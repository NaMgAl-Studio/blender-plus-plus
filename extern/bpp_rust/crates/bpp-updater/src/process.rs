use std::path::Path;
use std::process::{Child, Command, Stdio};
use std::time::Duration;

use anyhow::{Context, Result, ensure};

#[cfg(target_os = "linux")]
pub struct Parent(std::os::fd::OwnedFd);

#[cfg(target_os = "linux")]
impl Parent {
    pub fn open(pid: u32, blender: &Path) -> Result<Self> {
        use rustix::process::{Pid, PidfdFlags, pidfd_open};
        let id = Pid::from_raw(pid.try_into()?).context("Invalid Alloy process ID")?;
        let parent =
            pidfd_open(id, PidfdFlags::empty()).context("Cannot open the Alloy process")?;
        let image = std::fs::read_link(format!("/proc/{pid}/exe"))?;
        ensure!(
            image == blender,
            "The waiting process is not this Alloy executable"
        );
        Ok(Self(parent))
    }

    pub fn exited(&self, wait: Duration) -> Result<bool> {
        use rustix::event::{PollFd, PollFlags, Timespec, poll};
        let mut fds = [PollFd::new(&self.0, PollFlags::IN)];
        let timeout = Timespec {
            tv_sec: wait.as_secs().try_into()?,
            tv_nsec: wait.subsec_nanos().into(),
        };
        match poll(&mut fds, Some(&timeout)) {
            Ok(n) => Ok(n != 0),
            Err(rustix::io::Errno::INTR) => Ok(false),
            Err(err) => Err(err).context("Waiting for Alloy to exit"),
        }
    }
}

#[cfg(windows)]
pub struct Parent(windows_sys::Win32::Foundation::HANDLE);

#[cfg(windows)]
impl Parent {
    pub fn open(pid: u32, blender: &Path) -> Result<Self> {
        use std::ffi::OsString;
        use std::io::Error;
        use std::os::windows::ffi::OsStringExt;
        use windows_sys::Win32::System::Threading::{
            OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION, PROCESS_SYNCHRONIZE,
            QueryFullProcessImageNameW,
        };

        // SAFETY: OpenProcess takes no borrowed memory. Parent owns the returned handle.
        let handle = unsafe {
            OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_SYNCHRONIZE,
                0,
                pid,
            )
        };
        ensure!(
            !handle.is_null(),
            "Cannot open the Alloy process: {}",
            Error::last_os_error()
        );
        let parent = Self(handle);
        let mut buffer = vec![0u16; 32768];
        let mut len = buffer.len().try_into()?;
        // SAFETY: The handle is live; buffer is writable for len UTF-16 code units.
        let ok = unsafe { QueryFullProcessImageNameW(parent.0, 0, buffer.as_mut_ptr(), &mut len) };
        ensure!(
            ok != 0,
            "Cannot identify the Alloy process: {}",
            Error::last_os_error()
        );
        let image = std::path::PathBuf::from(OsString::from_wide(&buffer[..len as usize]))
            .canonicalize()?;
        ensure!(
            image == blender,
            "The waiting process is not this Alloy executable"
        );
        Ok(parent)
    }

    pub fn exited(&self, wait: Duration) -> Result<bool> {
        use windows_sys::Win32::Foundation::{WAIT_OBJECT_0, WAIT_TIMEOUT};
        use windows_sys::Win32::System::Threading::WaitForSingleObject;
        let millis = wait.as_millis().try_into()?;
        // SAFETY: The process handle remains valid for the duration of the wait.
        match unsafe { WaitForSingleObject(self.0, millis) } {
            WAIT_OBJECT_0 => Ok(true),
            WAIT_TIMEOUT => Ok(false),
            _ => Err(std::io::Error::last_os_error()).context("Waiting for Alloy to exit"),
        }
    }
}

#[cfg(windows)]
impl Drop for Parent {
    fn drop(&mut self) {
        // SAFETY: This is the unique owner of the non-null handle from OpenProcess.
        unsafe { windows_sys::Win32::Foundation::CloseHandle(self.0) };
    }
}

pub fn detached_worker(command: &mut Command) -> Result<Child> {
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        command.process_group(0);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        use windows_sys::Win32::System::Threading::{CREATE_NEW_PROCESS_GROUP, DETACHED_PROCESS};
        command.creation_flags(CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS);
    }
    command
        .stdin(Stdio::null())
        .spawn()
        .context("Cannot start the detached update helper")
}

pub fn ensure_closed(blender: &Path) -> Result<()> {
    #[cfg(target_os = "linux")]
    for process in std::fs::read_dir("/proc")? {
        let process = process?;
        if process
            .file_name()
            .as_encoded_bytes()
            .iter()
            .all(u8::is_ascii_digit)
            && std::fs::read_link(process.path().join("exe")).is_ok_and(|image| image == blender)
        {
            anyhow::bail!(
                "Another instance of this Alloy install is running. Close it before applying the update"
            );
        }
    }
    // On Windows, loaded binaries are also protected by rename sharing restrictions.
    #[cfg(not(target_os = "linux"))]
    let _ = blender;
    Ok(())
}

pub fn launch(blender: &Path, saved_file: Option<&Path>, health: Option<&Path>) -> Result<Child> {
    let mut command = Command::new(blender);
    command.current_dir(
        blender
            .parent()
            .context("Missing Alloy install directory")?,
    );
    if std::env::var_os("ALLOY_UPDATE_OFFLINE").is_some_and(|v| v == "1") {
        command.arg("--offline-mode");
    }
    command.env_remove("ALLOY_UPDATE_OFFLINE");
    if let Some(saved_file) = saved_file {
        command.arg("--disable-autoexec").arg(saved_file);
    }
    if let Some(health) = health {
        command.env("ALLOY_UPDATE_HEALTH", health);
        command.env_remove("ALLOY_UPDATE_ROLLBACK");
    } else {
        command.env_remove("ALLOY_UPDATE_HEALTH");
        command.env("ALLOY_UPDATE_ROLLBACK", "1");
    }
    command
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .context("Cannot relaunch Alloy")
}
