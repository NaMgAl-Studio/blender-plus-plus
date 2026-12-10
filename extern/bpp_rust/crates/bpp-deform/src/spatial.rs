// SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
// SPDX-License-Identifier: GPL-3.0-or-later

use glam::Vec3;
use std::ops::{ControlFlow, Range};

#[derive(Clone, Copy)]
pub(crate) struct Bounds {
    pub lo: Vec3,
    pub hi: Vec3,
}

impl Bounds {
    pub fn point(p: Vec3) -> Self {
        Self { lo: p, hi: p }
    }

    fn union(self, other: Self) -> Self {
        Self {
            lo: self.lo.min(other.lo),
            hi: self.hi.max(other.hi),
        }
    }

    pub fn swept<const N: usize>(ids: [usize; N], start: &[Vec3], end: &[Vec3]) -> Self {
        ids.into_iter().fold(Self::point(start[ids[0]]), |b, i| {
            b.union(Self::point(start[i])).union(Self::point(end[i]))
        })
    }

    pub fn padded(self, r: f32) -> Self {
        Self {
            lo: self.lo - Vec3::splat(r),
            hi: self.hi + Vec3::splat(r),
        }
    }

    pub fn overlaps(self, other: Self) -> bool {
        self.lo.cmple(other.hi).all() && self.hi.cmpge(other.lo).all()
    }

    pub fn distance_squared(self, p: Vec3) -> f32 {
        (p - p.clamp(self.lo, self.hi)).length_squared()
    }

    // The cage uses a fixed ray whose three direction components are nonzero.
    pub fn intersects_ray(self, origin: Vec3, inverse_dir: Vec3) -> bool {
        let a = (self.lo - origin) * inverse_dir;
        let b = (self.hi - origin) * inverse_dir;
        a.max(b).min_element() >= a.min(b).max_element().max(0.0)
    }
}

enum Contents {
    Leaf(Range<usize>),
    Branch(Box<[Node; 2]>),
}

struct Node {
    bounds: Bounds,
    contents: Contents,
}

#[derive(Default)]
pub(crate) struct Bvh {
    root: Option<Node>,
    leaves: Vec<(usize, Bounds)>,
}

impl Bvh {
    pub fn new(bounds: impl IntoIterator<Item = Bounds>) -> Self {
        let mut leaves: Vec<_> = bounds.into_iter().enumerate().collect();
        let root = (!leaves.is_empty()).then(|| Self::split(&mut leaves, 0));
        Self { root, leaves }
    }

    fn split(leaves: &mut [(usize, Bounds)], first: usize) -> Node {
        let bounds = leaves.iter().fold(leaves[0].1, |a, (_, b)| a.union(*b));
        let contents = if leaves.len() <= 8 {
            Contents::Leaf(first..first + leaves.len())
        } else {
            let axis = (bounds.hi - bounds.lo).max_position();
            let middle = leaves.len() / 2;
            leaves.select_nth_unstable_by(middle, |(i, a), (j, b)| {
                (a.lo[axis] + a.hi[axis])
                    .total_cmp(&(b.lo[axis] + b.hi[axis]))
                    .then(i.cmp(j))
            });
            let (left, right) = leaves.split_at_mut(middle);
            Contents::Branch(Box::new([
                Self::split(left, first),
                Self::split(right, first + middle),
            ]))
        };
        Node { bounds, contents }
    }

    pub fn visit<T>(
        &self,
        overlaps: impl Fn(Bounds) -> bool,
        mut visit: impl FnMut(usize) -> ControlFlow<T>,
    ) -> ControlFlow<T> {
        if let Some(node) = &self.root {
            self.visit_node(node, &overlaps, &mut visit)?;
        }
        ControlFlow::Continue(())
    }

    fn visit_node<T>(
        &self,
        node: &Node,
        overlaps: &impl Fn(Bounds) -> bool,
        visit: &mut impl FnMut(usize) -> ControlFlow<T>,
    ) -> ControlFlow<T> {
        if overlaps(node.bounds) {
            match &node.contents {
                Contents::Leaf(range) => {
                    for &(i, bounds) in &self.leaves[range.clone()] {
                        if overlaps(bounds) {
                            visit(i)?;
                        }
                    }
                }
                Contents::Branch(children) => {
                    for child in children.iter() {
                        self.visit_node(child, overlaps, visit)?;
                    }
                }
            }
        }
        ControlFlow::Continue(())
    }

    pub fn nearest(&self, p: Vec3, mut distance: impl FnMut(usize) -> f32) -> Option<usize> {
        let best_squared = std::cell::Cell::new(f32::INFINITY);
        let mut best = None;
        let _ = self.visit(
            |bounds| bounds.distance_squared(p) <= best_squared.get(),
            |index| {
                let d = distance(index);
                if d < best_squared.get()
                    || (d == best_squared.get() && best.is_some_and(|i| index < i))
                {
                    best_squared.set(d);
                    best = Some(index);
                }
                ControlFlow::<()>::Continue(())
            },
        );
        best
    }
}
