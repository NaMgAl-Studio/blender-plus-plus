/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include <functional>
#include "hybrid/hybrid_probe_publication.hh"
namespace blender::eevee {
enum class HybridProbeOperation { WorldFace, WorldRemap, WorldIrradiance, ProbeFace, ProbeRemap };
/* A render-thread-only scope observes ACTUAL original draw sites. No GPU handle
 * or resource escapes the original owner; ordinary EEVEE has no callback. */
inline thread_local std::function<void(HybridProbeOperation)> *hybrid_probe_observer = nullptr;
inline void hybrid_probe_observe(HybridProbeOperation operation)
{
  if (hybrid_probe_observer) { (*hybrid_probe_observer)(operation); }
}
struct HybridProbePublicationService {
  uint64_t epoch = 0, generation = 0;
  double time = 0;
  std::function<bool()> current;
  /* Invoked AFTER real capture + GPU fence, BEFORE any dependent query draw.
   * May delay publication, cancel or invalidate; never grants an override. */
  std::function<void(const render::hybrid::ProbeTicket &,
                     const render::hybrid::ProbeGpuCompletion &)> before_publish;
};
struct HybridProbePublicationStats {
  uint64_t capture_sample = uint64_t(-1), query_sample = uint64_t(-1);
  render::hybrid::ProbeTicket ticket;
  render::hybrid::ProbeGpuCompletion gpu;
  bool completed = false, published = false, dependent_draw_started = false;
  bool external_current_before_publish = false;
};
}  // namespace blender::eevee
