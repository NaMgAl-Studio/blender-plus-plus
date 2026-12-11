use crate::{FontError, VerifiedFont, scripts_for};
use ab_glyph_rasterizer::{Point, Rasterizer, point};
use harfrust::{Buffer, Direction, Feature, Font, ShapeOptions, ShaperFont, Tag, shape};
use std::sync::Arc;
use ttf_parser::{Face, GlyphId, OutlineBuilder};
use unicode_bidi::BidiInfo;
use unicode_script::{Script, UnicodeScript};

pub const SPECIMEN_SIZE: [usize; 2] = [304, 64];

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Features {
    pub liga: bool,
    pub kern: bool,
    pub smcp: bool,
    pub tnum: bool,
}

impl Default for Features {
    fn default() -> Self {
        Self {
            liga: true,
            kern: true,
            smcp: false,
            tnum: false,
        }
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Axis {
    pub tag: String,
    pub min: f32,
    pub default: f32,
    pub max: f32,
    pub value: f32,
}

#[derive(Debug)]
pub struct Specimen {
    pub alpha: Vec<u8>,
    pub axes: Vec<Axis>,
    pub missing_glyphs: bool,
}

fn default_sample(face: &Face<'_>, scripts: &[String]) -> String {
    let read = |text: &str| text.chars().all(|c| face.glyph_index(c).is_some());
    for (tag, text) in [
        ("Latn", "Office 0123"),
        (
            "Grek",
            "\u{0391}\u{03bb}\u{03c6}\u{03ac}\u{03b2}\u{03b7}\u{03c4}\u{03bf}",
        ),
        (
            "Cyrl",
            "\u{0410}\u{043b}\u{0444}\u{0430}\u{0432}\u{0438}\u{0442}",
        ),
        (
            "Arab",
            "\u{0627}\u{0644}\u{0639}\u{0631}\u{0628}\u{064a}\u{0629}",
        ),
        (
            "Deva",
            "\u{0926}\u{0947}\u{0935}\u{0928}\u{093e}\u{0917}\u{0930}\u{0940}",
        ),
        ("Jpan", "\u{3072}\u{3089}\u{304c}\u{306a}"),
        ("Hans", "\u{7b80}\u{4f53}\u{4e2d}\u{6587}"),
        ("Kore", "\u{d55c}\u{ae00}"),
        ("Hang", "\u{d55c}\u{ae00}"),
        ("Zsym", "\u{2192} \u{25a1} \u{25cb}"),
    ] {
        if scripts.iter().any(|script| script == tag) && read(text) {
            return text.into();
        }
    }
    let symbols = scripts.iter().any(|tag| tag == "Zsym");
    let scripts: Vec<_> = scripts.iter().filter_map(|tag| scripts_for(tag)).collect();
    let mut sample = String::new();
    if let Some(cmap) = face.tables().cmap {
        for table in cmap
            .subtables
            .into_iter()
            .filter(|table| table.is_unicode())
        {
            table.codepoints(|cp| {
                if sample.len() < 28
                    && let Some(ch) = char::from_u32(cp)
                    && scripts
                        .iter()
                        .any(|group| group.contains(&Some(ch.script())))
                    && (ch.is_alphabetic()
                        || (symbols && !ch.is_ascii() && !ch.is_control() && !ch.is_whitespace()))
                    && face.glyph_index(ch).is_some()
                    && !sample.contains(ch)
                {
                    sample.push(ch);
                }
            });
            if sample.len() >= 28 {
                break;
            }
        }
    }
    sample
}

fn script_runs(run: &str) -> Vec<&str> {
    let (mut start, mut previous) = (0, None);
    let mut result = Vec::new();
    for (i, c) in run.char_indices() {
        let script = c.script();
        if !matches!(script, Script::Common | Script::Inherited | Script::Unknown) {
            if previous.is_some_and(|p| p != script) {
                result.push(&run[start..i]);
                start = i;
            }
            previous = Some(script);
        }
    }
    result.push(&run[start..]);
    result
}

struct Outline<'a> {
    canvas: &'a mut Rasterizer,
    origin: [f32; 2],
    scale: f32,
    start: Point,
    current: Point,
}

impl Outline<'_> {
    fn point(&self, x: f32, y: f32) -> Point {
        point(
            (self.origin[0] + x * self.scale).clamp(1.0, (SPECIMEN_SIZE[0] - 2) as f32),
            (self.origin[1] - y * self.scale).clamp(1.0, (SPECIMEN_SIZE[1] - 2) as f32),
        )
    }
}

impl OutlineBuilder for Outline<'_> {
    fn move_to(&mut self, x: f32, y: f32) {
        self.current = self.point(x, y);
        self.start = self.current;
    }

    fn line_to(&mut self, x: f32, y: f32) {
        let p = self.point(x, y);
        self.canvas.draw_line(self.current, p);
        self.current = p;
    }

    fn quad_to(&mut self, x1: f32, y1: f32, x: f32, y: f32) {
        let p = self.point(x, y);
        self.canvas.draw_quad(self.current, self.point(x1, y1), p);
        self.current = p;
    }

    fn curve_to(&mut self, x1: f32, y1: f32, x2: f32, y2: f32, x: f32, y: f32) {
        let p = self.point(x, y);
        self.canvas
            .draw_cubic(self.current, self.point(x1, y1), self.point(x2, y2), p);
        self.current = p;
    }

    fn close(&mut self) {
        self.canvas.draw_line(self.current, self.start);
    }
}

/// Shape a single preview line without font fallback. Variation coordinates affect both
/// shaping (including advances) and outlines, and never change the verified font bytes.
pub fn render_specimen(
    verified: VerifiedFont<'_>,
    text: &str,
    features: Features,
    variations: &[(String, f32)],
) -> Result<Specimen, FontError> {
    let err = FontError::Specimen;
    if text.chars().count() > 96 || text.chars().any(char::is_control) || variations.len() > 32 {
        return Err(err(
            "expected a single line of up to 96 characters and no more than 32 axes",
        ));
    }
    let bytes = Arc::new(verified.bytes);
    let mut parser = Face::parse(&bytes, 0).map_err(|_| err("could not open outlines"))?;
    let shared: Arc<dyn AsRef<[u8]> + Send + Sync> = bytes.clone();
    let font = Font::new(shared, 0).ok_or(err("could not open shaping tables"))?;
    let mut axes = Vec::new();
    let mut location = Vec::new();
    for axis in parser.variation_axes().into_iter().take(32) {
        let tag = axis.tag.to_bytes();
        let Ok(name) = str::from_utf8(&tag) else {
            continue;
        };
        let value = variations
            .iter()
            .find_map(|(key, val)| (key == name).then_some(*val))
            .unwrap_or(axis.def_value);
        if !value.is_finite()
            || value < axis.min_value
            || value > axis.max_value
            || parser.set_variation(axis.tag, value).is_none()
        {
            return Err(err("invalid variable axis coordinate"));
        }
        location.push((Tag::new(&tag), value));
        axes.push(Axis {
            tag: name.into(),
            min: axis.min_value,
            default: axis.def_value,
            max: axis.max_value,
            value,
        });
    }
    let font = font.instance_builder().variations(location).build();
    let shaper = ShaperFont::new(&font);
    let features = [
        (*b"liga", features.liga),
        (*b"kern", features.kern),
        (*b"smcp", features.smcp),
        (*b"tnum", features.tnum),
    ]
    .map(|(tag, enabled)| Feature::new(Tag::new(&tag), u32::from(enabled), ..));
    let sample = text
        .trim()
        .is_empty()
        .then(|| default_sample(&parser, &verified.face.scripts));
    let text = sample.as_deref().unwrap_or(text);
    if text.is_empty() {
        return Err(err("enter sample text for this face"));
    }
    let bidi = BidiInfo::new(text, None);
    let mut glyphs = Vec::new();
    let mut pen = 0.0;
    let mut bounds = [0.0f32; 4];
    let mut missing_glyphs = false;
    for paragraph in &bidi.paragraphs {
        let (levels, runs) = bidi.visual_runs(paragraph, paragraph.range.clone());
        for run in runs {
            let rtl = levels[run.start].is_rtl();
            let mut parts = script_runs(&text[run]);
            if rtl {
                parts.reverse();
            }
            for part in parts {
                let mut buffer = Buffer::new();
                buffer.push_str(part);
                buffer.set_direction(if rtl {
                    Direction::RightToLeft
                } else {
                    Direction::LeftToRight
                });
                buffer.guess_segment_properties();
                shape(
                    &shaper,
                    &mut buffer,
                    ShapeOptions::new().features(&features),
                )
                .map_err(|_| err("could not shape this sample"))?;
                for (info, pos) in buffer.glyph_infos().iter().zip(buffer.glyph_positions()) {
                    if glyphs.len() >= 512 {
                        return Err(err("sample expands to too many glyphs"));
                    }
                    let glyph =
                        GlyphId(u16::try_from(info.glyph_id).map_err(|_| err("invalid glyph"))?);
                    missing_glyphs |= glyph.0 == 0;
                    let [x, y] = [pen + pos.x_offset as f32, pos.y_offset as f32];
                    if let Some(b) = parser.glyph_bounding_box(glyph) {
                        bounds[0] = bounds[0].min(x + f32::from(b.x_min));
                        bounds[1] = bounds[1].min(y + f32::from(b.y_min));
                        bounds[2] = bounds[2].max(x + f32::from(b.x_max));
                        bounds[3] = bounds[3].max(y + f32::from(b.y_max));
                        glyphs.push((glyph, [x, y]));
                    }
                    pen += pos.x_advance as f32;
                }
            }
        }
    }
    let [width, height] = SPECIMEN_SIZE;
    let scale = (46.0 / f32::from(parser.units_per_em()))
        .min((width - 12) as f32 / (bounds[2] - bounds[0]).max(1.0))
        .min((height - 8) as f32 / (bounds[3] - bounds[1]).max(1.0));
    let baseline = (height as f32 + (bounds[1] + bounds[3]) * scale) * 0.5;
    let mut canvas = Rasterizer::new(width, height);
    for (glyph, [x, y]) in glyphs {
        let mut outline = Outline {
            canvas: &mut canvas,
            origin: [6.0 + (x - bounds[0]) * scale, baseline - y * scale],
            scale,
            start: point(0.0, 0.0),
            current: point(0.0, 0.0),
        };
        parser.outline_glyph(glyph, &mut outline);
    }
    let mut alpha = vec![0; width * height];
    canvas
        .for_each_pixel(|i, coverage| alpha[i] = (255.0 * coverage.clamp(0.0, 1.0)).round() as u8);
    Ok(Specimen {
        alpha,
        axes,
        missing_glyphs,
    })
}
