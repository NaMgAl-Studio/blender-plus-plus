# Alloy Deform

In the 3D Viewport sidebar, open **Alloy → Alloy Deform**. Set each participating
mesh to **Cloth**, **Soft Body**, or **Collider** in the active view layer.
An optional vertex group selects pins. Leave **Pin Target** unset to sample
the body's own evaluated mesh, or select a mesh with matching vertex order
and connectivity. Animated colliders and pin targets must keep their topology
throughout the run.

**Preview Deformation** plays a wire preview over the scene's frame range (or its
preview range). Esc stops the run and restores the original frame. **Bake PC2**
creates an output collection with native Mesh Cache modifiers. Keep its external
cache directory with the blend file; Blender undo does not delete cache files.
**Bake Shape Keys** stores smaller bakes in the blend file. Both leave the
original objects and their modifiers unchanged. If cloth tears, the output's
Geometry Nodes modifier removes each affected face from the first torn frame.

The elastic solver works offline without weights. **Neural Optimizer** takes an
explicit local, non-executable `.npz` tensor archive and an optional SHA-256
digest. Pickled checkpoints and unrecognized tensors are rejected. No weights
or vendor binaries are bundled, and the solver never downloads them.

## Design and provenance

`World` couples triangle cloth and tetrahedral soft bodies in Z-up world space.
It advances complete frames transactionally, with optional graph-network updates
and swept vertex/face and edge/edge contact truncation. The C ABI sends only
bounded value data to a cancellable worker. The Blender main thread samples
evaluated geometry and owns all output datablocks.

The implementation was written in Rust from the behavior of
[Ni-zav/nedo-blender](https://github.com/Ni-zav/nedo-blender/tree/0257afc6a443a19b1e018721c6d75a62e235636a)
(GPL-3.0-or-later). The checkpoint format follows
[Neural Deformable Optimizer](https://github.com/zhojyu/nedo) by Jingyu Zhou,
Chenyang Zhou, Junjie Cao, Miles Macklin, and Anka He Chen. Swept contact
truncation follows the Divide and Truncate method used by
[Newton](https://github.com/newton-physics/newton). Those references are
Apache-2.0; no source or checkpoint assets from them are distributed here.
