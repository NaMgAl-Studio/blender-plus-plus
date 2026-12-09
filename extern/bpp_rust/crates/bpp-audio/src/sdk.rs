use libloading::Library;
use std::{
    ffi::{CStr, c_void},
    path::Path,
};

#[derive(Debug)]
pub struct SteamAudioLibrary(Library);

impl SteamAudioLibrary {
    /// # Safety
    /// Only load an explicitly trusted Steam Audio SDK binary and its trusted dependencies.
    pub unsafe fn open(path: &Path) -> Result<Self, String> {
        let filename = if cfg!(target_os = "windows") {
            "phonon.dll"
        } else if cfg!(target_os = "linux") {
            "libphonon.so"
        } else if cfg!(target_os = "macos") {
            "libphonon.dylib"
        } else {
            return Err("Steam Audio is not supported on this platform".into());
        };
        if !path.is_absolute() || path.file_name().is_none_or(|name| name != filename) {
            return Err(format!("Use an absolute path to an approved {filename}"));
        }
        if !path.is_file() {
            return Err(format!("Steam Audio SDK not found at {}", path.display()));
        }
        #[cfg(windows)]
        // SAFETY: The caller trusts the module; search dependencies in its directory or System32.
        let library =
            unsafe { libloading::os::windows::Library::load_with_flags(path, 0x100 | 0x800) }
                .map(Library::from);
        #[cfg(not(windows))]
        // SAFETY: The caller trusts the SDK and its dependencies and supplied an absolute path.
        let library = unsafe { Library::new(path) };
        library
            .map(Self)
            .map_err(|error| format!("Could not load the Steam Audio SDK: {error}"))
    }

    /// # Safety
    /// The caller must interpret the symbol according to the SDK ABI and keep the library alive.
    pub unsafe fn entry(&self, symbol: &CStr) -> Result<*mut c_void, libloading::Error> {
        // SAFETY: The caller upholds the function type and lifetime of the returned address.
        unsafe { self.0.get::<*mut c_void>(symbol.to_bytes_with_nul()) }.map(|symbol| *symbol)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn never_searches_for_a_bare_or_misnamed_sdk() {
        for path in [
            "libphonon.so",
            "phonon.dll",
            "libphonon.dylib",
            "/tmp/other.so",
        ] {
            // SAFETY: No input is an approved absolute path, so no library is loaded.
            let result = unsafe { SteamAudioLibrary::open(Path::new(path)) };
            assert!(result.is_err());
        }
    }
}
