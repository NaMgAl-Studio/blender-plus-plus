//! Local Alloy Sync protocol and exact interchange timing. Socket I/O belongs on a worker.

pub mod interchange;
#[cfg(target_os = "linux")]
pub mod local;

use serde::{Deserialize, Serialize};
use std::fmt;
use std::io::{self, Read, Write};

pub const PROTOCOL_VERSION: u16 = 1;
pub const MAX_FRAME_BYTES: usize = 1024 * 1024;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Fps {
    pub numerator: u32,
    pub denominator: u32,
    pub drop_frame: bool,
}

impl Fps {
    pub fn nominal(self) -> Option<u8> {
        match (self.numerator, self.denominator, self.drop_frame) {
            (24, 1, false) => Some(24),
            (25, 1, false) => Some(25),
            (30, 1, false) | (30_000, 1_001, _) => Some(30),
            _ => None,
        }
    }

    fn valid_origin(self, [hour, minute, second, frame]: [u8; 4]) -> bool {
        self.nominal().is_some_and(|nominal| {
            hour < 24
                && minute < 60
                && second < 60
                && frame < nominal
                && (!self.drop_frame || minute % 10 == 0 || second != 0 || frame >= 2)
        })
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
pub struct FramePosition {
    pub frame: i64,
    pub subframe: f64,
}

impl FramePosition {
    fn valid(self) -> bool {
        (0.0..1.0).contains(&self.subframe)
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TransportState {
    Playing,
    Paused,
    Stopped,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Transport {
    pub state: TransportState,
    pub frame: i64,
    pub subframe: f64,
    pub loop_enabled: bool,
    pub loop_in: Option<FramePosition>,
    pub loop_out: Option<FramePosition>,
    pub tempo_bpm: f64,
    pub timecode_origin: [u8; 4],
    pub fps: Fps,
}

impl Transport {
    fn valid(&self) -> bool {
        (0.0..1.0).contains(&self.subframe)
            && self.tempo_bpm.is_finite()
            && self.tempo_bpm > 0.0
            && self.fps.valid_origin(self.timecode_origin)
            && self.loop_in.is_none_or(FramePosition::valid)
            && self.loop_out.is_none_or(FramePosition::valid)
            && (!self.loop_enabled
                || matches!((self.loop_in, self.loop_out), (Some(a), Some(b))
                    if a.frame < b.frame || a.frame == b.frame && a.subframe < b.subframe))
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum MarkerKind {
    #[default]
    Cue,
    Cut,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct SyncMarker {
    pub frame: i64,
    pub subframe: f64,
    pub label: String,
    pub kind: MarkerKind,
}

type Matrix = [[f64; 4]; 4];

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct SourcePose {
    pub id: String,
    pub matrix: Matrix,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct SpatialPose {
    pub revision: u64,
    pub listener: Matrix,
    pub sources: Vec<SourcePose>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Snapshot {
    pub transport: Transport,
    pub markers: Vec<SyncMarker>,
    pub spatial_pose: Option<SpatialPose>,
}

fn valid_markers(markers: &[SyncMarker]) -> bool {
    markers.len() <= 4096
        && markers
            .iter()
            .all(|marker| marker.label.len() <= 1024 && (0.0..1.0).contains(&marker.subframe))
}

fn valid_pose(pose: &SpatialPose) -> bool {
    let finite = |matrix: &Matrix| matrix.iter().flatten().all(|value| value.is_finite());
    pose.sources.len() <= 4096
        && finite(&pose.listener)
        && pose
            .sources
            .iter()
            .all(|source| valid_id(&source.id) && finite(&source.matrix))
}

fn valid_id(id: &str) -> bool {
    !id.is_empty() && id.len() <= 256 && !id.chars().any(char::is_control)
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(tag = "type", content = "payload", rename_all = "snake_case")]
pub enum BridgeMessage {
    Playhead {
        frame: i64,
        subframe: f64,
    },
    Marker {
        frame: i64,
        label: String,
    },
    AudioRole {
        track_id: u64,
        role: String,
    },
    Stem {
        track_id: u64,
        bwf_time_reference: u64,
        path: String,
    },
    Handshake {
        protocol_version: u16,
        session_id: String,
        capabilities: Vec<String>,
        sample_rate: u32,
        buffer_size: u32,
        smpte_origin: [u8; 4],
        fps: Fps,
    },
    TransportSync(Transport),
    MarkerSync {
        markers: Vec<SyncMarker>,
    },
    SpatialPoseSync(SpatialPose),
    SnapshotRequest,
    StateSnapshot(Snapshot),
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Envelope {
    pub version: u16,
    pub message: BridgeMessage,
    #[serde(default)]
    pub seq: u64,
    #[serde(default)]
    pub revision: u64,
    #[serde(default)]
    pub session_id: String,
    #[serde(default)]
    pub project_id: String,
}

impl Envelope {
    fn validate(&self) -> Result<(), BridgeError> {
        if self.version != PROTOCOL_VERSION {
            return Err(BridgeError::UnsupportedVersion(self.version));
        }
        let valid = match &self.message {
            BridgeMessage::Playhead { subframe, .. } => (0.0..1.0).contains(subframe),
            BridgeMessage::Marker { label, .. } => label.len() <= 1024,
            BridgeMessage::AudioRole { role, .. } => role.len() <= 256,
            BridgeMessage::Stem { path, .. } => !path.is_empty() && path.len() <= 4096,
            BridgeMessage::Handshake {
                protocol_version,
                session_id,
                capabilities,
                sample_rate,
                buffer_size,
                smpte_origin,
                fps,
            } => {
                if *protocol_version != PROTOCOL_VERSION {
                    return Err(BridgeError::UnsupportedVersion(*protocol_version));
                }
                valid_id(session_id)
                    && *session_id == self.session_id
                    && capabilities.len() <= 32
                    && capabilities.iter().all(|capability| capability.len() <= 64)
                    && (8_000..=384_000).contains(sample_rate)
                    && (1..=16_384).contains(buffer_size)
                    && fps.valid_origin(*smpte_origin)
            }
            BridgeMessage::TransportSync(transport) => transport.valid(),
            BridgeMessage::MarkerSync { markers } => valid_markers(markers),
            BridgeMessage::SpatialPoseSync(pose) => valid_pose(pose),
            BridgeMessage::SnapshotRequest => true,
            BridgeMessage::StateSnapshot(snapshot) => {
                snapshot.transport.valid()
                    && valid_markers(&snapshot.markers)
                    && snapshot.spatial_pose.as_ref().is_none_or(valid_pose)
            }
        };
        if valid {
            Ok(())
        } else {
            Err(BridgeError::InvalidMessage)
        }
    }
}

/// A gate belongs to one authenticated connection. Reconnect with a fresh gate and snapshot.
#[derive(Debug)]
pub struct SessionGate {
    project: String,
    local_session: String,
    local_can_write: bool,
    peer: Option<(String, u64, u64)>,
    peer_is_writer: bool,
}

impl SessionGate {
    pub fn new(
        project: String,
        local_session: String,
        local_can_write: bool,
    ) -> Result<Self, BridgeError> {
        if !valid_id(&project) || !valid_id(&local_session) {
            return Err(BridgeError::WrongSession);
        }
        Ok(Self {
            project,
            local_session,
            local_can_write,
            peer: None,
            peer_is_writer: false,
        })
    }

    pub fn accept(&mut self, envelope: &Envelope) -> Result<(), BridgeError> {
        envelope.validate()?;
        if envelope.project_id != self.project
            || !valid_id(&envelope.session_id)
            || envelope.session_id == self.local_session
        {
            return Err(BridgeError::WrongSession);
        }
        if let Some((session, seq, revision)) = &self.peer {
            if envelope.session_id != *session {
                return Err(BridgeError::WrongSession);
            }
            if envelope.seq <= *seq || envelope.revision < *revision {
                return Err(BridgeError::StaleMessage);
            }
        } else if !matches!(envelope.message, BridgeMessage::Handshake { .. }) {
            return Err(BridgeError::WrongSession);
        }
        if let BridgeMessage::Handshake { capabilities, .. } = &envelope.message {
            let has = |name: &str| capabilities.iter().any(|capability| capability == name);
            self.peer_is_writer = has("transport.writer")
                || (!has("transport.reader")
                    && has("transport.write")
                    && (!self.local_can_write || envelope.session_id < self.local_session));
        } else if matches!(
            envelope.message,
            BridgeMessage::Playhead { .. }
                | BridgeMessage::Marker { .. }
                | BridgeMessage::TransportSync(_)
                | BridgeMessage::MarkerSync { .. }
                | BridgeMessage::StateSnapshot(_)
        ) && !self.peer_is_writer
        {
            return Err(BridgeError::WrongWriter);
        }
        self.peer = Some((envelope.session_id.clone(), envelope.seq, envelope.revision));
        Ok(())
    }

    pub fn local_is_writer(&self) -> bool {
        self.peer.is_some() && self.local_can_write && !self.peer_is_writer
    }
}

#[derive(Debug)]
pub enum BridgeError {
    Io(io::Error),
    Codec(serde_json::Error),
    EmptyFrame,
    FrameTooLarge(usize),
    UnsupportedVersion(u16),
    InvalidMessage,
    WrongSession,
    StaleMessage,
    WrongWriter,
    NotReady,
}

impl fmt::Display for BridgeError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Io(error) => write!(formatter, "IPC I/O failed: {error}"),
            Self::Codec(error) => write!(formatter, "IPC message is invalid: {error}"),
            Self::EmptyFrame => formatter.write_str("IPC frame cannot be empty"),
            Self::FrameTooLarge(size) => write!(formatter, "IPC frame size {size} exceeds limit"),
            Self::UnsupportedVersion(version) => {
                write!(formatter, "IPC protocol version {version} is not supported")
            }
            Self::InvalidMessage => formatter.write_str("IPC message has invalid fields"),
            Self::WrongSession => formatter.write_str("IPC project or peer session does not match"),
            Self::StaleMessage => formatter.write_str("IPC sequence or revision is stale"),
            Self::WrongWriter => formatter.write_str("IPC peer does not own transport"),
            Self::NotReady => formatter.write_str("IPC handshake has not completed"),
        }
    }
}

impl std::error::Error for BridgeError {}

impl From<io::Error> for BridgeError {
    fn from(error: io::Error) -> Self {
        Self::Io(error)
    }
}

impl From<serde_json::Error> for BridgeError {
    fn from(error: serde_json::Error) -> Self {
        Self::Codec(error)
    }
}

/// Write one length-prefixed JSON message, rejecting unbounded payloads.
pub fn write_message(writer: &mut impl Write, message: &BridgeMessage) -> Result<(), BridgeError> {
    write_envelope(
        writer,
        &Envelope {
            version: PROTOCOL_VERSION,
            message: message.clone(),
            seq: 0,
            revision: 0,
            session_id: String::new(),
            project_id: String::new(),
        },
    )
}

pub fn write_envelope(writer: &mut impl Write, envelope: &Envelope) -> Result<(), BridgeError> {
    envelope.validate()?;
    let payload = serde_json::to_vec(envelope)?;
    if payload.len() > MAX_FRAME_BYTES {
        return Err(BridgeError::FrameTooLarge(payload.len()));
    }
    writer.write_all(&(payload.len() as u32).to_be_bytes())?;
    writer.write_all(&payload)?;
    Ok(())
}

/// Read exactly one bounded length-prefixed message.
pub fn read_message(reader: &mut impl Read) -> Result<BridgeMessage, BridgeError> {
    Ok(read_envelope(reader)?.message)
}

pub fn read_envelope(reader: &mut impl Read) -> Result<Envelope, BridgeError> {
    let mut length_bytes = [0; 4];
    reader.read_exact(&mut length_bytes)?;
    let length = u32::from_be_bytes(length_bytes) as usize;
    if length == 0 {
        return Err(BridgeError::EmptyFrame);
    }
    if length > MAX_FRAME_BYTES {
        return Err(BridgeError::FrameTooLarge(length));
    }
    let mut payload = vec![0; length];
    reader.read_exact(&mut payload)?;
    let envelope: Envelope = serde_json::from_slice(&payload)?;
    envelope.validate()?;
    Ok(envelope)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    #[test]
    fn message_round_trip_uses_bounded_framing() {
        let message = BridgeMessage::Stem {
            track_id: 7,
            bwf_time_reference: 48_000,
            path: "stem.wav".into(),
        };
        let mut frame = Cursor::new(Vec::new());
        write_message(&mut frame, &message).unwrap();
        frame.set_position(0);
        assert_eq!(read_message(&mut frame).unwrap(), message);
    }

    #[test]
    fn oversized_length_is_rejected_before_allocation() {
        let mut bytes = Cursor::new(((MAX_FRAME_BYTES as u32) + 1).to_be_bytes());
        assert!(matches!(
            read_message(&mut bytes),
            Err(BridgeError::FrameTooLarge(_))
        ));
    }

    #[test]
    fn unsupported_protocol_version_is_rejected() {
        let payload =
            br#"{"version":2,"message":{"type":"playhead","payload":{"frame":3,"subframe":0}}}"#;
        let mut frame = Cursor::new(Vec::new());
        frame
            .write_all(&(payload.len() as u32).to_be_bytes())
            .unwrap();
        frame.write_all(payload).unwrap();
        frame.set_position(0);
        assert!(matches!(
            read_message(&mut frame),
            Err(BridgeError::UnsupportedVersion(2))
        ));
    }

    #[test]
    fn dori_handshake_elects_writer_and_rejects_replays() {
        let payload = br#"{"version":1,"session_id":"dori.123","project_id":"Demo","seq":1,"revision":10,"message":{"type":"handshake","payload":{"protocol_version":1,"session_id":"dori.123","capabilities":["transport.write","transport.sync_v1"],"sample_rate":48000,"buffer_size":256,"smpte_origin":[1,0,0,0],"fps":{"numerator":30000,"denominator":1001,"drop_frame":true}}}}"#;
        let mut wire = (payload.len() as u32).to_be_bytes().to_vec();
        wire.extend_from_slice(payload);
        let hello = read_envelope(&mut wire.as_slice()).unwrap();
        let mut gate = SessionGate::new("Demo".into(), "alloy.123".into(), true).unwrap();
        gate.accept(&hello).unwrap();
        assert!(gate.local_is_writer());
        assert!(matches!(
            gate.accept(&hello),
            Err(BridgeError::StaleMessage)
        ));
        let mut update = hello;
        update.seq = 2;
        update.message = BridgeMessage::Playhead {
            frame: 4,
            subframe: 0.25,
        };
        assert!(matches!(
            gate.accept(&update),
            Err(BridgeError::WrongWriter)
        ));
        update.session_id = "new-session".into();
        assert!(matches!(
            gate.accept(&update),
            Err(BridgeError::WrongSession)
        ));
    }
}
