mod archive;
mod install;
mod process;
mod release;

use std::ffi::OsStr;
use std::fs::File;
use std::io::{self, Read, Write};
use std::path::Path;
use std::process::ExitCode;

use anyhow::{Context, Result, bail, ensure};
use release::{Config, Entry};
use serde::Serialize;
use serde_json::json;

pub fn emit(event: &impl Serialize) -> Result<()> {
    let mut stdout = io::stdout().lock();
    serde_json::to_writer(&mut stdout, event)?;
    stdout.write_all(b"\n")?;
    stdout.flush()?;
    Ok(())
}

fn check(config: &Config, app: &Path) -> Result<()> {
    let Some((release, version)) = release::check(config)? else {
        return emit(&json!({"event": "current", "installed": config.version.to_string()}));
    };
    let mut asset = release.recommended(config).map(|a| a.name.as_str());
    let can_stage = (|| {
        ensure!(
            config.key.is_some(),
            "This build has no trusted release signing key"
        );
        install::Install::open(config, app)?;
        let manifest = release::manifest(config, &release)?;
        let (_, asset) = manifest.archive(config, &release)?;
        Ok::<_, anyhow::Error>(asset.name.as_str())
    })();
    let notice = match &can_stage {
        Ok(signed) => {
            asset = Some(signed);
            None
        }
        Err(error) => Some(format!("{error:#}")),
    };
    let tag = &release.tag_name;
    let notes: String = release
        .body
        .as_deref()
        .unwrap_or_default()
        .chars()
        .filter(|c| !c.is_control() || matches!(c, '\n' | '\t'))
        .take(4000)
        .collect();
    emit(&json!({
        "event": "release",
        "installed": config.version.to_string(),
        "version": version.to_string(),
        "tag": tag,
        "url": config.release_url(tag),
        "asset": asset,
        "notes": notes,
        "can_stage": can_stage.is_ok(),
        "notice": notice,
    }))
}

fn as_text(arg: &OsStr) -> Result<&str> {
    arg.to_str().context("Invalid updater argument encoding")
}

fn pid(arg: &OsStr) -> Result<u32> {
    let pid = as_text(arg)?.parse()?;
    ensure!(pid != 0, "Invalid Alloy process ID");
    Ok(pid)
}

fn run() -> Result<()> {
    let config = Config::built()?;
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    let [command, rest @ ..] = args.as_slice() else {
        bail!("Specify check, stage, arm, recover, manifest-entry or manifest-message");
    };
    match (as_text(command)?, rest) {
        ("check", [app]) => check(&config, Path::new(app)),
        ("stage", [app, tag]) => {
            let version = install::Install::open(&config, Path::new(app))?.stage(as_text(tag)?)?;
            emit(&json!({"event": "staged", "version": version}))
        }
        ("arm", [app, process, rest @ ..]) if rest.len() <= 1 => {
            let approval = install::Install::open(&config, Path::new(app))?
                .arm(pid(process)?, rest.first().map(Path::new))?;
            emit(&json!({"event": "armed", "approval": approval}))
        }
        ("apply-wait", [app, process, tag, handoff, rest @ ..]) if rest.len() <= 1 => {
            install::Install::open(&config, Path::new(app))?.apply_wait(
                pid(process)?,
                as_text(tag)?,
                Path::new(handoff),
                rest.first().map(Path::new),
            )
        }
        ("recover", [root]) => {
            install::recover(&config, Path::new(root))?;
            emit(&json!({"event": "recovered"}))
        }
        ("manifest-entry", [tag, floor, archive]) => emit(&Entry::for_archive(
            &config,
            as_text(tag)?,
            as_text(floor)?,
            Path::new(archive),
        )?),
        ("manifest-message", [path]) => {
            let mut bytes = Vec::new();
            File::open(path)?
                .take(16 * 1024 + 1)
                .read_to_end(&mut bytes)?;
            ensure!(
                bytes.len() <= 16 * 1024,
                "Manifest entry exceeds the size limit"
            );
            let entry: Entry = serde_json::from_slice(&bytes)?;
            io::stdout().write_all(&entry.signing_message()?)?;
            Ok(())
        }
        _ => bail!("Unsupported updater command or incorrect arguments"),
    }
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            if let Err(report_error) =
                emit(&json!({"event": "error", "message": format!("{error:#}")}))
            {
                eprintln!("{error:#} (could not report the error: {report_error:#})");
            }
            ExitCode::FAILURE
        }
    }
}
