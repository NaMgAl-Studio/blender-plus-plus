//! Runtime boundary for optional FSR and Temporal-OIDN integrations; neither has a
//! counterpart in the audited reference workspaces. This crate adds no UI shell and exposes
//! controls only through Blender++ studio-tool regions. Keep vendor code/binaries out of the
//! port, honor each SDK's terms, and do not alter Blender's native interface.

use libloading::Library;
use std::fmt;

pub const FSR_LIBRARY_LINUX: &str = "libamd_fidelityfx_upscaler_vk.so";
pub const FSR_LIBRARY_WINDOWS: &str = "amd_fidelityfx_upscaler_vk.dll";
pub const TEMPORAL_OIDN_LIBRARY_LINUX: &str = "libOpenImageDenoise.so";
pub const TEMPORAL_OIDN_LIBRARY_WINDOWS: &str = "OpenImageDenoise.dll";

#[derive(Debug)]
pub enum LoadError {
    NoCandidates,
    Unavailable(String),
}

impl fmt::Display for LoadError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NoCandidates => formatter.write_str("no runtime library candidates provided"),
            Self::Unavailable(details) => {
                write!(formatter, "no candidate library could load: {details}")
            }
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
}
