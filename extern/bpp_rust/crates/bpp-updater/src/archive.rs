use std::fs::{self, File, Metadata, OpenOptions};
use std::io::{self, Read, Seek};
use std::path::{Path, PathBuf};

use anyhow::{Context, Result, bail, ensure};

use crate::release::{Config, Format, Verified};

pub const MARKER: &str = ".alloy-portable-updater";
pub const HELPER: &str = if cfg!(windows) {
    "alloy-updater.exe"
} else {
    "alloy-updater"
};
const MAX_FILES: usize = 200_000;
const MAX_UNPACKED: u64 = 20 * 1024 * 1024 * 1024;

pub fn version_dir(name: &str) -> bool {
    name.split_once('.').is_some_and(|(a, b)| {
        [a, b]
            .iter()
            .all(|n| !n.is_empty() && n.len() <= 3 && n.bytes().all(|c| c.is_ascii_digit()))
    })
}

pub fn managed_dir(name: &str) -> bool {
    matches!(name, "bin" | "lib" | "blender.shared") || version_dir(name)
}

pub fn managed_file(config: &Config, name: &str) -> bool {
    !local_name(name)
        && (name == config.app
            || matches!(
                name,
                MARKER
                    | HELPER
                    | "blender-launcher"
                    | "blender-thumbnailer"
                    | "blender-launcher.exe"
                    | "blender-thumbnailer.exe"
            )
            || cfg!(windows)
                && matches!(
                    name,
                    "blender.exe.manifest" | "blender-launcher.exe.manifest"
                )
            || (cfg!(windows) && name.to_ascii_lowercase().ends_with(".dll")))
}

pub fn local_name(name: &str) -> bool {
    let name = name.to_ascii_lowercase();
    matches!(
        name.as_str(),
        "portable" | "config" | "notice" | "copying" | "phonon.dll"
    ) || name.starts_with("amd_fidelityfx_upscaler_vk")
        || name.starts_with("libphonon")
}

pub fn safe_component(name: &str) -> bool {
    if name.is_empty()
        || name.len() > 240
        || name.ends_with(['.', ' '])
        || name
            .chars()
            .any(|c| c.is_control() || "/\\:<>|*?\"".contains(c))
    {
        return false;
    }
    let base = name
        .split('.')
        .next()
        .unwrap_or_default()
        .trim_end()
        .to_ascii_uppercase();
    !matches!(
        base.as_str(),
        "CON" | "PRN" | "AUX" | "NUL" | "CONIN$" | "CONOUT$"
    ) && !base
        .strip_prefix("COM")
        .or_else(|| base.strip_prefix("LPT"))
        .is_some_and(|n| {
            matches!(
                n,
                "0" | "1"
                    | "2"
                    | "3"
                    | "4"
                    | "5"
                    | "6"
                    | "7"
                    | "8"
                    | "9"
                    | "\u{00b9}"
                    | "\u{00b2}"
                    | "\u{00b3}"
            )
        })
}

pub fn plain(meta: &Metadata) -> bool {
    if meta.is_symlink() {
        return false;
    }
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x400;
        if meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
            return false;
        }
    }
    meta.is_file() || meta.is_dir()
}

pub fn require_type(path: &Path, dir: bool) -> Result<()> {
    let meta = fs::symlink_metadata(path).with_context(|| format!("Missing {}", path.display()))?;
    ensure!(
        plain(&meta) && if dir { meta.is_dir() } else { meta.is_file() },
        "Unexpected file type at {}",
        path.display()
    );
    Ok(())
}

fn require_app(path: &Path) -> Result<()> {
    require_type(path, false)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        ensure!(
            fs::metadata(path)?.permissions().mode() & 0o100 != 0,
            "Expected an executable at {}",
            path.display()
        );
    }
    Ok(())
}

pub fn check_marker(root: &Path, config: &Config) -> Result<()> {
    let path = root.join(MARKER);
    require_type(&path, false).context("This install is not opted in to portable updates")?;
    let mut marker = String::new();
    File::open(path)?.take(512).read_to_string(&mut marker)?;
    ensure!(
        marker == config.marker(),
        "Portable marker does not match this release repository"
    );
    Ok(())
}

pub fn bundle_version(root: &Path) -> Result<String> {
    let mut found = None;
    for item in fs::read_dir(root)? {
        let item = item?;
        if let Some(name) = item.file_name().to_str().filter(|s| version_dir(s)) {
            ensure!(
                found.is_none(),
                "Portable install has more than one version directory"
            );
            require_type(&item.path(), true)?;
            found = Some(name.to_owned());
        }
    }
    found.context("Portable install has no version directory")
}

pub fn validate_bundle(root: &Path, config: &Config) -> Result<String> {
    check_marker(root, config)?;
    require_app(&root.join(config.app))?;
    require_app(&root.join(HELPER))?;
    let version = bundle_version(root)?;
    let library_dir = if cfg!(windows) {
        "blender.shared"
    } else {
        "lib"
    };
    require_type(&root.join(library_dir), true)?;
    let resource = root.join(&version);
    for subdir in ["scripts", "scripts/startup", "scripts/startup/bl_operators"] {
        require_type(&resource.join(subdir), true)?;
    }
    require_type(
        &resource.join("scripts/startup/bl_operators/alloy_update.py"),
        false,
    )?;
    Ok(version)
}

struct Unpacker<'a> {
    destination: &'a Path,
    config: &'a Config,
    wrapper: &'a str,
    wrapped: Option<bool>,
    files: usize,
    bytes: u64,
    #[cfg(target_os = "linux")]
    links: Vec<(PathBuf, PathBuf)>,
}

impl Unpacker<'_> {
    fn path(&mut self, name: &str, size: u64, dir: bool) -> Result<Option<PathBuf>> {
        self.files += 1;
        self.bytes = self
            .bytes
            .checked_add(size)
            .context("Archive size overflow")?;
        ensure!(
            self.files <= MAX_FILES && self.bytes <= MAX_UNPACKED,
            "Unpacked update exceeds the file or size limit"
        );
        let name = name.strip_suffix('/').unwrap_or(name);
        if name == "." && dir {
            return Ok(None);
        }
        let name = name.strip_prefix("./").unwrap_or(name);
        let mut parts: Vec<_> = name.split('/').collect();
        ensure!(
            parts.len() <= 50 && parts.iter().all(|p| safe_component(p)),
            "Invalid path in update archive: {name:?}"
        );
        let wrapped = parts[0] == self.wrapper;
        ensure!(
            self.wrapped.is_none_or(|w| w == wrapped),
            "Archive mixes flat and wrapped paths"
        );
        self.wrapped = Some(wrapped);
        if wrapped {
            parts.remove(0);
            if parts.is_empty() {
                ensure!(dir, "Archive wrapper is not a directory");
                return Ok(None);
            }
        }
        let top = parts[0];
        if parts.iter().any(|p| local_name(p)) {
            return Ok(None);
        }
        if managed_dir(top) {
            ensure!(
                parts.len() > 1 || dir,
                "Expected managed directory at {name:?}"
            );
        } else if managed_file(self.config, top) {
            ensure!(
                parts.len() == 1 && !dir,
                "Expected managed file at {name:?}"
            );
        } else {
            return Ok(None);
        }
        Ok(Some(parts.iter().collect()))
    }

    fn dir(&self, rel: &Path) -> Result<()> {
        fs::create_dir_all(self.destination.join(rel))
            .with_context(|| format!("Cannot stage directory {}", rel.display()))
    }

    fn file(&self, rel: &Path, reader: impl Read, size: u64, mode: u32) -> Result<()> {
        if let Some(parent) = rel.parent() {
            self.dir(parent)?;
        }
        let mut out = OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(self.destination.join(rel))
            .with_context(|| format!("Cannot stage file {}", rel.display()))?;
        let copied = io::copy(&mut reader.take(size + 1), &mut out)?;
        ensure!(
            copied == size,
            "Truncated or oversized archive member {}",
            rel.display()
        );
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            out.set_permissions(fs::Permissions::from_mode(mode & 0o777))?;
        }
        #[cfg(not(unix))]
        let _ = mode;
        out.sync_all()?;
        Ok(())
    }

    fn zip(&mut self, source: impl Read + Seek) -> Result<()> {
        let mut archive = zip::ZipArchive::new(source).context("Invalid ZIP archive")?;
        ensure!(archive.len() <= MAX_FILES, "Too many ZIP members");
        for index in 0..archive.len() {
            let entry = archive.by_index(index)?;
            let mode = entry.unix_mode().unwrap_or(0o644);
            let dir = entry.is_dir();
            let kind = mode & 0o170000;
            let name = entry.name().context("Invalid ZIP member name")?;
            ensure!(
                !entry.is_symlink() && (kind == 0 || kind == if dir { 0o040000 } else { 0o100000 }),
                "Unexpected special ZIP member {name}"
            );
            let size = entry.size();
            if let Some(rel) = self.path(&name, size, dir)? {
                if dir {
                    self.dir(&rel)?;
                } else {
                    self.file(&rel, entry, size, mode)?;
                }
            }
        }
        Ok(())
    }

    #[cfg(target_os = "linux")]
    fn tar(&mut self, source: impl Read) -> Result<()> {
        let mut archive = tar::Archive::new(source);
        for entry in archive.entries()? {
            let entry = entry?;
            let name = entry.path_bytes();
            let name = std::str::from_utf8(&name).context("Invalid tar member name")?;
            let kind = entry.header().entry_type();
            let size = entry.size();
            ensure!(
                kind.is_dir() || kind.is_file() || kind.is_symlink(),
                "Unexpected special tar member {name:?}"
            );
            if let Some(rel) = self.path(name, size, kind.is_dir())? {
                if kind.is_dir() {
                    self.dir(&rel)?;
                } else if kind.is_file() {
                    let mode = entry.header().mode()?;
                    self.file(&rel, entry, size, mode)?;
                } else {
                    let link = entry
                        .link_name_bytes()
                        .context("Missing tar symlink target")?;
                    let target = std::str::from_utf8(&link).context("Invalid symlink target")?;
                    self.defer_link(rel, target)?;
                }
            }
        }
        Ok(())
    }

    #[cfg(target_os = "linux")]
    fn defer_link(&mut self, path: PathBuf, target: &str) -> Result<()> {
        let parent = path.parent().context("Missing symlink parent")?;
        ensure!(
            parent.components().count() != 0,
            "Unexpected top-level symlink"
        );
        let mut resolved = parent.to_path_buf();
        for part in target.split('/') {
            match part {
                "." => (),
                ".." => ensure!(
                    resolved.components().count() > 1 && resolved.pop(),
                    "Symlink leaves its bundle directory"
                ),
                _ => {
                    ensure!(
                        safe_component(part) && !local_name(part),
                        "Invalid update symlink target"
                    );
                    resolved.push(part);
                }
            }
        }
        self.dir(parent)?;
        self.links.push((path, PathBuf::from(target)));
        Ok(())
    }

    #[cfg(target_os = "linux")]
    fn finish_links(&self) -> Result<()> {
        use std::os::unix::fs::symlink;
        // Create links only after all ordinary entries. No archive write can traverse a link.
        for (path, target) in &self.links {
            symlink(target, self.destination.join(path))
                .with_context(|| format!("Cannot stage symlink {}", path.display()))?;
        }
        let root = self.destination.canonicalize()?;
        for (path, _) in &self.links {
            let resolved = root
                .join(path)
                .canonicalize()
                .with_context(|| format!("Invalid or dangling symlink {}", path.display()))?;
            ensure!(
                resolved.starts_with(
                    root.join(path.components().next().context("Empty symlink path")?)
                ),
                "Symlink leaves its bundle directory"
            );
        }
        Ok(())
    }
}

pub fn extract(
    archive: File,
    verified: &Verified<'_>,
    destination: &Path,
    config: &Config,
) -> Result<String> {
    fs::create_dir(destination)?;
    let mut unpacker = Unpacker {
        destination,
        config,
        wrapper: verified.format.stem(verified.asset_name),
        wrapped: None,
        files: 0,
        bytes: 0,
        #[cfg(target_os = "linux")]
        links: Vec::new(),
    };
    match verified.format {
        Format::Zip => unpacker.zip(archive)?,
        #[cfg(target_os = "linux")]
        Format::TarXz => unpacker.tar(xz2::read::XzDecoder::new(archive))?,
        #[cfg(target_os = "linux")]
        Format::TarGz => unpacker.tar(flate2::read::GzDecoder::new(archive))?,
        _ => bail!("This platform cannot apply the selected archive format"),
    }
    #[cfg(target_os = "linux")]
    unpacker.finish_links()?;
    validate_bundle(destination, config)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{Cursor, Write};

    #[test]
    fn zip_stages_only_managed_files() {
        let config = Config::built().unwrap();
        let temp = tempfile::tempdir().unwrap();
        let mut zip = zip::ZipWriter::new(Cursor::new(Vec::new()));
        let opt = zip::write::SimpleFileOptions::default()
            .compression_method(zip::CompressionMethod::Deflated)
            .unix_permissions(0o755);
        zip.start_file(format!("release/{MARKER}"), opt).unwrap();
        zip.write_all(config.marker().as_bytes()).unwrap();
        for path in [
            config.app,
            HELPER,
            "5.3/scripts/startup/bl_operators/alloy_update.py",
            "lib/library.bin",
            "blender.shared/library.bin",
            "portable/config/startup.blend",
            "lib/libphonon.so",
            "NOTICE",
        ] {
            zip.start_file(format!("release/{path}"), opt).unwrap();
            zip.write_all(b"payload").unwrap();
        }
        let data = zip.finish().unwrap();
        let mut unpacker = Unpacker {
            destination: temp.path(),
            config: &config,
            wrapper: "release",
            wrapped: None,
            files: 0,
            bytes: 0,
            #[cfg(target_os = "linux")]
            links: Vec::new(),
        };
        unpacker.zip(data).unwrap();
        assert_eq!(validate_bundle(temp.path(), &config).unwrap(), "5.3");
        assert_eq!(fs::read(temp.path().join(config.app)).unwrap(), b"payload");
        assert!(
            temp.path()
                .join("5.3/scripts/startup/bl_operators/alloy_update.py")
                .is_file()
        );
        assert!(!temp.path().join("portable").exists());
        assert!(!temp.path().join("lib/libphonon.so").exists());
        assert!(!temp.path().join("NOTICE").exists());
        for invalid in [
            "release/../data",
            "/release/lib/x",
            "release/lib/C:foo",
            "release/lib/COM1.txt",
        ] {
            assert!(unpacker.path(invalid, 0, false).is_err());
        }
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn handles_packed_linux_archives() {
        fn tar_data() -> Vec<u8> {
            let mut archive = tar::Builder::new(Vec::new());
            let mut header = tar::Header::new_ustar();
            header.set_mode(0o755);
            header.set_size(7);
            archive
                .append_data(&mut header, "release/lib/library.so", &b"payload"[..])
                .unwrap();
            archive.into_inner().unwrap()
        }

        let config = Config::built().unwrap();
        let tar = tar_data();
        let mut gz = flate2::write::GzEncoder::new(Vec::new(), flate2::Compression::fast());
        gz.write_all(&tar).unwrap();
        let gz = gz.finish().unwrap();
        let mut xz = xz2::write::XzEncoder::new(Vec::new(), 0);
        xz.write_all(&tar).unwrap();
        let xz = xz.finish().unwrap();
        let sources: [Box<dyn Read>; 2] = [
            Box::new(flate2::read::GzDecoder::new(&gz[..])),
            Box::new(xz2::read::XzDecoder::new(&xz[..])),
        ];
        for source in sources {
            let temp = tempfile::tempdir().unwrap();
            let mut unpacker = Unpacker {
                destination: temp.path(),
                config: &config,
                wrapper: "release",
                wrapped: None,
                files: 0,
                bytes: 0,
                links: vec![],
            };
            unpacker.tar(source).unwrap();
            assert_eq!(
                fs::read(temp.path().join("lib/library.so")).unwrap(),
                b"payload"
            );
        }
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn accepts_portable_library_link_chains_but_not_escaping_links() {
        let config = Config::built().unwrap();
        let temp = tempfile::tempdir().unwrap();
        let mut unpacker = Unpacker {
            destination: temp.path(),
            config: &config,
            wrapper: "release",
            wrapped: None,
            files: 0,
            bytes: 0,
            links: vec![],
        };
        unpacker
            .file(Path::new("lib/libsample.so.1.2"), &b"test"[..], 4, 0o644)
            .unwrap();
        unpacker
            .defer_link("lib/libsample.so".into(), "libsample.so.1")
            .unwrap();
        unpacker
            .defer_link("lib/libsample.so.1".into(), "libsample.so.1.2")
            .unwrap();
        assert!(
            unpacker
                .defer_link("lib/outside".into(), "../../outside")
                .is_err()
        );
        unpacker.finish_links().unwrap();
        assert_eq!(
            fs::read(temp.path().join("lib/libsample.so")).unwrap(),
            b"test"
        );
    }
}
