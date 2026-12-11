//! BS.1770 integrated loudness and Annex 2 true peak for a native 48 kHz mono/stereo mix.

use crate::EditError;

pub const METER_RATE: usize = 48_000;
pub const MAX_METER_FRAMES: usize = METER_RATE * 7200;
const HOP: usize = METER_RATE / 10;
const Q: f32 = 1.0 / 8192.0;
// Annex 2 polyphase coefficients, quantized as in the recommendation.
const FIR: [[i16; 12]; 4] = [
    [
        14, 90, -161, 272, -487, 1125, 7964, -838, 390, -218, 122, -68,
    ],
    [
        -239, 240, -424, 730, -1364, 3810, 6388, -1641, 832, -477, 271, -155,
    ],
    [
        -155, 271, -477, 832, -1641, 6388, 3810, -1364, 730, -424, 240, -239,
    ],
    [
        -68, 122, -218, 390, -838, 7964, 1125, -487, 272, -161, 90, 14,
    ],
];

#[derive(Clone, Copy, Debug, Default)]
struct Filter([f64; 2]);

impl Filter {
    fn push(&mut self, input: f64, [b0, b1, b2, a1, a2]: [f64; 5]) -> f64 {
        let out = b0 * input + self.0[0];
        self.0 = [b1 * input - a1 * out + self.0[1], b2 * input - a2 * out];
        out
    }
}

#[derive(Debug, Default)]
struct Channel {
    shelf: Filter,
    high_pass: Filter,
    peak_history: [f32; 24],
    peak_pos: usize,
    peak: f32,
}

impl Channel {
    fn peak_push(&mut self, input: f32) {
        self.peak_pos = if self.peak_pos == 0 {
            11
        } else {
            self.peak_pos - 1
        };
        self.peak_history[self.peak_pos] = input;
        self.peak_history[self.peak_pos + 12] = input;
        let window = &self.peak_history[self.peak_pos..self.peak_pos + 12];
        self.peak = self.peak.max(input.abs());
        for phase in FIR {
            let sample: f32 = phase
                .iter()
                .zip(window)
                .map(|(&c, &x)| f32::from(c) * x)
                .sum();
            self.peak = self.peak.max((sample * Q).abs());
        }
    }

    fn energy(&mut self, input: f32) -> f64 {
        let x = self.shelf.push(
            f64::from(input),
            [
                1.535_124_859_586_97,
                -2.691_696_189_406_38,
                1.198_392_810_852_85,
                -1.690_659_293_182_41,
                0.732_480_774_215_85,
            ],
        );
        self.high_pass
            .push(
                x,
                [1.0, -2.0, 1.0, -1.990_047_454_833_98, 0.990_072_250_366_21],
            )
            .powi(2)
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Loudness {
    pub integrated_lufs: Option<f64>,
    pub true_peak_dbtp: Option<f64>,
}

#[derive(Debug)]
pub struct Meter {
    channels: Vec<Channel>,
    frames: usize,
    energy: [f64; 4],
    blocks: Vec<f64>,
}

fn lufs(energy: f64) -> f64 {
    -0.691 + 10.0 * energy.log10()
}

impl Meter {
    pub fn new(channels: usize) -> Result<Self, EditError> {
        if !(1..=2).contains(&channels) {
            return Err(EditError::InvalidAudio("expected mono or stereo at 48 kHz"));
        }
        Ok(Self {
            channels: (0..channels).map(|_| Channel::default()).collect(),
            frames: 0,
            energy: [0.0; 4],
            blocks: Vec::new(),
        })
    }

    pub fn push(&mut self, samples: &[f32]) -> Result<(), EditError> {
        if !samples.len().is_multiple_of(self.channels.len())
            || samples.iter().any(|x| !x.is_finite())
        {
            return Err(EditError::InvalidAudio("incomplete or non-finite PCM"));
        }
        if samples.len() / self.channels.len() > MAX_METER_FRAMES - self.frames {
            return Err(EditError::InvalidAudio(
                "limit is two hours per measurement",
            ));
        }
        for frame in samples.chunks_exact(self.channels.len()) {
            let hop = self.frames / HOP % 4;
            for (channel, &sample) in self.channels.iter_mut().zip(frame) {
                channel.peak_push(sample);
                self.energy[hop] += channel.energy(sample);
            }
            self.frames += 1;
            if self.frames.is_multiple_of(HOP) {
                if self.frames >= 4 * HOP {
                    let block = self.energy.iter().sum::<f64>() / (4 * HOP) as f64;
                    if lufs(block) >= -70.0 {
                        self.blocks.push(block);
                    }
                }
                self.energy[(hop + 1) % 4] = 0.0;
            }
        }
        Ok(())
    }

    pub fn finish(mut self) -> Loudness {
        for channel in &mut self.channels {
            for _ in 0..11 {
                channel.peak_push(0.0);
            }
        }
        let true_peak = self.channels.iter().map(|c| c.peak).fold(0.0, f32::max);
        let integrated_lufs = (!self.blocks.is_empty()).then(|| {
            let absolute_mean = self.blocks.iter().sum::<f64>() / self.blocks.len() as f64;
            let (energy, count) = self
                .blocks
                .iter()
                .copied()
                .filter(|&energy| energy >= absolute_mean / 10.0)
                .fold((0.0, 0), |(sum, count), value| (sum + value, count + 1));
            lufs(energy / f64::from(count))
        });
        Loudness {
            integrated_lufs,
            true_peak_dbtp: (true_peak > 0.0).then(|| 20.0 * f64::from(true_peak).log10()),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::f64::consts::{FRAC_PI_2, FRAC_PI_4, TAU};

    #[test]
    fn reference_stereo_tone_with_a_quiet_tail() {
        let mut meter = Meter::new(2).unwrap();
        let gain = 10f64.powf(-23.0 / 20.0);
        let pcm: Vec<_> = (0..(METER_RATE * 4))
            .flat_map(|i| {
                let level = if i < METER_RATE * 3 {
                    gain
                } else {
                    gain / 100.0
                };
                let x = ((TAU * 1000.0 * i as f64 / METER_RATE as f64).sin() * level) as f32;
                [x, x]
            })
            .collect();
        for chunk in pcm.chunks(1534) {
            meter.push(chunk).unwrap();
        }
        let result = meter.finish();
        // FFmpeg ebur128 reference for this gated stereo fixture.
        assert!(
            (result.integrated_lufs.unwrap() + 23.223).abs() < 0.1,
            "{result:?}"
        );
        assert!(
            (result.true_peak_dbtp.unwrap() + 22.975).abs() < 0.2,
            "{result:?}"
        );
    }

    #[test]
    fn oversampling_detects_an_intersample_peak_and_does_not_invent_silent_loudness() {
        let mut meter = Meter::new(1).unwrap();
        let samples: Vec<_> = (0..METER_RATE)
            .map(|i| {
                let fade = ((i.min(METER_RATE - 1 - i)) as f32 / 100.0).min(1.0);
                fade * (FRAC_PI_2 * i as f64 + FRAC_PI_4).sin() as f32
            })
            .collect();
        meter.push(&samples).unwrap();
        assert!(meter.finish().true_peak_dbtp.unwrap().abs() < 0.3);
        let mut meter = Meter::new(2).unwrap();
        meter.push(&vec![0.0; METER_RATE]).unwrap();
        let result = meter.finish();
        assert_eq!(result.integrated_lufs, None);
        assert_eq!(result.true_peak_dbtp, None);
    }
}
