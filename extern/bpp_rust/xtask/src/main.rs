mod fsr4;

use std::path::Path;

type TaskResult<T> = Result<T, Box<dyn std::error::Error>>;

fn main() -> TaskResult<()> {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    match args.as_slice() {
        [command] if command == "headers" => generate_header(),
        [command, dll] if command == "setup-fsr4" => fsr4::setup(Path::new(dll)),
        _ => Err(concat!(
            "usage: cargo run -p bpp-xtask -- headers\n",
            "       cargo run -p bpp-xtask -- setup-fsr4 <path/to/amd_fidelityfx_upscaler_dx12.dll>"
        )
        .into()),
    }
}

fn workspace() -> &'static Path {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("xtask is inside the workspace")
}

fn generate_header() -> TaskResult<()> {
    let workspace = workspace();
    let output = workspace.join("include/bpp_rust.h");
    std::fs::create_dir_all(output.parent().expect("header has a parent directory"))?;

    let header = cbindgen::Builder::new()
        .with_crate(workspace.join("crates/bpp-ffi"))
        .with_config(cbindgen::Config::from_file(
            workspace.join("cbindgen.toml"),
        )?)
        .generate()?;
    header.write_to_file(&output);
    println!("generated {}", output.display());
    Ok(())
}
