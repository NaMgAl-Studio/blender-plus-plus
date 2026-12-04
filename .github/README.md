# Blender++

Blender++ is a planned hybrid workstation based on Blender 5.3. It keeps Blender's C++ core
and `.blend` data model while introducing Rust/`egui` editor regions and creative-workstation
subsystems.

This branch establishes the Rust workspace and its integration boundaries. Production GPU
compositing, editor replacements, painting tools, and renderer integrations remain in
development; Python `bl_ui` panels and Blender's existing render/audio systems remain in place.

- **Project overview, build prerequisites, feature direction, and roadmap:** [README.md](../README.md)
- **Development conventions and verification commands:** [AGENTS.md](../AGENTS.md)
- **Rust workspace:** [`extern/bpp_rust/`](../extern/bpp_rust/)
- **Build setup:** [Blender developer build instructions](https://developer.blender.org/docs/handbook/building_blender/)

The Blender++ core is GPL-3.0-or-later. Dependencies and adaptations must preserve their
upstream notices and remain license-compatible.
