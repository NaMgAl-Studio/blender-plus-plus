/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include "infos/eevee_nodetree_infos.hh"
VERTEX_SHADER_CREATE_INFO(eevee_nodetree)
#include "eevee_hybrid_query_shared.bsl.hh"
#include "draw_model.bsl.hh"
#include "eevee_pipeline.bsl.hh"
#include "eevee_attributes_mesh_lib.glsl"
#include "eevee_nodetree_vert_lib.glsl"
#include "gpu_shader_math_vector_safe_lib.glsl"
namespace eevee {
[[vertex]] void hybrid_query_vertex([[resource_table]] const HybridQuery &query,
                                    [[resource_table]] const PipelineConstants & /*pipeline*/,
                                    [[resource_table]] const draw::Model &models,
                                    [[resource_table]] const draw::Infos &infos,
                                    [[resource_table]] const draw::Resource &resources,
                                    [[instance_index]] const int instance_index,
                                    [[vertex_id]] const int vertex_id,
                                    [[in]] const HybridQueryVertexInput &vertex,
                                    [[position]] float4 &position)
{
  const draw::ID id = resources.get(instance_index);
  const uint resource_id = id.resource_id<1>();
  const ObjectMatrices object = models.get(resource_id);
  const ObjectInfos object_info = infos.get(resource_id);
  auto &interp = interface_get(eevee_geom_iface_info, interp);
  auto &interp_flat = interface_get(eevee_geom_iface_info, interp_flat);
  interp_flat.resource_id_raw = id.raw_id;
  interp.P = object.point_object_to_world(vertex.pos);
  interp.N = safe_normalize(object.normal_object_to_world(vertex.nor));
  const float3 orco = vertex.pos * object_info.orco_mul + object_info.orco_add;
  attrib_load(MeshVertex{vertex.pos, to_float3x3(object.model_inverse), orco});
  int v = vertex_id % 3;
  if (query.query_geometric_normal.w > 0.0f) { v = (v == 1) ? 2 : (v == 2) ? 1 : 0; }
  position = float4(float((v & 1) << 2) - 1.0f,
                    float((v & 2) << 1) - 1.0f, 0.0f, 1.0f);
}
}  // namespace eevee
