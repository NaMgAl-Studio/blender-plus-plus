/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include <string>
#include <memory>
#include <vector>
#include <functional>
#include "BLI_math_vector_types.hh"
#include "RE_hybrid_scene.hh"
#include "eevee_hybrid_shadow_shared.hh"
#include "eevee_hybrid_raycast_shared.hh"
#include "eevee_hybrid_shadow_page_shared.hh"
#include "eevee_hybrid_source_coverage_shared.hh"
#include "GPU_hybrid_query.hh"
#include "eevee_hybrid_light.hh"
#include "eevee_hybrid_probe.hh"
#include "hybrid/hybrid_scheduler.hh"
namespace blender::eevee {
/* A synchronous adapter-owned context. No Cycles scene/Film lock may be held
 * while constructing or running it. It never borrows another DRWContext's ownership. */
class HybridQueryContext {
  struct State;
  std::unique_ptr<State> state_;
 public:
  explicit HybridQueryContext(Depsgraph *depsgraph, bool isolate_cancel_wait_pool = false);
  ~HybridQueryContext();
  bool ready() const;
  /* Cancel-only wait: release this adapter's owned draw/context locks so the
   * real UI can process Esc. Requires a private texture pool from construction;
   * the viewport retains its original pool during the wait. Reacquire the SAME context for cleanup; no draw
   * may resume after another UI view has used this shared context. */
  bool release_owned_gpu_for_cancel_wait();
  bool reacquire_owned_gpu_after_cancel_wait();
};
/* A value-owned exact original GPU light interval. The callback is synchronous,
 * adapter-owned, and runs without Cycles scene/Film or draw-manager locks. */
struct HybridJointShadowRequest {
  render::hybrid::ShadowPolicySelection shadow_policy;
  uint64_t epoch = 0, generation = 0, query_id = 0, light_sample_id = 0;
  double time = 0;
  uint64_t receiver_id = 0, receiver_primitive_id = 0, receiver_material_id = 0;
  HybridShadowRayRecord native_ray = {};
  HybridCulledLightSource native_light;
  render::hybrid::PathContinuation path;
};
struct HybridJointShadowResponse {
  render::hybrid::ShadowPolicySelection shadow_policy;
  render::hybrid::ShadowContributionOwner shadow_owner = render::hybrid::ShadowContributionOwner::Unassigned;
  uint64_t epoch = 0, generation = 0, query_id = 0, light_sample_id = 0;
  double time = 0;
  uint64_t source_id = 0, receiver_id = 0;
  float3 visibility = float3(0);
  std::string status = "JointShadowServiceUnavailable";
};
struct HybridJointShadowService {
  render::hybrid::ShadowPolicySelection shadow_policy;
  uint64_t epoch = 0, generation = 0;
  double time = 0;
  render::hybrid::PathContinuation path;
  std::function<HybridJointShadowResponse(const HybridJointShadowRequest &)> evaluate;
};
/* A synchronous node service bound to an actual native caller, not a scene cache. */
struct HybridNodeQueryRequest {
  uint64_t epoch = 0, generation = 0, query_id = 0;
  double time = 0;
  uint64_t caller_instance = 0, caller_primitive = 0, caller_material = 0;
  GPUHybridRaycastItem item;
  HybridNodeQueryRecord record = {};
};
struct HybridNodeQueryResponse {
  uint64_t epoch = 0, generation = 0, query_id = 0;
  double time = 0;
  uint64_t caller_instance = 0, caller_primitive = 0, caller_material = 0;
  uint64_t target_instance = 0, target_primitive = 0, target_material = 0;
  int target_backend = 0;
  GPUHybridRaycastItem item;
  HybridNodeQueryRecord record = {};
  std::string status = "NativeNodeQueryServiceUnavailable";
};
struct HybridNodeQueryService {
  uint64_t epoch = 0, generation = 0;
  double time = 0;
  std::function<HybridNodeQueryResponse(const HybridNodeQueryRequest &)> evaluate;
};
/* Complete original CY surface response at actual GPU raster fragments, with
 * original native shader/UV and real raster derivatives. Never CPU re-intersect
 * an independently rounded pixel ray to decide whether a GPU fragment exists. */
struct HybridSourceCoverageRequest {
  uint64_t epoch = 0, generation = 0, query_id = 0, batch_id = 0;
  double time = 0;
  uint64_t instance_id = 0, primitive_id = 0, material_id = 0;
  int2 extent = int2(0);
  render::hybrid::NodePathContext caller_context;
  float3 origin = float3(0);
  std::vector<HybridSourceCoverageFragment> fragments;
};
struct HybridSourceCoverageResponse {
  uint64_t epoch = 0, generation = 0, query_id = 0, batch_id = 0;
  double time = 0;
  uint64_t instance_id = 0, primitive_id = 0, material_id = 0;
  int2 extent = int2(0);
  /* Native transparent RGB and an explicit original primitive hit flag. */
  std::vector<float4> pixels;
  uint32_t shader_evaluations = 0;
  std::string status = "SourceNativeCyclesCoverageUnavailable";
};
struct HybridSourceCoverageService {
  uint64_t epoch = 0, generation = 0;
  double time = 0;
  std::function<bool()> current;
  std::function<HybridSourceCoverageResponse(const HybridSourceCoverageRequest &)> evaluate;
};
/* Actual native VSM fragments. Full identities and parent path accompany each
 * value-owned primitive/page batch. No cross-epoch ShaderData or GPU pointers. */
struct HybridSourceShadowPageStats {
  uint64_t batches = 0, fragments = 0, shader_evaluations = 0;
  /* Authenticated native evaluation and GPU preflight are not atlas commits. */
  uint64_t preflight_batches = 0;
  uint64_t native_update_rounds = 0, native_views = 0, capture_draws = 0, overflow_replays = 0;
  uint64_t declared_opaque = 0, declared_excluded = 0, submitted_fragments = 0;
  uint64_t depth_writes = 0, depth_changed = 0, transparent_discards = 0;
  bool ready = false;
};
struct HybridSourceShadowPageRequest {
  uint64_t epoch = 0, generation = 0, query_id = 0, batch_id = 0;
  double time = 0;
  uint64_t instance_id = 0, primitive_id = 0, material_id = 0;
  render::hybrid::ShadowPolicySelection shadow_policy;
  render::hybrid::NodePathContext caller_context;
  uint2 shadow_set_membership = uint2(0);
  uint32_t view_index = 0, page_x = 0, page_y = 0, physical_page = 0;
  std::vector<HybridShadowPageFragment> fragments;
};
struct HybridSourceShadowPageResponse {
  uint64_t epoch = 0, generation = 0, query_id = 0, batch_id = 0;
  double time = 0;
  uint64_t instance_id = 0, primitive_id = 0, material_id = 0;
  uint64_t shader_evaluations = 0, declared_opaque = 0, declared_excluded = 0;
  std::vector<float4> transparency;
  std::string status = "SourceNativeCyclesShadowPagesUnavailable";
};
struct HybridSourceShadowPageService {
  uint64_t epoch = 0, generation = 0, query_id = 0;
  double time = 0;
  std::function<bool()> current;
  std::function<bool()> begin; /* Invalidate the previous atlas readiness. */
  std::function<HybridSourceShadowPageResponse(const HybridSourceShadowPageRequest &)> evaluate;
  /* Synchronous owner checkpoint after GPU preflight, before ANY batch write.
   * No borrowed resources escape; current() must be rechecked after it. */
  std::function<bool(const HybridSourceShadowPageRequest &, const HybridSourceShadowPageStats &)> precommit;
  /* Only after ALL original ShadowModule update rounds, not the first 64 views. */
  std::function<bool(const HybridSourceShadowPageStats &)> complete;
};
/* Renderer-neutral real path visibility/flags, separate from legacy EV g_data. */
enum HybridNodeVisibility : uint32_t {
  HYBRID_NODE_CAMERA = 1u << 0, HYBRID_NODE_TRANSMIT = 1u << 1,
  HYBRID_NODE_DIFFUSE = 1u << 2, HYBRID_NODE_GLOSSY = 1u << 3,
  HYBRID_NODE_VOLUME = 1u << 4, HYBRID_NODE_SHADOW = 1u << 5,
};
enum HybridNodeFlags : uint32_t {
  HYBRID_NODE_REFLECT = 1u << 0, HYBRID_NODE_SINGULAR = 1u << 1,
  HYBRID_NODE_TRANSPARENT = 1u << 2, HYBRID_NODE_EMISSION = 1u << 3,
};
using HybridNodePathContext = render::hybrid::NodePathContext;
/* Actual native material-batch triangle, mapped by exact original corners.
 * This is NOT yet a per-node hit token or an approximation from hit_position. */
struct HybridSourcePrimitiveBinding {
  uint64_t instance_id = 0, primitive_id = 0, material_id = 0;
  uint32_t resource_index = 0, material_slot = 0, batch_primitive = 0;
  uint32_t index_start = 0, index_base = 0, index_bits = 0;
  int backend = 0;
  std::array<int, 3> corners{};
  uint64_t prepass_shader_uuid = 0;
};
struct HybridSourceObjectBinding {
  uint64_t instance_id = 0;
  uint32_t resource_index = 0, object_uid = 0, parent_uid = 0;
  std::array<int, 8> persistent_id{};
  bool is_instance = false;
};
struct HybridSurfaceQuery {
  render::hybrid::RayQuery ray;
  render::hybrid::Hit hit;
  int path_depth = 0;
  float closure_random = 0.0f;
  render::hybrid::Domain domain = render::hybrid::Domain::ShadowTransmittance;
  /* Explicit experimental lighting owner: never changes the old local-query default. */
  bool native_eevee_lighting = false;
  /* Explicit P1 owned ORIGINAL forward raster domain. No point-query fallback. */
  bool native_forward_view = false;
  uint32_t lighting_sample = 0;
  /* Angular width of one declared query-view pixel; zero means unavailable. */
  float lighting_pixel_spread = 0.0f;
  float lighting_ray_width = 0.0f; /* Native ray-cone width at the current origin. */
  /* Declared query-view pixel identity, also used by native shadow/closure RNG. */
  int2 lighting_extent = int2(1);
  int2 lighting_pixel = int2(0);
  bool capture_native_shadows = false;
  /* Storage quantum only; a full native replay grows it without dropping rays. */
  uint32_t shadow_capture_capacity = 16;
  /* Never retained beyond this synchronous query or serialized as an identity. */
  const HybridJointShadowService *joint_shadow_service = nullptr;
  const HybridProbePublicationService *probe_publication_service = nullptr;
  const HybridNodeQueryService *node_query_service = nullptr;
  uint32_t node_query_capacity = 16;
  HybridNodePathContext node_path;
  /* Actual query-only auxiliary view, never a main-camera depth/cache. */
  bool source_auxiliary_view = false;
  /* Explicit diagnostic GPU resource allocation, never an index substitution. */
  uint32_t source_resource_gap = 0;
  const HybridSourceCoverageService *source_coverage_service = nullptr;
  const HybridSourceShadowPageService *source_shadow_page_service = nullptr;
  render::hybrid::ShadowPolicySelection shadow_policy;
};
struct HybridSurfaceResponse {
  bool native_deferred_view_evaluated = false;
  uint4 native_deferred_view_key = uint4(0);
  uint64_t native_deferred_view_shader_uuid = 0;
  bool native_forward_view_evaluated = false;
  uint4 native_forward_view_key = uint4(0);
  uint64_t native_forward_view_shader_uuid = 0;
  HybridProbePublicationStats probe_publication;
  render::hybrid::ShadowPolicySelection shadow_policy;
  render::hybrid::ShadowContributionOwner shadow_owner = render::hybrid::ShadowContributionOwner::Unassigned;
  HybridSourceShadowPageStats source_shadow_pages;
  bool native_subsurface_neighbourhood = false;
  uint32_t raster_uuid_keys_validated = 0, subsurface_sample_len = 0, subsurface_object_id_bits = 0;
  uint32_t subsurface_transport_bits = 0, subsurface_light_texels = 0;
  uint64_t subsurface_full_texels = 0, subsurface_changed_direct_elements = 0;
  std::vector<std::array<uint64_t,5>> subsurface_shadow_receivers;
  /* Actual original-setup UINT32 scratch, never inferred from prepass metadata. */
  std::vector<uint32_t> subsurface_object_ids;
  std::string status = "EeveeAdapterUnavailable";
  float3 transmittance = float3(0);
  float coverage = 0;
  render::hybrid::TaskToken task_token;
  float3 radiance = float3(0);
  /* Diagnostic original-forward attachment format; native transport uses FP32 radiance above. */
  float3 native_forward_storage_radiance = float3(0);
  bool native_forward_storage_finite = false;
  bool native_forward_storage_range_exceeded = false;
  std::vector<HybridShadowRayRecord> native_shadow_rays;
  std::vector<HybridCulledLightSource> native_light_sources;
  uint32_t shadow_capture_replays = 0;
  std::vector<HybridJointShadowResponse> joint_shadow_segments;
  bool joint_visibility_replayed = false;
  int node_semantics = -1;
  HybridNodePathContext node_path;
  int invalid_shadow_record_index = -1;
  std::vector<HybridNodeQueryResponse> node_query_results;
  uint32_t node_query_submissions = 0;
  bool node_query_prefix_replayed = false;
  bool source_view_ready = false;
  uint32_t source_view_resource_id = 0, source_view_instances = 0;
  uint32_t source_view_object_id_bits = 0, source_view_max_resource_index = 0;
  uint32_t source_view_reserved_resources = 0;
  std::vector<HybridSourceObjectBinding> source_object_bindings;
  std::vector<uint32_t> source_observed_object_ids;
  std::vector<HybridSourcePrimitiveBinding> source_primitive_bindings;
  uint32_t source_index_readbacks = 0, source_uuid_keys_validated = 0;
  uint32_t native_ev_slot_syncs = 0, native_cy_slot_exclusions = 0;
  uint32_t native_cy_bound_syncs = 0;
  bool native_slot_filter_active = false;
  uint32_t source_view_primitive_id_bits = 0, source_view_primitive_readback_texels = 0;
  std::vector<std::array<uint32_t,3>> source_observed_primitive_keys;
  uint32_t source_cycles_primitives = 0, source_cycles_shader_evaluations = 0;
  int2 source_view_extent = int2(0), source_view_pixel = int2(0);
};
/* Diagnostic of the production GPU IBO decoder, not a surface/radiance oracle.
 * Native compressed IndexBufs are uploaded and compared at every element. */
struct HybridSourceIndexBoundaryCase {
  std::string name, status;
  uint32_t index_count = 0, index_start = 0, index_base = 0, index_bits = 0;
  uint32_t groups_x = 0, groups_y = 0;
  uint32_t expected_first = 0, actual_first = 0, expected_last = 0, actual_last = 0;
  uint64_t compared_count = 0, mismatch_count = 0;
};
struct HybridSourceIndexBoundaryResult {
  std::string status = "SourceIndexBoundaryNotRun";
  uint32_t max_groups_x = 0, max_groups_y = 0, production_row_groups = 0;
  uint64_t max_storage_bytes = 0;
  std::vector<HybridSourceIndexBoundaryCase> cases;
};
HybridSourceIndexBoundaryResult hybrid_source_index_boundaries(Depsgraph *depsgraph);

/* Exact original-native GBuffer/irradiance/sample-table replay. This is a
 * nonlocal kernel diagnostic, NOT actual CY parent integration or P1 acceptance. */
struct HybridSubsurfaceReplayResult {
  std::string status = "HybridSubsurfaceReplayNotRun";
  uint32_t width = 0, height = 0, sample_len = 0, object_id_bits = 0;
  uint64_t direct_compared = 0, direct_mismatches = 0;
  uint64_t indirect_compared = 0, indirect_mismatches = 0;
  bool use_split_radiance = false;
};
HybridSubsurfaceReplayResult hybrid_subsurface_replay(Depsgraph *depsgraph,
                                                     const char *original_metadata_file);

/* Real scene -> native raster GBuffer -> original deferred lighting -> SSS16.
 * No reference buffer/irradiance/sample-table input. This initial generator is
 * explicitly all-EV / source-camera semantics; mixed coverage, true parent and
 * Enhanced per-fragment context still have separate mandatory work. */
struct HybridSubsurfaceGenerateRequest {
  int2 extent = int2(0);
  float4x4 view_matrix, projection_matrix;
  uint32_t sample_count = 0;
  std::string output_directory;
};
struct HybridSubsurfaceGenerateResult {
  std::string status = "HybridSubsurfaceGenerateNotRun";
  uint32_t width = 0, height = 0, sample_count = 0;
  uint32_t observed_samples = 0, sample_len = 0, object_id_bits = 0;
  uint32_t native_ev_slot_syncs = 0;
};
HybridSubsurfaceGenerateResult hybrid_subsurface_generate(
    Depsgraph *depsgraph, const HybridSubsurfaceGenerateRequest &request);


/* GPU context must be active. Always executes the original EV GPU node graph; any
 * unsupported context gets an explicit status, never a replacement material. */
HybridSurfaceResponse hybrid_surface_query(const render::hybrid::SceneSyncResult &scene,
                                           const HybridSurfaceQuery &query);
/* Versioned reference dispatch; preserves value-owned context and consumes once.
 * This does not itself suspend a Cycles integrator path or write a Film. */
HybridSurfaceResponse hybrid_surface_query_scheduled(
    const render::hybrid::SceneSyncResult &scene,
    const HybridSurfaceQuery &query,
    render::hybrid::ReferenceScheduler &scheduler,
    uint64_t generation,
    const render::hybrid::PathContinuation &path);
}  // namespace blender::eevee
