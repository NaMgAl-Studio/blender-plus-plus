use std::collections::BTreeMap;
use std::fs::{self, File, Metadata, OpenOptions};
use std::io::{self, Read};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::thread::sleep;
use std::time::{Duration, Instant};

use anyhow::{Context, Result, bail, ensure};
use serde::{Deserialize, Serialize, de::DeserializeOwned};
use serde_json::json;

use crate::archive::{self, HELPER, MARKER, plain, require_type, safe_component};
use crate::process::{self, Parent};
use crate::release::{self, Config, Manifest};

pub const STATE: &str = ".alloy-update";
const STAGED: &str = "staged";
const PLAN: &str = "transaction.json";
const BACKUP: &str = "backup";
const PREPARE: &str = "preparing";
const MANIFEST: &str = "manifest.json";
const TICK: Duration = Duration::from_millis(100);

pub struct Install<'a> {
    root: PathBuf,
    app: PathBuf,
    state: PathBuf,
    config: &'a Config,
}

fn optional_metadata(path: &Path) -> Result<Option<Metadata>> {
    match fs::symlink_metadata(path) {
        Ok(meta) => Ok(Some(meta)),
        Err(err) if err.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(err) => Err(err).with_context(|| format!("Inspecting {}", path.display())),
    }
}

fn owned_dir(path: &Path, private: bool) -> Result<()> {
    require_type(path, true)?;
    #[cfg(target_os = "linux")]
    {
        use std::os::unix::fs::MetadataExt;
        let meta = fs::metadata(path)?;
        let uid = rustix::process::getuid();
        ensure!(
            !uid.is_root()
                && uid == rustix::process::geteuid()
                && meta.uid() == uid.as_raw()
                && meta.mode() & (if private { 0o077 } else { 0o022 }) == 0,
            "Update directory is not owned exclusively by this user: {}",
            path.display()
        );
    }
    #[cfg(not(target_os = "linux"))]
    let _ = private;
    Ok(())
}

fn make_private(path: &Path) -> Result<()> {
    #[cfg(unix)]
    let created = {
        use std::os::unix::fs::DirBuilderExt;
        fs::DirBuilder::new().mode(0o700).create(path)
    };
    #[cfg(not(unix))]
    let created = fs::create_dir(path);
    match created {
        Ok(()) => (),
        Err(err) if err.kind() == io::ErrorKind::AlreadyExists => (),
        Err(err) => return Err(err).with_context(|| format!("Creating {}", path.display())),
    }
    owned_dir(path, true)
}

fn portable_root(path: &Path) -> Result<()> {
    owned_dir(path, false)?;
    #[cfg(target_os = "linux")]
    {
        let system = [
            "/usr", "/bin", "/sbin", "/lib", "/lib64", "/etc", "/sys", "/proc", "/nix", "/opt",
            "/snap", "/var", "/run",
        ];
        ensure!(
            path.parent().is_some()
                && !system.iter().any(|d| path.starts_with(d))
                && !std::env::home_dir()
                    .is_some_and(|home| home.canonicalize().is_ok_and(|home| home == path))
                && !Path::new("/.flatpak-info").exists()
                && !path.components().any(|c| matches!(
                    c.as_os_str().to_str(),
                    Some("flatpak" | ".nix-profile" | "squashfs-root")
                )),
            "Use the package manager or release page to update this install"
        );
    }
    #[cfg(windows)]
    {
        let profile =
            std::env::var_os("USERPROFILE").context("Cannot determine the Windows user profile")?;
        let profile = PathBuf::from(profile).canonicalize()?;
        let relative = path
            .strip_prefix(&profile)
            .context("In-place updates require a portable install in the user profile")?;
        ensure!(
            !relative.as_os_str().is_empty()
                && !relative.components().any(|c| ["AppData", "WindowsApps"]
                    .iter()
                    .any(|p| c.as_os_str().eq_ignore_ascii_case(p))),
            "Use the package manager or release page to update this install"
        );
    }
    Ok(())
}

fn remove_private(path: &Path) -> Result<()> {
    if optional_metadata(path)?.is_some() {
        owned_dir(path, true)?;
        fs::remove_dir_all(path).with_context(|| format!("Removing {}", path.display()))?;
    }
    Ok(())
}

fn sync_dir(path: &Path) -> Result<()> {
    #[cfg(unix)]
    File::open(path)?.sync_all()?;
    #[cfg(not(unix))]
    let _ = path;
    Ok(())
}

fn move_path(from: &Path, to: &Path) -> Result<()> {
    ensure!(
        optional_metadata(to)?.is_none(),
        "Destination already exists: {}",
        to.display()
    );
    fs::rename(from, to)
        .with_context(|| format!("Moving {} to {}", from.display(), to.display()))?;
    sync_dir(from.parent().context("Missing source directory")?)?;
    sync_dir(to.parent().context("Missing destination directory")?)
}

fn read_json<T: DeserializeOwned>(path: &Path) -> Result<T> {
    require_type(path, false)?;
    let mut bytes = Vec::new();
    File::open(path)?
        .take(512 * 1024 + 1)
        .read_to_end(&mut bytes)?;
    ensure!(
        bytes.len() <= 512 * 1024,
        "Update state file exceeds the size limit"
    );
    serde_json::from_slice(&bytes).with_context(|| format!("Reading {}", path.display()))
}

fn write_json(path: &Path, obj: &impl Serialize) -> Result<()> {
    let parent = path.parent().context("Missing update state directory")?;
    let mut tmp = tempfile::NamedTempFile::new_in(parent)?;
    serde_json::to_writer(tmp.as_file_mut(), obj)?;
    tmp.as_file().sync_all()?;
    tmp.persist(path)?;
    sync_dir(parent)
}

impl<'a> Install<'a> {
    pub fn open(config: &'a Config, app: &Path) -> Result<Self> {
        require_type(app, false)?;
        let app = app.canonicalize()?;
        let install = Self::from_root(
            config,
            app.parent().context("Missing Alloy install directory")?,
        )?;
        ensure!(
            app == install.app.canonicalize()?,
            "Unexpected installed application executable"
        );
        archive::validate_bundle(&install.root, config)?;
        Ok(install)
    }

    fn from_root(config: &'a Config, root: &Path) -> Result<Self> {
        require_type(root, true)?;
        let root = root.canonicalize()?;
        portable_root(&root)?;
        archive::check_marker(&root, config)?;
        let app = root.join(config.app);
        let state = root.join(STATE);
        Ok(Self {
            root,
            app,
            state,
            config,
        })
    }

    fn lock(&self) -> Result<File> {
        make_private(&self.state)?;
        let path = self.state.join("lock");
        if optional_metadata(&path)?.is_some() {
            require_type(&path, false)?;
        }
        let lock = OpenOptions::new()
            .read(true)
            .write(true)
            .create(true)
            .truncate(false)
            .open(path)?;
        lock.try_lock()
            .context("Another update operation is already running")?;
        Ok(lock)
    }

    fn require_idle(&self) -> Result<()> {
        ensure!(
            optional_metadata(&self.state.join(PLAN))?.is_none()
                && optional_metadata(&self.state.join(BACKUP))?.is_none(),
            "An interrupted update needs recovery before preparing another release"
        );
        Ok(())
    }

    fn staged(&self, tag: &str) -> Result<Manifest> {
        let ready = self.state.join(STAGED);
        owned_dir(&ready, true)?;
        let manifest: Manifest = read_json(&ready.join(MANIFEST))?;
        manifest.verify(self.config, tag)?;
        let payload = ready.join("payload");
        require_type(&payload, true)?;
        archive::validate_bundle(&payload, self.config)?;
        Ok(manifest)
    }

    pub fn stage(&self, tag: &str) -> Result<String> {
        let _lock = self.lock()?;
        self.require_idle()?;
        let staged = self.state.join(STAGED);
        let already_prepared = optional_metadata(&staged)?.is_some();
        if already_prepared {
            owned_dir(&staged, true)?;
            let manifest: Manifest = read_json(&staged.join(MANIFEST))?;
            if manifest.entry.tag == tag {
                return Ok(self.staged(tag)?.entry.version);
            }
        }

        let release = release::by_tag(self.config, tag)?;
        let manifest = release::manifest(self.config, &release)?;
        let (verified, asset) = manifest.archive(self.config, &release)?;

        let working = self.state.join(PREPARE);
        remove_private(&working)?;
        make_private(&working)?;
        let prepared = (|| {
            let archive = working.join("download");
            let file = OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(&archive)?;
            release::download(asset, &verified, file, |bytes, total| {
                crate::emit(&json!({"event": "download", "bytes": bytes, "total": total}))
            })?;
            crate::emit(&json!({"event": "extract"}))?;
            archive::extract(
                File::open(&archive)?,
                &verified,
                &working.join("payload"),
                self.config,
            )?;
            fs::remove_file(&archive)?;
            write_json(&working.join(MANIFEST), &manifest)?;
            let retired = tempfile::tempdir_in(&self.state)?;
            let old = retired.path().join(STAGED);
            if already_prepared {
                fs::rename(&staged, &old)?;
            }
            if let Err(err) = fs::rename(&working, &staged) {
                if already_prepared && let Err(restore) = fs::rename(&old, &staged) {
                    let retained = retired.keep();
                    bail!(
                        "Couldn't publish staging: {err}; couldn't restore staging: {restore}. Retained at {}",
                        retained.display()
                    );
                }
                return Err(err).context("Publishing prepared update");
            }
            sync_dir(&self.state)?;
            Ok(())
        })();
        if let Err(error) = &prepared
            && let Err(cleanup) = remove_private(&working)
        {
            bail!("{error:#}; couldn't clear interrupted staging: {cleanup:#}");
        }
        prepared?;
        Ok(manifest.entry.version)
    }

    pub fn arm(&self, pid: u32, saved_file: Option<&Path>) -> Result<PathBuf> {
        let lock = self.lock()?;
        self.require_idle()?;
        let staged = self.state.join(STAGED);
        owned_dir(&staged, true)?;
        let manifest: Manifest = read_json(&staged.join(MANIFEST))?;
        let tag = &manifest.entry.tag;
        self.staged(tag)?;
        let recovery = self.state.join("recovery");
        make_private(&recovery)?;
        let source = self.root.join(HELPER);
        require_type(&source, false)?;
        let tmp = tempfile::NamedTempFile::new_in(&recovery)?;
        fs::copy(&source, tmp.path())?;
        let runner = recovery.join(HELPER);
        tmp.as_file().sync_all()?;
        if optional_metadata(&runner)?.is_some() {
            require_type(&runner, false)?;
        }
        tmp.persist(&runner)?;
        sync_dir(&recovery)?;

        let handoff = tempfile::Builder::new()
            .prefix("handoff-")
            .tempdir_in(&self.state)?;
        let log = File::create(handoff.path().join("apply.log"))?;
        let mut command = Command::new(&runner);
        command
            .arg("apply-wait")
            .arg(&self.app)
            .arg(pid.to_string())
            .arg(tag)
            .arg(handoff.path());
        if let Some(saved_file) = saved_file {
            command.arg(saved_file);
        }
        command
            .current_dir(&recovery)
            .stdout(Stdio::from(log.try_clone()?))
            .stderr(Stdio::from(log));
        drop(lock);
        let mut child = process::detached_worker(&mut command)?;
        let start = Instant::now();
        while start.elapsed() < Duration::from_secs(10) {
            if optional_metadata(&handoff.path().join("armed"))?.is_some() {
                return Ok(handoff.keep().join("approved"));
            }
            if let Some(status) = child.try_wait()? {
                let mut log = String::new();
                File::open(handoff.path().join("apply.log"))?
                    .take(8192)
                    .read_to_string(&mut log)?;
                bail!(
                    "Update helper could not prepare for restart ({status}): {}",
                    log.trim()
                );
            }
            sleep(TICK);
        }
        stop_child(&mut child)?;
        bail!("Timed out preparing the update helper; Alloy has not been closed")
    }

    pub fn apply_wait(
        &self,
        pid: u32,
        tag: &str,
        handoff: &Path,
        saved_file: Option<&Path>,
    ) -> Result<()> {
        let _lock = self.lock()?;
        self.require_idle()?;
        ensure!(
            handoff.parent() == Some(&self.state)
                && handoff
                    .file_name()
                    .and_then(|s| s.to_str())
                    .is_some_and(|s| s.starts_with("handoff-")),
            "Invalid update handoff"
        );
        owned_dir(handoff, true)?;
        let manifest = self.staged(tag)?;
        if let Some(saved_file) = saved_file {
            ensure!(
                saved_file.is_absolute() && saved_file.is_file(),
                "Cannot reopen the saved project"
            );
        }
        let parent = Parent::open(pid, &self.app.canonicalize()?)?;
        File::create_new(handoff.join("armed"))?;
        let approved = handoff.join("approved");
        let start = Instant::now();
        loop {
            if optional_metadata(&approved)?.is_some() {
                require_type(&approved, false)?;
                break;
            }
            ensure!(
                !parent.exited(TICK)? && start.elapsed() < Duration::from_secs(90),
                "The update restart was not approved"
            );
        }
        let start = Instant::now();
        while !parent.exited(TICK)? {
            ensure!(
                start.elapsed() < Duration::from_secs(120),
                "Alloy did not exit; update was not applied"
            );
        }
        require_type(&approved, false).context("The update restart was cancelled")?;

        let health = handoff.join("healthy");
        let outcome = self.activate(&health, saved_file);
        let result_path = self.state.join("result.json");
        match outcome {
            Ok(()) => {
                let cleanup = self.clean_committed();
                write_json(
                    &result_path,
                    &json!({
                        "version": manifest.entry.version, "ok": true,
                        "cleanup_error": cleanup.as_ref().err().map(|err| format!("{err:#}")),
                    }),
                )?;
                cleanup.context("Update started successfully but its backup cleanup is incomplete")
            }
            Err(err) => {
                let recovery = self.recover();
                let result = json!({
                    "ok": false, "version": manifest.entry.version, "error": format!("{err:#}"),
                    "recovery_error": recovery.as_ref().err().map(|e| format!("{e:#}")),
                });
                if recovery.is_ok() {
                    let report = write_json(&result_path, &result);
                    // If another instance blocked the update, leave that instance alone.
                    if process::ensure_closed(&self.app.canonicalize()?).is_ok() {
                        process::launch(&self.app, saved_file, None)?;
                    }
                    report?;
                } else {
                    write_json(&result_path, &result)?;
                    recovery.context(
                        "Couldn't restore the previous release; the recovery backup was retained",
                    )?;
                }
                Err(err)
            }
        }
    }

    fn activate(&self, health: &Path, saved_file: Option<&Path>) -> Result<()> {
        process::ensure_closed(&self.app.canonicalize()?)?;
        let payload = self.state.join(STAGED).join("payload");
        let old_version = archive::bundle_version(&self.root)?;
        let new_version = archive::bundle_version(&payload)?;
        preserve_local(&self.root, &payload, &old_version, &new_version)?;

        let mut journal = Journal::plan(self, &payload, &old_version, &new_version)?;
        let backup = self.state.join(BACKUP);
        let journal_path = self.state.join(PLAN);
        make_private(&backup)?;
        write_json(&journal_path, &journal)?;
        journal.switch(&self.root, &payload, &backup)?;

        let mut child = process::launch(&self.app, saved_file, Some(health))?;
        if let Err(err) = await_health(&mut child, health) {
            stop_child(&mut child).context("Cannot stop the unhealthy updated process")?;
            return Err(err);
        }
        journal.committed = true;
        if let Err(err) = write_json(&journal_path, &journal) {
            stop_child(&mut child)
                .context("Cannot stop the updated process after a journal error")?;
            return Err(err);
        }
        Ok(())
    }

    fn clean_committed(&self) -> Result<()> {
        archive::validate_bundle(&self.root, self.config)?;
        remove_private(&self.state.join(STAGED))?;
        remove_private(&self.state.join(BACKUP))?;
        fs::remove_file(self.state.join(PLAN))?;
        sync_dir(&self.state)
    }

    fn recover(&self) -> Result<()> {
        let journal_path = self.state.join(PLAN);
        if optional_metadata(&journal_path)?.is_none() {
            let backup = self.state.join(BACKUP);
            if optional_metadata(&backup)?.is_some() {
                owned_dir(&backup, true)?;
                fs::remove_dir(backup)
                    .context("A backup without a transaction journal requires manual recovery")?;
            }
            return Ok(());
        }
        let journal: Journal = read_json(&journal_path)?;
        journal.validate(self.config)?;
        if journal.committed {
            return self.clean_committed();
        }
        if optional_metadata(&self.app)?.is_some() {
            process::ensure_closed(&self.app.canonicalize()?)?;
        }
        let staged = self.state.join(STAGED);
        owned_dir(&staged, true)?;
        let payload = staged.join("payload");
        require_type(&payload, true)?;
        let backup = self.state.join(BACKUP);
        owned_dir(&backup, true)?;
        journal.rollback(&self.root, &payload, &backup)?;
        archive::validate_bundle(&self.root, self.config)?;
        fs::remove_file(journal_path)?;
        fs::remove_dir(backup)?;
        sync_dir(&self.state)
    }
}

pub fn recover(config: &Config, root: &Path) -> Result<()> {
    let install = Install::from_root(config, root)?;
    let _lock = install.lock()?;
    install.recover()
}

fn stop_child(child: &mut Child) -> Result<()> {
    if child.try_wait()?.is_none() {
        child.kill()?;
    }
    child.wait()?;
    Ok(())
}

fn await_health(child: &mut Child, health: &Path) -> Result<()> {
    let start = Instant::now();
    while start.elapsed() < Duration::from_secs(90) {
        if let Some(status) = child.try_wait()? {
            bail!("Updated Alloy exited before startup completed ({status})");
        }
        if optional_metadata(health)?.is_some() {
            require_type(health, false)?;
            return Ok(());
        }
        sleep(TICK);
    }
    bail!("Updated Alloy did not acknowledge startup within 90 seconds")
}

fn preserve_local(root: &Path, payload: &Path, old_version: &str, new_version: &str) -> Result<()> {
    let old_config = root.join(old_version).join("config");
    let new_config = payload.join(new_version).join("config");
    clear_staged_local(&new_config)?;
    if optional_metadata(&old_config)?.is_some() {
        copy_local(&old_config, &new_config)?;
    }
    for dir in ["bin", "lib", "blender.shared"] {
        let from = root.join(dir);
        let to = payload.join(dir);
        if optional_metadata(&to)?.is_none() {
            continue;
        }
        require_type(&to, true)?;
        for item in fs::read_dir(&to)? {
            let item = item?;
            if item.file_name().to_str().is_some_and(archive::local_name) {
                clear_staged_local(&item.path())?;
            }
        }
        if optional_metadata(&from)?.is_none() {
            continue;
        }
        require_type(&from, true)?;
        for item in fs::read_dir(&from)? {
            let item = item?;
            if item.file_name().to_str().is_some_and(archive::local_name) {
                copy_local(&item.path(), &to.join(item.file_name()))?;
            }
        }
    }
    Ok(())
}

fn clear_staged_local(to: &Path) -> Result<()> {
    // A retry may have left a copy inside staging. Never remove anything in the live install.
    if let Some(existing) = optional_metadata(to)? {
        if existing.is_dir() && plain(&existing) {
            fs::remove_dir_all(to)?;
        } else if existing.is_file() || existing.is_symlink() {
            fs::remove_file(to)?;
        } else {
            bail!("Unexpected staged file type at {}", to.display());
        }
    }
    Ok(())
}

fn copy_local(from: &Path, to: &Path) -> Result<()> {
    let meta = fs::symlink_metadata(from)?;
    #[cfg(unix)]
    if meta.is_symlink() {
        return std::os::unix::fs::symlink(fs::read_link(from)?, to)
            .context("Preserving a local symlink");
    }
    ensure!(
        plain(&meta),
        "Unsupported local provider file type at {}",
        from.display()
    );
    if meta.is_dir() {
        fs::create_dir(to)?;
        for item in fs::read_dir(from)? {
            let item = item?;
            copy_local(&item.path(), &to.join(item.file_name()))?;
        }
    } else {
        fs::copy(from, to)?;
    }
    Ok(())
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Change {
    old: bool,
    new: bool,
    dir: bool,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Journal {
    committed: bool,
    changes: BTreeMap<String, Change>,
}

impl Journal {
    fn plan(
        install: &Install<'_>,
        payload: &Path,
        old_version: &str,
        new_version: &str,
    ) -> Result<Self> {
        let mut changes = BTreeMap::new();
        for item in fs::read_dir(payload)? {
            let item = item?;
            let name = item
                .file_name()
                .into_string()
                .map_err(|_| anyhow::anyhow!("Invalid staged path name"))?;
            if name == MARKER {
                continue;
            }
            let dir = archive::managed_dir(&name);
            require_type(&item.path(), dir)?;
            let current = install.root.join(&name);
            let old = optional_metadata(&current)?.is_some();
            if old {
                require_type(&current, dir)?;
            }
            changes.insert(
                name,
                Change {
                    old,
                    new: true,
                    dir,
                },
            );
        }
        if old_version != new_version {
            changes.insert(
                old_version.to_owned(),
                Change {
                    old: true,
                    new: false,
                    dir: true,
                },
            );
        }
        let journal = Self {
            committed: false,
            changes,
        };
        journal.validate(install.config)?;
        Ok(journal)
    }

    fn validate(&self, config: &Config) -> Result<()> {
        ensure!(
            self.changes.contains_key(config.app) && self.changes.len() <= 2048,
            "Invalid update journal"
        );
        for (path, change) in &self.changes {
            ensure!(
                safe_component(path)
                    && path != MARKER
                    && (change.old || change.new)
                    && if change.dir {
                        archive::managed_dir(path)
                    } else {
                        archive::managed_file(config, path)
                    },
                "Unexpected path in update journal: {path:?}"
            );
        }
        Ok(())
    }

    fn switch(&self, root: &Path, payload: &Path, backup: &Path) -> Result<()> {
        for (path, change) in &self.changes {
            let current = root.join(path);
            if change.old {
                require_type(&current, change.dir)?;
                move_path(&current, &backup.join(path))?;
            }
            if change.new {
                let staged = payload.join(path);
                require_type(&staged, change.dir)?;
                move_path(&staged, &current)?;
            }
        }
        Ok(())
    }

    fn rollback(&self, root: &Path, payload: &Path, backup: &Path) -> Result<()> {
        let mut errors = Vec::new();
        for (path, change) in self.changes.iter().rev() {
            let current = root.join(path);
            let old = backup.join(path);
            let staged = payload.join(path);
            let restored = (|| -> Result<()> {
                if change.old && optional_metadata(&old)?.is_some() {
                    require_type(&old, change.dir)?;
                    if optional_metadata(&current)?.is_some() {
                        ensure!(change.new, "Unexpected install entry during rollback");
                        require_type(&current, change.dir)?;
                        move_path(&current, &staged)?;
                    }
                    move_path(&old, &current)?;
                } else if change.old {
                    require_type(&current, change.dir)?;
                } else if change.new
                    && optional_metadata(&staged)?.is_none()
                    && optional_metadata(&current)?.is_some()
                {
                    require_type(&current, change.dir)?;
                    move_path(&current, &staged)?;
                }
                Ok(())
            })();
            if let Err(err) = restored {
                errors.push(format!("{path}: {err:#}"));
            }
        }
        ensure!(
            errors.is_empty(),
            "Could not roll back every update path: {}",
            errors.join("; ")
        );
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rollback_restores_original_after_an_interrupted_swap() {
        let config = Config::built().unwrap();
        let temp = tempfile::tempdir().unwrap();
        let app = temp.path().join("install");
        let staged = temp.path().join("staged");
        let backup = temp.path().join("backup");
        fs::create_dir(&app).unwrap();
        fs::create_dir(&staged).unwrap();
        fs::create_dir(&backup).unwrap();
        fs::write(app.join(config.app), b"old").unwrap();
        fs::write(staged.join(config.app), b"new").unwrap();
        fs::write(app.join("COPYING"), b"license").unwrap();
        fs::write(app.join("portable"), b"preferences").unwrap();
        let changes = BTreeMap::from([
            (
                config.app.to_owned(),
                Change {
                    old: true,
                    new: true,
                    dir: false,
                },
            ),
            (
                "lib".to_owned(),
                Change {
                    old: false,
                    new: true,
                    dir: true,
                },
            ),
        ]);
        let journal = Journal {
            committed: false,
            changes,
        };
        journal.validate(&config).unwrap();
        assert!(journal.switch(&app, &staged, &backup).is_err());
        assert_eq!(fs::read(app.join(config.app)).unwrap(), b"new");
        journal.rollback(&app, &staged, &backup).unwrap();
        journal.rollback(&app, &staged, &backup).unwrap();
        assert_eq!(fs::read(app.join(config.app)).unwrap(), b"old");
        assert_eq!(fs::read(staged.join(config.app)).unwrap(), b"new");
        assert_eq!(fs::read(app.join("COPYING")).unwrap(), b"license");
        assert_eq!(fs::read(app.join("portable")).unwrap(), b"preferences");
    }

    #[test]
    fn preserves_config_and_local_providers_without_reintroducing_removed_copies() {
        let temp = tempfile::tempdir().unwrap();
        let root = temp.path().join("installed");
        let payload = temp.path().join("replacement");
        fs::create_dir_all(root.join("5.2/config")).unwrap();
        fs::create_dir_all(root.join("lib/amd_fidelityfx_upscaler_vk")).unwrap();
        fs::create_dir_all(payload.join("5.3")).unwrap();
        fs::create_dir_all(payload.join("lib")).unwrap();
        fs::write(root.join("5.2/config/userpref.blend"), b"preferences").unwrap();
        let provider_path = "lib/amd_fidelityfx_upscaler_vk/provider.bin";
        fs::write(root.join(provider_path), b"locally built").unwrap();
        preserve_local(&root, &payload, "5.2", "5.3").unwrap();
        assert_eq!(
            fs::read(payload.join(provider_path)).unwrap(),
            b"locally built"
        );
        assert_eq!(
            fs::read(payload.join("5.3/config/userpref.blend")).unwrap(),
            b"preferences"
        );
        fs::remove_dir_all(root.join("lib/amd_fidelityfx_upscaler_vk")).unwrap();
        preserve_local(&root, &payload, "5.2", "5.3").unwrap();
        assert!(!payload.join(provider_path).exists());
    }
}
