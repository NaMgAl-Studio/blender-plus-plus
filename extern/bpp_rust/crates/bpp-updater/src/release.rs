use std::fs::File;
use std::io::{Read, Write};
use std::path::Path;
use std::sync::Arc;
use std::time::{Duration, Instant};

use anyhow::{Context, Result, bail, ensure};
use ring::{digest, signature};
use semver::Version;
use serde::{Deserialize, Serialize, de::DeserializeOwned};
use ureq::{
    Agent, Body,
    http::{Response, Uri, header},
    tls::TlsConfig,
};

const MAX_METADATA: u64 = 8 * 1024 * 1024;
const MAX_MANIFEST: u64 = 16 * 1024;
const MAX_ARCHIVE: u64 = 4 * 1024 * 1024 * 1024;
const SIGNING_DOMAIN: &[u8] = b"alloy-update-manifest-v1\n";

pub struct Config {
    pub repository: &'static str,
    pub version: Version,
    pub target: &'static str,
    pub app: &'static str,
    pub key: Option<[u8; 32]>,
}

impl Config {
    pub fn built() -> Result<Self> {
        let repository =
            option_env!("ALLOY_UPDATE_REPOSITORY").unwrap_or("NaMgAl-Studio/blender-plus-plus");
        let (owner, repo) = repository
            .split_once('/')
            .context("Invalid update repository")?;
        ensure!(segment(owner) && segment(repo), "Invalid update repository");
        let version = Version::parse(
            option_env!("ALLOY_UPDATE_VERSION").unwrap_or(env!("CARGO_PKG_VERSION")),
        )
        .context("Invalid build release version")?;
        let app = option_env!("ALLOY_UPDATE_APP").unwrap_or(if cfg!(windows) {
            "blender.exe"
        } else {
            "blender"
        });
        ensure!(segment(app), "Invalid build executable name");
        let key = option_env!("ALLOY_UPDATE_PUBLIC_KEY")
            .filter(|s| !s.is_empty())
            .map(decode_hex)
            .transpose()
            .context("Invalid build update public key")?;
        Ok(Self {
            repository,
            version,
            target: env!("ALLOY_UPDATE_TARGET"),
            app,
            key,
        })
    }

    pub fn marker(&self) -> String {
        format!("alloy-portable-updater-v1\n{}\n", self.repository)
    }

    pub fn release_url(&self, tag: &str) -> String {
        format!("https://github.com/{}/releases/tag/{tag}", self.repository)
    }

    fn asset_url(&self, tag: &str, name: &str) -> String {
        format!(
            "https://github.com/{}/releases/download/{tag}/{name}",
            self.repository
        )
    }

    pub fn manifest_name(&self) -> String {
        format!("alloy-update-{}.json", self.target)
    }
}

fn segment(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= 220
        && !matches!(value, "." | "..")
        && value
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"._-+".contains(&c))
}

pub fn decode_hex<const N: usize>(value: &str) -> Result<[u8; N]> {
    ensure!(
        value.len() == N * 2
            && value
                .bytes()
                .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c)),
        "Expected lowercase hexadecimal data"
    );
    let mut bytes = [0; N];
    hex::decode_to_slice(value, &mut bytes)?;
    Ok(bytes)
}

fn tag_version(tag: &str) -> Result<Version> {
    ensure!(segment(tag), "Invalid release tag");
    Version::parse(tag.strip_prefix('v').unwrap_or(tag))
        .context("Release tag is not semantic versioning")
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Format {
    TarXz,
    TarGz,
    Zip,
    Manual,
}

impl Format {
    pub fn stem(self, name: &str) -> &str {
        let suffix = match self {
            Self::TarXz => ".tar.xz",
            Self::TarGz => ".tar.gz",
            Self::Zip => ".zip",
            Self::Manual => return name,
        };
        &name[..name.len() - suffix.len()]
    }
}

pub fn asset_format(target: &str, name: &str) -> Option<Format> {
    if !segment(name) {
        return None;
    }
    let lower = name.to_ascii_lowercase();
    let parts: Vec<_> = lower.split(['-', '_', '.']).collect();
    let x64 = parts.contains(&"x64")
        || parts.contains(&"amd64")
        || parts.windows(2).any(|w| w == ["x86", "64"]);
    if parts.iter().any(|p| matches!(*p, "arm64" | "aarch64")) {
        return None;
    }
    if target == "x86_64-unknown-linux-gnu" && parts.contains(&"linux") && x64 {
        if lower.ends_with(".tar.xz") {
            return Some(Format::TarXz);
        }
        if lower.ends_with(".tar.gz") {
            return Some(Format::TarGz);
        }
        if lower.ends_with(".appimage")
            || lower.ends_with(".bin")
            || lower.ends_with("linux-x86_64")
            || lower.ends_with("linux-amd64")
        {
            return Some(Format::Manual);
        }
    } else if matches!(target, "x86_64-pc-windows-msvc" | "x86_64-pc-windows-gnu")
        && (parts.iter().any(|p| matches!(*p, "windows64" | "win64"))
            || x64 && parts.iter().any(|p| matches!(*p, "windows" | "win")))
    {
        if lower.ends_with(".zip") {
            return Some(Format::Zip);
        }
        if lower.ends_with(".exe") {
            return Some(Format::Manual);
        }
    }
    None
}

#[derive(Debug, Deserialize)]
pub struct Asset {
    pub name: String,
    pub browser_download_url: String,
    pub size: u64,
    #[serde(default)]
    digest: Option<String>,
}

impl Asset {
    fn check_url(&self, config: &Config, tag: &str) -> Result<()> {
        ensure!(
            segment(&self.name) && self.browser_download_url == config.asset_url(tag, &self.name),
            "Release asset URL does not match the repository, tag and file name"
        );
        Ok(())
    }
}

#[derive(Debug, Deserialize)]
pub struct Release {
    pub tag_name: String,
    pub draft: bool,
    pub prerelease: bool,
    pub body: Option<String>,
    pub assets: Vec<Asset>,
}

impl Release {
    fn version(&self) -> Option<Version> {
        let version = tag_version(&self.tag_name).ok()?;
        (!self.draft && self.prerelease != version.pre.is_empty()).then_some(version)
    }

    pub fn recommended(&self, config: &Config) -> Option<&Asset> {
        self.assets
            .iter()
            .filter_map(|asset| Some((asset, asset_format(config.target, &asset.name)?)))
            .min_by_key(|(_, format)| *format == Format::Manual)
            .map(|(asset, _)| asset)
    }
}

fn latest(config: &Config, releases: Vec<Release>) -> Option<(Release, Version)> {
    releases
        .into_iter()
        .filter(|r| !config.version.pre.is_empty() || !r.prerelease)
        .filter_map(|r| {
            let version = r.version()?;
            Some((r, version))
        })
        .max_by(|(_, a), (_, b)| a.cmp_precedence(b))
        .filter(|(_, version)| version.cmp_precedence(&config.version).is_gt())
}

#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Entry {
    schema: u32,
    repository: String,
    pub tag: String,
    pub version: String,
    channel: String,
    target_triple: String,
    archive_url: String,
    sha256: String,
    min_compatible_version: String,
}

impl Entry {
    pub fn signing_message(&self) -> Result<Vec<u8>> {
        let mut bytes = SIGNING_DOMAIN.to_vec();
        serde_json::to_writer(&mut bytes, self)?;
        Ok(bytes)
    }

    pub fn for_archive(config: &Config, tag: &str, floor: &str, archive: &Path) -> Result<Self> {
        let version = tag_version(tag)?;
        let floor = Version::parse(floor).context("Invalid compatibility floor")?;
        ensure!(
            !floor.cmp_precedence(&version).is_gt(),
            "Compatibility floor exceeds the release version"
        );
        let name = archive
            .file_name()
            .and_then(|n| n.to_str())
            .context("Invalid archive name")?;
        let format = asset_format(config.target, name)
            .context("Archive name does not identify this target")?;
        ensure!(
            format != Format::Manual,
            "Only portable archives can be signed for in-place updates"
        );
        let mut file = File::open(archive)?;
        let size = file.metadata()?.len();
        ensure!(
            (1..=MAX_ARCHIVE).contains(&size),
            "Invalid release archive size"
        );
        let mut buffer = vec![0; 128 * 1024];
        let mut sha = digest::Context::new(&digest::SHA256);
        let mut read = 0;
        while let n @ 1.. = file.read(&mut buffer)? {
            read += n as u64;
            ensure!(read <= size, "Release archive changed while hashing");
            sha.update(&buffer[..n]);
        }
        ensure!(read == size, "Release archive changed while hashing");
        Ok(Self {
            schema: 1,
            repository: config.repository.into(),
            tag: tag.into(),
            version: version.to_string(),
            channel: if version.pre.is_empty() {
                "stable"
            } else {
                "prerelease"
            }
            .into(),
            target_triple: config.target.into(),
            archive_url: config.asset_url(tag, name),
            sha256: hex::encode(sha.finish()),
            min_compatible_version: floor.to_string(),
        })
    }
}

#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Manifest {
    pub entry: Entry,
    ed25519_sig: String,
}

pub struct Verified<'a> {
    pub asset_name: &'a str,
    pub format: Format,
    sha256: [u8; 32],
}

impl Manifest {
    pub fn verify(&self, config: &Config, tag: &str) -> Result<Verified<'_>> {
        let e = &self.entry;
        let key = config
            .key
            .context("This build has no trusted release signing key")?;
        ensure!(e.schema == 1, "Unsupported update manifest schema");
        ensure!(
            e.repository == config.repository && e.target_triple == config.target && e.tag == tag,
            "Update manifest does not match this repository, target or release tag"
        );
        let version = tag_version(tag)?;
        let channel = if version.pre.is_empty() {
            "stable"
        } else {
            "prerelease"
        };
        ensure!(
            e.version == version.to_string()
                && e.channel == channel
                && (channel == "stable" || !config.version.pre.is_empty()),
            "Update manifest version or channel does not match this release"
        );
        ensure!(
            version.cmp_precedence(&config.version).is_gt(),
            "Release is not newer than this install"
        );
        let floor =
            Version::parse(&e.min_compatible_version).context("Invalid compatibility floor")?;
        ensure!(
            !config.version.cmp_precedence(&floor).is_lt(),
            "This release requires an updater from version {floor} or later"
        );
        let asset_name = e
            .archive_url
            .rsplit('/')
            .next()
            .context("Missing archive name")?;
        let format =
            asset_format(config.target, asset_name).context("Unexpected update archive type")?;
        ensure!(
            format != Format::Manual && e.archive_url == config.asset_url(tag, asset_name),
            "Manifest does not identify a portable archive of this GitHub release"
        );
        let sha256 = decode_hex(&e.sha256).context("Invalid signed SHA-256")?;
        let sig =
            decode_hex::<64>(&self.ed25519_sig).context("Invalid Ed25519 signature encoding")?;
        signature::UnparsedPublicKey::new(&signature::ED25519, key)
            .verify(&e.signing_message()?, &sig)
            .map_err(|_| anyhow::anyhow!("Release manifest signature verification failed"))?;
        Ok(Verified {
            asset_name,
            format,
            sha256,
        })
    }

    pub fn archive<'a>(
        &self,
        config: &Config,
        release: &'a Release,
    ) -> Result<(Verified<'_>, &'a Asset)> {
        let verified = self.verify(config, &release.tag_name)?;
        let asset = release
            .assets
            .iter()
            .find(|a| a.name == verified.asset_name)
            .context("The signed archive is missing from the release")?;
        asset.check_url(config, &release.tag_name)?;
        ensure!(
            (1..=MAX_ARCHIVE).contains(&asset.size),
            "Archive size is zero or exceeds the download limit"
        );
        if let Some(digest) = &asset.digest {
            ensure!(
                digest == &format!("sha256:{}", self.entry.sha256),
                "GitHub and the signed archive digest disagree"
            );
        }
        Ok((verified, asset))
    }
}

fn get(mut url: String, asset: bool, timeout: Duration) -> Result<Response<Body>> {
    #[allow(
        deprecated,
        reason = "Use the same ring backend for release TLS and Ed25519"
    )]
    let provider = rustls::crypto::ring::default_provider();
    let agent: Agent = Agent::config_builder()
        .tls_config(
            TlsConfig::builder()
                .unversioned_rustls_crypto_provider(Arc::new(provider))
                .build(),
        )
        .max_redirects(0)
        .max_redirects_will_error(false)
        .http_status_as_error(false)
        .timeout_connect(Some(Duration::from_secs(10)))
        .timeout_recv_response(Some(Duration::from_secs(20)))
        .timeout_global(Some(timeout))
        .build()
        .into();
    for hop in 0..=4 {
        let uri: Uri = url.parse().context("Invalid update URL")?;
        let authority = uri.authority().map(|a| a.as_str());
        let allowed = matches!(
            (asset, hop, authority),
            (false, 0, Some("api.github.com"))
                | (true, 0, Some("github.com"))
                | (
                    true,
                    1..,
                    Some(
                        "release-assets.githubusercontent.com"
                            | "objects.githubusercontent.com"
                            | "github-releases.githubusercontent.com",
                    ),
                )
        );
        ensure!(
            uri.scheme_str() == Some("https") && allowed,
            "Update URL left the trusted HTTPS release hosts"
        );
        let response = agent
            .get(uri)
            .header(header::USER_AGENT, "Alloy-Updater/1")
            .header(header::ACCEPT_ENCODING, "identity")
            .call()
            .context("Unable to contact GitHub Releases")?;
        let status = response.status();
        if status.is_success() {
            return Ok(response);
        }
        ensure!(
            asset && status.is_redirection() && hop < 4,
            "GitHub Releases returned HTTP {status}"
        );
        url = response
            .headers()
            .get(header::LOCATION)
            .context("GitHub asset redirect is missing a Location")?
            .to_str()?
            .to_owned();
    }
    bail!("Too many GitHub asset redirects")
}

fn json_body<T: DeserializeOwned>(response: Response<Body>, limit: u64) -> Result<T> {
    let mut bytes = Vec::new();
    response
        .into_body()
        .into_reader()
        .take(limit + 1)
        .read_to_end(&mut bytes)?;
    ensure!(
        bytes.len() as u64 <= limit,
        "Update metadata exceeds the size limit"
    );
    serde_json::from_slice(&bytes).context("Invalid JSON update metadata")
}

pub fn check(config: &Config) -> Result<Option<(Release, Version)>> {
    let url = format!(
        "https://api.github.com/repos/{}/releases?per_page=20",
        config.repository
    );
    let releases = json_body(get(url, false, Duration::from_secs(30))?, MAX_METADATA)?;
    Ok(latest(config, releases))
}

pub fn by_tag(config: &Config, tag: &str) -> Result<Release> {
    tag_version(tag)?;
    let url = format!(
        "https://api.github.com/repos/{}/releases/tags/{tag}",
        config.repository
    );
    let release: Release = json_body(get(url, false, Duration::from_secs(30))?, MAX_METADATA)?;
    ensure!(
        release.tag_name == tag && release.version().is_some(),
        "Unexpected GitHub release"
    );
    Ok(release)
}

pub fn manifest(config: &Config, release: &Release) -> Result<Manifest> {
    let asset = release
        .assets
        .iter()
        .find(|a| a.name == config.manifest_name())
        .context("This release does not publish a signed manifest for this platform")?;
    asset.check_url(config, &release.tag_name)?;
    ensure!(
        (1..=MAX_MANIFEST).contains(&asset.size),
        "Invalid update manifest size"
    );
    json_body(
        get(
            asset.browser_download_url.clone(),
            true,
            Duration::from_secs(30),
        )?,
        MAX_MANIFEST,
    )
}

fn copy_verified(
    reader: &mut impl Read,
    out: &mut impl Write,
    size: u64,
    expected: &[u8; 32],
    mut progress: impl FnMut(u64, u64) -> Result<()>,
) -> Result<()> {
    let mut sha = digest::Context::new(&digest::SHA256);
    let mut buffer = vec![0; 128 * 1024];
    let mut received = 0;
    let mut report_at = Instant::now();
    while let n @ 1.. = reader.read(&mut buffer)? {
        received += n as u64;
        ensure!(
            received <= size,
            "Archive is larger than the declared release asset"
        );
        sha.update(&buffer[..n]);
        out.write_all(&buffer[..n])?;
        if report_at.elapsed() >= Duration::from_millis(250) {
            progress(received, size)?;
            report_at = Instant::now();
        }
    }
    ensure!(received == size, "Archive download was incomplete");
    ensure!(
        sha.finish().as_ref() == expected,
        "Archive SHA-256 mismatch"
    );
    progress(size, size)?;
    Ok(())
}

pub fn download(
    asset: &Asset,
    verified: &Verified<'_>,
    mut out: impl Write,
    progress: impl FnMut(u64, u64) -> Result<()>,
) -> Result<()> {
    let mut response = get(
        asset.browser_download_url.clone(),
        true,
        Duration::from_secs(1200),
    )?;
    copy_verified(
        &mut response.body_mut().as_reader(),
        &mut out,
        asset.size,
        &verified.sha256,
        progress,
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use ring::signature::{Ed25519KeyPair, KeyPair};

    fn config() -> Config {
        Config {
            repository: "studio/alloy",
            version: Version::new(5, 2, 2),
            target: "x86_64-unknown-linux-gnu",
            app: "blender",
            key: None,
        }
    }

    #[test]
    fn selects_newest_matching_release_from_json() {
        let releases = serde_json::from_str(
            r#"[
            {"tag_name":"v5.3.0","prerelease":false,"draft":false,"assets":[]},
            {"tag_name":"v5.9.0","prerelease":false,"draft":false,"assets":[]},
            {"tag_name":"v5.10.0","prerelease":false,"draft":false,"assets":[
              {"name":"alloy-5.10.0-linux-arm64.tar.xz","browser_download_url":"","size":10},
              {"name":"alloy-5.10.0-linux-x86_64.AppImage","browser_download_url":"","size":10},
              {"name":"alloy-5.10.0-linux-x86_64.tar.xz","browser_download_url":"","size":10}]},
            {"tag_name":"v5.11.0-beta.1","prerelease":true,"draft":false,"assets":[]},
            {"tag_name":"v6.0.0","prerelease":false,"draft":true,"assets":[]}
            ]"#,
        )
        .unwrap();
        let config = config();
        let (release, version) = latest(&config, releases).unwrap();
        assert_eq!(version, Version::new(5, 10, 0));
        assert_eq!(
            release.recommended(&config).unwrap().name,
            "alloy-5.10.0-linux-x86_64.tar.xz"
        );
        assert_eq!(
            asset_format("x86_64-pc-windows-msvc", "Alloy-5.3.0-windows64.zip"),
            Some(Format::Zip)
        );
        assert_eq!(
            asset_format("x86_64-pc-windows-msvc", "Alloy-5.3.0-windows-x64.exe"),
            Some(Format::Manual)
        );
        assert_eq!(
            asset_format(config.target, "Alloy-5.3.0-linux-amd64.tar.gz"),
            Some(Format::TarGz)
        );
    }

    #[test]
    fn signature_binds_release_and_archive_identity() {
        let mut config = config();
        let key = Ed25519KeyPair::from_seed_unchecked(&[7; 32]).unwrap();
        let tag = "v5.3.0";
        let entry = Entry {
            schema: 1,
            repository: config.repository.into(),
            tag: tag.into(),
            version: "5.3.0".into(),
            channel: "stable".into(),
            target_triple: config.target.into(),
            archive_url: config.asset_url(tag, "alloy-linux-x86_64.tar.xz"),
            sha256: "ab".repeat(32),
            min_compatible_version: "5.2.0".into(),
        };
        let mut m = Manifest {
            ed25519_sig: hex::encode(key.sign(&entry.signing_message().unwrap()).as_ref()),
            entry,
        };
        assert!(m.verify(&config, tag).is_err());
        config.key = Some(key.public_key().as_ref().try_into().unwrap());
        assert!(m.verify(&config, tag).is_ok());
        assert!(m.verify(&config, "v5.3.1").is_err());
        m.entry.sha256 = "ba".repeat(32);
        assert!(m.verify(&config, tag).is_err());
        m.entry.sha256 = "ab".repeat(32);
        m.entry.min_compatible_version = "5.3.0".into();
        assert!(m.verify(&config, tag).is_err());
    }

    #[test]
    fn checksum_rejects_wrong_or_incomplete_payload() {
        let payload = b"the archive";
        let sha = digest::digest(&digest::SHA256, payload)
            .as_ref()
            .try_into()
            .unwrap();
        let size = payload.len() as u64;
        let mut out = Vec::new();
        copy_verified(&mut &payload[..], &mut out, size, &sha, |_, _| Ok(())).unwrap();
        assert_eq!(out, payload);
        assert!(
            copy_verified(
                &mut &payload[..],
                &mut Vec::new(),
                size,
                &[0; 32],
                |_, _| Ok(())
            )
            .is_err()
        );
        assert!(
            copy_verified(
                &mut &payload[..],
                &mut Vec::new(),
                size + 1,
                &sha,
                |_, _| Ok(())
            )
            .is_err()
        );
    }
}
