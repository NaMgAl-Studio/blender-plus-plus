use crate::{EditError, Time};
use serde::Deserialize;
use std::fmt::Write;

pub const MAX_CAPTION_BYTES: usize = 2 * 1024 * 1024;

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Caption {
    pub start: Time,
    pub end: Time,
    pub text: String,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum CaptionFormat {
    SubRip,
    WebVtt,
}

pub fn write_captions(mut cues: Vec<Caption>, format: CaptionFormat) -> Result<String, EditError> {
    let invalid = EditError::InvalidCaption;
    if cues.is_empty() || cues.len() > 4096 {
        return Err(invalid("select between one and 4096 nonempty cues"));
    }
    cues.sort_by_key(|cue| (cue.start, cue.end));
    let webvtt = format == CaptionFormat::WebVtt;
    let separator = if webvtt { '.' } else { ',' };
    let stamp = |ms: i64| {
        format!(
            "{:02}:{:02}:{:02}{separator}{:03}",
            ms / 3_600_000,
            ms / 60_000 % 60,
            ms / 1000 % 60,
            ms % 1000,
        )
    };
    let mut result = if webvtt {
        "WEBVTT\n\n".into()
    } else {
        String::new()
    };
    for (index, cue) in cues.iter().enumerate() {
        let (start, end) = (cue.start.rounded_millis(), cue.end.rounded_millis());
        if cue.start < Time::ZERO || end <= start || end >= 360_000_000 {
            return Err(invalid(
                "cue must have a positive millisecond range within 100 hours",
            ));
        }
        if cue.text.len() > 4096
            || cue
                .text
                .chars()
                .any(|c| c.is_control() && !matches!(c, '\r' | '\n' | '\t'))
        {
            return Err(invalid("invalid or oversized cue text"));
        }
        let text = cue.text.replace("\r\n", "\n").replace('\r', "\n");
        if text.trim().is_empty() {
            return Err(invalid("a cue has no text"));
        }
        if !webvtt {
            writeln!(result, "{}", index + 1).expect("writing to a string");
        }
        writeln!(result, "{} --> {}", stamp(start), stamp(end)).expect("writing to a string");
        for line in text.lines().filter(|line| !line.trim().is_empty()) {
            for c in line.chars() {
                match c {
                    '&' if webvtt => result.push_str("&amp;"),
                    '<' if webvtt => result.push_str("&lt;"),
                    '>' if webvtt => result.push_str("&gt;"),
                    _ => result.push(c),
                }
            }
            result.push('\n');
        }
        result.push('\n');
        if result.len() > MAX_CAPTION_BYTES {
            return Err(invalid("subtitle file exceeds 2 MiB"));
        }
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn orders_cues_and_rounds_ntsc_ranges_without_starting_a_new_block_in_the_text() {
        let at = |frame: i64| Time::new(frame * 1001, 30_000).unwrap();
        let cues = vec![
            Caption {
                start: at(30),
                end: at(60),
                text: "Second".into(),
            },
            Caption {
                start: at(1),
                end: at(30),
                text: "A & B\r\n\r\n<text> -->".into(),
            },
        ];
        assert_eq!(
            write_captions(cues.clone(), CaptionFormat::WebVtt).unwrap(),
            "WEBVTT\n\n00:00:00.033 --> 00:00:01.001\nA &amp; B\n&lt;text&gt; --&gt;\n\n00:00:01.001 --> 00:00:02.002\nSecond\n\n"
        );
        assert!(
            write_captions(cues, CaptionFormat::SubRip)
                .unwrap()
                .starts_with("1\n00:00:00,033 --> 00:00:01,001\nA & B\n")
        );
    }

    #[test]
    fn rejects_cue_that_collapses_to_zero_milliseconds() {
        let cue = Caption {
            start: Time::ZERO,
            end: Time::new(1, 10_000).unwrap(),
            text: "Cue".into(),
        };
        assert!(matches!(
            write_captions(vec![cue], CaptionFormat::SubRip),
            Err(EditError::InvalidCaption(_))
        ));
    }
}
