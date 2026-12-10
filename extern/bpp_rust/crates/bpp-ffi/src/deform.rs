// SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
// SPDX-License-Identifier: GPL-3.0-or-later

use crate::sync::BppBytes;
use bpp_deform::{Error, MAX_CHECKPOINT_BYTES, Network, World, pc2_header};
use std::{
    fs::File,
    io::Read,
    path::PathBuf,
    ptr, slice, str,
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
        mpsc::{Receiver, SyncSender, TryRecvError, TrySendError, sync_channel},
    },
    thread::{self, JoinHandle},
};

const MAX_JSON_BYTES: usize = 32 << 20;
const MAX_PATH_BYTES: usize = 16 << 10;
pub const BPP_DEFORM_ERROR_BYTES: usize = 512;

#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum BppDeformStatus {
    Idle,
    Pending,
    Ready,
    Frame,
    Invalid,
    Limit,
    Numerical,
    Checkpoint,
    Cancelled,
    Closed,
    Internal,
}
use BppDeformStatus as Status;

#[repr(C)]
#[derive(Debug)]
pub struct BppDeformEvent {
    pub status: BppDeformStatus,
    pub bytes: BppBytes,
}

#[repr(C)]
#[derive(Debug)]
pub struct BppDeformPc2Header {
    pub status: BppDeformStatus,
    pub bytes: [u8; 32],
}

enum Command {
    Step(Vec<u8>),
    Reset,
}

enum Checkpoint {
    Elastic,
    Custom(Vec<u8>, String),
    Bundled(PathBuf),
}

impl Checkpoint {
    fn load(self, cancel: &AtomicBool) -> Result<Option<Network>, Error> {
        if cancel.load(Ordering::Relaxed) {
            return Err(Error::Cancelled);
        }
        match self {
            Self::Elastic => Ok(None),
            Self::Custom(bytes, digest) => {
                Network::load(&bytes, (!digest.is_empty()).then_some(&digest), cancel).map(Some)
            }
            Self::Bundled(path) => {
                let read_error = |error| {
                    Error::Checkpoint(format!(
                        "cannot read bundled model {}: {error}",
                        path.display()
                    ))
                };
                let info = path.metadata().map_err(read_error)?;
                if !info.is_file() || info.len() > MAX_CHECKPOINT_BYTES as u64 {
                    return Err(Error::Checkpoint(
                        "bundled model is not a regular file within the size limit".into(),
                    ));
                }
                let mut bytes = Vec::with_capacity(info.len() as usize);
                File::open(&path)
                    .map_err(read_error)?
                    .take(MAX_CHECKPOINT_BYTES as u64 + 1)
                    .read_to_end(&mut bytes)
                    .map_err(read_error)?;
                Network::load_bundled(&bytes, cancel).map(Some)
            }
        }
    }
}

#[derive(Debug)]
struct Event(Status, Vec<u8>);

impl Event {
    fn empty(status: Status) -> Self {
        Self(status, Vec::new())
    }

    fn error(status: Status, error: impl std::fmt::Display) -> Self {
        Self(status, error.to_string().into_bytes())
    }

    fn core_error(error: Error) -> Self {
        let status = match error {
            Error::Invalid(_) => Status::Invalid,
            Error::Limit(_) => Status::Limit,
            Error::Numerical => Status::Numerical,
            Error::Cancelled => Status::Cancelled,
            Error::Checkpoint(_) => Status::Checkpoint,
        };
        Self::error(status, error)
    }
}

/// A single-client worker. No Blender datablock or callback crosses into the worker.
#[derive(Debug)]
pub struct BppDeformSession {
    cancel: Arc<AtomicBool>,
    commands: SyncSender<Command>,
    events: Receiver<Event>,
    worker: JoinHandle<()>,
    event: Event,
    pending: bool,
    initialized: bool,
}

fn simulate(
    spec: Vec<u8>,
    checkpoint: Checkpoint,
    cancel: &AtomicBool,
    commands: &Receiver<Command>,
    events: &SyncSender<Event>,
) {
    let open = move || {
        let input = serde_json::from_slice(&spec).map_err(|e| Event::error(Status::Invalid, e))?;
        drop(spec);
        let network = checkpoint.load(cancel).map_err(Event::core_error)?;
        World::new(input, network, cancel).map_err(Event::core_error)
    };
    let mut world = match open() {
        Ok(world) => world,
        Err(error) => {
            // A disconnected receiver means the host has already closed.
            let _ = events.send(error);
            return;
        }
    };
    if events.send(Event::empty(Status::Ready)).is_err() {
        return;
    }
    while let Ok(command) = commands.recv() {
        let event = if cancel.load(Ordering::Relaxed) {
            Event::core_error(Error::Cancelled)
        } else {
            match command {
                Command::Step(input) => serde_json::from_slice(&input)
                    .map_err(|e| Event::error(Status::Invalid, e))
                    .and_then(|input| world.step(input, cancel).map_err(Event::core_error))
                    .and_then(|frame| {
                        serde_json::to_vec(&frame).map_err(|e| Event::error(Status::Internal, e))
                    })
                    .map_or_else(|e| e, |bytes| Event(Status::Frame, bytes)),
                Command::Reset => {
                    world.reset();
                    Event::empty(Status::Ready)
                }
            }
        };
        if events.send(event).is_err() {
            break;
        }
    }
}

unsafe fn input<'a>(bytes: BppBytes, limit: usize) -> Result<&'a [u8], Status> {
    if bytes.len == 0 {
        return Ok(&[]);
    }
    if bytes.len > limit {
        return Err(Status::Limit);
    }
    if bytes.data.is_null() {
        return Err(Status::Invalid);
    }
    // SAFETY: The caller keeps the input readable for the length of the call.
    Ok(unsafe { slice::from_raw_parts(bytes.data, bytes.len) })
}

impl BppDeformSession {
    fn start(spec: &[u8], checkpoint: Checkpoint) -> std::io::Result<Self> {
        let spec = spec.to_vec();
        let cancel = Arc::new(AtomicBool::new(false));
        let worker_cancel = Arc::clone(&cancel);
        let (commands, requests) = sync_channel(1);
        let (responses, events) = sync_channel(1);
        let worker = thread::Builder::new()
            .name("alloy-deform".into())
            .spawn(move || {
                simulate(spec, checkpoint, &worker_cancel, &requests, &responses);
            })?;
        Ok(Self {
            cancel,
            commands,
            events,
            worker,
            event: Event::empty(Status::Pending),
            pending: true,
            initialized: false,
        })
    }

    fn queue(&mut self, command: impl FnOnce() -> Command) -> Status {
        if self.cancel.load(Ordering::Relaxed) {
            return Status::Cancelled;
        }
        if self.pending {
            return Status::Pending;
        }
        if !self.initialized {
            return Status::Closed;
        }
        match self.commands.try_send(command()) {
            Ok(()) => {
                self.pending = true;
                Status::Ready
            }
            Err(TrySendError::Full(_)) => Status::Pending,
            Err(TrySendError::Disconnected(_)) => Status::Closed,
        }
    }

    fn poll(&mut self) -> BppDeformEvent {
        self.event = match self.events.try_recv() {
            Ok(event) => {
                self.pending = false;
                self.initialized |= event.0 == Status::Ready;
                event
            }
            Err(TryRecvError::Empty) => Event::empty(if self.pending {
                Status::Pending
            } else {
                Status::Idle
            }),
            Err(TryRecvError::Disconnected) => {
                self.pending = false;
                Event::empty(Status::Closed)
            }
        };
        BppDeformEvent {
            status: self.event.0,
            bytes: BppBytes {
                data: self.event.1.as_ptr(),
                len: self.event.1.len(),
            },
        }
    }

    fn close(self) -> Status {
        self.cancel.store(true, Ordering::Relaxed);
        drop(self.events);
        drop(self.commands);
        if self.worker.join().is_ok() {
            Status::Ready
        } else {
            Status::Internal
        }
    }
}

fn input_error(status: Status) -> &'static str {
    if status == Status::Limit {
        "Alloy Deform input exceeds the byte limit"
    } else {
        "Invalid Alloy Deform input buffer"
    }
}

unsafe fn open_world(
    world_json: BppBytes,
    checkpoint: Result<Checkpoint, &'static str>,
    error: *mut u8,
) -> *mut BppDeformSession {
    let start = move || {
        // SAFETY: The caller keeps the world description readable for this call.
        let spec = unsafe { input(world_json, MAX_JSON_BYTES) }.map_err(input_error)?;
        if spec.is_empty() {
            return Err("Expected a world description".into());
        }
        BppDeformSession::start(spec, checkpoint?).map_err(|e| e.to_string())
    };
    match start() {
        Ok(session) => Box::into_raw(Box::new(session)),
        Err(message) => {
            if !error.is_null() {
                let count =
                    message.floor_char_boundary(message.len().min(BPP_DEFORM_ERROR_BYTES - 1));
                // SAFETY: The caller provides disjoint writable error storage.
                unsafe {
                    ptr::copy_nonoverlapping(message.as_ptr(), error, count);
                    *error.add(count) = 0;
                }
            }
            ptr::null_mut()
        }
    }
}

/// Queue a world description and an optional non-executable checkpoint for initialization.
///
/// # Safety
/// Inputs are readable for this call. Optional `error` is disjoint, writable storage for
/// BPP_DEFORM_ERROR_BYTES bytes. The returned session is owned by the calling thread; it
/// must consume it exactly once via `bpp_ffi_deform_close`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_deform_open(
    world_json: BppBytes,
    checkpoint: BppBytes,
    sha256: BppBytes,
    error: *mut u8,
) -> *mut BppDeformSession {
    let source = || {
        // SAFETY: The caller keeps the checkpoint and digest readable for this call.
        let (bytes, digest) =
            unsafe { (input(checkpoint, MAX_CHECKPOINT_BYTES), input(sha256, 64)) };
        let (bytes, digest) = (bytes.map_err(input_error)?, digest.map_err(input_error)?);
        if bytes.is_empty() {
            return if digest.is_empty() {
                Ok(Checkpoint::Elastic)
            } else {
                Err("A checkpoint is required if a digest is supplied")
            };
        }
        let digest = str::from_utf8(digest).map_err(|_| "Expected a 64-digit SHA-256")?;
        Ok(Checkpoint::Custom(bytes.to_vec(), digest.to_owned()))
    };
    // SAFETY: The caller supplies the world description and optional error buffer.
    unsafe { open_world(world_json, source(), error) }
}

fn native_path(bytes: &[u8]) -> Result<PathBuf, &'static str> {
    if bytes.contains(&0) {
        return Err("Invalid bundled checkpoint path");
    }
    #[cfg(unix)]
    let path = {
        use std::os::unix::ffi::OsStrExt;
        PathBuf::from(std::ffi::OsStr::from_bytes(bytes))
    };
    #[cfg(not(unix))]
    let path = PathBuf::from(str::from_utf8(bytes).map_err(|_| "Invalid bundled checkpoint path")?);
    if !path.is_absolute() {
        return Err("Expected an absolute bundled checkpoint path");
    }
    Ok(path)
}

/// Open the installed neural model on the worker. Its pinned digest cannot be overridden.
///
/// # Safety
/// The path is a readable, absolute Blender filesystem path (UTF-8 on Windows).
/// Other ownership and buffer rules are identical to `bpp_ffi_deform_open`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_deform_open_bundled(
    world_json: BppBytes,
    model_path: BppBytes,
    error: *mut u8,
) -> *mut BppDeformSession {
    // SAFETY: The caller keeps the path readable for this call.
    let checkpoint = unsafe { input(model_path, MAX_PATH_BYTES) }
        .map_err(input_error)
        .and_then(native_path)
        .map(Checkpoint::Bundled);
    // SAFETY: The caller supplies the world description and optional error buffer.
    unsafe { open_world(world_json, checkpoint, error) }
}

/// Queue one frame. Ready means accepted; the next completion is read with `poll`.
///
/// # Safety
/// The session is null or exclusively borrowed by its owner. Input is readable for this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_deform_step(
    session: *mut BppDeformSession,
    frame_json: BppBytes,
) -> BppDeformStatus {
    // SAFETY: The caller supplies an exclusive live session and readable input, or null.
    let (session, frame_json) = unsafe { (session.as_mut(), input(frame_json, MAX_JSON_BYTES)) };
    match (session, frame_json) {
        (Some(session), Ok(bytes)) => session.queue(|| Command::Step(bytes.to_vec())),
        (_, Err(status)) => status,
        (None, _) => Status::Invalid,
    }
}

/// Queue a reset after consuming the preceding completion.
///
/// # Safety
/// The session is null or exclusively borrowed by its owner.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_deform_reset(session: *mut BppDeformSession) -> BppDeformStatus {
    // SAFETY: Only the session owner may call this function.
    unsafe { session.as_mut() }.map_or(Status::Invalid, |s| s.queue(|| Command::Reset))
}

/// Take one completion, or return Pending/Idle without waiting. Frame bytes are UTF-8 JSON;
/// error bytes are UTF-8 text. Views remain valid until the next poll or close.
///
/// # Safety
/// The session is null or exclusively borrowed by its owner.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_deform_poll(session: *mut BppDeformSession) -> BppDeformEvent {
    // SAFETY: Only the session owner may call this function.
    unsafe { session.as_mut() }.map_or(
        BppDeformEvent {
            status: Status::Invalid,
            bytes: BppBytes {
                data: ptr::null(),
                len: 0,
            },
        },
        BppDeformSession::poll,
    )
}

/// Cancel outstanding work and join the worker. Does not touch any Blender data.
///
/// # Safety
/// A non-null session is consumed exactly once by its owner.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_deform_close(session: *mut BppDeformSession) -> BppDeformStatus {
    if session.is_null() {
        return Status::Ready;
    }
    // SAFETY: The sole session owner transfers ownership.
    unsafe { Box::from_raw(session) }.close()
}

#[unsafe(no_mangle)]
pub extern "C" fn bpp_ffi_deform_pc2_header(
    points: u32,
    start: f32,
    rate: f32,
    samples: u32,
) -> BppDeformPc2Header {
    match pc2_header(points, start, rate, samples) {
        Ok(bytes) => BppDeformPc2Header {
            status: Status::Ready,
            bytes,
        },
        Err(_) => BppDeformPc2Header {
            status: Status::Invalid,
            bytes: [0; 32],
        },
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{Duration, Instant};

    const WORLD: &[u8] = br#"{"bodies":[{"role":"cloth","vertices":[[0,0,1],[1,0,1],[0,1,1]],"triangles":[[0,1,2]],"pins":[0]}]}"#;
    const FRAME: &[u8] = br#"{"seconds":0.04,"pins":[[[0,0,2]]],"colliders":[]}"#;

    fn wait(session: &mut BppDeformSession, status: Status) -> &[u8] {
        let deadline = Instant::now() + Duration::from_secs(5);
        while session.poll().status == Status::Pending {
            assert!(
                Instant::now() < deadline,
                "simulation worker did not respond"
            );
            thread::sleep(Duration::from_millis(1));
        }
        assert_eq!(session.event.0, status, "{:?}", session.event);
        &session.event.1
    }

    #[test]
    fn only_one_command_is_accepted_and_reset_replays_the_first_frame() {
        let mut session = BppDeformSession::start(WORLD, Checkpoint::Elastic).unwrap();
        assert_eq!(session.queue(|| Command::Reset), Status::Pending);
        wait(&mut session, Status::Ready);
        assert_eq!(
            session.queue(|| Command::Step(b"{}".to_vec())),
            Status::Ready
        );
        wait(&mut session, Status::Invalid);
        assert_eq!(
            session.queue(|| Command::Step(FRAME.to_vec())),
            Status::Ready
        );
        let first = wait(&mut session, Status::Frame).to_vec();
        assert!(first.starts_with(br#"{"number":1,"bodies":[{"vertices":[[0.0,0.0,2.0]"#));
        assert_eq!(session.queue(|| Command::Reset), Status::Ready);
        wait(&mut session, Status::Ready);
        assert_eq!(
            session.queue(|| Command::Step(FRAME.to_vec())),
            Status::Ready
        );
        assert_eq!(wait(&mut session, Status::Frame), first);
        assert_eq!(session.close(), Status::Ready);
    }

    #[test]
    fn the_bundled_checkpoint_opens_and_produces_a_frame_through_the_abi() {
        let path = concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../../../../release/datafiles/models/deform/learned_optimizer.npz"
        );
        let view = |bytes: &[u8]| BppBytes {
            data: bytes.as_ptr(),
            len: bytes.len(),
        };
        let mut error = [0; BPP_DEFORM_ERROR_BYTES];
        // SAFETY: Both views and the writable error buffer stay live through the call.
        let session = unsafe {
            bpp_ffi_deform_open_bundled(view(WORLD), view(path.as_bytes()), error.as_mut_ptr())
        };
        assert!(
            !session.is_null(),
            "{}",
            String::from_utf8_lossy(
                &error[..error.iter().position(|&n| n == 0).unwrap_or(error.len())]
            )
        );
        // SAFETY: This uniquely owned session was allocated by open_world.
        let mut session = unsafe { Box::from_raw(session) };
        wait(&mut session, Status::Ready);
        assert_eq!(
            session.queue(|| Command::Step(FRAME.to_vec())),
            Status::Ready
        );
        assert!(
            wait(&mut session, Status::Frame)
                .starts_with(br#"{"number":1,"bodies":[{"vertices":[[0.0,0.0,2.0]"#)
        );
        assert_eq!(session.close(), Status::Ready);
    }

    #[test]
    fn an_invalid_checkpoint_does_not_fall_back_to_elastic_and_close_cancels_work() {
        let source = Checkpoint::Custom(b"not a checkpoint".to_vec(), String::new());
        let mut session = BppDeformSession::start(WORLD, source).unwrap();
        wait(&mut session, Status::Checkpoint);
        assert_eq!(session.queue(|| Command::Reset), Status::Closed);
        assert_eq!(session.close(), Status::Ready);

        let mut session = BppDeformSession::start(WORLD, Checkpoint::Elastic).unwrap();
        wait(&mut session, Status::Ready);
        assert_eq!(
            session.queue(|| Command::Step(FRAME.to_vec())),
            Status::Ready
        );
        let cancel = Arc::clone(&session.cancel);
        assert_eq!(session.close(), Status::Ready);
        assert!(cancel.load(Ordering::Relaxed));
    }
}
