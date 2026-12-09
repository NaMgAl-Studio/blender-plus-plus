use std::io::{self, Read, Seek, SeekFrom};
use std::path::{Component, Path, PathBuf};

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct BroadcastWave {
    pub time_reference: u64,
    pub sample_rate: u32,
}

fn invalid(message: &'static str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message)
}

/// Inspect RIFF/WAVE metadata without allocating or reading the audio payload.
pub fn read_bwf(file: &mut (impl Read + Seek)) -> io::Result<BroadcastWave> {
    let available = file.seek(SeekFrom::End(0))?;
    file.rewind()?;
    let mut riff = [0; 12];
    file.read_exact(&mut riff)?;
    if &riff[..4] != b"RIFF" || &riff[8..12] != b"WAVE" {
        return Err(invalid("expected a RIFF/WAVE stem"));
    }
    let end = 8 + u64::from(u32::from_le_bytes([riff[4], riff[5], riff[6], riff[7]]));
    if !(12..=available).contains(&end) {
        return Err(invalid("invalid RIFF length"));
    }
    let mut position = 12;
    let mut format = None;
    let mut timestamp = None;
    let mut has_audio = false;
    for _ in 0..4096 {
        if position == end {
            if let (Some(sample_rate), Some(time_reference), true) = (format, timestamp, has_audio)
            {
                return Ok(BroadcastWave {
                    time_reference,
                    sample_rate,
                });
            }
            return Err(invalid("missing BWF format, audio or bext timestamp"));
        }
        if end - position < 8 {
            return Err(invalid("truncated RIFF chunk header"));
        }
        file.seek(SeekFrom::Start(position))?;
        let mut chunk = [0; 8];
        file.read_exact(&mut chunk)?;
        let size = u64::from(u32::from_le_bytes([chunk[4], chunk[5], chunk[6], chunk[7]]));
        position += 8 + size + (size & 1);
        if position > end {
            return Err(invalid("RIFF chunk extends past end of file"));
        }
        match &chunk[..4] {
            b"fmt " if size >= 16 && format.is_none() => {
                let mut f = [0; 16];
                file.read_exact(&mut f)?;
                let rate = u32::from_le_bytes([f[4], f[5], f[6], f[7]]);
                if !(8_000..=384_000).contains(&rate) || u16::from_le_bytes([f[2], f[3]]) == 0 {
                    return Err(invalid("invalid WAVE rate or channel count"));
                }
                format = Some(rate);
            }
            b"bext" if size >= 346 && timestamp.is_none() => {
                file.seek(SeekFrom::Current(338))?;
                let mut bytes = [0; 8];
                file.read_exact(&mut bytes)?;
                timestamp = Some(u64::from_le_bytes(bytes));
            }
            b"fmt " | b"bext" => return Err(invalid("invalid or duplicate WAVE metadata")),
            b"data" if size != 0 => has_audio = true,
            _ => (),
        }
    }
    Err(invalid("too many RIFF chunks"))
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct StemPlacement {
    pub frame: i64,
    pub delay_seconds: f64,
}

/// Return the preceding frame and a nonnegative subframe delay. Drop-frame affects labels only.
pub fn place_stem(
    stem: BroadcastWave,
    origin_samples: u64,
    start_frame: i64,
    fps_num: u32,
    fps_den: u32,
) -> io::Result<StemPlacement> {
    if !(8_000..=384_000).contains(&stem.sample_rate) || fps_num == 0 || fps_den == 0 {
        return Err(invalid("invalid stem or scene rate"));
    }
    let samples = i128::from(stem.time_reference) - i128::from(origin_samples);
    let numerator = samples * i128::from(fps_num);
    let divisor = i128::from(stem.sample_rate) * i128::from(fps_den);
    let frame = i64::try_from(i128::from(start_frame) + numerator.div_euclid(divisor))
        .map_err(|_| invalid("stem frame is out of range"))?;
    let delay_seconds =
        numerator.rem_euclid(divisor) as f64 / (f64::from(stem.sample_rate) * f64::from(fps_num));
    Ok(StemPlacement {
        frame,
        delay_seconds,
    })
}

/// Resolve an existing media file beneath the chosen interchange directory.
pub fn resolve_media(root: &Path, relative: &Path) -> io::Result<PathBuf> {
    if relative.as_os_str().is_empty()
        || relative
            .components()
            .any(|part| !matches!(part, Component::Normal(_)))
    {
        return Err(invalid("expected a relative media path"));
    }
    let root = root.canonicalize()?;
    let path = root.join(relative).canonicalize()?;
    if !path.starts_with(&root) || !path.is_file() {
        return Err(invalid("media is not a file within the interchange root"));
    }
    Ok(path)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    #[test]
    fn parses_bwf_with_padding_and_64_bit_timestamp() {
        let mut file = b"RIFF\0\0\0\0WAVE".to_vec();
        file.extend_from_slice(b"JUNK\x01\0\0\0x\0");
        file.extend_from_slice(b"fmt \x10\0\0\0\x01\0\x01\0\x80\xbb\0\0\0\x77\x01\0\x02\0\x10\0");
        file.extend_from_slice(b"bext\x5a\x01\0\0");
        file.extend([0; 338]);
        let time_reference = u64::from(u32::MAX) + 42;
        file.extend(time_reference.to_le_bytes());
        file.extend_from_slice(b"data\x02\0\0\0\0\0");
        let riff_size = (file.len() - 8) as u32;
        file[4..8].copy_from_slice(&riff_size.to_le_bytes());
        assert_eq!(
            read_bwf(&mut Cursor::new(&file)).unwrap(),
            BroadcastWave {
                time_reference,
                sample_rate: 48_000
            },
        );
        assert!(read_bwf(&mut Cursor::new(&file[..file.len() - 1])).is_err());
    }

    #[test]
    fn exact_fractional_rates_and_negative_placement() {
        let stem = BroadcastWave {
            sample_rate: 48_000,
            time_reference: 47_999,
        };
        let early = place_stem(stem, 48_000, 101, 24_000, 1_001).unwrap();
        assert_eq!(early.frame, 100);
        assert!((early.delay_seconds - (1001.0 / 24000.0 - 1.0 / 48000.0)).abs() < 1e-12);
        let cut = BroadcastWave {
            time_reference: 48_000 + 16_016,
            ..stem
        };
        let placed = place_stem(cut, 48_000, 101, 30_000, 1_001).unwrap();
        assert_eq!(
            placed,
            StemPlacement {
                frame: 111,
                delay_seconds: 0.0
            }
        );
        assert!(place_stem(cut, 0, 1, 0, 1).is_err());
    }

    #[test]
    fn media_resolution_rejects_parent_paths_and_escaping_symlinks() {
        let project = tempfile::tempdir().unwrap();
        let root = project.path().join("media");
        std::fs::create_dir(&root).unwrap();
        std::fs::write(root.join("stem.wav"), b"stem").unwrap();
        std::fs::write(project.path().join("outside.wav"), b"outside").unwrap();
        assert_eq!(
            resolve_media(&root, Path::new("stem.wav")).unwrap(),
            root.canonicalize().unwrap().join("stem.wav")
        );
        assert!(resolve_media(&root, Path::new("../outside.wav")).is_err());
        #[cfg(unix)]
        {
            std::os::unix::fs::symlink(project.path().join("outside.wav"), root.join("link.wav"))
                .unwrap();
            assert!(resolve_media(&root, Path::new("link.wav")).is_err());
        }
    }
}
