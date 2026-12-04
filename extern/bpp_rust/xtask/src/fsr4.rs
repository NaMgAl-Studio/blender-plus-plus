use bpp_upscale::{FSR_SDK_DLL, FSR_SDK_DLL_VERSION, fsr_provider_filename};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;

use crate::{TaskResult, workspace};

const REPOSITORY: &str = "https://github.com/Astyyyyy/fsr4-vk.git";
const REVISION: &str = "b0125ea9798633750f83ebabbc00279bcb49d8dd";
const BUILD_DIR: &str = "build/blender-plus-plus";

pub fn setup(input: &Path) -> TaskResult<()> {
    let filename =
        fsr_provider_filename().ok_or("FSR setup supports x86-64 Linux and Windows only")?;
    let dll = sdk_input(input)?;
    let workspace = workspace().canonicalize()?;
    let target = local_directory(&workspace, "target")?;
    let builds = local_directory(&target, "fsr4-vk")?;
    let job = tempfile::Builder::new()
        .prefix("build-")
        .tempdir_in(builds)?;
    let source = job.path().join("source");

    run(
        "cloning fsr4-vk build sources",
        Command::new("git").current_dir(job.path()).args([
            "clone",
            "--no-checkout",
            REPOSITORY,
            "source",
        ]),
    )?;
    run(
        "checking out the pinned fsr4-vk revision",
        Command::new("git")
            .current_dir(&source)
            .args(["checkout", "--detach", REVISION]),
    )?;
    run(
        "initializing pinned shader tool sources",
        Command::new("git").current_dir(&source).args([
            "submodule",
            "update",
            "--init",
            "--recursive",
        ]),
    )?;

    let python = if cfg!(windows) { "python" } else { "python3" };
    run(
        "validating the SDK DLL and extracting, converting and patching assets",
        Command::new(python)
            .current_dir(&source)
            .args(["tools/setup.py", "--dll"])
            .arg(&dll),
    )?;

    let mut configure = Command::new("cmake");
    configure.current_dir(&source).args([
        "-S",
        ".",
        "-B",
        BUILD_DIR,
        "-DCMAKE_BUILD_TYPE=Release",
        "-DFSR4_EMBEDDED_ASSETS=ON",
        "-DCMAKE_LIBRARY_OUTPUT_DIRECTORY_RELEASE=provider",
        "-DCMAKE_RUNTIME_OUTPUT_DIRECTORY_RELEASE=provider",
    ]);
    if cfg!(windows) {
        configure.args(["-A", "x64"]);
    }
    run("configuring the native FSR provider", &mut configure)?;
    run(
        "building the native FSR provider",
        Command::new("cmake").current_dir(&source).args([
            "--build",
            BUILD_DIR,
            "--config",
            "Release",
            "--target",
            "amd_fidelityfx_upscaler_vk",
            "--parallel",
            "4",
        ]),
    )?;

    let provider = source.join(BUILD_DIR).join("provider").join(filename);
    let metadata = fs::metadata(&provider)
        .map_err(|error| format!("locating {}: {error}", provider.display()))?;
    if !metadata.is_file() || metadata.len() == 0 {
        return Err(format!("no usable provider produced at {}", provider.display()).into());
    }
    let _ = job.keep();
    println!("FSR Vulkan provider: {}", provider.display());
    Ok(())
}

fn sdk_input(input: &Path) -> TaskResult<PathBuf> {
    let dll = input.canonicalize().map_err(|error| {
        format!(
            "expected local SDK {FSR_SDK_DLL} {FSR_SDK_DLL_VERSION}: {}: {error}",
            input.display()
        )
    })?;
    if !fs::metadata(&dll)?.is_file() {
        return Err(format!("expected an SDK DLL file, got {}", dll.display()).into());
    }
    Ok(dll)
}

fn local_directory(parent: &Path, name: &str) -> TaskResult<PathBuf> {
    let path = parent.join(name);
    fs::create_dir_all(&path)?;
    if path.canonicalize()? != path {
        return Err(format!("FSR build directory must not redirect: {}", path.display()).into());
    }
    Ok(path)
}

fn run(stage: &str, command: &mut Command) -> TaskResult<()> {
    let status = command.status().map_err(|error| {
        format!(
            "{stage}: could not start {:?}: {error}",
            command.get_program()
        )
    })?;
    if !status.success() {
        return Err(format!("{stage}: {:?} exited with {status}", command.get_program()).into());
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn setup_rejects_a_missing_sdk_or_directory_before_starting_tools() {
        let dir = tempfile::tempdir().unwrap();
        let missing = dir.path().join(FSR_SDK_DLL);
        assert!(
            sdk_input(&missing)
                .unwrap_err()
                .to_string()
                .contains(FSR_SDK_DLL_VERSION)
        );
        fs::create_dir(&missing).unwrap();
        assert!(
            sdk_input(&missing)
                .unwrap_err()
                .to_string()
                .contains("expected an SDK DLL file")
        );
    }
}
