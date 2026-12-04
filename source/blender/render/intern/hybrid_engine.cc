/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include "BKE_report.hh"
#include "BLI_string.h"
#include "DEG_depsgraph_query.hh"
#include "RE_engine.h"
#include "RE_hybrid_scene.hh"

namespace blender {

static void hybrid_render(RenderEngine *engine, Depsgraph *depsgraph)
{
  /* G1/P2a is an honest diagnostic entry point, not two beauty renders plus a mask. Never
   * change scene.render.engine or silently call a single backend on behalf of mixed materials. */
  const render::hybrid::SceneSyncResult synced = render::hybrid::sync_depsgraph(depsgraph);
  for (const std::string &error : synced.errors) {
    RE_engine_report(engine, RPT_ERROR, error.c_str());
  }
  const bool unresolved = !synced.ok();
  const char *message =
      unresolved ? "Blender++ P1: resolve scene/material synchronization diagnostics first. "
                   "No fallback render was produced." :
                   "Blender++ P1: EV/CY shading adapters and the shared integrator are "
                   "not connected yet. Geometry/dispatch tests are not a rendered image.";
  RE_engine_report(engine, RPT_ERROR, message);
  RE_engine_set_error_message(engine, message);
}

void RE_hybrid_engine_register()
{
  static RenderEngineType type = {};
  STRNCPY(type.idname, "BLENDERPP_HYBRID");
  STRNCPY(type.name, "Blender++ (P1 Diagnostic)");
  type.flag = RE_INTERNAL;
  type.render = hybrid_render;
  RE_engines_register(&type);
}

}  // namespace blender
