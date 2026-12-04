//! Runtime boundary for Steam Audio (`libphonon.so`) and Audaspace hooks; there is no audited
//! Rust crate or UI panel to port. Planned `Dialogue`, `Foley`, `SFX`, `Score`, and `Ambience`
//! role/subrole tags annotate VSE strips and `Speaker` objects; listener/source transforms
//! sync to Dōri's spatial mixer over the bridge. Keep Blender's native audio ownership,
//! load the SDK optionally, and preserve Apache/third-party/trademark notices.

use bpp_ffi::SpeakerHandle;
use libloading::Library;
use std::fmt;

pub const STEAM_AUDIO_LIBRARY_LINUX: &str = "libphonon.so";
pub const STEAM_AUDIO_LIBRARY_WINDOWS: &str = "phonon.dll";
pub const STEAM_AUDIO_LIBRARY_MACOS: &str = "libphonon.dylib";

#[derive(Debug)]
pub enum AudioLoadError {
    NoCandidates,
    Unavailable(String),
}

impl fmt::Display for AudioLoadError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NoCandidates => formatter.write_str("no Steam Audio library candidates provided"),
            Self::Unavailable(details) => write!(formatter, "Steam Audio unavailable: {details}"),
        }
    }
}

impl std::error::Error for AudioLoadError {}

pub struct SteamAudioRuntime {
    library: Library,
    loaded_name: String,
}

impl SteamAudioRuntime {
    pub fn load_first(candidates: &[&str]) -> Result<Self, AudioLoadError> {
        if candidates.is_empty() {
            return Err(AudioLoadError::NoCandidates);
        }
        let mut errors = Vec::with_capacity(candidates.len());
        for candidate in candidates {
            // SAFETY: The host must supply a trusted Steam Audio binary matching the expected
            // `libphonon` ABI; keeping the `Library` alive bounds any future symbol lifetime.
            match unsafe { Library::new(*candidate) } {
                Ok(library) => {
                    return Ok(Self {
                        library,
                        loaded_name: (*candidate).to_owned(),
                    });
                }
                Err(error) => errors.push(format!("{candidate}: {error}")),
            }
        }
        Err(AudioLoadError::Unavailable(errors.join("; ")))
    }

    pub fn loaded_name(&self) -> &str {
        &self.loaded_name
    }

    pub fn library(&self) -> &Library {
        &self.library
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SpatialMode {
    Hrtf,
    Ambisonics,
    EmbreeRayTracing,
}

/// Speaker datablock reference supplied to the future Audaspace DSP adapter.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct SpatialSource {
    pub speaker: SpeakerHandle,
    pub mode: SpatialMode,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn no_library_candidates_do_not_succeed_silently() {
        assert!(matches!(
            SteamAudioRuntime::load_first(&[]),
            Err(AudioLoadError::NoCandidates)
        ));
    }
}
