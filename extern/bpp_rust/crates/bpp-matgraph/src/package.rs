use crate::{GraphError, MAX_GRAPH_BYTES, MaterialGraph, Node, NodeId, Operation, Pixel, Program};
use roxmltree::{Document, Node as Xml, ParsingOptions};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::io::{Cursor, Read, Write};
use zip::{ZipArchive, ZipWriter, write::SimpleFileOptions};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PackageFormat {
    AlloyJson,
    Sbs,
    Mcmat,
}

pub fn read_package(format: PackageFormat, bytes: &[u8]) -> Result<Program, GraphError> {
    if bytes.len() > MAX_GRAPH_BYTES {
        return Err(GraphError::Limit);
    }
    let (graph, portable_sbs) = match format {
        PackageFormat::AlloyJson => (serde_json::from_slice(bytes).map_err(invalid)?, None),
        PackageFormat::Sbs => (read_sbs(bytes)?, Some(bytes.to_vec())),
        PackageFormat::Mcmat => read_mcmat(bytes)?,
    };
    let mut program = graph.compile()?;
    program.portable_sbs = portable_sbs;
    Ok(program)
}

fn invalid(detail: impl ToString) -> GraphError {
    GraphError::Format(detail.to_string())
}

fn unsupported(node: Option<NodeId>, detail: impl ToString) -> GraphError {
    GraphError::Unsupported {
        node,
        detail: detail.to_string(),
    }
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Marker {
    version: u32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    encoding: Option<String>,
}

/// The Alloy extension stores procedural nodes that have no equivalent SBS filter.
pub fn write_package(program: &Program) -> Result<Vec<u8>, GraphError> {
    let (entry, payload, encoding) = match &program.portable_sbs {
        Some(source) => ("source.sbs", source.clone(), None),
        None => (
            "graph.json",
            serde_json::to_vec(program.graph()).map_err(invalid)?,
            Some("alloy-texture-graph-v1".into()),
        ),
    };
    let manifest = serde_json::to_vec(&Marker {
        version: 3,
        encoding,
    })
    .map_err(invalid)?;
    if payload.len() + manifest.len() > MAX_GRAPH_BYTES {
        return Err(GraphError::Limit);
    }
    let mut archive = ZipWriter::new(Cursor::new(Vec::new()));
    let options = SimpleFileOptions::default().compression_method(zip::CompressionMethod::Deflated);
    for (name, bytes) in [("material.json", &manifest), (entry, &payload)] {
        archive.start_file(name, options).map_err(invalid)?;
        archive.write_all(bytes).map_err(invalid)?;
    }
    let bytes = archive.finish().map_err(invalid)?.into_inner();
    if bytes.len() > MAX_GRAPH_BYTES {
        return Err(GraphError::Limit);
    }
    Ok(bytes)
}

fn read_mcmat(bytes: &[u8]) -> Result<(MaterialGraph, Option<Vec<u8>>), GraphError> {
    let mut zip = ZipArchive::new(Cursor::new(bytes)).map_err(invalid)?;
    if zip.len() > 32 {
        return Err(GraphError::Limit);
    }
    let mut marker = None;
    let mut source = None;
    let mut graph = None;
    let mut remaining = MAX_GRAPH_BYTES;
    for i in 0..zip.len() {
        let member = zip.by_index(i).map_err(invalid)?;
        let name = member.name().map_err(invalid)?;
        if member.is_symlink()
            || name.contains(['\\', ':'])
            || name.split('/').any(|part| matches!(part, "." | ".." | ""))
        {
            return Err(invalid("unsafe archive member path"));
        }
        let (target, limit) = match name.as_ref() {
            "material.json" => (&mut marker, 1024),
            "source.sbs" => (&mut source, remaining),
            "graph.json" => (&mut graph, remaining),
            name if name.starts_with("resources/") => {
                return Err(unsupported(
                    None,
                    "embedded resources; supply Blender image inputs instead",
                ));
            }
            _ => return Err(invalid("unexpected archive member")),
        };
        if target.is_some() {
            return Err(invalid("duplicate archive member"));
        }
        let limit = remaining.min(limit);
        if member.size() > limit as u64 {
            return Err(GraphError::Limit);
        }
        let mut decoded = Vec::new();
        member
            .take(limit as u64 + 1)
            .read_to_end(&mut decoded)
            .map_err(invalid)?;
        remaining = remaining
            .checked_sub(decoded.len())
            .ok_or(GraphError::Limit)?;
        if decoded.len() > limit {
            return Err(GraphError::Limit);
        }
        *target = Some(decoded);
    }
    let marker: Marker =
        serde_json::from_slice(&marker.ok_or_else(|| invalid("missing material.json"))?)
            .map_err(invalid)?;
    if marker.version != 3 {
        return Err(unsupported(
            None,
            format!("MCMAT version {}", marker.version),
        ));
    }
    match (marker.encoding.as_deref(), graph, source) {
        (None, None, Some(source)) => Ok((read_sbs(&source)?, Some(source))),
        (Some("alloy-texture-graph-v1"), Some(graph), None) => {
            Ok((serde_json::from_slice(&graph).map_err(invalid)?, None))
        }
        (None | Some("alloy-texture-graph-v1"), _, _) => {
            Err(invalid("missing or ambiguous material graph payload"))
        }
        (Some(encoding), _, _) => Err(unsupported(None, format!("MCMAT encoding {encoding}"))),
    }
}

fn children<'a, 'input>(
    node: Xml<'a, 'input>,
    tag: &'static str,
) -> impl Iterator<Item = Xml<'a, 'input>> {
    node.children().filter(move |n| n.has_tag_name(tag))
}

fn child<'a, 'input>(node: Xml<'a, 'input>, tag: &'static str) -> Option<Xml<'a, 'input>> {
    children(node, tag).next()
}

fn value<'a>(node: Xml<'a, '_>, tag: &'static str) -> Option<&'a str> {
    child(node, tag)?.attribute("v")
}

fn uid(node: Xml<'_, '_>, tag: &'static str) -> Result<NodeId, GraphError> {
    value(node, tag)
        .and_then(|n| n.parse::<NodeId>().ok())
        .ok_or_else(|| invalid(format!("missing or invalid {tag}")))
}

fn section<'a, 'input>(
    node: Xml<'a, 'input>,
    container: &'static str,
    item: &'static str,
) -> impl Iterator<Item = Xml<'a, 'input>> {
    child(node, container)
        .into_iter()
        .flat_map(move |contents| children(contents, item))
}

fn identifier(node: Xml<'_, '_>) -> Result<String, GraphError> {
    value(node, "identifier")
        .filter(|name| crate::valid_name(name))
        .map(str::to_owned)
        .ok_or_else(|| invalid("missing or invalid identifier"))
}

fn read_sbs(bytes: &[u8]) -> Result<MaterialGraph, GraphError> {
    let xml = std::str::from_utf8(bytes).map_err(invalid)?;
    let doc = Document::parse_with_options(
        xml,
        ParsingOptions {
            nodes_limit: 20_000,
            ..Default::default()
        },
    )
    .map_err(invalid)?;
    let package = doc.root_element();
    if !package.has_tag_name("package") {
        return Err(invalid("expected a package root"));
    }
    for dependency in section(package, "dependencies", "dependency") {
        let filename = value(dependency, "filename").unwrap_or_default();
        if filename != "?himself" {
            return Err(unsupported(
                None,
                format!("external dependency '{filename}'"),
            ));
        }
    }
    let content = child(package, "content").ok_or_else(|| invalid("missing SBS content"))?;
    let mut elements = content.children().filter(Xml::is_element);
    let graph = elements
        .next()
        .filter(|n| n.has_tag_name("graph"))
        .ok_or_else(|| unsupported(None, "expected one root SBS graph"))?;
    if elements.next().is_some() {
        return Err(unsupported(None, "nested graphs and resources"));
    }

    let mut image_entries = BTreeMap::new();
    for input in section(graph, "paraminputs", "paraminput") {
        if !matches!(value(input, "type"), Some("1" | "2")) {
            return Err(unsupported(
                None,
                format!("SBS parameter '{}'", identifier(input)?),
            ));
        }
        if image_entries
            .insert(uid(input, "uid")?, identifier(input)?)
            .is_some()
        {
            return Err(invalid("duplicate input UID"));
        }
    }
    let mut output_entries = BTreeMap::new();
    for output in section(graph, "graphOutputs", "graphoutput") {
        if output_entries
            .insert(uid(output, "uid")?, identifier(output)?)
            .is_some()
        {
            return Err(invalid("duplicate output UID"));
        }
    }
    let mut components = BTreeMap::new();
    for comp in section(graph, "compNodes", "compNode") {
        if components.len() == crate::MAX_NODES {
            return Err(GraphError::Limit);
        }
        let id = uid(comp, "uid")?;
        if id == 0 || components.insert(id, comp).is_some() {
            return Err(GraphError::Duplicate(id));
        }
    }

    let mut outputs = BTreeMap::new();
    let mut nodes = Vec::new();
    for (&id, &component) in &components {
        let operation = child(component, "compImplementation")
            .and_then(|implementation| {
                let mut children = implementation.children().filter(Xml::is_element);
                children.next().filter(|_| children.next().is_none())
            })
            .ok_or_else(|| invalid(format!("missing or ambiguous implementation for node {id}")))?;
        let connections = section(component, "connections", "connection").collect::<Vec<_>>();
        let operation = match operation.tag_name().name() {
            "compOutputBridge" => {
                let &[connection] = connections.as_slice() else {
                    return Err(invalid(format!("output {id} needs exactly one connection")));
                };
                if value(connection, "identifier") != Some("inputNodeOutput") {
                    return Err(invalid(format!("invalid input socket on output {id}")));
                }
                let target = uid(connection, "connRef")?;
                let source = components
                    .get(&target)
                    .ok_or(GraphError::MissingNode(target))?;
                if let Some(port) = value(connection, "connRefOutput")
                    && !section(*source, "compOutputs", "compOutput")
                        .any(|output| value(output, "uid") == Some(port))
                {
                    return Err(invalid(format!("unknown output socket on node {target}")));
                }
                let name = output_entries
                    .remove(&uid(operation, "output")?)
                    .ok_or_else(|| invalid(format!("output {id} has no declared identifier")))?;
                if outputs.insert(name.clone(), target).is_some() {
                    return Err(invalid(format!("duplicate output '{name}'")));
                }
                continue;
            }
            "compInputBridge" if connections.is_empty() => {
                if section(operation, "parameters", "parameter").any(|p| {
                    value(p, "name") != Some("bitmapresourcepath")
                        || constant(p).and_then(|v| v.attribute("v")) != Some("")
                }) {
                    return Err(unsupported(
                        Some(id),
                        "image bridge with embedded or external binding",
                    ));
                }
                let name = image_entries
                    .get(&uid(operation, "entry")?)
                    .ok_or_else(|| invalid(format!("unknown image entry on node {id}")))?;
                Operation::Image { name: name.clone() }
            }
            "compFilter"
                if value(operation, "filter") == Some("uniform") && connections.is_empty() =>
            {
                Operation::Solid {
                    value: uniform(id, operation)?,
                }
            }
            other => {
                return Err(unsupported(
                    Some(id),
                    value(operation, "filter").unwrap_or(other),
                ));
            }
        };
        if section(component, "compOutputs", "compOutput").count() > 1 {
            return Err(unsupported(Some(id), "multiple output sockets"));
        }
        nodes.push(Node { id, op: operation });
    }
    if !output_entries.is_empty() {
        return Err(invalid("a declared SBS output has no output bridge"));
    }
    Ok(MaterialGraph {
        tileable: true,
        nodes,
        outputs,
    })
}

fn constant<'a, 'input>(parameter: Xml<'a, 'input>) -> Option<Xml<'a, 'input>> {
    let mut values = child(parameter, "paramValue")?
        .children()
        .filter(Xml::is_element);
    values
        .next()
        .filter(|c| c.tag_name().name().starts_with("constantValue") && values.next().is_none())
}

fn uniform(id: NodeId, filter: Xml<'_, '_>) -> Result<Pixel, GraphError> {
    let mut color = [0.0, 0.0, 0.0, 1.0];
    let mut gray = None;
    let mut seen = std::collections::BTreeSet::new();
    for p in section(filter, "parameters", "parameter") {
        let name = value(p, "name").ok_or_else(|| invalid("unnamed uniform parameter"))?;
        if !seen.insert(name) {
            return Err(invalid(format!("duplicate uniform parameter '{name}'")));
        }
        let c = constant(p).ok_or_else(|| unsupported(Some(id), format!("dynamic '{name}'")))?;
        let v = c
            .attribute("v")
            .ok_or_else(|| invalid("missing uniform value"))?;
        match (name, c.tag_name().name()) {
            ("colorswitch", "constantValueBool") if matches!(v, "0" | "1") => gray = Some(v == "0"),
            ("outputsize", "constantValueInt2")
                if value(p, "relativeTo") == Some("1")
                    && v.split_ascii_whitespace().eq(["0", "0"]) => {}
            // These base parameters do not affect a uniform's value.
            ("randomseed" | "tiling", "constantValueInt32") if v.parse::<i32>().is_ok() => {}
            ("outputcolor", "constantValueFloat1") => {
                let v: f32 = v.parse().map_err(invalid)?;
                color = [v, v, v, 1.0];
            }
            ("outputcolor", "constantValueFloat4") => {
                let mut parts = v.split_ascii_whitespace();
                for channel in &mut color {
                    *channel = parts
                        .next()
                        .ok_or_else(|| invalid("incomplete uniform color"))?
                        .parse()
                        .map_err(invalid)?;
                }
                if parts.next().is_some() {
                    return Err(invalid("invalid uniform color"));
                }
            }
            _ => return Err(unsupported(Some(id), format!("uniform parameter '{name}'"))),
        }
    }
    if gray == Some(true) {
        color = [color[0], color[0], color[0], 1.0];
    }
    Ok(color)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{CookCache, Request, Role};

    const SBS: &str = r#"<package><content><graph>
      <identifier v="Surface"/><graphOutputs><graphoutput><uid v="1"/><identifier v="baseColor"/></graphoutput></graphOutputs>
      <compNodes>
        <compNode><uid v="10"/><compOutputs><compOutput><uid v="30"/><comptype v="1"/></compOutput></compOutputs>
          <compImplementation><compFilter><filter v="uniform"/><parameters>
            <parameter><name v="colorswitch"/><paramValue><constantValueBool v="1"/></paramValue></parameter>
            <parameter><name v="outputcolor"/><paramValue><constantValueFloat4 v="0.25 0.5 0.75 1"/></paramValue></parameter>
          </parameters></compFilter></compImplementation>
        </compNode>
        <compNode><uid v="20"/><connections><connection><identifier v="inputNodeOutput"/><connRef v="10"/><connRefOutput v="30"/></connection></connections>
          <compImplementation><compOutputBridge><output v="1"/></compOutputBridge></compImplementation>
        </compNode>
      </compNodes></graph></content></package>"#;

    fn archive(version: u32, entry: &str, source: &[u8]) -> Vec<u8> {
        let mut zip = ZipWriter::new(Cursor::new(Vec::new()));
        let opts =
            SimpleFileOptions::default().compression_method(zip::CompressionMethod::Deflated);
        zip.start_file("material.json", opts).unwrap();
        write!(zip, r#"{{"version":{version}}}"#).unwrap();
        zip.start_file(entry, opts).unwrap();
        zip.write_all(source).unwrap();
        zip.finish().unwrap().into_inner()
    }

    #[test]
    fn cooks_a_portable_sbs_graph_through_both_readers() {
        let source = read_package(PackageFormat::Sbs, SBS.as_bytes()).unwrap();
        let packed = write_package(&source).unwrap();
        let reopened = read_package(PackageFormat::Mcmat, &packed).unwrap();
        assert_eq!(reopened.portable_sbs.as_deref(), Some(SBS.as_bytes()));
        let req = Request {
            output: "baseColor".into(),
            tile: 1002,
            size: [2, 2],
            frame: 0,
            role: Role::SceneLinear,
            parameters: BTreeMap::new(),
            images: BTreeMap::new(),
        };
        for (format, bytes) in [
            (PackageFormat::Sbs, SBS.as_bytes()),
            (PackageFormat::Mcmat, &packed),
        ] {
            let pixels = CookCache::new(read_package(format, bytes).unwrap())
                .cook(req.clone(), || false)
                .unwrap();
            assert_eq!(&*pixels, &[[0.25, 0.5, 0.75, 1.0]; 4]);
        }
    }

    #[test]
    fn rejects_unsafe_or_oversized_archive_content_and_non_v3_packages() {
        let open = |bytes: Vec<u8>| read_package(PackageFormat::Mcmat, &bytes).unwrap_err();
        assert!(matches!(
            open(archive(3, "../source.sbs", SBS.as_bytes())),
            GraphError::Format(_)
        ));
        assert!(matches!(
            open(archive(2, "source.sbs", SBS.as_bytes())),
            GraphError::Unsupported { .. }
        ));
        assert_eq!(
            open(archive(3, "source.sbs", &vec![0; MAX_GRAPH_BYTES + 1])),
            GraphError::Limit
        );
    }

    #[test]
    fn reports_the_unsupported_operator_and_validates_socket_identity() {
        let unsupported = SBS.replace("v=\"uniform\"", "v=\"unavailableLibraryNode\"");
        assert!(matches!(
            read_package(PackageFormat::Sbs, unsupported.as_bytes()),
            Err(GraphError::Unsupported { node: Some(10), .. })
        ));
        let wrong_socket = SBS.replace("<connRefOutput v=\"30\"/>", "<connRefOutput v=\"31\"/>");
        assert!(matches!(
            read_package(PackageFormat::Sbs, wrong_socket.as_bytes()),
            Err(GraphError::Format(_))
        ));
    }

    #[test]
    fn alloy_mcmat_preserves_procedural_nodes_and_channel_links() {
        let program = read_package(
            PackageFormat::AlloyJson,
            br#"{"tileable":true,"nodes":[
                {"id":8,"op":{"kind":"ridged","cells":[8,6],"seed":17,"octaves":4}},
                {"id":9,"op":{"kind":"normal","source":8,"strength":1.5}}],
                "outputs":{"height":8,"normal":9}}"#,
        )
        .unwrap();
        let bytes = write_package(&program).unwrap();
        let previous = read_package(PackageFormat::Mcmat, &bytes).unwrap();
        assert_eq!(previous.graph(), program.graph());
    }
}
