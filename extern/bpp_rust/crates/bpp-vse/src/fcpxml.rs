use crate::{EditError, MAX_XML_BYTES, Time};
use roxmltree::{Document, Node, ParsingOptions};
use serde::{Deserialize, Serialize};
use std::{collections::BTreeMap, fmt::Write};

const MAX_CLIPS: usize = 512;
const MAX_NOTES: usize = 64;

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Media {
    Audio,
    Image,
    Video,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Clip {
    pub name: String,
    pub url: String,
    pub media: Media,
    pub lane: i32,
    pub offset: Time,
    pub source: Time,
    pub duration: Time,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub role: Option<String>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Marker {
    pub name: String,
    pub time: Time,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Timeline {
    pub name: String,
    pub rate: Time,
    pub origin: Time,
    pub drop_frame: bool,
    pub size: [u32; 2],
    pub clips: Vec<Clip>,
    pub markers: Vec<Marker>,
    pub notes: Vec<String>,
}

#[derive(Debug)]
struct Asset<'a> {
    url: &'a str,
    name: &'a str,
    start: Time,
    length: Option<Time>,
    image: bool,
    picture: bool,
    audio: bool,
}

fn format(detail: impl Into<String>) -> EditError {
    EditError::Format(detail.into())
}

fn attr_time(node: Node<'_, '_>, name: &str, fallback: Time) -> Result<Time, EditError> {
    node.attribute(name).map(str::parse).unwrap_or(Ok(fallback))
}

fn child<'a, 'i>(node: Node<'a, 'i>, tag: &str) -> Option<Node<'a, 'i>> {
    node.children().find(|n| n.has_tag_name(tag))
}

fn required<'a>(node: Node<'a, '_>, key: &str) -> Result<&'a str, EditError> {
    node.attribute(key)
        .filter(|s| !s.is_empty())
        .ok_or_else(|| format(format!("missing {key} on {}", node.tag_name().name())))
}

fn still(url: &str) -> bool {
    url.rsplit_once('.').is_some_and(|(_, ext)| {
        matches!(
            ext.to_ascii_lowercase().as_str(),
            "png" | "jpg" | "jpeg" | "exr" | "bmp" | "tiff" | "tif" | "webp" | "tga"
        )
    })
}

pub fn read_fcpxml(text: &str) -> Result<Timeline, EditError> {
    if text.len() > MAX_XML_BYTES {
        return Err(EditError::Limit("document"));
    }
    // Final Cut writes this declaration without a DTD. Never allow a real DTD or entities.
    let text = text.replacen("<!DOCTYPE fcpxml>", "", 1);
    let doc = Document::parse_with_options(
        &text,
        ParsingOptions {
            nodes_limit: 32_000,
            ..Default::default()
        },
    )
    .map_err(|e| format(e.to_string()))?;
    let root = doc.root_element();
    if !root.has_tag_name("fcpxml")
        || !matches!(root.attribute("version"), Some("1.9" | "1.10" | "1.11"))
    {
        return Err(format("expected FCPXML version 1.9, 1.10 or 1.11"));
    }
    let mut projects = root.descendants().filter(|n| n.has_tag_name("project"));
    let project = projects.next().ok_or_else(|| format("no project"))?;
    if projects.next().is_some() {
        return Err(format("choose a document containing one project"));
    }
    let sequence = child(project, "sequence").ok_or_else(|| format("missing project sequence"))?;
    let resources = child(root, "resources").ok_or_else(|| format("missing resource list"))?;
    let format_id = required(sequence, "format")?;
    let definition = resources
        .children()
        .find(|n| n.has_tag_name("format") && n.attribute("id") == Some(format_id))
        .ok_or_else(|| format("unknown sequence format"))?;
    let rate = required(definition, "frameDuration")?.parse()?;
    let origin = attr_time(sequence, "tcStart", Time::ZERO)?;
    let dimension = |name| {
        definition
            .attribute(name)
            .map(|s| {
                s.parse::<u32>()
                    .map_err(|_| format("invalid sequence dimensions"))
            })
            .unwrap_or(Ok(0))
    };
    let drop_frame = match sequence.attribute("tcFormat") {
        Some("DF") => true,
        None | Some("NDF") => false,
        _ => return Err(format("unknown timecode format")),
    };
    let mut graph = Timeline {
        name: project.attribute("name").unwrap_or("Sequence").into(),
        rate,
        origin,
        drop_frame,
        size: [dimension("width")?, dimension("height")?],
        clips: Vec::new(),
        markers: Vec::new(),
        notes: Vec::new(),
    };
    let mut assets = BTreeMap::new();
    for node in resources.children().filter(|n| n.has_tag_name("asset")) {
        if assets.len() == MAX_CLIPS {
            return Err(EditError::Limit("assets"));
        }
        let id = required(node, "id")?;
        let Some(url) = node
            .children()
            .find(|n| {
                n.has_tag_name("media-rep")
                    && matches!(n.attribute("kind"), Some("original-media") | None)
            })
            .and_then(|n| n.attribute("src"))
            .or_else(|| node.attribute("src"))
        else {
            graph.note(format!("asset '{id}' has no original media"));
            continue;
        };
        let image = still(url);
        let asset = Asset {
            url,
            name: node.attribute("name").unwrap_or(id),
            start: attr_time(node, "start", Time::ZERO)?,
            length: node.attribute("duration").map(str::parse).transpose()?,
            image,
            picture: image || node.attribute("hasVideo") == Some("1"),
            audio: node.attribute("hasAudio") == Some("1"),
        };
        if assets.insert(id, asset).is_some() {
            return Err(format("duplicate asset ID"));
        }
    }
    let spine = child(sequence, "spine").ok_or_else(|| format("missing primary storyline"))?;
    let mut cursor = origin;
    for item in spine.children().filter(Node::is_element) {
        let offset = attr_time(item, "offset", cursor)?;
        let start = offset.checked_sub(origin)?;
        if let Some(length) = visit(&mut graph, &assets, item, start, 0, 0)? {
            cursor = offset.checked_add(length)?;
        }
    }
    graph
        .clips
        .sort_by_key(|clip| (clip.offset, clip.lane, clip.media));
    graph.markers.sort_by_key(|marker| marker.time);
    graph.validate()?;
    Ok(graph)
}

impl Timeline {
    fn note(&mut self, note: String) {
        if self.notes.len() < MAX_NOTES {
            self.notes.push(note);
        } else if self.notes.len() == MAX_NOTES {
            self.notes
                .push("Additional unsupported edits omitted".into());
        }
    }

    fn validate(&self) -> Result<(), EditError> {
        if self.clips.len() > MAX_CLIPS || self.markers.len() > MAX_CLIPS {
            return Err(EditError::Limit("clips or markers"));
        }
        if self.rate < Time::new(1, 240)?
            || self.rate > Time::new(1, 1)?
            || self.size.iter().any(|&side| side > 16_384)
        {
            return Err(format(
                "sequence resolution or frame duration is not supported",
            ));
        }
        if !good_text(&self.name, 256)
            || self
                .markers
                .iter()
                .any(|m| !good_text(&m.name, 256) || m.time < Time::ZERO)
        {
            return Err(format("invalid project name or marker"));
        }
        for clip in &self.clips {
            if !good_text(&clip.name, 256)
                || !good_text(&clip.url, 4096)
                || !clip.url.starts_with("file:")
                || !(-32..=32).contains(&clip.lane)
                || (clip.media == Media::Audio) != (clip.lane < 0)
                || clip.offset < Time::ZERO
                || clip.source < Time::ZERO
                || clip.duration <= Time::ZERO
                || clip
                    .role
                    .as_deref()
                    .is_some_and(|role| clip.media != Media::Audio || !bpp_audio::valid_role(role))
            {
                return Err(format(format!(
                    "invalid edit or local media URL for '{}'",
                    clip.name
                )));
            }
            clip.offset.checked_add(clip.duration)?;
            clip.source.checked_add(clip.duration)?;
        }
        Ok(())
    }
}

fn good_text(text: &str, limit: usize) -> bool {
    !text.is_empty() && text.len() <= limit && !text.chars().any(char::is_control)
}

fn visit<'a>(
    graph: &mut Timeline,
    assets: &BTreeMap<&str, Asset<'a>>,
    node: Node<'a, '_>,
    offset: Time,
    parent_lane: i32,
    depth: usize,
) -> Result<Option<Time>, EditError> {
    if depth > 16 {
        return Err(EditError::Limit("connected clip nesting"));
    }
    let tag = node.tag_name().name();
    let selection = node.attribute("srcEnable").unwrap_or("all");
    let lane = node
        .attribute("lane")
        .map(|lane| lane.parse::<i32>().map_err(|_| format("invalid lane")))
        .transpose()?
        .unwrap_or(parent_lane);
    if !(-32..=32).contains(&lane) {
        return Err(EditError::Limit("lane index"));
    }
    let asset = match tag {
        "asset-clip" | "video" | "audio" => Some(
            assets
                .get(required(node, "ref")?)
                .ok_or_else(|| format("clip references missing or unsupported original media"))?,
        ),
        "gap" => None,
        _ => {
            graph.note(format!("Unsupported storyline element '{tag}'"));
            return node.attribute("duration").map(str::parse).transpose();
        }
    };
    let length: Time = required(node, "duration")?.parse()?;
    if length <= Time::ZERO {
        return Err(format("clip duration must be positive"));
    }
    let start = attr_time(node, "start", asset.map_or(Time::ZERO, |asset| asset.start))?;
    if let Some(asset) = asset {
        let name = node.attribute("name").unwrap_or(asset.name);
        if child(node, "timeMap").is_some() {
            graph.note(format!("Skipped retimed clip '{name}'"));
        } else {
            let source = start.checked_sub(asset.start)?;
            if !asset.image
                && let Some(asset_end) = asset.length
                && asset_end > Time::ZERO
                && source.checked_add(length)? > asset_end
            {
                return Err(format(format!(
                    "source trim exceeds asset duration for '{name}'"
                )));
            }
            if !matches!(selection, "all" | "audio" | "video" | "none") {
                return Err(format("unsupported srcEnable value"));
            }
            let before = graph.clips.len();
            if asset.picture && tag != "audio" && matches!(selection, "all" | "video") && lane >= 0
            {
                graph.clips.push(Clip {
                    name: name.into(),
                    url: asset.url.into(),
                    media: if asset.image {
                        Media::Image
                    } else {
                        Media::Video
                    },
                    lane,
                    offset,
                    source,
                    duration: length,
                    role: None,
                });
            }
            if asset.audio && tag != "video" && matches!(selection, "all" | "audio") {
                let role = node.attribute("audioRole").and_then(|role| {
                    if bpp_audio::valid_role(role) {
                        Some(role.to_owned())
                    } else {
                        graph.note(format!("Unsupported audio role on '{name}'"));
                        None
                    }
                });
                graph.clips.push(Clip {
                    name: name.into(),
                    url: asset.url.into(),
                    media: Media::Audio,
                    lane: -lane.abs().max(1),
                    offset,
                    source,
                    duration: length,
                    role,
                });
            }
            if graph.clips.len() > MAX_CLIPS {
                return Err(EditError::Limit("clips"));
            }
            if before == graph.clips.len() {
                graph.note(format!("No enabled video or audio for '{name}'"));
            }
        }
    }
    for item in node.children().filter(Node::is_element) {
        let tag = item.tag_name().name();
        match tag {
            "asset-clip" | "video" | "audio" | "gap" => {
                let child_offset = attr_time(item, "offset", start)?
                    .checked_sub(start)?
                    .checked_add(offset)?;
                visit(graph, assets, item, child_offset, lane, depth + 1)?;
            }
            "marker" => {
                if graph.markers.len() == MAX_CLIPS {
                    return Err(EditError::Limit("markers"));
                }
                let time = attr_time(item, "start", start)?
                    .checked_sub(start)?
                    .checked_add(offset)?;
                graph.markers.push(Marker {
                    name: required(item, "value")?.into(),
                    time,
                });
            }
            "timeMap" | "metadata" | "note" => {}
            _ => graph.note(format!("Unsupported clip child '{tag}'")),
        }
    }
    Ok(Some(length))
}

fn xml(s: &str) -> String {
    s.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
}

pub fn write_fcpxml(timeline: &Timeline) -> Result<String, EditError> {
    timeline.validate()?;
    if timeline.clips.is_empty() {
        return Err(format("cannot export an empty timeline"));
    }
    let mut primary = timeline
        .clips
        .iter()
        .enumerate()
        .filter(|(_, c)| c.lane == 0)
        .collect::<Vec<_>>();
    primary.sort_by_key(|(_, c)| c.offset);
    let duration = timeline
        .clips
        .iter()
        .map(|clip| clip.offset.checked_add(clip.duration))
        .collect::<Result<Vec<_>, _>>()?
        .into_iter()
        .max()
        .ok_or_else(|| format("empty timeline"))?;
    let mut anchors = Vec::new();
    let mut cursor = Time::ZERO;
    for (index, clip) in primary {
        if clip.offset < cursor {
            return Err(format("overlapping primary storyline clips"));
        }
        if cursor < clip.offset {
            anchors.push((None, cursor, clip.offset));
        }
        cursor = clip.offset.checked_add(clip.duration)?;
        anchors.push((Some(index), clip.offset, cursor));
    }
    if cursor < duration {
        anchors.push((None, cursor, duration));
    }
    let mut output = String::from(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<!DOCTYPE fcpxml>\n<fcpxml version=\"1.11\"><resources>\n",
    );
    write!(
        output,
        "<format id=\"r1\" frameDuration=\"{}\"",
        timeline.rate
    )
    .unwrap();
    if timeline.size.into_iter().all(|side| side > 0) {
        write!(
            output,
            " width=\"{}\" height=\"{}\"",
            timeline.size[0], timeline.size[1]
        )
        .unwrap();
    }
    output.push_str("/>\n");
    for (i, clip) in timeline.clips.iter().enumerate() {
        let (video, audio) = if clip.media == Media::Audio {
            (0, 1)
        } else {
            (1, 0)
        };
        writeln!(output,
            "<asset id=\"a{i}\" name=\"{}\" start=\"0s\" duration=\"{}\" hasVideo=\"{video}\" hasAudio=\"{audio}\"><media-rep kind=\"original-media\" src=\"{}\"/></asset>",
            xml(&clip.name), clip.source.checked_add(clip.duration)?, xml(&clip.url),
        ).unwrap();
    }
    writeln!(output,
        "</resources><library><event name=\"Sequence\"><project name=\"{}\"><sequence format=\"r1\" duration=\"{duration}\" tcStart=\"{}\" tcFormat=\"{}\"><spine>",
        xml(&timeline.name), timeline.origin, if timeline.drop_frame { "DF" } else { "NDF" },
    ).unwrap();
    for (index, start, end) in anchors {
        let offset = timeline.origin.checked_add(start)?;
        let source = if let Some(index) = index {
            emit_clip(&mut output, index, &timeline.clips[index], offset, ">");
            timeline.clips[index].source
        } else {
            writeln!(
                output,
                "<gap name=\"Gap\" offset=\"{offset}\" start=\"0s\" duration=\"{}\">",
                end.checked_sub(start)?
            )
            .unwrap();
            Time::ZERO
        };
        for (i, clip) in timeline
            .clips
            .iter()
            .enumerate()
            .filter(|(_, c)| c.lane != 0 && c.offset >= start && c.offset < end)
        {
            emit_clip(
                &mut output,
                i,
                clip,
                source.checked_add(clip.offset.checked_sub(start)?)?,
                "/>",
            );
        }
        for marker in timeline
            .markers
            .iter()
            .filter(|m| m.time >= start && (m.time < end || end == duration && m.time == end))
        {
            writeln!(
                output,
                "<marker start=\"{}\" duration=\"{}\" value=\"{}\"/>",
                source.checked_add(marker.time.checked_sub(start)?)?,
                timeline.rate,
                xml(&marker.name)
            )
            .unwrap();
        }
        output.push_str(if index.is_some() {
            "</asset-clip>\n"
        } else {
            "</gap>\n"
        });
    }
    if timeline.markers.iter().any(|marker| marker.time > duration) {
        return Err(format("a timeline marker is beyond the exported sequence"));
    }
    output.push_str("</spine></sequence></project></event></library></fcpxml>\n");
    if output.len() > MAX_XML_BYTES {
        return Err(EditError::Limit("document"));
    }
    Ok(output)
}

fn emit_clip(out: &mut String, i: usize, clip: &Clip, offset: Time, end: &str) {
    write!(out, "<asset-clip ref=\"a{i}\" name=\"{}\" srcEnable=\"{}\" offset=\"{offset}\" start=\"{}\" duration=\"{}\"",
        xml(&clip.name), if clip.media == Media::Audio { "audio" } else { "video" },
        clip.source, clip.duration).unwrap();
    if clip.lane != 0 {
        write!(out, " lane=\"{}\"", clip.lane).unwrap();
    }
    if let Some(role) = &clip.role {
        write!(out, " audioRole=\"{}\"", xml(role)).unwrap();
    }
    writeln!(out, "{end}").unwrap();
}

#[cfg(test)]
mod tests {
    use super::*;

    const CUT: &str = r#"<?xml version="1.0"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.10"><resources>
  <format id="r1" width="1920" height="1080" frameDuration="1001/24000s"/>
  <asset id="cam" name="Camera" start="10s" hasVideo="1" duration="5s"><media-rep kind="original-media" src="file:///media/camera.mov"/></asset>
  <asset id="mic" name="Mic" start="100s" hasAudio="1" duration="20s" src="file:///media/mic.wav"/>
</resources><library><event><project name="Cut &amp; Grade"><sequence format="r1" tcStart="3600s"><spine>
  <asset-clip ref="cam" offset="3600s" start="11s" duration="2s">
    <asset-clip ref="mic" lane="-1" offset="265001/24000s" start="102s" duration="1s"/>
    <marker start="12s" value="Cut &quot;B&quot;"/>
  </asset-clip>
</spine></sequence></project></event></library></fcpxml>"#;

    #[test]
    fn preserves_connected_lanes_source_trims_timecode_and_markers() {
        let timeline = read_fcpxml(CUT).unwrap();
        assert_eq!(timeline.clips[0].source.to_string(), "1s");
        assert_eq!(timeline.clips[1].offset.to_string(), "1001/24000s");
        assert_eq!(timeline.clips[1].source.to_string(), "2s");
        assert_eq!(timeline.clips[1].lane, -1);
        assert_eq!(timeline.markers[0].time.to_string(), "1s");
        assert_eq!(
            timeline,
            read_fcpxml(&write_fcpxml(&timeline).unwrap()).unwrap()
        );
    }

    #[test]
    fn reports_unsupported_retimes_and_rejects_external_entities_and_invalid_trims() {
        let retimed = CUT.replace("<marker", "<timeMap/><marker");
        assert_eq!(
            read_fcpxml(&retimed).unwrap().notes,
            ["Skipped retimed clip 'Camera'"]
        );
        let hostile = CUT.replace(
            "<!DOCTYPE fcpxml>",
            "<!DOCTYPE fcpxml [<!ENTITY bad 'value'>]>",
        );
        assert!(read_fcpxml(&hostile).is_err());
        let trim = CUT.replace("start=\"102s\"", "start=\"125s\"");
        assert!(read_fcpxml(&trim).is_err());
    }

    #[test]
    fn rejects_a_url_that_requires_network_access() {
        assert!(read_fcpxml(&CUT.replace("file:///media", "https://example.invalid")).is_err());
    }
}
