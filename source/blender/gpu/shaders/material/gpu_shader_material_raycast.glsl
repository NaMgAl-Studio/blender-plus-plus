/* SPDX-FileCopyrightText: 2025 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

[[node]]
void node_raycast(float3 position,
                  float3 direction,
                  float length,
                  float &is_hit,
                  float &is_self_hit,
                  float &hit_distance,
                  float3 &hit_position,
                  float3 &hit_normal)
{
  bool hit = false;
  bool self_hit = false;
  raycast_eval(
      position, direction, length, false, hit, self_hit, hit_distance, hit_position, hit_normal);
  is_hit = hit ? 1.0f : 0.0f;
  is_self_hit = self_hit ? 1.0f : 0.0f;
}

[[node]]
void node_raycast_only_local(float3 position,
                             float3 direction,
                             float length,
                             float &is_hit,
                             float &is_self_hit,
                             float &hit_distance,
                             float3 &hit_position,
                             float3 &hit_normal)
{
  bool hit = false;
  bool self_hit = false;
  raycast_eval(
      position, direction, length, true, hit, self_hit, hit_distance, hit_position, hit_normal);
  is_hit = hit ? 1.0f : 0.0f;
  is_self_hit = self_hit ? 1.0f : 0.0f;
}

/* Query-aware functions never replace the ordinary EV node functions above.
 * Source geometry still calls the original evaluator; Source attributes retain
 * the original zero definition. Enhanced consumes authorized native responses. */
[[node]]
void node_hybrid_raycast(float2 key, float3 position, float3 direction, float length,
                        float only_local, float &is_hit, float &is_self,
                        float &hit_distance, float3 &hit_position, float3 &hit_normal,
                        float2 &token)
{
#ifdef MAT_HYBRID_NODE_QUERIES
  if (g_hybrid_node_flags.x == 1u) {
    hybrid_node_raycast_geometry(key,position,direction,length,only_local,
                                is_hit,is_self,hit_distance,hit_position,hit_normal,token);
    return;
  }
#endif
  bool hit = false, self_hit = false;
#ifdef MAT_HYBRID_SOURCE_VIEW
  uint4 identity;
  int2 texel;
  raycast_eval_identity(position,direction,length,only_local != 0.0f,hit,self_hit,
                       hit_distance,hit_position,hit_normal,identity,texel);
  hybrid_node_source_observe(key,position,direction,length,only_local,hit,self_hit,
                            hit_distance,hit_position,hit_normal,identity,texel,token);
#else
  raycast_eval(position,direction,length,only_local != 0.0f,hit,self_hit,
               hit_distance,hit_position,hit_normal);
  token = float2(0.0f);
#endif
  is_hit = hit ? 1.0f : 0.0f; is_self = self_hit ? 1.0f : 0.0f;
}
[[node]]
void node_hybrid_raycast_vector_attribute(float2 key, float2 token, float3 &value)
{
  value = float3(0.0f);
#ifdef MAT_HYBRID_NODE_QUERIES
  if (g_hybrid_node_flags.x == 1u) { value = hybrid_node_raycast_attribute(key,token); }
#endif
}
[[node]]
void node_hybrid_raycast_scalar_attribute(float2 key, float2 token, float &value)
{
  value = 0.0f;
#ifdef MAT_HYBRID_NODE_QUERIES
  if (g_hybrid_node_flags.x == 1u) { value = hybrid_node_raycast_attribute(key,token).x; }
#endif
}
