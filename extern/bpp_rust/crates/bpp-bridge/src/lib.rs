//! Planned Blender↔Dōri round-trip exports `.fcpxml` plus a timecode-burned proxy; Dōri groups
//! Tracks/Buses by Audio Role, locks the proxy to its Global Video Track with cut markers, and
//! returns SMPTE-timestamped BWF stems for timeline placement. Sync playhead frame/timecode,
//! loop ranges, scene markers, and Steam Audio listener/source transforms over
//! `/tmp/douri_blender.sock`. Keep IPC bounded/versioned and socket I/O off audio callbacks;
//! expose controls only in new studio regions, preserving native Blender UI and license notices.

use serde::{Deserialize, Serialize};
use std::fmt;
use std::io::{self, Read, Write};

pub const PROTOCOL_VERSION: u16 = 1;
pub const MAX_FRAME_BYTES: usize = 1024 * 1024;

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
}

#[derive(Debug)]
pub enum BridgeError {
    Io(io::Error),
    Codec(serde_json::Error),
    EmptyFrame,
    FrameTooLarge(usize),
    UnsupportedVersion(u16),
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
    let payload = serde_json::to_vec(&VersionedMessageRef {
        version: PROTOCOL_VERSION,
        message,
    })?;
    if payload.is_empty() {
        return Err(BridgeError::EmptyFrame);
    }
    if payload.len() > MAX_FRAME_BYTES {
        return Err(BridgeError::FrameTooLarge(payload.len()));
    }
    writer.write_all(&(payload.len() as u32).to_be_bytes())?;
    writer.write_all(&payload)?;
    Ok(())
}

/// Read exactly one bounded length-prefixed message.
pub fn read_message(reader: &mut impl Read) -> Result<BridgeMessage, BridgeError> {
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
    let envelope: VersionedMessage = serde_json::from_slice(&payload)?;
    if envelope.version != PROTOCOL_VERSION {
        return Err(BridgeError::UnsupportedVersion(envelope.version));
    }
    Ok(envelope.message)
}

#[derive(Serialize)]
struct VersionedMessageRef<'a> {
    version: u16,
    message: &'a BridgeMessage,
}

#[derive(Deserialize)]
struct VersionedMessage {
    version: u16,
    message: BridgeMessage,
}

#[cfg(unix)]
pub fn connect_unix(
    path: impl AsRef<std::path::Path>,
) -> io::Result<std::os::unix::net::UnixStream> {
    std::os::unix::net::UnixStream::connect(path)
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
        let payload = serde_json::to_vec(&VersionedMessageRef {
            version: PROTOCOL_VERSION + 1,
            message: &BridgeMessage::Playhead {
                frame: 3,
                subframe: 0.0,
            },
        })
        .unwrap();
        let mut frame = Cursor::new(Vec::new());
        frame
            .write_all(&(payload.len() as u32).to_be_bytes())
            .unwrap();
        frame.write_all(&payload).unwrap();
        frame.set_position(0);
        assert!(matches!(
            read_message(&mut frame),
            Err(BridgeError::UnsupportedVersion(2))
        ));
    }
}
