/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once

#include <array>
#include <string>
#include <vector>

#include "hybrid/hybrid_contract.hh"
#include "BLI_math_matrix_types.hh"

namespace blender {
struct Depsgraph;
struct Object;
struct Mesh;
struct Material;
namespace render::hybrid {

/* Session identities, not file-stable asset identities. Keep the complete key alongside its
 * compact ID; no reuse of shading/history across epochs is authorized by a matching hash alone. */
struct InstanceRecord {
  uint64_t id;
  uint32_t object_uid;
  uint32_t parent_uid;
  std::array<int, 8> persistent_id;
  bool is_instance;
  std::string object_name;
};
struct PrimitiveBinding {
  int face_index;
  std::array<int, 3> corners;
};
/* Borrowed only for this evaluated snapshot's synchronous adapter call. Never cache
 * these pointers across depsgraph updates or serialize them. Dupli transforms are copied. */
struct RuntimePrimitiveBinding {
  Object *object;
  const Mesh *mesh;
  Material *material;
  float4x4 object_to_world;
};
struct SceneSyncResult {
  Snapshot snapshot = {};
  bool render_evaluation = false;
  std::vector<InstanceRecord> instances;
  std::vector<PrimitiveBinding> primitives;
  std::vector<RuntimePrimitiveBinding> runtime_primitives;
  std::vector<std::string> material_names;
  std::vector<std::string> errors;
  bool ok() const
  {
    return errors.empty();
  }
};

/* Conservative full resynchronization of evaluated mesh surfaces. Every attempt gets a new
 * process-local epoch; no pointer cache survives a depsgraph update. Unsupported geometry is
 * diagnosed, never silently omitted. This does NOT evaluate shader displacement, motion samples,
 * lights, volumes, closures or shadows. Those remain required subsequent P1/P3 work. */
SceneSyncResult sync_depsgraph(Depsgraph *depsgraph, bool allow_viewport = false);
/* Debug serialization of the same scene builder used by the native diagnostic engine. */
std::string debug_depsgraph_snapshot(Depsgraph *depsgraph, bool allow_viewport);
/* Runs real EV GPU node graphs for explicit diagnostic queries, not a Beauty render. */
std::string debug_depsgraph_eevee_queries(Depsgraph *depsgraph, const char *queries_json);

}  // namespace render::hybrid
}  // namespace blender
