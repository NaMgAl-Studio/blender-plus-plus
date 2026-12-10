# Alloy Deform checkpoint attribution

`learned_optimizer.npz` contains the pretrained weights for Neural Deformable
Optimizer by Jingyu Zhou, Chenyang Zhou, Junjie Cao, Miles Macklin, and Anka He
Chen (Dalian University of Technology and NVIDIA). The original
[`2026-12-05.pt`](https://github.com/zhojyu/nedo/blob/ef77a7c9738d705e24c7d5644e4ef968ea6f485a/checkpoints/2026-12-05.pt)
is released with the upstream project under
[Apache-2.0](https://github.com/zhojyu/nedo/blob/ef77a7c9738d705e24c7d5644e4ef968ea6f485a/LICENSE).
The Apache license accompanies this asset in the installation.

[Ni-zav and contributors](https://github.com/Ni-zav/nedo-blender) converted the
weights to a non-executable NumPy archive with 24 float32 tensors and 113,574
parameters. Alloy redistributed that archive byte-for-byte under a different
filename. See `manifest.sha256` for its checksum and the accompanying
`THIRD_PARTY_NOTICES.md` for source and conversion provenance.
