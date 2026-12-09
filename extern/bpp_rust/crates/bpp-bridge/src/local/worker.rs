use std::io::{self, Read, Write};
use std::path::PathBuf;
use std::sync::Arc;
use std::sync::atomic::{AtomicU8, Ordering};
use std::sync::mpsc::{self, Receiver, SyncSender, TryRecvError, TrySendError};
use std::thread;
use std::time::{Duration, Instant};

use crate::{
    BridgeError, BridgeMessage, Envelope, MAX_FRAME_BYTES, SessionGate, read_envelope,
    write_envelope,
};

const QUEUE_LIMIT: usize = 8;
const TICK: Duration = Duration::from_millis(10);
const IO_DEADLINE: Duration = Duration::from_secs(3);
const CONNECTING: u8 = 0;
const READER: u8 = 1;
const WRITER: u8 = 2;
const CLOSED: u8 = 3;

#[derive(Debug)]
pub enum PeerEvent {
    Ready { local_writer: bool, hello: Envelope },
    Message(Envelope),
    Disconnected(BridgeError),
}

#[derive(Debug)]
pub struct Client {
    commands: SyncSender<BridgeMessage>,
    events: Receiver<PeerEvent>,
    result: Receiver<BridgeError>,
    state: Arc<AtomicU8>,
}

impl Client {
    /// Connect on a worker; dropping the client closes its command channel.
    pub fn start(path: PathBuf, hello: Envelope) -> Result<Self, BridgeError> {
        hello.validate()?;
        let BridgeMessage::Handshake { capabilities, .. } = &hello.message else {
            return Err(BridgeError::InvalidMessage);
        };
        let gate = SessionGate::new(
            hello.project_id.clone(),
            hello.session_id.clone(),
            capabilities
                .iter()
                .any(|capability| capability == "transport.write"),
        )?;
        let (commands, inbound) = mpsc::sync_channel(QUEUE_LIMIT);
        let (outbound, events) = mpsc::sync_channel(QUEUE_LIMIT);
        let (terminal, result) = mpsc::sync_channel(1);
        let state = Arc::new(AtomicU8::new(CONNECTING));
        let worker_state = Arc::clone(&state);
        thread::Builder::new()
            .name("alloy-sync".into())
            .spawn(move || {
                let result = run(path, hello, gate, &inbound, &outbound, &worker_state);
                worker_state.store(CLOSED, Ordering::Release);
                if let Err(error) = result {
                    let _ = terminal.try_send(error);
                }
            })?;
        Ok(Self {
            commands,
            events,
            result,
            state,
        })
    }

    pub fn send(&self, message: BridgeMessage) -> Result<(), BridgeError> {
        let state = self.state.load(Ordering::Acquire);
        if state == CONNECTING {
            return Err(BridgeError::NotReady);
        }
        if state == CLOSED {
            return Err(disconnected());
        }
        match message {
            BridgeMessage::SnapshotRequest | BridgeMessage::SpatialPoseSync(_) => (),
            BridgeMessage::TransportSync(_)
            | BridgeMessage::MarkerSync { .. }
            | BridgeMessage::StateSnapshot(_) => {
                if state != WRITER {
                    return Err(BridgeError::WrongWriter);
                }
            }
            _ => return Err(BridgeError::InvalidMessage),
        }
        let candidate = Envelope {
            version: crate::PROTOCOL_VERSION,
            message,
            seq: 0,
            revision: 0,
            session_id: String::new(),
            project_id: String::new(),
        };
        write_envelope(&mut io::sink(), &candidate)?;
        self.commands
            .try_send(candidate.message)
            .map_err(|error| match error {
                TrySendError::Full(_) => BridgeError::Io(io::Error::new(
                    io::ErrorKind::WouldBlock,
                    "Alloy Sync command queue is full",
                )),
                TrySendError::Disconnected(_) => disconnected(),
            })
    }

    pub fn poll(&self) -> Option<PeerEvent> {
        self.events
            .try_recv()
            .ok()
            .or_else(|| self.result.try_recv().ok().map(PeerEvent::Disconnected))
    }
}

fn disconnected() -> BridgeError {
    io::Error::new(io::ErrorKind::BrokenPipe, "Alloy Sync peer disconnected").into()
}

fn run(
    path: PathBuf,
    mut hello: Envelope,
    mut gate: SessionGate,
    inbound: &Receiver<BridgeMessage>,
    outbound: &SyncSender<PeerEvent>,
    state: &AtomicU8,
) -> Result<(), BridgeError> {
    let mut stream = super::connect(&path)?;
    let mut outgoing = Vec::new();
    write_envelope(&mut outgoing, &hello)?;
    let mut decoder = Wire::default();
    let mut writing_since = Instant::now();
    let mut latest_pose = None;
    let mut pose_revision = None;
    let mut connected = false;
    let mut request_snapshot = false;
    let start = Instant::now();

    loop {
        if outgoing.is_empty() {
            let pending = if std::mem::take(&mut request_snapshot) {
                Ok(BridgeMessage::SnapshotRequest)
            } else {
                inbound.try_recv()
            };
            match pending {
                Ok(message) => {
                    hello.seq = hello.seq.checked_add(1).ok_or(BridgeError::StaleMessage)?;
                    hello.revision = hello
                        .revision
                        .checked_add(1)
                        .ok_or(BridgeError::StaleMessage)?;
                    hello.message = message;
                    write_envelope(&mut outgoing, &hello)?;
                    writing_since = Instant::now();
                }
                Err(TryRecvError::Disconnected) => return Ok(()),
                Err(TryRecvError::Empty) => (),
            }
        }
        if !outgoing.is_empty() {
            if writing_since.elapsed() >= IO_DEADLINE {
                return Err(
                    io::Error::new(io::ErrorKind::TimedOut, "Alloy Sync write timed out").into(),
                );
            }
            match stream.write(&outgoing) {
                Ok(0) => return Err(disconnected()),
                Ok(count) => {
                    outgoing.drain(..count);
                }
                Err(error) if error.kind() == io::ErrorKind::WouldBlock => (),
                Err(error) if error.kind() == io::ErrorKind::Interrupted => (),
                Err(error) => return Err(error.into()),
            }
        }
        if !connected && start.elapsed() >= IO_DEADLINE {
            return Err(
                io::Error::new(io::ErrorKind::TimedOut, "Alloy Sync handshake timed out").into(),
            );
        }
        for mut envelope in decoder.read(&mut stream)? {
            match gate.accept(&envelope) {
                Ok(()) => (),
                Err(BridgeError::StaleMessage | BridgeError::WrongWriter) => continue,
                Err(error) => return Err(error),
            }
            let event = match &mut envelope.message {
                BridgeMessage::Handshake { capabilities, .. } => {
                    let granted_writer = capabilities.iter().any(|cap| cap == "transport.writer");
                    let granted_reader = capabilities.iter().any(|cap| cap == "transport.reader");
                    if !granted_writer && !granted_reader {
                        continue;
                    }
                    if connected
                        || granted_writer == granted_reader
                        || granted_reader != gate.local_is_writer()
                    {
                        return Err(BridgeError::WrongWriter);
                    }
                    connected = true;
                    request_snapshot =
                        granted_writer && capabilities.iter().any(|cap| cap == "snapshot.recovery");
                    state.store(
                        if granted_reader { WRITER } else { READER },
                        Ordering::Release,
                    );
                    PeerEvent::Ready {
                        local_writer: granted_reader,
                        hello: envelope,
                    }
                }
                _ if !connected => continue,
                BridgeMessage::SpatialPoseSync(pose) => {
                    if pose_revision.is_none_or(|last| pose.revision >= last) {
                        pose_revision = Some(pose.revision);
                        latest_pose = Some(envelope);
                    }
                    continue;
                }
                BridgeMessage::StateSnapshot(snapshot) => {
                    request_snapshot = false;
                    if let Some(pose) = &snapshot.spatial_pose
                        && pose_revision.is_none_or(|last| pose.revision >= last)
                    {
                        pose_revision = Some(pose.revision);
                        latest_pose = None;
                    } else {
                        snapshot.spatial_pose = None;
                    }
                    PeerEvent::Message(envelope)
                }
                BridgeMessage::AudioRole { .. } | BridgeMessage::Stem { .. } => continue,
                _ => PeerEvent::Message(envelope),
            };
            if let Err(error) = outbound.try_send(event) {
                return match error {
                    TrySendError::Full(_) => Err(io::Error::new(
                        io::ErrorKind::WouldBlock,
                        "Alloy Sync receive queue is full; reconnect to resynchronize",
                    )
                    .into()),
                    TrySendError::Disconnected(_) => Ok(()),
                };
            }
        }
        if let Some(pose) = latest_pose.take() {
            match outbound.try_send(PeerEvent::Message(pose)) {
                Ok(()) => (),
                Err(TrySendError::Full(PeerEvent::Message(pose))) => latest_pose = Some(pose),
                Err(TrySendError::Disconnected(_)) => return Ok(()),
                Err(TrySendError::Full(_)) => return Err(BridgeError::InvalidMessage),
            }
        }
        thread::sleep(TICK);
    }
}

#[derive(Default)]
struct Wire {
    pending: Vec<u8>,
    partial_since: Option<Instant>,
}

impl Wire {
    fn read(&mut self, stream: &mut impl Read) -> Result<Vec<Envelope>, BridgeError> {
        let mut chunk = [0; 8192];
        let mut messages = Vec::new();
        match stream.read(&mut chunk) {
            Ok(0) => return Err(disconnected()),
            Ok(count) => self.pending.extend_from_slice(&chunk[..count]),
            Err(error)
                if matches!(
                    error.kind(),
                    io::ErrorKind::WouldBlock | io::ErrorKind::Interrupted
                ) => {}
            Err(error) => return Err(error.into()),
        }
        let mut offset = 0;
        while let Some(header) = self.pending.get(offset..offset + 4) {
            let length = u32::from_be_bytes([header[0], header[1], header[2], header[3]]) as usize;
            if length == 0 {
                return Err(BridgeError::EmptyFrame);
            }
            if length > MAX_FRAME_BYTES {
                return Err(BridgeError::FrameTooLarge(length));
            }
            let end = offset + length + 4;
            let Some(frame) = self.pending.get(offset..end) else {
                break;
            };
            messages.push(read_envelope(&mut &frame[..])?);
            offset = end;
        }
        self.pending.drain(..offset);
        if self.pending.is_empty() {
            self.partial_since = None;
        } else if offset != 0 {
            self.partial_since = Some(Instant::now());
        } else if self
            .partial_since
            .get_or_insert_with(Instant::now)
            .elapsed()
            >= IO_DEADLINE
        {
            return Err(
                io::Error::new(io::ErrorKind::TimedOut, "incomplete Alloy Sync frame").into(),
            );
        }
        Ok(messages)
    }
}

#[cfg(test)]
mod tests {
    use std::fs;
    use std::os::unix::fs::PermissionsExt;
    use std::os::unix::net::{UnixListener, UnixStream};

    use super::*;
    use crate::{Fps, PROTOCOL_VERSION};

    fn hello(session: &str, capabilities: &[&str]) -> Envelope {
        Envelope {
            version: PROTOCOL_VERSION,
            message: BridgeMessage::Handshake {
                protocol_version: PROTOCOL_VERSION,
                session_id: session.into(),
                capabilities: capabilities.iter().map(|cap| (*cap).into()).collect(),
                sample_rate: 48_000,
                buffer_size: 256,
                smpte_origin: [0; 4],
                fps: Fps {
                    numerator: 24,
                    denominator: 1,
                    drop_frame: false,
                },
            },
            seq: 1,
            revision: 0,
            session_id: session.into(),
            project_id: "Demo".into(),
        }
    }

    fn pair() -> (tempfile::TempDir, Client, UnixStream) {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("dori.sock");
        let listener = UnixListener::bind(&path).unwrap();
        fs::set_permissions(&path, fs::Permissions::from_mode(0o600)).unwrap();
        let client = Client::start(path, hello("alloy.1", &["transport.read"])).unwrap();
        let (mut peer, _) = listener.accept().unwrap();
        peer.set_read_timeout(Some(IO_DEADLINE)).unwrap();
        peer.set_write_timeout(Some(IO_DEADLINE)).unwrap();
        assert_eq!(read_envelope(&mut peer).unwrap().session_id, "alloy.1");
        (dir, client, peer)
    }

    fn event(client: &Client) -> PeerEvent {
        let deadline = Instant::now() + IO_DEADLINE;
        loop {
            if let Some(event) = client.poll() {
                return event;
            }
            assert!(Instant::now() < deadline, "no worker event");
            thread::sleep(TICK);
        }
    }

    fn grant(peer: &mut UnixStream) -> Envelope {
        let mut grant = hello("dori.1", &["transport.write", "snapshot.recovery"]);
        write_envelope(peer, &grant).unwrap();
        grant.seq = 2;
        grant.message = hello("dori.1", &["transport.writer", "snapshot.recovery"]).message;
        write_envelope(peer, &grant).unwrap();
        grant
    }

    #[test]
    fn fragmented_grant_requests_snapshot_and_replays_do_not_echo() {
        let (_dir, client, mut peer) = pair();
        assert!(matches!(
            client.send(BridgeMessage::SnapshotRequest),
            Err(BridgeError::NotReady)
        ));
        let grant = grant(&mut peer);
        assert!(matches!(
            event(&client),
            PeerEvent::Ready {
                local_writer: false,
                ..
            }
        ));
        assert_eq!(
            read_envelope(&mut peer).unwrap().message,
            BridgeMessage::SnapshotRequest
        );
        let mut update = Envelope {
            message: BridgeMessage::Playhead {
                frame: 20,
                subframe: 0.5,
            },
            seq: 3,
            revision: 7,
            ..grant
        };
        let mut wire = Vec::new();
        write_envelope(&mut wire, &update).unwrap();
        peer.write_all(&wire[..3]).unwrap();
        peer.write_all(&wire[3..]).unwrap();
        assert!(matches!(event(&client), PeerEvent::Message(message) if message == update));
        write_envelope(&mut peer, &update).unwrap();
        update.seq += 1;
        update.message = BridgeMessage::Playhead {
            frame: 21,
            subframe: 0.0,
        };
        write_envelope(&mut peer, &update).unwrap();
        assert!(matches!(event(&client), PeerEvent::Message(message) if message == update));
        peer.set_read_timeout(Some(Duration::from_millis(80)))
            .unwrap();
        assert_eq!(
            peer.read(&mut [0_u8; 1]).unwrap_err().kind(),
            io::ErrorKind::WouldBlock
        );
    }

    #[test]
    fn saturated_transport_reports_disconnect_instead_of_dropping_timeline_updates() {
        let (_dir, client, mut peer) = pair();
        let grant = grant(&mut peer);
        for seq in 3..(QUEUE_LIMIT + 5) as u64 {
            write_envelope(
                &mut peer,
                &Envelope {
                    seq,
                    message: BridgeMessage::Playhead {
                        frame: seq as i64,
                        subframe: 0.25,
                    },
                    ..grant.clone()
                },
            )
            .unwrap();
        }
        let error = client.result.recv_timeout(IO_DEADLINE).unwrap();
        assert!(
            matches!(error, BridgeError::Io(error) if error.kind() == io::ErrorKind::WouldBlock)
        );
        assert!(matches!(
            client.send(BridgeMessage::SnapshotRequest),
            Err(BridgeError::Io(_))
        ));
    }
}
