//! `bpp-xtask setup-fsr4` builds the Vulkan provider locally using the SDK's Windows
//! `amd_fidelityfx_upscaler_dx12.dll` as data input, including on Linux. The DX12 DLL
//! is never loaded. Pass the generated `amd_fidelityfx_upscaler_vk.so` or `.dll` by
//! absolute path to [`RuntimeLibrary::load_fsr_provider`]. Neither the input nor the
//! generated weights, shaders, or provider is shipped by Blender++.
//!
//! EEVEE Vulkan dispatch and the Cycles HIP temporal prefilter/OIDN path are design
//! targets. See `docs/IMPLEMENTATION_RESEARCH.md` for their frame and lifetime contracts.

use libloading::Library;
use std::fmt;
use std::path::{Path, PathBuf};

pub const FSR_SDK_DLL: &str = "amd_fidelityfx_upscaler_dx12.dll";
pub const FSR_SDK_DLL_VERSION: &str = "4.1.1.2740";
pub const FSR_LIBRARY_LINUX: &str = "amd_fidelityfx_upscaler_vk.so";
pub const FSR_LIBRARY_WINDOWS: &str = "amd_fidelityfx_upscaler_vk.dll";
pub const TEMPORAL_OIDN_LIBRARY_LINUX: &str = "libOpenImageDenoise.so";
pub const TEMPORAL_OIDN_LIBRARY_WINDOWS: &str = "OpenImageDenoise.dll";

pub const fn fsr_provider_filename() -> Option<&'static str> {
    if cfg!(all(target_arch = "x86_64", target_os = "linux")) {
        Some(FSR_LIBRARY_LINUX)
    } else if cfg!(all(target_arch = "x86_64", target_os = "windows")) {
        Some(FSR_LIBRARY_WINDOWS)
    } else {
        None
    }
}

#[derive(Debug)]
pub enum LoadError {
    NoCandidates,
    Unavailable(String),
    UnsupportedFsrPlatform,
    InvalidFsrProviderPath {
        path: PathBuf,
        expected: &'static str,
    },
}

impl fmt::Display for LoadError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NoCandidates => formatter.write_str("no runtime library candidates provided"),
            Self::Unavailable(details) => {
                write!(formatter, "no candidate library could load: {details}")
            }
            Self::UnsupportedFsrPlatform => {
                formatter.write_str("FSR provider setup supports x86-64 Linux and Windows only")
            }
            Self::InvalidFsrProviderPath { path, expected } => write!(
                formatter,
                "expected an absolute path to the locally built {expected}, got {}",
                path.display()
            ),
        }
    }
}

impl std::error::Error for LoadError {}

/// An owned dynamic library handle. The library stays loaded as long as symbols may be used.
pub struct RuntimeLibrary {
    library: Library,
    name: String,
}

impl RuntimeLibrary {
    /// Load the generated Vulkan provider without falling back to a platform search path.
    ///
    /// # Safety
    /// The caller must trust the library and its dependencies to run native initialization
    /// and termination code, and must check the vendor ABI before calling any symbols.
    pub unsafe fn load_fsr_provider(path: &Path) -> Result<Self, LoadError> {
        let expected = fsr_provider_filename().ok_or(LoadError::UnsupportedFsrPlatform)?;
        if !path.is_absolute() || path.file_name().is_none_or(|name| name != expected) {
            return Err(LoadError::InvalidFsrProviderPath {
                path: path.to_owned(),
                expected,
            });
        }
        let name = path.display().to_string();
        // SAFETY: The caller vouches for the native code at the explicit path.
        let library = unsafe { Library::new(path) }
            .map_err(|error| LoadError::Unavailable(format!("{name}: {error}")))?;
        Ok(Self { library, name })
    }

    /// Load the first available platform library by its explicit candidate name.
    pub fn load_first(candidates: &[&str]) -> Result<Self, LoadError> {
        if candidates.is_empty() {
            return Err(LoadError::NoCandidates);
        }
        let mut errors = Vec::with_capacity(candidates.len());
        for candidate in candidates {
            // SAFETY: This loader is only called for optional runtime integrations, and the
            // caller must choose a trusted vendor library matching its documented ABI.
            match unsafe { Library::new(*candidate) } {
                Ok(library) => {
                    return Ok(Self {
                        library,
                        name: (*candidate).to_owned(),
                    });
                }
                Err(error) => errors.push(format!("{candidate}: {error}")),
            }
        }
        Err(LoadError::Unavailable(errors.join("; ")))
    }

    pub fn name(&self) -> &str {
        &self.name
    }

    /// Access symbols only while this owner remains alive; callers must uphold each vendor ABI.
    pub fn library(&self) -> &Library {
        &self.library
    }
}

/// Renderer integration targets; availability is determined by runtime loading.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum UpscaleTarget {
    Fsr41Vulkan,
    TemporalOidnHipPrefilter,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn empty_candidate_list_is_an_explicit_error() {
        assert!(matches!(
            RuntimeLibrary::load_first(&[]),
            Err(LoadError::NoCandidates)
        ));
    }

    #[test]
    fn fsr_loader_rejects_the_sdk_input_and_bare_provider_name() {
        let Some(provider) = fsr_provider_filename() else {
            assert!(matches!(
                // SAFETY: Unsupported targets return before opening any library.
                unsafe { RuntimeLibrary::load_fsr_provider(Path::new(FSR_LIBRARY_LINUX)) },
                Err(LoadError::UnsupportedFsrPlatform)
            ));
            return;
        };
        let sdk_dll = std::env::current_dir().unwrap().join(FSR_SDK_DLL);
        for path in [&sdk_dll, Path::new(provider)] {
            assert!(matches!(
                // SAFETY: These inputs fail path validation before a library can be opened.
                unsafe { RuntimeLibrary::load_fsr_provider(path) },
                Err(LoadError::InvalidFsrProviderPath { .. })
            ));
        }
    }
}
