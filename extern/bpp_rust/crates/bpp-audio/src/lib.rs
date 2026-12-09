//! Audio role interchange and fixed-storage DSP for Blender-owned sound readers.

mod sdk;
pub use sdk::SteamAudioLibrary;

pub const TAPS: usize = 512;
pub const IMPULSE_SIZE: usize = 2 * TAPS;
pub const TRANSITION: usize = 128;

/// FCPXML role tokens are independent of display labels and the speaker's spatial mode.
pub fn valid_role(label: &str) -> bool {
    let (root, child) = label
        .split_once('.')
        .map_or((label, None), |(root, child)| (root, Some(child)));
    matches!(root, "dialogue" | "foley" | "sfx" | "score" | "ambience")
        && child.is_none_or(|child| {
            !child.is_empty()
                && child.len() <= 63
                && child
                    .bytes()
                    .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'_' | b'-'))
        })
}

/// Apply a planar stereo impulse response to mono audio with causal, fixed-length history.
/// `fade` is the number of samples left in a transition from `old` to `current`.
pub fn convolve(
    history: &mut [f32; IMPULSE_SIZE],
    cursor: &mut usize,
    old: &[f32; IMPULSE_SIZE],
    current: &[f32; IMPULSE_SIZE],
    fade: &mut usize,
    input: &[f32],
    interleaved: &mut [f32],
) {
    for (&sample, pair) in input.iter().zip(interleaved.as_chunks_mut::<2>().0) {
        *cursor = cursor.wrapping_sub(1) & (TAPS - 1);
        let sample = if sample.is_finite() { sample } else { 0.0 };
        history[*cursor] = sample;
        history[*cursor + TAPS] = sample;
        let window = &history[*cursor..*cursor + TAPS];
        let blend = *fade as f32 / TRANSITION as f32;
        for (channel, dst) in pair.iter_mut().enumerate() {
            let start = channel * TAPS;
            let dot = |taps: &[f32; IMPULSE_SIZE]| {
                window
                    .iter()
                    .zip(&taps[start..start + TAPS])
                    .map(|(&s, &h)| s * h)
                    .sum::<f32>()
            };
            let wet = dot(current);
            *dst = if *fade == 0 {
                wet
            } else {
                wet * (1.0 - blend) + dot(old) * blend
            };
        }
        *fade = fade.saturating_sub(1);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stereo_delay_and_gain_survive_split_buffers_and_wrap() {
        let mut taps = [0.0; IMPULSE_SIZE];
        taps[0] = 0.75;
        taps[TAPS + 2] = -0.5;
        let mut state = [0.0; IMPULSE_SIZE];
        let mut cursor = 1;
        let mut output = [3.0; 8];
        let mut fade = 0;
        convolve(
            &mut state,
            &mut cursor,
            &taps,
            &taps,
            &mut fade,
            &[1.0],
            &mut output[..2],
        );
        convolve(
            &mut state,
            &mut cursor,
            &taps,
            &taps,
            &mut fade,
            &[f32::NAN, 0.0, 0.0],
            &mut output[2..],
        );
        assert_eq!(output, [0.75, 0.0, 0.0, 0.0, 0.0, -0.5, 0.0, 0.0]);
    }

    #[test]
    fn filter_transition_preserves_timeline_and_is_chunk_independent() {
        let mut old = [0.0; IMPULSE_SIZE];
        let mut current = [0.0; IMPULSE_SIZE];
        old[0] = 1.0;
        current[TAPS] = 1.0;
        let mut fade = TRANSITION;
        let mut output = [0.0; (TRANSITION + 1) * 2];
        let mut cursor = 0;
        let mut state = [0.0; IMPULSE_SIZE];
        convolve(
            &mut state,
            &mut cursor,
            &old,
            &current,
            &mut fade,
            &[1.0; 64],
            &mut output[..128],
        );
        convolve(
            &mut state,
            &mut cursor,
            &old,
            &current,
            &mut fade,
            &[1.0; 65],
            &mut output[128..],
        );
        assert_eq!(&output[..2], &[1.0, 0.0]);
        assert_eq!(&output[128..130], &[0.5, 0.5]);
        assert_eq!(&output[TRANSITION * 2..], &[0.0, 1.0]);
    }

    #[test]
    fn role_labels_are_bounded_stable_interchange_tokens() {
        assert!(valid_role("dialogue.Boom_1"));
        for invalid in [
            "unassigned",
            "dialogue.",
            "score.cue.1",
            "foley../file",
            "ambience\n",
        ] {
            assert!(!valid_role(invalid), "{invalid}");
        }
    }
}
