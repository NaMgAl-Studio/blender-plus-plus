//! Ownership boundary for opt-in local Alloy Sync clients.

#[cfg(target_os = "linux")]
use bpp_bridge::local::{Client, DOURI_SOCKET, PeerEvent};
#[cfg(target_os = "linux")]
use bpp_bridge::{BridgeError, BridgeMessage, Envelope, Fps, PROTOCOL_VERSION};

#[derive(Debug)]
pub struct BppSyncClient {
    #[cfg(target_os = "linux")]
    client: Client,
    #[cfg(target_os = "linux")]
    event: Vec<u8>,
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppBytes {
    pub data: *const u8,
    pub len: usize,
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppSyncSettings {
    pub sample_rate: u32,
    pub buffer_size: u32,
    pub fps_num: u32,
    pub fps_den: u32,
    pub timecode_origin: [u8; 4],
    pub drop_frame: bool,
    pub can_write: bool,
}

#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum BppSyncStatus {
    Idle,
    ReadyReader,
    ReadyWriter,
    Message,
    Disconnected,
    Invalid,
    NotReady,
    NotWriter,
    QueueFull,
    Unsupported,
}

#[repr(C)]
#[derive(Debug)]
pub struct BppSyncOpen {
    pub client: *mut BppSyncClient,
    pub status: BppSyncStatus,
}

#[repr(C)]
#[derive(Debug)]
pub struct BppSyncEvent {
    pub status: BppSyncStatus,
    pub bytes: BppBytes,
}

impl BppSyncEvent {
    fn empty(status: BppSyncStatus) -> Self {
        Self {
            status,
            bytes: BppBytes {
                data: core::ptr::null(),
                len: 0,
            },
        }
    }
}

#[cfg(target_os = "linux")]
unsafe fn input<'a>(bytes: BppBytes, limit: usize) -> Option<&'a [u8]> {
    if bytes.len == 0 {
        return Some(&[]);
    }
    if bytes.data.is_null() || bytes.len > limit {
        return None;
    }
    // SAFETY: The caller keeps the buffer readable for the duration of the call.
    Some(unsafe { core::slice::from_raw_parts(bytes.data, bytes.len) })
}

/// Start a worker without performing I/O on the calling thread. An empty path uses Dori's socket.
///
/// # Safety
/// Nonempty input buffers must be readable and stable for this call. The returned client belongs
/// to the caller, and must be closed once. All operations on it must use the same host thread.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_sync_open(
    project: BppBytes,
    session: BppBytes,
    path: BppBytes,
    settings: BppSyncSettings,
) -> BppSyncOpen {
    let fail = |status| BppSyncOpen {
        client: core::ptr::null_mut(),
        status,
    };
    #[cfg(target_os = "linux")]
    {
        use std::os::unix::ffi::OsStrExt;

        // SAFETY: The caller keeps the input buffers readable for this call.
        let (project, session, path) =
            unsafe { (input(project, 256), input(session, 256), input(path, 107)) };
        let (Some(project), Some(session), Some(path)) = (
            project.and_then(|text| str::from_utf8(text).ok()),
            session.and_then(|text| str::from_utf8(text).ok()),
            path,
        ) else {
            return fail(BppSyncStatus::Invalid);
        };
        let path = if path.is_empty() {
            DOURI_SOCKET.as_bytes()
        } else {
            path
        };
        let fps = Fps {
            numerator: settings.fps_num,
            denominator: settings.fps_den,
            drop_frame: settings.drop_frame,
        };
        let mut capabilities: Vec<String> = [
            "transport.read",
            "transport.sync_v1",
            "markers.read",
            "markers.sync_v1",
            "snapshot.recovery",
            "spatial_pose.v1",
            "spatial_pose.read",
            "spatial_pose.write",
        ]
        .map(str::to_owned)
        .into();
        if settings.can_write {
            capabilities.extend(["transport.write".into(), "markers.write".into()]);
        }
        let hello = Envelope {
            version: PROTOCOL_VERSION,
            message: BridgeMessage::Handshake {
                protocol_version: PROTOCOL_VERSION,
                session_id: session.into(),
                capabilities,
                sample_rate: settings.sample_rate,
                buffer_size: settings.buffer_size,
                smpte_origin: settings.timecode_origin,
                fps,
            },
            seq: 1,
            revision: 0,
            session_id: session.into(),
            project_id: project.into(),
        };
        match Client::start(std::ffi::OsStr::from_bytes(path).into(), hello) {
            Ok(client) => BppSyncOpen {
                client: Box::into_raw(Box::new(BppSyncClient {
                    client,
                    event: Vec::new(),
                })),
                status: BppSyncStatus::Idle,
            },
            Err(BridgeError::Io(_)) => fail(BppSyncStatus::Disconnected),
            Err(_) => fail(BppSyncStatus::Invalid),
        }
    }
    #[cfg(not(target_os = "linux"))]
    {
        let _ = (project, session, path, settings);
        fail(BppSyncStatus::Unsupported)
    }
}

/// Drop an Alloy-owned client without waiting for worker I/O.
///
/// # Safety
/// `client` must be null or a live pointer returned by `bpp_ffi_sync_open`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_sync_close(client: *mut BppSyncClient) {
    if !client.is_null() {
        // SAFETY: The caller releases the live Box pointer exactly once.
        drop(unsafe { Box::from_raw(client) });
    }
}

/// Pop a worker event. The view expires at the next poll or when the client is closed.
///
/// # Safety
/// `client` must be null or a live pointer owned by the calling thread.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_sync_poll(client: *mut BppSyncClient) -> BppSyncEvent {
    #[cfg(target_os = "linux")]
    {
        // SAFETY: The caller exclusively owns the live client (or passed null).
        let Some(client) = (unsafe { client.as_mut() }) else {
            return BppSyncEvent::empty(BppSyncStatus::Invalid);
        };
        let (status, payload) = match client.client.poll() {
            Some(PeerEvent::Ready {
                local_writer,
                hello,
            }) => (
                if local_writer {
                    BppSyncStatus::ReadyWriter
                } else {
                    BppSyncStatus::ReadyReader
                },
                serde_json::to_vec(&hello),
            ),
            Some(PeerEvent::Message(message)) => {
                (BppSyncStatus::Message, serde_json::to_vec(&message))
            }
            Some(PeerEvent::Disconnected(error)) => (
                BppSyncStatus::Disconnected,
                Ok(error.to_string().into_bytes()),
            ),
            None => return BppSyncEvent::empty(BppSyncStatus::Idle),
        };
        let status = match payload {
            Ok(bytes) => {
                client.event = bytes;
                status
            }
            Err(error) => {
                client.event = error.to_string().into_bytes();
                BppSyncStatus::Invalid
            }
        };
        BppSyncEvent {
            status,
            bytes: BppBytes {
                data: client.event.as_ptr(),
                len: client.event.len(),
            },
        }
    }
    #[cfg(not(target_os = "linux"))]
    {
        let _ = client;
        BppSyncEvent::empty(BppSyncStatus::Unsupported)
    }
}

/// Queue a complete JSON `BridgeMessage` without waiting for the peer.
///
/// # Safety
/// `client` must be null or a live pointer owned by the calling thread. `message` must remain
/// readable for this call; the worker never borrows the caller's memory.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_sync_send(
    client: *mut BppSyncClient,
    message: BppBytes,
) -> BppSyncStatus {
    #[cfg(target_os = "linux")]
    {
        // SAFETY: The caller owns the live client (or passed null).
        let Some(client) = (unsafe { client.as_ref() }) else {
            return BppSyncStatus::Invalid;
        };
        // SAFETY: The caller keeps the message buffer readable for this call.
        let Some(message) = (unsafe { input(message, bpp_bridge::MAX_FRAME_BYTES) }) else {
            return BppSyncStatus::Invalid;
        };
        let Ok(message) = serde_json::from_slice(message) else {
            return BppSyncStatus::Invalid;
        };
        match client.client.send(message) {
            Ok(()) => BppSyncStatus::Idle,
            Err(BridgeError::NotReady) => BppSyncStatus::NotReady,
            Err(BridgeError::WrongWriter) => BppSyncStatus::NotWriter,
            Err(BridgeError::Io(error)) if error.kind() == std::io::ErrorKind::WouldBlock => {
                BppSyncStatus::QueueFull
            }
            Err(BridgeError::Io(_)) => BppSyncStatus::Disconnected,
            Err(_) => BppSyncStatus::Invalid,
        }
    }
    #[cfg(not(target_os = "linux"))]
    {
        let _ = (client, message);
        BppSyncStatus::Unsupported
    }
}
