//! Serializable graph boundary informed by MaterialCraft's `nodes`, `eval`, `core`, and
//! `formats` crates; selected `ui-egui` widgets belong only in new studio tools. Planned
//! cooked outputs stream into Blender `Image` (`ImBuf`) datablocks and Principled BSDF sockets
//! through Blender's Vulkan context. Native Node Editors remain intact. Preserve MIT/Apache
//! notices, remove ArtCraft branding, and defer SBS assets with unclear redistribution rights.

use serde::{Deserialize, Serialize};

/// Stable identifier for a node within one material graph.
pub type NodeId = u64;

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Node {
    pub id: NodeId,
    pub kind: String,
    pub position: [f32; 2],
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Link {
    pub from_node: NodeId,
    pub from_socket: String,
    pub to_node: NodeId,
    pub to_socket: String,
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct MaterialGraph {
    pub tileable: bool,
    pub nodes: Vec<Node>,
    pub links: Vec<Link>,
}

impl MaterialGraph {
    pub fn validate(&self) -> Result<(), GraphError> {
        for node in &self.nodes {
            if !node.position.into_iter().all(f32::is_finite) {
                return Err(GraphError::InvalidPosition(node.id));
            }
        }
        for link in &self.links {
            if !self.nodes.iter().any(|node| node.id == link.from_node) {
                return Err(GraphError::MissingNode(link.from_node));
            }
            if !self.nodes.iter().any(|node| node.id == link.to_node) {
                return Err(GraphError::MissingNode(link.to_node));
            }
        }
        Ok(())
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PackageFormat {
    SubstanceSbs,
    MaterialCraftMcmat,
}

impl PackageFormat {
    pub fn from_extension(extension: &str) -> Option<Self> {
        match extension
            .trim_start_matches('.')
            .to_ascii_lowercase()
            .as_str()
        {
            "sbs" => Some(Self::SubstanceSbs),
            "mcmat" => Some(Self::MaterialCraftMcmat),
            _ => None,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum GraphError {
    InvalidPosition(NodeId),
    MissingNode(NodeId),
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn graph_round_trips_as_json_and_checks_links() {
        let graph = MaterialGraph {
            tileable: true,
            nodes: vec![Node {
                id: 1,
                kind: "noise".into(),
                position: [0.0, 1.0],
            }],
            links: vec![],
        };
        graph.validate().unwrap();
        let json = serde_json::to_string(&graph).unwrap();
        assert_eq!(serde_json::from_str::<MaterialGraph>(&json).unwrap(), graph);

        let invalid = MaterialGraph {
            links: vec![Link {
                from_node: 9,
                from_socket: "out".into(),
                to_node: 1,
                to_socket: "in".into(),
            }],
            ..graph
        };
        assert_eq!(invalid.validate(), Err(GraphError::MissingNode(9)));
    }

    #[test]
    fn package_formats_are_explicit() {
        assert_eq!(
            PackageFormat::from_extension(".SBS"),
            Some(PackageFormat::SubstanceSbs)
        );
        assert_eq!(
            PackageFormat::from_extension("mcmat"),
            Some(PackageFormat::MaterialCraftMcmat)
        );
        assert_eq!(PackageFormat::from_extension("blend"), None);
    }
}
