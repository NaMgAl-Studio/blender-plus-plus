/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include "eevee_hybrid_raycast_shared.hh"
namespace eevee {
/* Mutually exclusive with the old query-lit shadow capture. The node-query
 * variant owns exactly its old engine slots5/7, not sampling6 or draw8-11. */
/* Reserved before material textures are allocated. Only Source query variants
 * bind this actual owned sidecar; ordinary/Enhanced shaders never require it.
 * Slots15/16 belong to planar probes and17..19 to GBuffer: never steal them. */
struct HybridSourceIdentity {
  [[sampler(20)]] usampler2D source_primitive_tx;
};
struct HybridNodeQueryCapture {
  [[push_constant]] const int node_query_capacity;
  [[storage(5, read_write)]] HybridNodeQueryHeader &node_query_header;
  [[storage(7, read_write)]] HybridNodeQueryRecord (&node_query_records)[];
};
}  // namespace eevee
uint hybrid_node_index_decode(float2 encoded)
{
  return uint(encoded.x) | (uint(encoded.y) << 16u);
}
float2 hybrid_node_index_encode(uint index)
{
  return float2(float(index & 65535u), float(index >> 16u));
}
HybridNodeQueryRecord hybrid_node_query_empty_record()
{
  HybridNodeQueryRecord r;
  r.identity = uint4(0u); r.origin = r.direction = float4(0.0f);
  r.shadow.origin = r.shadow.direction = float4(0.0f);
  r.shadow.identity = r.shadow.evaluation = uint4(0u);
  r.shadow.parameters = r.shadow.shading_position = float4(0.0f);
  r.shadow.geometric_normal = r.shadow.shading_normal = r.shadow.joint_visibility = float4(0.0f);
  r.result = r.hit_position = r.hit_normal = r.attribute_value = float4(0.0f);
  return r;
}
bool hybrid_node_query_same_inputs(HybridNodeQueryRecord a, HybridNodeQueryRecord b)
{
  if (a.identity.x == 4u) {
    /* Source authorization must not mask an altered original screen result. */
    if (!all(equal(floatBitsToUint(a.result.xyz),floatBitsToUint(b.result.xyz))) ||
        !all(equal(floatBitsToUint(a.hit_position),floatBitsToUint(b.hit_position))) ||
        !all(equal(floatBitsToUint(a.hit_normal),floatBitsToUint(b.hit_normal)))) { return false; }
  }
  return all(equal(a.identity,b.identity)) &&
      all(equal(floatBitsToUint(a.origin),floatBitsToUint(b.origin))) &&
      all(equal(floatBitsToUint(a.direction),floatBitsToUint(b.direction))) &&
      all(equal(floatBitsToUint(a.shadow.origin),floatBitsToUint(b.shadow.origin))) &&
      all(equal(floatBitsToUint(a.shadow.direction),floatBitsToUint(b.shadow.direction))) &&
      all(equal(a.shadow.identity,b.shadow.identity)) && all(equal(a.shadow.evaluation,b.shadow.evaluation)) &&
      all(equal(floatBitsToUint(a.shadow.parameters),floatBitsToUint(b.shadow.parameters))) &&
      all(equal(floatBitsToUint(a.shadow.shading_position),floatBitsToUint(b.shadow.shading_position))) &&
      all(equal(floatBitsToUint(a.shadow.geometric_normal),floatBitsToUint(b.shadow.geometric_normal))) &&
      all(equal(floatBitsToUint(a.shadow.shading_normal),floatBitsToUint(b.shadow.shading_normal)));
}
HybridNodeQueryRecord hybrid_node_query_record(HybridNodeQueryRecord request, uint &index)
{
  [[resource_table]] eevee::HybridNodeQueryCapture &capture = resource_table_get(eevee::HybridNodeQueryCapture);
  index = atomicAdd(capture.node_query_header.count,1u);
  if (index >= uint(capture.node_query_capacity)) {
    atomicAdd(capture.node_query_header.pending,1u); return request;
  }
  if (index < capture.node_query_header.prefix_size) {
    const HybridNodeQueryRecord expected = capture.node_query_records[index];
    if (!hybrid_node_query_same_inputs(request,expected) || expected.result.w != 1.0f) {
      atomicAdd(capture.node_query_header.replay_mismatch,1u); return request;
    }
    return expected;
  }
  capture.node_query_records[index] = request;
  atomicAdd(capture.node_query_header.pending,1u);
  return request;
}
void hybrid_node_raycast_geometry(float2 key, float3 position, float3 direction,
                                  float length, float only_local,
                                  float &is_hit, float &is_self, float &distance,
                                  float3 &hit_position, float3 &hit_normal, float2 &token)
{
  HybridNodeQueryRecord request = hybrid_node_query_empty_record();
  request.identity = uint4(1u,hybrid_node_index_decode(key),0xffffffffu,1u);
  request.origin = float4(position,length); request.direction = float4(direction,only_local);
  request.result.z = length; /* exact native miss default, never final until authorized. */
  uint index;
  const HybridNodeQueryRecord result = hybrid_node_query_record(request,index);
  is_hit = result.result.x; is_self = result.result.y; distance = result.result.z;
  hit_position = result.hit_position.xyz; hit_normal = result.hit_normal.xyz;
  token = hybrid_node_index_encode(index);
}
float3 hybrid_node_raycast_attribute(float2 key, float2 token)
{
  [[resource_table]] eevee::HybridNodeQueryCapture &capture = resource_table_get(eevee::HybridNodeQueryCapture);
  HybridNodeQueryRecord request = hybrid_node_query_empty_record();
  const uint parent = hybrid_node_index_decode(token);
  request.identity = uint4(2u,hybrid_node_index_decode(key),parent,1u);
  if (parent < uint(capture.node_query_capacity)) {
    const HybridNodeQueryRecord geometry = capture.node_query_records[parent];
    request.origin = geometry.origin; request.direction = geometry.direction;
  }
  uint index;
  return hybrid_node_query_record(request,index).attribute_value.xyz;
}
float3 hybrid_node_query_shadow(HybridShadowRayRecord shadow, float3 original_visibility)
{
  HybridNodeQueryRecord request = hybrid_node_query_empty_record();
  request.identity = uint4(3u,0u,0xffffffffu,1u); request.shadow = shadow;
  request.result = float4(original_visibility,0.0f);
  uint index;
  return hybrid_node_query_record(request,index).result.xyz;
}


/* Source resource lookup must stay in its own helper. BSL wraps an entire
 * function body in CREATE_INFO guards for every resource_table used within it;
 * putting this lookup into a common node/evaluator disables its Enhanced path. */

#ifdef MAT_HYBRID_SOURCE_VIEW
uint4 hybrid_source_identity_at_texel(int2 hit_texel, uint object_id)
{
  [[resource_table]] const eevee::HybridSourceIdentity &source = resource_table_get(eevee::HybridSourceIdentity);
  const uint2 primitive = texelFetch(source.source_primitive_tx,hit_texel,0).xy;
  return uint4(object_id,primitive.x,primitive.y,1u);
}
#endif

/* ABI1 tape/op4, payload1: read-only original screen result and same-covered
 * identity. This never requests native world geometry or changes graph outputs. */
void hybrid_node_source_observe(float2 key, float3 position, float3 direction,
                                float length, float only_local, bool is_hit, bool self_hit,
                                float hit_distance, float3 hit_position, float3 hit_normal,
                                uint4 hit_identity, int2 hit_texel,
                                float2 &token)
{
  HybridNodeQueryRecord request = hybrid_node_query_empty_record();
  request.identity = uint4(4u, hybrid_node_index_decode(key), 0xffffffffu, 1u);
  request.origin = float4(position, length); request.direction = float4(direction, only_local);
  [[resource_table]] const eevee::HybridSourceIdentity &source = resource_table_get(eevee::HybridSourceIdentity);
  const int2 extent = textureSize(source.source_primitive_tx,0);
  request.shadow.identity = hit_identity;
  request.shadow.evaluation = uint4(uint(hit_texel.x),uint(hit_texel.y),uint(extent.x),uint(extent.y));
  request.result = float4(is_hit ? 1.0f : 0.0f, self_hit ? 1.0f : 0.0f, hit_distance, 0.0f);
  request.hit_position = float4(hit_position,0.0f); request.hit_normal = float4(hit_normal,0.0f);
  uint index;
  /* Authorization is observational: the original values above remain the node
   * outputs even during provisional/replayed draws. No response BSDF is used. */
  hybrid_node_query_record(request,index);
  token = hybrid_node_index_encode(index);
}
