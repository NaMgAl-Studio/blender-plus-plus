/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: Apache-2.0 */
#pragma once
#include "kernel/hybrid_types.h"
#include "kernel/geom/shader_data.h"
#include "kernel/svm/raycast.h"

CCL_NAMESPACE_BEGIN
ccl_device void hybrid_raycast_evaluate(KernelGlobals kg,
                                       const HybridRaycastInput *input,
                                       HybridRaycastOutput *output,
                                       HybridRaycastAttributeOutput *attributes)
{
  *output = HybridRaycastOutput{};
  if (!isfinite_safe(input->position) || !isfinite_safe(input->direction) ||
      !isfinite_safe(input->distance) || !isfinite_safe(input->bump_filter_width) || input->bump_filter_width < 0 ||
      (input->distance > 0 && len_squared(input->direction) == 0) ||
      input->caller_intersection.object == OBJECT_NONE || input->caller_intersection.prim == PRIM_NONE ||
      input->expected_caller_shader == SHADER_NONE ||
      (input->attribute_count && (!input->attributes || !attributes))) { return; }
  for (uint i = 0; i < input->attribute_count; i++) {
    attributes[i] = HybridRaycastAttributeOutput{};
    if (input->attributes[i].id > uint64_t(0x7fffffffu) ||
        input->attributes[i].output_type > uint8_t(NODE_ATTR_OUTPUT_FLOAT_ALPHA)) { return; }
  }
#ifdef __SHADER_RAYTRACE__
  ShaderDataTinyStorage caller_storage;
  ShaderData &caller = *AS_SHADER_DATA(&caller_storage);
  shader_setup_from_ray(kg, &caller, &input->caller_ray, &input->caller_intersection);
  if ((caller.shader & SHADER_MASK) != input->expected_caller_shader) {
    output->status = HybridRaycastStatus::CallerMismatch; return;
  }
  output->caller.status = HybridSurfaceStatus::Hit;
  output->caller.intersection = input->caller_intersection;
  output->caller.shader = caller.shader & SHADER_MASK;
  output->caller.position = caller.P; output->caller.normal = caller.N;
  output->caller.geometric_normal = caller.Ng;
  output->hit_distance = input->distance;
  ShaderDataTinyStorage hit_storage;
  ShaderData &hit = *AS_SHADER_DATA(&hit_storage);
  if (!svm_raycast(kg, nullptr, &caller, input->position, input->direction,
                  input->distance, input->only_local, input->bump_filter_width, hit)) {
    output->status = HybridRaycastStatus::Miss; return;
  }
  output->status = HybridRaycastStatus::Hit;
  output->self_hit = caller.object == hit.object;
  output->hit_distance = hit.ray_length;
  output->hit_position = input->position + input->direction * hit.ray_length;
  output->hit_normal = hit.N;
  output->hit.status = HybridSurfaceStatus::Hit;
  output->hit.shader = hit.shader & SHADER_MASK;
  output->hit.position = hit.P; output->hit.normal = hit.N; output->hit.geometric_normal = hit.Ng;
  output->hit.intersection = {hit.ray_length, hit.u, hit.v, hit.prim, hit.object, hit.type};
  for (uint i = 0; i < input->attribute_count; i++) {
    SVMNodeAttr node = {};
    node.attr = int(input->attributes[i].id);
    node.output_type = NodeAttributeOutputType(input->attributes[i].output_type);
    node.bump_offset = NODE_BUMP_OFFSET_CENTER;
    NodeAttributeOutputType type;
    const AttributeDescriptor desc = svm_node_attr_init(kg, &hit, node, &type);
    attributes[i].found = is_attribute_found(desc);
    /* Keep exact native missing-attribute and Alpha conversion behavior. A host
     * sync-omission check must run before interpreting absence as genuine. */
    float3 value = svm_node_attr_surface_eval<float3>(kg, &hit, node, type, desc);
    if (type != NODE_ATTR_OUTPUT_FLOAT3) { value = make_float3(average(value)); }
    attributes[i].value = value;
  }
#else
  output->status = HybridRaycastStatus::UnsupportedKernel;
#endif
}
CCL_NAMESPACE_END
