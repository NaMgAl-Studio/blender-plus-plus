/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
/* Uses the ACTUAL original material packer/decoder, not copied enum widths or
 * invented blend flags. Pure isolated CPU key test, no rendering claim. */
#include "eevee_material.hh"
#include "eevee_hybrid_volume_uuid.hh"
#include <cstdio>
#include <cstdlib>
#include <set>

using namespace blender::eevee;
static size_t assertions = 0;
static void require(bool value)
{
  if (!value) { std::fprintf(stderr, "UUID assertion%zu failed\n", assertions+1); std::exit(1); }
  assertions++;
}
int main()
{
  static_assert(MAT_PIPE_HYBRID_QUERY_SOURCE_LIT == 15);
  static_assert(HYBRID_NATIVE_SOURCE_FORWARD_UUID_TAG < HYBRID_VOLUME_QUERY_UUID_TAG);
  static_assert(HYBRID_VOLUME_NATIVE_UUID_MASK == ((HYBRID_NATIVE_SOURCE_FORWARD_UUID_TAG << 1)-1));
  std::set<uint64_t> original, all;
  for (int p=0;p<16;p++) for (int g=0;g<5;g++) for (int d=0;d<2;d++) for (int t=0;t<2;t++)
  for (int shadow=0;shadow<2;shadow++) for (bool source:{false,true}) for (bool raster:{false,true}) for (bool native:{false,true}) {
    const auto uuid=shader_uuid_from_material_type(eMaterialPipeline(p),eMaterialGeometry(g),eMaterialDisplacement(d),eMaterialThickness(t),char(shadow?blender::MA_BL_TRANSPARENT_SHADOW:0),source,raster,native);
    require(original.insert(uuid).second);
    for (auto mode:{HybridVolumeShaderUuidMode::Native,HybridVolumeShaderUuidMode::Coefficients,HybridVolumeShaderUuidMode::Observer}) {
      const auto encoded=hybrid_volume_shader_uuid_from_native(uuid,mode);
      require(encoded.status==HybridVolumeShaderUuidStatus::Valid && encoded.native_uuid==uuid);
      require(all.insert(encoded.uuid).second);
      const auto decoded=hybrid_volume_shader_uuid_decode(encoded.uuid);
      require(decoded.status==HybridVolumeShaderUuidStatus::Valid && decoded.uuid==encoded.uuid && decoded.native_uuid==uuid && decoded.mode==mode);
      eMaterialPipeline rp; eMaterialGeometry rg; eMaterialDisplacement rd; eMaterialThickness rt; bool rs;
      material_type_from_shader_uuid(encoded.uuid,rp,rg,rd,rt,rs);
      require(int(rp)==p && int(rg)==g && int(rd)==d && int(rt)==t && rs==bool(shadow));
      require(shader_uuid_is_source_prepass(encoded.uuid)==source && shader_uuid_is_hybrid_raster(encoded.uuid)==raster && shader_uuid_is_native_source_forward(encoded.uuid)==native);
      require(mode!=HybridVolumeShaderUuidMode::Native || encoded.uuid==uuid);
    }
  }
  require(original.size()==5120 && all.size()==15360);
  require(hybrid_volume_shader_uuid_from_native(0,HybridVolumeShaderUuidMode(3)).status==HybridVolumeShaderUuidStatus::InvalidMode);
  require(hybrid_volume_shader_uuid_from_native(uint64_t(1)<<63,HybridVolumeShaderUuidMode::Native).status==HybridVolumeShaderUuidStatus::UnknownNativeBits);
  require(hybrid_volume_shader_uuid_from_native(HYBRID_VOLUME_QUERY_UUID_TAG,HybridVolumeShaderUuidMode::Coefficients).status==HybridVolumeShaderUuidStatus::AlreadyTagged);
  require(hybrid_volume_shader_uuid_from_native(HYBRID_VOLUME_OBSERVER_UUID_TAG,HybridVolumeShaderUuidMode::Native).status==HybridVolumeShaderUuidStatus::AlreadyTagged);
  require(hybrid_volume_shader_uuid_decode(HYBRID_VOLUME_QUERY_UUID_TAG|HYBRID_VOLUME_OBSERVER_UUID_TAG).status==HybridVolumeShaderUuidStatus::ConflictingTags);
  require(hybrid_volume_shader_uuid_decode(uint64_t(1)<<63).status==HybridVolumeShaderUuidStatus::UnknownNativeBits);
  std::printf("PASS_NATIVE_MATERIAL_VOLUME_UUID_PREREQUISITE_ONLY %zu assertions 5120original 15360tagged; NOT GPUVolume or P1\n",assertions);
}
