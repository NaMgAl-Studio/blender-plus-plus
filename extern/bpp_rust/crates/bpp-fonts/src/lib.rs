//! Opt-in font catalogs and preview specimens. Verification returns the exact bytes to pack
//! into a native VFont; title layout, fallback policy and drawing belong to Blender.

mod specimen;

pub use specimen::{Axis, Features, SPECIMEN_SIZE, Specimen, render_specimen};

use ring::digest::{SHA256, digest};
use serde::Serialize;
use std::{
    collections::BTreeSet,
    fmt,
    fs::{self, File},
    io::{self, Read},
    path::{Path, PathBuf},
};
use unicode_script::{Script, UnicodeScript};

pub const MAX_MANIFEST_BYTES: usize = 256 * 1024;
pub const MAX_TEXT_BYTES: usize = 64 * 1024;
const MAX_FONT_BYTES: usize = 32 * 1024 * 1024;

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct FontFace {
    pub family: String,
    pub style: String,
    pub path: PathBuf,
    pub scripts: Vec<String>,
    pub license: String,
    pub license_file: PathBuf,
    pub sha256: String,
    pub source: String,
}

#[derive(Clone, Debug)]
pub struct FontCatalog {
    faces: Vec<FontFace>,
}

#[derive(Debug)]
pub struct VerifiedFont<'a> {
    pub face: &'a FontFace,
    pub bytes: Vec<u8>,
    pub source_path: PathBuf,
}

#[derive(Debug)]
pub enum FontError {
    Limit(&'static str),
    Manifest { line: usize, reason: &'static str },
    NotFound { family: String, style: String },
    Path(PathBuf),
    File { path: PathBuf, source: io::Error },
    License(PathBuf),
    Digest(PathBuf),
    InvalidFace(PathBuf),
    MissingScript(String),
    MissingGlyph(char),
    Specimen(&'static str),
}

impl fmt::Display for FontError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Limit(what) => write!(f, "{what} exceeds the Alloy font limit"),
            Self::Manifest { line, reason } => write!(f, "font manifest line {line}: {reason}"),
            Self::NotFound { family, style } => write!(f, "no catalog face '{family} / {style}'"),
            Self::Path(path) => write!(
                f,
                "font catalog path is not a regular file under its root: {}",
                path.display()
            ),
            Self::File { path, source } => write!(f, "could not read {}: {source}", path.display()),
            Self::License(path) => {
                write!(f, "missing or invalid license text for {}", path.display())
            }
            Self::Digest(path) => write!(f, "SHA-256 mismatch for {}", path.display()),
            Self::InvalidFace(path) => write!(
                f,
                "unsupported or invalid OpenType/TrueType face: {}",
                path.display()
            ),
            Self::MissingScript(script) => {
                write!(f, "font has no mapped glyph for declared script '{script}'")
            }
            Self::MissingGlyph(character) => {
                write!(f, "font has no glyph for U+{:04X}", u32::from(*character))
            }
            Self::Specimen(detail) => write!(f, "Font specimen: {detail}"),
        }
    }
}

impl std::error::Error for FontError {}

impl FontCatalog {
    /// Read the eight-field, pipe-separated manifest, without opening any font or license files.
    pub fn parse(manifest: &str) -> Result<Self, FontError> {
        if manifest.len() > MAX_MANIFEST_BYTES {
            return Err(FontError::Limit("manifest"));
        }
        let mut faces = Vec::new();
        let mut keys = BTreeSet::new();
        for (index, raw) in manifest.lines().enumerate() {
            let line = raw.trim();
            if line.is_empty() || line.starts_with('#') {
                continue;
            }
            let invalid = |reason| FontError::Manifest {
                line: index + 1,
                reason,
            };
            if faces.len() == 512 || line.len() > 4096 {
                return Err(FontError::Limit("manifest entries"));
            }
            let fields: Vec<_> = line.split(" | ").map(str::trim).collect();
            let [
                family,
                style,
                file,
                scripts,
                license,
                license_file,
                sha256,
                source,
            ] = fields.as_slice()
            else {
                return Err(invalid("expected eight fields separated by ' | '"));
            };
            if fields
                .iter()
                .any(|f| f.is_empty() || f.chars().any(char::is_control))
                || family.len() > 128
                || style.len() > 128
            {
                return Err(invalid("invalid or empty field"));
            }
            if !valid_relative(file) || !valid_relative(license_file) {
                return Err(invalid(
                    "font and license paths must be relative to the catalog root",
                ));
            }
            let path = PathBuf::from(file);
            if !matches!(
                path.extension().and_then(|ext| ext.to_str()),
                Some("otf" | "ttf" | "OTF" | "TTF")
            ) {
                return Err(invalid("font must be a single OpenType or TrueType face"));
            }
            if sha256.len() != 64
                || !sha256
                    .bytes()
                    .all(|ch| ch.is_ascii_digit() || (b'a'..=b'f').contains(&ch))
            {
                return Err(invalid("expected lowercase hexadecimal SHA-256"));
            }
            if !license
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'-' | b'+'))
                || !source.starts_with("https://")
                || source.len() <= 8
                || source.chars().any(char::is_whitespace)
            {
                return Err(invalid(
                    "expected a license identifier and HTTPS source URL",
                ));
            }
            let mut scripts = scripts.split(',').map(str::trim).collect::<Vec<_>>();
            if scripts.len() > 16 || scripts.iter().any(|tag| scripts_for(tag).is_none()) {
                return Err(invalid("expected recognized ISO 15924 script codes"));
            }
            scripts.sort_unstable();
            scripts.dedup();
            if !keys.insert((family.to_lowercase(), style.to_lowercase())) {
                return Err(invalid("duplicate family and style"));
            }
            faces.push(FontFace {
                family: (*family).into(),
                style: (*style).into(),
                path,
                scripts: scripts.into_iter().map(str::to_owned).collect(),
                license: (*license).into(),
                license_file: PathBuf::from(license_file),
                sha256: (*sha256).into(),
                source: (*source).into(),
            });
        }
        faces.sort_by(|a, b| (&a.family, &a.style).cmp(&(&b.family, &b.style)));
        Ok(Self { faces })
    }

    pub fn faces(&self) -> &[FontFace] {
        &self.faces
    }

    pub fn resolve<'a>(
        &'a self,
        root: &Path,
        family: &str,
        style: &str,
        text: &str,
    ) -> Result<VerifiedFont<'a>, FontError> {
        if text.len() > MAX_TEXT_BYTES {
            return Err(FontError::Limit("title text"));
        }
        let face = self
            .faces
            .iter()
            .find(|face| face.family == family && face.style == style)
            .ok_or_else(|| FontError::NotFound {
                family: family.into(),
                style: style.into(),
            })?;
        let root = fs::canonicalize(root).map_err(|source| FontError::File {
            path: root.into(),
            source,
        })?;
        if !root.is_dir() {
            return Err(FontError::Path(root));
        }
        let license = read_bounded(&root, &face.license_file, 256 * 1024, "license text")?;
        if str::from_utf8(&license)
            .map_or(true, |text| text.trim().is_empty() || text.contains('\0'))
        {
            return Err(FontError::License(face.license_file.clone()));
        }
        let bytes = read_bounded(&root, &face.path, MAX_FONT_BYTES, "font file")?;
        if hex::encode(digest(&SHA256, &bytes).as_ref()) != face.sha256 {
            return Err(FontError::Digest(face.path.clone()));
        }
        validate_face(&bytes, face, text)?;
        Ok(VerifiedFont {
            face,
            bytes,
            source_path: root.join(&face.path),
        })
    }
}

fn valid_relative(path: &str) -> bool {
    path.len() <= 512
        && !path.contains(['\\', ':'])
        && path.split('/').all(|part| {
            !matches!(part, "" | "." | "..")
                && !part.ends_with(['.', ' '])
                && !part
                    .bytes()
                    .any(|b| matches!(b, b'?' | b'*' | b'<' | b'>' | b'"' | b'|'))
        })
}

#[cfg(target_os = "linux")]
fn open_under(root: &Path, path: &Path) -> io::Result<File> {
    use rustix::fs::{Mode, OFlags, openat};

    let base = OFlags::RDONLY | OFlags::NOFOLLOW | OFlags::CLOEXEC | OFlags::NONBLOCK;
    let mut parent = File::open(root)?;
    let mut parts = path.iter().peekable();
    while let Some(part) = parts.next() {
        let flags = if parts.peek().is_some() {
            base | OFlags::DIRECTORY
        } else {
            base
        };
        parent = File::from(openat(&parent, part, flags, Mode::empty())?);
    }
    Ok(parent)
}

#[cfg(not(target_os = "linux"))]
fn open_under(root: &Path, path: &Path) -> io::Result<File> {
    let target = fs::canonicalize(root.join(path))?;
    if !target.starts_with(root) {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            "path escapes the font catalog",
        ));
    }
    File::open(target)
}

fn read_bounded(
    root: &Path,
    path: &Path,
    max: usize,
    name: &'static str,
) -> Result<Vec<u8>, FontError> {
    let io_error = |source| FontError::File {
        path: path.into(),
        source,
    };
    let file = open_under(root, path).map_err(io_error)?;
    let meta = file.metadata().map_err(io_error)?;
    if !meta.is_file() {
        return Err(FontError::Path(path.into()));
    }
    if meta.len() > max as u64 {
        return Err(FontError::Limit(name));
    }
    let mut data = Vec::new();
    file.take(max as u64 + 1)
        .read_to_end(&mut data)
        .map_err(io_error)?;
    if data.len() > max {
        return Err(FontError::Limit(name));
    }
    Ok(data)
}

fn scripts_for(tag: &str) -> Option<[Option<Script>; 3]> {
    Some(match tag {
        "Hans" | "Hant" => [Some(Script::Han), None, None],
        "Jpan" => [Some(Script::Hiragana), Some(Script::Katakana), None],
        "Kore" => [Some(Script::Hangul), None, None],
        _ => {
            let script = Script::from_short_name(tag)?;
            if matches!(script, Script::Unknown | Script::Common | Script::Inherited) {
                return None;
            }
            [Some(script), None, None]
        }
    })
}

fn validate_face(bytes: &[u8], face: &FontFace, text: &str) -> Result<(), FontError> {
    let invalid = || FontError::InvalidFace(face.path.clone());
    if ttf_parser::fonts_in_collection(bytes).is_some() {
        return Err(invalid());
    }
    let font = ttf_parser::Face::parse(bytes, 0).map_err(|_| invalid())?;
    let has_glyph = |ch| font.glyph_index(ch).is_some_and(|glyph| glyph.0 != 0);
    let mut expected = face
        .scripts
        .iter()
        .map(|tag| (tag, scripts_for(tag)))
        .collect::<Vec<_>>();
    // The catalog declaration proves presence, not full script coverage. The actual title is
    // checked separately so a subset with one mapped character cannot mask missing glyphs.
    for ch in (0..=0x10_ffff).filter_map(char::from_u32) {
        if expected.is_empty() {
            break;
        }
        let script = ch.script();
        if expected
            .iter()
            .any(|(_, group)| group.is_some_and(|s| s.contains(&Some(script))))
            && has_glyph(ch)
        {
            expected.retain(|(_, group)| !group.is_some_and(|s| s.contains(&Some(script))));
        }
    }
    if let Some((tag, _)) = expected.first() {
        return Err(FontError::MissingScript((*tag).clone()));
    }
    for ch in text.chars() {
        if matches!(
            ch,
            '\n' | '\t' | '\r' | '\u{200c}' | '\u{200d}' | '\u{fe00}'..='\u{fe0f}'
        ) {
            continue;
        }
        if !has_glyph(ch) {
            return Err(FontError::MissingGlyph(ch));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    const ROBOTO: &[u8] = include_bytes!("../../../../../tests/files/blenfont/Roboto.ttf");

    fn manifest(scripts: &str) -> String {
        let hash = hex::encode(digest(&SHA256, ROBOTO).as_ref());
        format!(
            "Roboto | Regular | fonts/title.ttf | {scripts} | Apache-2.0 | LICENSE.txt | {hash} | https://example.invalid/font\n"
        )
    }

    fn directory() -> tempfile::TempDir {
        let directory = tempfile::tempdir().unwrap();
        fs::create_dir(directory.path().join("fonts")).unwrap();
        fs::write(directory.path().join("fonts/title.ttf"), ROBOTO).unwrap();
        fs::write(
            directory.path().join("LICENSE.txt"),
            "Test fixture license reference\n",
        )
        .unwrap();
        directory
    }

    #[test]
    fn specimens_use_the_verified_face_and_opentype_ligatures() {
        let directory = directory();
        let catalog = FontCatalog::parse(&manifest("Latn, Grek, Cyrl")).unwrap();
        let render = |liga| {
            render_specimen(
                catalog
                    .resolve(directory.path(), "Roboto", "Regular", "")
                    .unwrap(),
                "Office Ελληνικά Текст",
                Features {
                    liga,
                    ..Features::default()
                },
                &[],
            )
            .unwrap()
        };
        let specimen = render(true);
        assert!(!specimen.missing_glyphs);
        assert!(specimen.alpha.iter().any(|&alpha| alpha > 127));
        assert_ne!(specimen.alpha, render(false).alpha);
    }

    #[test]
    fn variable_specimens_change_the_outline_without_changing_the_face() {
        let directory = directory();
        let catalog = FontCatalog::parse(&manifest("Latn")).unwrap();
        let render = |axes: &[(String, f32)]| {
            render_specimen(
                catalog
                    .resolve(directory.path(), "Roboto", "Regular", "")
                    .unwrap(),
                "Wide 123",
                Features::default(),
                axes,
            )
            .unwrap()
        };
        let normal = render(&[]);
        let weight = normal.axes.iter().find(|axis| axis.tag == "wght").unwrap();
        let light = render(&[(weight.tag.clone(), weight.min)]);
        let heavy = render(&[(weight.tag.clone(), weight.max)]);
        assert_ne!(light.alpha, heavy.alpha);
        assert_eq!(normal.alpha, render(&[]).alpha);
    }

    #[test]
    fn checks_case_sensitive_resolution_and_mixed_script_glyphs() {
        let directory = directory();
        let catalog = FontCatalog::parse(&manifest("Latn, Grek, Cyrl")).unwrap();
        let resolved = catalog
            .resolve(
                directory.path(),
                "Roboto",
                "Regular",
                "Alloy Ελληνικά Текст",
            )
            .unwrap();
        assert_eq!(resolved.bytes, ROBOTO);
        assert_eq!(resolved.face.scripts, ["Cyrl", "Grek", "Latn"]);
        assert!(matches!(
            catalog.resolve(directory.path(), "roboto", "Regular", ""),
            Err(FontError::NotFound { .. })
        ));
        assert!(matches!(
            catalog.resolve(directory.path(), "Roboto", "Regular", "日本語"),
            Err(FontError::MissingGlyph('日'))
        ));
    }

    #[test]
    fn rejects_missing_substituted_or_mislabeled_faces() {
        let directory = directory();
        let font = directory.path().join("fonts/title.ttf");
        let catalog = FontCatalog::parse(&manifest("Arab")).unwrap();
        assert!(matches!(
            catalog.resolve(directory.path(), "Roboto", "Regular", ""),
            Err(FontError::MissingScript(_))
        ));
        let catalog = FontCatalog::parse(&manifest("Latn")).unwrap();
        let mut substituted = ROBOTO.to_vec();
        let last = substituted.len() - 1;
        substituted[last] ^= 1;
        fs::write(&font, substituted).unwrap();
        assert!(matches!(
            catalog.resolve(directory.path(), "Roboto", "Regular", ""),
            Err(FontError::Digest(_))
        ));
        fs::remove_file(font).unwrap();
        assert!(matches!(
            catalog.resolve(directory.path(), "Roboto", "Regular", ""),
            Err(FontError::File { .. })
        ));
    }

    #[test]
    fn rejects_duplicate_identity_and_manifest_path_traversal() {
        let text = manifest("Latn");
        assert!(matches!(
            FontCatalog::parse(&text.repeat(2)),
            Err(FontError::Manifest { line: 2, .. })
        ));
        for path in [
            "../title.ttf",
            "C:/title.ttf",
            "fonts//title.ttf",
            "fonts\\title.ttf",
        ] {
            assert!(FontCatalog::parse(&text.replace("fonts/title.ttf", path)).is_err());
        }
    }

    #[cfg(unix)]
    #[test]
    fn rejects_a_font_path_symlink_to_another_root() {
        let directory = directory();
        let outside = tempfile::tempdir().unwrap();
        let external = outside.path().join("title.ttf");
        fs::write(&external, ROBOTO).unwrap();
        let path = directory.path().join("fonts/title.ttf");
        fs::remove_file(&path).unwrap();
        std::os::unix::fs::symlink(&external, path).unwrap();
        let catalog = FontCatalog::parse(&manifest("Latn")).unwrap();
        assert!(
            catalog
                .resolve(directory.path(), "Roboto", "Regular", "")
                .is_err()
        );
    }
}
