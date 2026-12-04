/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once

#include <cstdint>
#include <string>
#include <string_view>
#include "BLI_span.hh"

namespace blender {
struct GPUMaterial;
struct bNode;

/* A synchronous graph-construction scope, not a runtime/evaluation service.
 * Material variants retain a value copy. No thread-local state is consulted by
 * deferred shader compilation or by a different renderer's ordinary material. */
class GPUMaterialHybridQueryScope {
  bool previous_;
 public:
  explicit GPUMaterialHybridQueryScope(bool enabled);
  ~GPUMaterialHybridQueryScope();
  GPUMaterialHybridQueryScope(const GPUMaterialHybridQueryScope &) = delete;
  GPUMaterialHybridQueryScope &operator=(const GPUMaterialHybridQueryScope &) = delete;
};

enum class GPUHybridRaycastOperation : uint32_t { Geometry = 1, Attribute = 2 };

/* Compiler metadata, never a scene-epoch/caller/target identity. Inlined nodes
 * can have different identifiers from their original group members. The query
 * service must bind the full material/epoch separately, not infer it from this. */
struct GPUHybridRaycastItem {
  GPUHybridRaycastOperation operation = GPUHybridRaycastOperation::Geometry;
  int32_t compiled_node_identifier = 0;
  int32_t item_identifier = -1;
  uint32_t native_output_type = 0; /* 0 vector, 1 float, 2 alpha. */
  std::string compiled_node_name;
  std::string attribute_name;
  bool dynamic_attribute_name = false;
};

bool GPU_material_hybrid_query_get(const GPUMaterial *material);
uint32_t GPU_material_hybrid_raycast_register(GPUMaterial *material,
                                             const bNode &compiled_node,
                                             GPUHybridRaycastOperation operation,
                                             int32_t item_identifier,
                                             uint32_t native_output_type,
                                             std::string_view attribute_name,
                                             bool dynamic_attribute_name);
Span<GPUHybridRaycastItem> GPU_material_hybrid_raycast_items(const GPUMaterial *material);
std::string_view GPU_material_hybrid_query_error(const GPUMaterial *material);
}  // namespace blender
