/* SPDX-FileCopyrightText: 2021 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup eevee
 *
 * Postprocess diffuse radiance output from the diffuse evaluation pass to mimic subsurface
 * transmission.
 *
 * This implementation follows the technique described in the SIGGRAPH presentation:
 * "Efficient screen space subsurface scattering SIGGRAPH 2018"
 * by Evgenii Golubev
 *
 * But, instead of having all the precomputed weights for all three color primaries,
 * we precompute a weight profile texture to be able to support per pixel AND per channel radius.
 */

#pragma once

#include "draw_pass.hh"
#include <string>
#include <functional>

#include "eevee_subsurface_shared.hh"

namespace blender::eevee {

using namespace draw;

/* -------------------------------------------------------------------- */
/** \name Subsurface
 *
 * \{ */

class Instance;

using SubsurfaceDataBuf = draw::UniformBuffer<SubsurfaceData>;
using SubsurfaceTileBuf = draw::StorageArrayBuffer<uint, 1024, true>;

struct SubsurfaceModule {
 private:
  Instance &inst_;
  /** Contains samples locations. */
  SubsurfaceDataBuf data_;
  /** Scene diffuse irradiance. Pointer bound at sync time, set at render time. */
  gpu::Texture *direct_light_tx_;
  gpu::Texture *indirect_light_tx_;
  /** Input radiance packed with surface ID. */
  TextureFromPool radiance_tx_;
  TextureFromPool object_id_tx_;
  /** Setup pass fill the radiance_id_tx_ for faster convolution. */
  PassSimple setup_ps_ = {"Subsurface.Prepare"};
  int3 setup_dispatch_size_ = {1, 1, 1};

  /** Screen space convolution pass. */
  PassSimple convolve_ps_ = {"Subsurface.Convolve"};
  SubsurfaceTileBuf convolve_tile_buf_;
  DispatchIndirectBuf convolve_dispatch_buf_;

  /* Process direct and indirect radiance separately. */
  bool use_split_radiance_ = false;
  /* Private query-domain variant. Ordinary EEVEE retains its original UINT_16 scratch. */
  bool hybrid_full_identity_ = false;
  gpu::Shader *hybrid_setup_shader_ = nullptr;

 public:
  SubsurfaceModule(Instance &inst) : inst_(inst)
  {
    /* Force first update. */
    data_.sample_len = -1;
  };

  ~SubsurfaceModule();

  void end_sync();

  /* Explicit owned query domain; same original setup/convolve source and 16 samples.
   * Failure is explicit. Never changes the ordinary renderer's default variant. */
  bool hybrid_end_sync(std::string &error);
  bool hybrid_render_replay(gpu::Texture *direct_diffuse_light_tx,
                            gpu::Texture *indirect_diffuse_light_tx,
                            View &view,
                            int2 extent,
                            const SubsurfaceData &native_samples,
                            std::string &error);
  bool hybrid_uses_split_radiance() const { return use_split_radiance_; }

  /* Read-only, synchronous observation of an adapter-owned native generation.
   * Ordinary instances never install it. No input buffers or sample table are
   * supplied by the observer and no GPU pointers may outlive the call. */
  using HybridNativeObserver = std::function<void(bool after_convolve,
                                                  gpu::Texture *direct,
                                                  gpu::Texture *indirect,
                                                  View &view,
                                                  int2 extent,
                                                  const SubsurfaceData &samples)>;
  bool hybrid_native_observer_set(HybridNativeObserver observer, std::string &error);

  /* Query-only, synchronous readback of the actual setup identity scratch.
   * Called after native setup and before convolve; no input IDs are supplied. */
  using HybridIdentityObserver = std::function<void(gpu::Texture *object_ids, int2 extent)>;
  bool hybrid_identity_observer_set(HybridIdentityObserver observer, std::string &error);
 private:
  HybridNativeObserver hybrid_native_observer_;
  HybridIdentityObserver hybrid_identity_observer_;
 public:



  /* Process the direct & indirect diffuse light buffers using screen space subsurface scattering.
   * Result is stored in the direct light texture. */
  void render(gpu::Texture *direct_diffuse_light_tx,
              gpu::Texture *indirect_diffuse_light_tx,
              eClosureBits active_closures,
              View &view);

 private:
  void sync_passes(eClosureBits active_closures);
  void render_impl(gpu::Texture *direct_diffuse_light_tx,
                   gpu::Texture *indirect_diffuse_light_tx,
                   View &view,
                   int2 extent);
  void precompute_samples_location();

  /** Christensen-Burley implementation. */
  static float burley_sample(float d, float x_rand);
  static float burley_eval(float d, float r);
  static float burley_pdf(float d, float r);
};

/** \} */

}  // namespace blender::eevee
