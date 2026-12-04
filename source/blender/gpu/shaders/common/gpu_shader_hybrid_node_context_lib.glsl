/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
/* Renderer-neutral node inputs. The EV adapter initializes these before the
 * original graph executes; ordinary GPU materials have no added resources. */
#ifdef MAT_HYBRID_QUERY
uint4 g_hybrid_node_flags = uint4(0u);
float4 g_hybrid_node_bounces = float4(0.0f);
float4 g_hybrid_node_bounces_extra = float4(0.0f);
#endif

/* Keep non-owner invocations alive through all derivative-dependent node
 * evaluation. Query-only side effects are masked until the deferred commit. */
#ifdef MAT_HYBRID_RASTER
bool g_hybrid_raster_fragment_owned = true;
#endif

/* One waiting native path owns this query view. Path properties are carried
 * as exact scalars; geometry/UV/normal and their derivative quad stay native
 * raster inputs. Do not approximate ShaderData::ray_length with interpolated
 * EV P or the rounded inverse query camera. Other raster domains keep their
 * existing node-length definition. */
#ifdef MAT_HYBRID_FORWARD_QUERY
float g_hybrid_forward_ray_length = 0.0f;
#endif
