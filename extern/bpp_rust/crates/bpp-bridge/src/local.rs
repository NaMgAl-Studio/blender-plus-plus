use std::fs::{self, File};
use std::io::{self, IoSlice, IoSliceMut, Write};
use std::mem::MaybeUninit;
use std::os::fd::AsFd;
use std::os::unix::fs::{FileExt, FileTypeExt, MetadataExt};
use std::os::unix::net::UnixStream;
use std::path::Path;

mod worker;
pub use worker::{Client, PeerEvent};

use rustix::fs::{MemfdFlags, SealFlags, fcntl_add_seals, fcntl_get_seals, memfd_create};
use rustix::net::{
    AddressFamily, RecvAncillaryBuffer, RecvAncillaryMessage, RecvFlags, SendAncillaryBuffer,
    SendAncillaryMessage, SendFlags, SocketAddrUnix, SocketFlags, SocketType, recvmsg, sendmsg,
    socket_with, sockopt,
};

pub const DOURI_SOCKET: &str = "/tmp/douri_blender.sock";
const MAX_SHARED_BYTES: usize = 16 * 1024 * 1024;
const SHARED_TAG: u8 = 0x41;
const SEALS: SealFlags = SealFlags::SEAL
    .union(SealFlags::SHRINK)
    .union(SealFlags::GROW)
    .union(SealFlags::WRITE);

fn check_peer(stream: &UnixStream) -> io::Result<()> {
    let cred = sockopt::socket_peercred(stream)?;
    if cred.uid != rustix::process::geteuid() {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            "unexpected socket peer UID",
        ));
    }
    Ok(())
}

/// Connect to a user-only socket without waiting on a full listen backlog.
pub fn connect(path: &Path) -> io::Result<UnixStream> {
    let metadata = fs::symlink_metadata(path)?;
    if !metadata.file_type().is_socket()
        || metadata.uid() != rustix::process::geteuid().as_raw()
        || metadata.mode() & 0o077 != 0
    {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            "expected a private user-owned socket",
        ));
    }
    let socket = socket_with(
        AddressFamily::UNIX,
        SocketType::STREAM,
        SocketFlags::NONBLOCK | SocketFlags::CLOEXEC,
        None,
    )?;
    rustix::net::connect(&socket, &SocketAddrUnix::new(path)?)?;
    let stream = UnixStream::from(socket);
    check_peer(&stream)?;
    Ok(stream)
}

/// An immutable shared-memory snapshot. Descriptor transfer is a separate, opt-in channel;
/// descriptor bytes are not mixed with Dori's existing JSON framing.
#[derive(Debug)]
pub struct SharedPayload {
    file: File,
    size: usize,
}

impl SharedPayload {
    pub fn new(data: &[u8]) -> io::Result<Self> {
        if data.is_empty() || data.len() > MAX_SHARED_BYTES {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "invalid shared payload size",
            ));
        }
        let mut file = File::from(memfd_create(
            c"alloy-snapshot",
            MemfdFlags::CLOEXEC | MemfdFlags::ALLOW_SEALING,
        )?);
        file.write_all(data)?;
        fcntl_add_seals(&file, SEALS)?;
        Ok(Self {
            file,
            size: data.len(),
        })
    }

    pub fn send(&self, stream: &UnixStream) -> io::Result<()> {
        check_peer(stream)?;
        let mut space = [MaybeUninit::uninit(); rustix::cmsg_space!(ScmRights(1))];
        let descriptors = [self.file.as_fd()];
        let mut control = SendAncillaryBuffer::new(&mut space);
        if !control.push(SendAncillaryMessage::ScmRights(&descriptors)) {
            return Err(io::Error::other(
                "could not attach shared payload descriptor",
            ));
        }
        if sendmsg(
            stream,
            &[IoSlice::new(&[SHARED_TAG])],
            &mut control,
            SendFlags::NOSIGNAL,
        )? != 1
        {
            return Err(io::Error::new(
                io::ErrorKind::WriteZero,
                "shared descriptor was not sent",
            ));
        }
        Ok(())
    }

    pub fn receive(stream: &UnixStream) -> io::Result<Self> {
        check_peer(stream)?;
        let mut space = [MaybeUninit::uninit(); rustix::cmsg_space!(ScmRights(2))];
        let mut control = RecvAncillaryBuffer::new(&mut space);
        let mut tag = [0];
        let response = recvmsg(
            stream,
            &mut [IoSliceMut::new(&mut tag)],
            &mut control,
            RecvFlags::CMSG_CLOEXEC,
        )?;
        let mut descriptors = control
            .drain()
            .flat_map(|item| match item {
                RecvAncillaryMessage::ScmRights(fds) => Some(fds),
                _ => None,
            })
            .flatten();
        let descriptor = descriptors.next();
        let invalid = || {
            io::Error::new(
                io::ErrorKind::InvalidData,
                "invalid shared payload descriptor",
            )
        };
        if response.bytes != 1
            || tag != [SHARED_TAG]
            || response.flags.contains(rustix::net::ReturnFlags::CTRUNC)
            || descriptors.next().is_some()
        {
            return Err(invalid());
        }
        let file = File::from(descriptor.ok_or_else(invalid)?);
        if !fcntl_get_seals(&file)?.contains(SEALS) {
            return Err(invalid());
        }
        let size = usize::try_from(file.metadata()?.len()).map_err(|_| invalid())?;
        if !(1..=MAX_SHARED_BYTES).contains(&size) {
            return Err(invalid());
        }
        Ok(Self { file, size })
    }

    pub fn read(&self) -> io::Result<Vec<u8>> {
        let mut data = vec![0; self.size];
        self.file.read_exact_at(&mut data, 0)?;
        Ok(data)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shares_a_sealed_snapshot_without_sending_the_payload_over_the_socket() {
        let (a, b) = UnixStream::pair().unwrap();
        let input = SharedPayload::new(b"linear pixel snapshot").unwrap();
        input.send(&a).unwrap();
        let output = SharedPayload::receive(&b).unwrap();
        assert_eq!(output.read().unwrap(), b"linear pixel snapshot");
        assert!(output.file.write_at(b"x", 0).is_err());
    }
}
