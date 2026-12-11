use crate::kernels::{gray, mix, perlin, ridged, worley};
use crate::{GraphError, MAX_PIXELS, NodeId, Operation, Pixel, Program, valid_name, valid_pixel};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

const MAX_SAMPLE_WORK: usize = 16 * MAX_PIXELS;
const MAX_RESIDENT_PIXELS: usize = 4 * MAX_PIXELS;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Role {
    SceneLinear,
    Data,
}

#[derive(Clone, Debug, PartialEq)]
pub struct ImageInput {
    pub pixels: Arc<[Pixel]>,
    pub tile: u32,
    pub size: [u32; 2],
    pub role: Role,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Request {
    pub output: String,
    pub tile: u32,
    pub size: [u32; 2],
    pub frame: i32,
    pub role: Role,
    pub parameters: BTreeMap<String, Pixel>,
    pub images: BTreeMap<String, ImageInput>,
}

/// Keeps the last completed output. A failed or cancelled request never publishes a cache entry.
#[derive(Debug)]
pub struct CookCache {
    program: Program,
    last: Option<(Request, Arc<[Pixel]>)>,
}

pub type NodeImages = BTreeMap<NodeId, Arc<[Pixel]>>;

impl CookCache {
    pub fn new(program: Program) -> Self {
        Self {
            program,
            last: None,
        }
    }

    pub fn program(&self) -> &Program {
        &self.program
    }

    pub fn cook(
        &mut self,
        request: Request,
        cancelled: impl FnMut() -> bool,
    ) -> Result<Arc<[Pixel]>, GraphError> {
        self.cook_progress(request, cancelled, |_, _| {})
    }

    pub fn cook_progress(
        &mut self,
        request: Request,
        mut cancelled: impl FnMut() -> bool,
        mut progress: impl FnMut(usize, usize),
    ) -> Result<Arc<[Pixel]>, GraphError> {
        let count = request.validate()?;
        if cancelled() {
            return Err(GraphError::Cancelled);
        }
        if let Some((key, pixels)) = &self.last
            && key == &request
        {
            return Ok(Arc::clone(pixels));
        }
        let output = *self
            .program
            .graph
            .outputs
            .get(&request.output)
            .ok_or_else(|| GraphError::MissingOutput(request.output.clone()))?;
        let pixels = self
            .program
            .evaluate(
                &request,
                count,
                &BTreeSet::from([output]),
                &mut cancelled,
                &mut progress,
            )?
            .remove(&output)
            .ok_or(GraphError::MissingNode(output))?;
        self.last = Some((request, Arc::clone(&pixels)));
        Ok(pixels)
    }
}

impl Request {
    fn validate(&self) -> Result<usize, GraphError> {
        let count = sample_count(self.size)?;
        if !valid_name(&self.output)
            || !(1001..=2000).contains(&self.tile)
            || self.parameters.len() > 32
            || self.images.len() > 16
            || self
                .parameters
                .iter()
                .any(|(k, v)| !valid_name(k) || !valid_pixel(*v))
        {
            return Err(GraphError::InvalidRequest);
        }
        let mut total = count;
        for (name, input) in &self.images {
            let len = sample_count(input.size)?;
            total += len;
            if total > MAX_RESIDENT_PIXELS {
                return Err(GraphError::Limit);
            }
            if !valid_name(name)
                || input.tile != self.tile
                || len != input.pixels.len()
                || input.pixels.iter().any(|pixel| !valid_pixel(*pixel))
            {
                return Err(GraphError::InvalidImage(name.clone()));
            }
        }
        Ok(count)
    }
}

fn sample_count([width, height]: [u32; 2]) -> Result<usize, GraphError> {
    if !(1..=8192).contains(&width) || !(1..=8192).contains(&height) {
        return Err(GraphError::InvalidRequest);
    }
    let count = width as usize * height as usize;
    if count > MAX_PIXELS {
        return Err(GraphError::Limit);
    }
    Ok(count)
}

impl Program {
    pub fn previews(&self, request: &Request) -> Result<NodeImages, GraphError> {
        let count = request.validate()?;
        if count > 32 * 32 {
            return Err(GraphError::Limit);
        }
        self.evaluate(
            request,
            count,
            &self.order.iter().copied().collect(),
            &mut || false,
            &mut |_, _| {},
        )
    }

    fn evaluate(
        &self,
        request: &Request,
        count: usize,
        targets: &BTreeSet<NodeId>,
        cancelled: &mut impl FnMut() -> bool,
        progress: &mut impl FnMut(usize, usize),
    ) -> Result<NodeImages, GraphError> {
        if request.parameters.keys().any(|key| {
            !self
                .graph
                .nodes
                .iter()
                .any(|node| matches!(&node.op, Operation::Parameter { name, .. } if name == key))
        }) {
            return Err(GraphError::InvalidRequest);
        }
        let mut needed = targets.clone();
        let mut users: BTreeMap<NodeId, usize> = BTreeMap::new();
        let mut weight = 0;
        for &id in self.order.iter().rev() {
            if needed.contains(&id) {
                let node = self.node(id)?;
                weight += node.op.weight();
                for source in node.op.sources().into_iter().flatten() {
                    needed.insert(source);
                    *users.entry(source).or_default() += 1;
                }
            }
        }
        if count * weight > MAX_SAMPLE_WORK {
            return Err(GraphError::Limit);
        }
        let mut values = NodeImages::new();
        progress(0, needed.len());
        let seed_for_tile = |seed: u32| {
            let tile = if self.graph.tileable { 0 } else { request.tile };
            seed ^ tile.wrapping_mul(0x9e37_79b9)
        };
        let mut done = 0;
        for &id in &self.order {
            if !needed.contains(&id) {
                continue;
            }
            if (values.len() + 1) * count > MAX_RESIDENT_PIXELS {
                return Err(GraphError::Limit);
            }
            let op = &self.node(id)?.op;
            let source = |id: NodeId| -> Result<&[Pixel], GraphError> {
                values
                    .get(&id)
                    .map(AsRef::as_ref)
                    .ok_or(GraphError::MissingNode(id))
            };
            let kernel = match op {
                Operation::Solid { value } => Kernel::Constant(*value),
                Operation::Parameter { name, default } => {
                    Kernel::Constant(*request.parameters.get(name).unwrap_or(default))
                }
                Operation::Image { name } => Kernel::Image(
                    request
                        .images
                        .get(name)
                        .ok_or_else(|| GraphError::MissingImage(name.clone()))?,
                ),
                Operation::Checker { a, b, cells } => Kernel::Checker(*a, *b, *cells),
                Operation::Noise { seed, cells } => Kernel::Noise(seed_for_tile(*seed), *cells),
                Operation::Perlin { seed, cells } => Kernel::Perlin(seed_for_tile(*seed), *cells),
                Operation::Voronoi { seed, cells } => {
                    Kernel::Cells(seed_for_tile(*seed), *cells, false)
                }
                Operation::Cellular { seed, cells } => {
                    Kernel::Cells(seed_for_tile(*seed), *cells, true)
                }
                Operation::Ridged {
                    seed,
                    cells,
                    octaves,
                } => Kernel::Ridged(seed_for_tile(*seed), *cells, *octaves),
                Operation::Frame { scale, offset } => {
                    let value = request.frame as f32 * scale + offset;
                    Kernel::Constant([value, value, value, 1.0])
                }
                Operation::Mix { a, b, factor } => Kernel::Mix(source(*a)?, source(*b)?, *factor),
                Operation::Multiply { a, b } => Kernel::Multiply(source(*a)?, source(*b)?),
                Operation::Invert { source: input } => Kernel::Invert(source(*input)?),
                Operation::Blur { source: input } => Kernel::Blur(source(*input)?),
                Operation::Warp {
                    source: input,
                    field,
                    amount,
                } => Kernel::Warp(source(*input)?, source(*field)?, *amount, false),
                Operation::SlopeBlur {
                    source: input,
                    field,
                    amount,
                } => Kernel::Warp(source(*input)?, source(*field)?, *amount, true),
                Operation::DirectionalBlur {
                    source: input,
                    angle,
                    amount,
                } => {
                    let (dy, dx) = (angle * std::f32::consts::TAU).sin_cos();
                    Kernel::DirectionalBlur(source(*input)?, [dx * amount, dy * amount])
                }
                Operation::Normal {
                    source: input,
                    strength,
                } => Kernel::Normal(source(*input)?, *strength),
                Operation::Curvature {
                    source: input,
                    strength,
                } => Kernel::Curvature(source(*input)?, *strength),
                Operation::Levels {
                    source: input,
                    low,
                    high,
                    gamma,
                } => Kernel::Levels(source(*input)?, *low, *high, gamma.recip()),
                Operation::GradientMap {
                    source: input,
                    low,
                    high,
                } => Kernel::GradientMap(source(*input)?, *low, *high),
                Operation::Weathering { a, b, mask, amount } => {
                    Kernel::Weathering(source(*a)?, source(*b)?, source(*mask)?, *amount)
                }
                Operation::Reroute { source: input } => Kernel::Copy(source(*input)?),
            };
            let pixels = kernel.execute(request.size, self.graph.tileable, cancelled, id)?;
            values.insert(id, pixels.into());
            for source in op.sources().into_iter().flatten() {
                if let Some(remain) = users.get_mut(&source) {
                    *remain -= 1;
                    if *remain == 0 && !targets.contains(&source) {
                        values.remove(&source);
                    }
                }
            }
            done += 1;
            progress(done, needed.len());
        }
        Ok(values)
    }
}

enum Kernel<'a> {
    Constant(Pixel),
    Image(&'a ImageInput),
    Checker(Pixel, Pixel, [u32; 2]),
    Noise(u32, [u32; 2]),
    Perlin(u32, [u32; 2]),
    Cells(u32, [u32; 2], bool),
    Ridged(u32, [u32; 2], u8),
    Mix(&'a [Pixel], &'a [Pixel], f32),
    Multiply(&'a [Pixel], &'a [Pixel]),
    Invert(&'a [Pixel]),
    Blur(&'a [Pixel]),
    Warp(&'a [Pixel], &'a [Pixel], f32, bool),
    DirectionalBlur(&'a [Pixel], [f32; 2]),
    Normal(&'a [Pixel], f32),
    Curvature(&'a [Pixel], f32),
    Levels(&'a [Pixel], f32, f32, f32),
    GradientMap(&'a [Pixel], Pixel, Pixel),
    Weathering(&'a [Pixel], &'a [Pixel], &'a [Pixel], f32),
    Copy(&'a [Pixel]),
}

impl Kernel<'_> {
    fn execute(
        self,
        [width, height]: [u32; 2],
        wrap: bool,
        cancelled: &mut impl FnMut() -> bool,
        id: NodeId,
    ) -> Result<Vec<Pixel>, GraphError> {
        let mut output = Vec::with_capacity(width as usize * height as usize);
        let index = |x: i32, y: i32| {
            let bound = |v: i32, dim: u32| {
                (if wrap {
                    v.rem_euclid(dim as i32)
                } else {
                    v.clamp(0, dim as i32 - 1)
                }) as usize
            };
            bound(y, height) * width as usize + bound(x, width)
        };
        let sample = |input: &[Pixel], x: f32, y: f32| {
            let (ix, iy) = (x.floor() as i32, y.floor() as i32);
            let (u, v) = (x - ix as f32, y - iy as f32);
            mix(
                mix(input[index(ix, iy)], input[index(ix + 1, iy)], u),
                mix(input[index(ix, iy + 1)], input[index(ix + 1, iy + 1)], u),
                v,
            )
        };
        let blur = |input: &[Pixel], x: f32, y: f32, [dx, dy]: [f32; 2], centered: bool| {
            let mut sum = [0.0; 4];
            for tap in 0..7 {
                let t = tap as f32 / 6.0 - if centered { 0.5 } else { 0.0 };
                let pixel = sample(input, x + dx * width as f32 * t, y + dy * height as f32 * t);
                for i in 0..4 {
                    sum[i] += pixel[i] / 7.0;
                }
            }
            sum[3] = sum[3].min(1.0);
            sum
        };
        for y in 0..height {
            if cancelled() {
                return Err(GraphError::Cancelled);
            }
            for x in 0..width {
                let i = (y * width + x) as usize;
                let cell = |cells: [u32; 2]| (x * cells[0] / width, y * cells[1] / height);
                let uv = || {
                    [
                        (x as f32 + 0.5) / width as f32,
                        (y as f32 + 0.5) / height as f32,
                    ]
                };
                let (ix, iy) = (x as i32, y as i32);
                let gradient = |input: &[Pixel]| {
                    [
                        input[index(ix + 1, iy)][0] - input[index(ix - 1, iy)][0],
                        input[index(ix, iy + 1)][0] - input[index(ix, iy - 1)][0],
                    ]
                };
                let pixel = match &self {
                    Self::Constant(color) => *color,
                    Self::Image(image) => {
                        let x = ((2 * x + 1) * image.size[0]) / (2 * width);
                        let y = ((2 * y + 1) * image.size[1]) / (2 * height);
                        image.pixels[(y * image.size[0] + x) as usize]
                    }
                    Self::Checker(a, b, cells) => {
                        let (x, y) = cell(*cells);
                        if (x + y) % 2 == 0 { *a } else { *b }
                    }
                    Self::Noise(seed, cells) => {
                        let (x, y) = cell(*cells);
                        let mut hash = (x | y << 16) ^ seed;
                        hash = (hash ^ (hash >> 16)).wrapping_mul(0x7feb_352d);
                        hash = (hash ^ (hash >> 15)).wrapping_mul(0x846c_a68b);
                        let gray = ((hash ^ (hash >> 16)) >> 8) as f32 / 16777215.0;
                        [gray, gray, gray, 1.0]
                    }
                    Self::Perlin(seed, cells) => {
                        gray((0.5 + perlin(uv(), *cells, *seed) * 0.5).clamp(0.0, 1.0))
                    }
                    Self::Cells(seed, cells, edge) => {
                        let [a, b] = worley(uv(), *cells, *seed);
                        gray(if *edge { (b - a).min(1.0) } else { a.min(1.0) })
                    }
                    Self::Ridged(seed, cells, octaves) => {
                        gray(ridged(uv(), *cells, *seed, *octaves))
                    }
                    Self::Mix(a, b, factor) => mix(a[i], b[i], *factor),
                    Self::Multiply(a, b) => std::array::from_fn(|c| a[i][c] * b[i][c]),
                    Self::Invert(input) => {
                        let [r, g, b, a] = input[i];
                        [1.0 - r, 1.0 - g, 1.0 - b, a]
                    }
                    Self::Blur(input) => {
                        let mut sum = [0.0; 4];
                        for dy in -1..=1 {
                            for dx in -1..=1 {
                                let p = input[index(x as i32 + dx, y as i32 + dy)];
                                for c in 0..4 {
                                    sum[c] += p[c] / 9.0;
                                }
                            }
                        }
                        sum[3] = sum[3].min(1.0);
                        sum
                    }
                    Self::Warp(input, field, amount, soften) => {
                        let [dx, dy] = gradient(field).map(|v| v.clamp(-1.0, 1.0) * amount);
                        if *soften {
                            blur(input, x as f32, y as f32, [dx, dy], false)
                        } else {
                            sample(
                                input,
                                x as f32 - dx * width as f32,
                                y as f32 - dy * height as f32,
                            )
                        }
                    }
                    Self::DirectionalBlur(input, delta) => {
                        blur(input, x as f32, y as f32, *delta, true)
                    }
                    Self::Normal(input, strength) => {
                        let [dx, dy] = gradient(input).map(|v| -v * strength);
                        let half_inv = 0.5 / (dx * dx + dy * dy + 1.0).sqrt();
                        [
                            0.5 + dx * half_inv,
                            0.5 + dy * half_inv,
                            0.5 + half_inv,
                            1.0,
                        ]
                    }
                    Self::Curvature(input, strength) => {
                        let sides = input[index(ix - 1, iy)][0]
                            + input[index(ix + 1, iy)][0]
                            + input[index(ix, iy - 1)][0]
                            + input[index(ix, iy + 1)][0];
                        gray((0.5 + (4.0 * input[i][0] - sides) * strength).clamp(0.0, 1.0))
                    }
                    Self::Levels(input, low, high, power) => {
                        let mut pixel = input[i];
                        for value in &mut pixel[..3] {
                            *value = ((*value - low) / (high - low)).clamp(0.0, 1.0).powf(*power);
                        }
                        pixel
                    }
                    Self::GradientMap(input, low, high) => {
                        mix(*low, *high, input[i][0].clamp(0.0, 1.0))
                    }
                    Self::Weathering(a, b, mask, amount) => {
                        mix(a[i], b[i], mask[i][0].clamp(0.0, 1.0) * amount)
                    }
                    Self::Copy(input) => input[i],
                };
                if !valid_pixel(pixel) {
                    return Err(GraphError::InvalidNode(id));
                }
                output.push(pixel);
            }
        }
        Ok(output)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{MaterialGraph, Node};

    fn program(nodes: Vec<Node>, tileable: bool) -> MaterialGraph {
        MaterialGraph {
            tileable,
            nodes,
            outputs: BTreeMap::from([("map".into(), 1)]),
        }
    }

    fn request() -> Request {
        Request {
            output: "map".into(),
            tile: 1001,
            size: [4, 1],
            frame: 1,
            role: Role::Data,
            parameters: BTreeMap::new(),
            images: BTreeMap::new(),
        }
    }

    #[test]
    fn validates_cycles_and_missing_links() {
        let first = Node {
            id: 1,
            op: Operation::Invert { source: 2 },
        };
        assert_eq!(
            program(vec![first.clone()], true).compile().unwrap_err(),
            GraphError::MissingNode(2)
        );
        let second = Node {
            id: 2,
            op: Operation::Invert { source: 1 },
        };
        assert_eq!(
            program(vec![first, second], true).compile().unwrap_err(),
            GraphError::Cycle(1)
        );
    }

    #[test]
    fn previews_the_filter_chain_and_reports_cancelled_topological_cooks() {
        let graph = crate::read_package(
            crate::PackageFormat::AlloyJson,
            br#"{"tileable":true,"nodes":[
                {"id":1,"op":{"kind":"perlin","seed":12,"cells":[4,4]}},
                {"id":2,"op":{"kind":"voronoi","seed":34,"cells":[4,4]}},
                {"id":3,"op":{"kind":"cellular","seed":34,"cells":[4,4]}},
                {"id":4,"op":{"kind":"ridged","seed":56,"cells":[4,4],"octaves":4}},
                {"id":5,"op":{"kind":"warp","source":1,"field":2,"amount":0.16}},
                {"id":6,"op":{"kind":"slope_blur","source":5,"field":4,"amount":0.3}},
                {"id":7,"op":{"kind":"directional_blur","source":6,"angle":0.3,"amount":0.3}},
                {"id":8,"op":{"kind":"curvature","source":7,"strength":2.0}},
                {"id":9,"op":{"kind":"levels","source":3,"low":0.1,"high":0.9,"gamma":2.0}},
                {"id":10,"op":{"kind":"gradient_map","source":8,"low":[0,0,0,1],"high":[1,0.5,0,1]}},
                {"id":11,"op":{"kind":"weathering","a":10,"b":7,"mask":9,"amount":0.7}},
                {"id":12,"op":{"kind":"reroute","source":11}}],
                "outputs":{"map":12}}"#,
        )
        .unwrap();
        let mut req = request();
        req.size = [32, 32];
        let previews = graph.previews(&req).unwrap();
        assert_ne!(previews[&1], previews[&5]);
        assert_ne!(previews[&2], previews[&3]);
        assert_ne!(previews[&5], previews[&6]);
        assert_ne!(previews[&6], previews[&7]);
        assert_eq!(previews[&11], previews[&12]);
        let mut cache = CookCache::new(graph);
        let done = std::cell::Cell::new(0);
        assert_eq!(
            cache.cook_progress(
                req.clone(),
                || done.get() == 5,
                |n, total| {
                    assert_eq!(total, 12);
                    done.set(n);
                }
            ),
            Err(GraphError::Cancelled),
        );
        assert_eq!(cache.cook(req.clone(), || false).unwrap(), previews[&12]);
        req.tile = 1002;
        assert_eq!(cache.cook(req, || false).unwrap(), previews[&12]);
    }

    #[test]
    fn tileable_blur_wraps_at_both_edges() {
        let nodes = vec![
            Node {
                id: 1,
                op: Operation::Blur { source: 2 },
            },
            Node {
                id: 2,
                op: Operation::Checker {
                    a: [1.0; 4],
                    b: [0.0, 0.0, 0.0, 1.0],
                    cells: [2, 1],
                },
            },
        ];
        let cook = |wrap| {
            CookCache::new(program(nodes.clone(), wrap).compile().unwrap())
                .cook(request(), || false)
                .unwrap()
        };
        assert!((cook(true)[0][0] - 2.0 / 3.0).abs() < 1e-6);
        assert!((cook(true)[3][0] - 1.0 / 3.0).abs() < 1e-6);
        assert_eq!(cook(false)[3][0], 0.0);
    }

    #[test]
    fn cache_tracks_frame_tile_resolution_and_role_and_survives_cancellation() {
        let mut cook = CookCache::new(
            program(
                vec![Node {
                    id: 1,
                    op: Operation::Frame {
                        scale: 0.25,
                        offset: 0.0,
                    },
                }],
                true,
            )
            .compile()
            .unwrap(),
        );
        let mut request = request();
        let first = cook.cook(request.clone(), || false).unwrap();
        assert!(Arc::ptr_eq(
            &first,
            &cook.cook(request.clone(), || false).unwrap()
        ));
        request.frame = 2;
        request.tile = 1011;
        request.size = [3, 2];
        request.role = Role::SceneLinear;
        let mut checks = 0;
        assert_eq!(
            cook.cook(request.clone(), || {
                checks += 1;
                checks >= 3
            })
            .unwrap_err(),
            GraphError::Cancelled
        );
        assert!(Arc::ptr_eq(&first, &cook.last.as_ref().unwrap().1));
        assert_eq!(
            &*cook.cook(request, || false).unwrap(),
            &[[0.5, 0.5, 0.5, 1.0]; 6]
        );
    }

    #[test]
    fn changed_image_and_parameter_values_invalidate_the_cook() {
        let mut cook = CookCache::new(
            program(
                vec![
                    Node {
                        id: 1,
                        op: Operation::Multiply { a: 2, b: 3 },
                    },
                    Node {
                        id: 2,
                        op: Operation::Image {
                            name: "albedo".into(),
                        },
                    },
                    Node {
                        id: 3,
                        op: Operation::Parameter {
                            name: "gain".into(),
                            default: [1.0; 4],
                        },
                    },
                ],
                false,
            )
            .compile()
            .unwrap(),
        );
        let mut req = request();
        assert_eq!(
            cook.cook(req.clone(), || false).unwrap_err(),
            GraphError::MissingImage("albedo".into())
        );
        req.images.insert(
            "albedo".into(),
            ImageInput {
                pixels: Arc::from([[0.4, 0.8, 0.2, 1.0]]),
                tile: 1001,
                size: [1, 1],
                role: Role::SceneLinear,
            },
        );
        assert_eq!(
            cook.cook(req.clone(), || false).unwrap()[3],
            [0.4, 0.8, 0.2, 1.0]
        );
        req.parameters.insert("gain".into(), [0.5, 0.25, 1.0, 1.0]);
        req.images.get_mut("albedo").unwrap().pixels = Arc::from([[0.2, 0.4, 0.8, 0.5]]);
        assert_eq!(cook.cook(req, || false).unwrap()[3], [0.1, 0.1, 0.8, 0.5]);
    }
}
