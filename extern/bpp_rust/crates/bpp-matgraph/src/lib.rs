//! Deterministic, bounded CPU texture cooking; Blender owns the resulting images and shaders.

mod cook;
mod package;

pub use cook::{CookCache, ImageInput, Request, Role};
pub use package::{PackageFormat, read_package};

use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};
use std::fmt;

pub type NodeId = u64;
pub type Pixel = [f32; 4];
pub const MAX_GRAPH_BYTES: usize = 1024 * 1024;
pub const MAX_PIXELS: usize = 1024 * 1024;
const MAX_NODES: usize = 256;

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct MaterialGraph {
    pub tileable: bool,
    pub nodes: Vec<Node>,
    pub outputs: BTreeMap<String, NodeId>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Node {
    pub id: NodeId,
    pub op: Operation,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum Operation {
    Solid { value: Pixel },
    Parameter { name: String, default: Pixel },
    Image { name: String },
    Checker { a: Pixel, b: Pixel, cells: [u32; 2] },
    Noise { seed: u32, cells: [u32; 2] },
    Frame { scale: f32, offset: f32 },
    Mix { a: NodeId, b: NodeId, factor: f32 },
    Multiply { a: NodeId, b: NodeId },
    Invert { source: NodeId },
    Blur { source: NodeId },
    Normal { source: NodeId, strength: f32 },
}

impl Operation {
    fn sources(&self) -> [Option<NodeId>; 2] {
        match *self {
            Self::Mix { a, b, .. } | Self::Multiply { a, b } => [Some(a), Some(b)],
            Self::Invert { source } | Self::Blur { source } | Self::Normal { source, .. } => {
                [Some(source), None]
            }
            _ => [None, None],
        }
    }

    fn valid(&self) -> bool {
        let grid = |cells: &[u32; 2]| cells.iter().all(|n| (1..=256).contains(n));
        match self {
            Self::Solid { value } => valid_pixel(*value),
            Self::Parameter { name, default } => valid_name(name) && valid_pixel(*default),
            Self::Image { name } => valid_name(name),
            Self::Checker { a, b, cells } => valid_pixel(*a) && valid_pixel(*b) && grid(cells),
            Self::Noise { cells, .. } => grid(cells),
            Self::Frame { scale, offset } => valid_value(*scale) && valid_value(*offset),
            Self::Mix { factor, .. } => (0.0..=1.0).contains(factor),
            Self::Normal { strength, .. } => (0.0..=100.0).contains(strength),
            _ => true,
        }
    }
}

fn valid_name(name: &str) -> bool {
    !name.is_empty() && name.len() <= 80 && !name.chars().any(char::is_control)
}

fn valid_value(value: f32) -> bool {
    (-65504.0..=65504.0).contains(&value)
}

pub fn valid_pixel(pixel: Pixel) -> bool {
    pixel[..3].iter().copied().all(valid_value) && (0.0..=1.0).contains(&pixel[3])
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum GraphError {
    Limit,
    Duplicate(NodeId),
    InvalidNode(NodeId),
    MissingNode(NodeId),
    Cycle(NodeId),
    MissingOutput(String),
    MissingImage(String),
    InvalidImage(String),
    InvalidRequest,
    Cancelled,
    Format(String),
    Unsupported {
        node: Option<NodeId>,
        detail: String,
    },
}

impl fmt::Display for GraphError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Limit => f.write_str("material graph or cook exceeds the work limit"),
            Self::Duplicate(id) => write!(f, "duplicate material node {id}"),
            Self::InvalidNode(id) => write!(f, "invalid parameters on material node {id}"),
            Self::MissingNode(id) => write!(f, "missing material node {id}"),
            Self::Cycle(id) => write!(f, "material graph cycle at node {id}"),
            Self::MissingOutput(name) => write!(f, "missing material output '{name}'"),
            Self::MissingImage(name) => write!(f, "missing material image input '{name}'"),
            Self::InvalidImage(name) => {
                write!(f, "invalid pixel buffer for material image '{name}'")
            }
            Self::InvalidRequest => {
                f.write_str("invalid material frame, tile, resolution, or parameters")
            }
            Self::Cancelled => f.write_str("material cook cancelled"),
            Self::Format(detail) => write!(f, "invalid material package: {detail}"),
            Self::Unsupported {
                node: Some(id),
                detail,
            } => write!(f, "unsupported SBS node {id}: {detail}"),
            Self::Unsupported { node: None, detail } => {
                write!(f, "unsupported material package: {detail}")
            }
        }
    }
}

impl std::error::Error for GraphError {}

#[derive(Debug)]
pub struct Program {
    graph: MaterialGraph,
    index: BTreeMap<NodeId, usize>,
    order: Vec<NodeId>,
}

impl MaterialGraph {
    pub fn compile(self) -> Result<Program, GraphError> {
        if self.nodes.is_empty() || self.nodes.len() > MAX_NODES || self.outputs.len() > 32 {
            return Err(GraphError::Limit);
        }
        let mut program = Program {
            graph: self,
            index: BTreeMap::new(),
            order: Vec::new(),
        };
        for (index, node) in program.graph.nodes.iter().enumerate() {
            if node.id == 0 || !node.op.valid() {
                return Err(GraphError::InvalidNode(node.id));
            }
            if program.index.insert(node.id, index).is_some() {
                return Err(GraphError::Duplicate(node.id));
            }
        }
        let mut ordered = BTreeSet::new();
        let mut active = BTreeSet::new();
        // Visit outputs and disconnected nodes in a stable order so malformed links never hide.
        let mut order = Vec::new();
        for &id in program.index.keys() {
            visit(&program, id, &mut ordered, &mut active, &mut order)?;
        }
        if program.graph.outputs.is_empty()
            || program.graph.outputs.keys().any(|name| !valid_name(name))
        {
            return Err(GraphError::MissingOutput(String::new()));
        }
        for &id in program.graph.outputs.values() {
            program.node(id)?;
        }
        program.order = order;
        Ok(program)
    }
}

impl Program {
    pub fn outputs(&self) -> impl Iterator<Item = &str> {
        self.graph.outputs.keys().map(String::as_str)
    }

    fn node(&self, id: NodeId) -> Result<&Node, GraphError> {
        self.index
            .get(&id)
            .and_then(|i| self.graph.nodes.get(*i))
            .ok_or(GraphError::MissingNode(id))
    }
}

fn visit(
    program: &Program,
    id: NodeId,
    ordered: &mut BTreeSet<NodeId>,
    active: &mut BTreeSet<NodeId>,
    order: &mut Vec<NodeId>,
) -> Result<(), GraphError> {
    if ordered.contains(&id) {
        return Ok(());
    }
    if !active.insert(id) {
        return Err(GraphError::Cycle(id));
    }
    for source in program.node(id)?.op.sources().into_iter().flatten() {
        visit(program, source, ordered, active, order)?;
    }
    active.remove(&id);
    ordered.insert(id);
    order.push(id);
    Ok(())
}
