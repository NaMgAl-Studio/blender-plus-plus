/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include "eevee_hybrid_query.hh"
#include "eevee_shader.hh"
#include "eevee_instance.hh"
#include "DNA_view3d_types.h"
#include "DNA_scene_types.h"

#include <algorithm>
#include <atomic>
#include <cmath>
#include <bit>
#include <climits>
#include <cstring>
#include <cstddef>
#include <cstdio>
#include <cstdlib>
#include <sstream>
#include <fstream>
#include <iomanip>
#include <stdexcept>
#include <exception>
#include <filesystem>

#include "BKE_attribute.hh"
#include "BKE_customdata.hh"
#include "BKE_mesh.hh"
#include "BKE_material.hh"
#include "BKE_node_legacy_types.hh"
#include "BKE_node_runtime.hh"
#include "DNA_node_types.h"
#include <set>
#include <map>
#include <tuple>
#include "MEM_guardedalloc.h"
#include "BLI_listbase.h"
#include "BLI_math_matrix.hh"
#include "BLI_math_vector.hh"
#include "BLI_serialize.hh"
#include <utility>
#include "DEG_depsgraph_query.hh"
#include "DNA_customdata_types.h"
#include "DNA_material_types.h"
#include "DNA_mesh_types.h"
#include "DNA_object_types.h"
#include "DRW_engine.hh"
#include "DRW_render.hh"
#include "GPU_batch.hh"
#include "GPU_compute.hh"
#include "GPU_index_buffer.hh"
#include "GPU_storage_buffer.hh"
#include "GPU_capabilities.hh"
#include "GPU_context.hh"
#include "GPU_hybrid_query.hh"
#include "GPU_framebuffer.hh"
#include "GPU_platform.hh"
#include "GPU_state.hh"
#include "GPU_shader.hh"
#include "gpu_shader_create_info.hh"
#include "GPU_texture.hh"
#include "GPU_texture_pool.hh"
#include "gpu_backend.hh"
#include "gpu_context_private.hh"
#include "GPU_vertex_buffer.hh"
#include "draw_manager.hh"
#include "draw_cache.hh"
#include "draw_pass.hh"
#include "draw_view.hh"

namespace blender::eevee {

template<class Fn> class QueryScopeExit {
  Fn fn_;
 public:
  explicit QueryScopeExit(Fn fn) : fn_(std::move(fn)) {}
  ~QueryScopeExit() { fn_(); }
  QueryScopeExit(const QueryScopeExit &) = delete;
};


/* Strict adapter compilation may throw. Do not let it unwind through the
 * Draw Manager's ExtractionGraph: the original iterator must always join and
 * free all queued extraction tasks. Preserve the exact exception and propagate
 * it only after the iterator and this adapter's sync have ended. */
template<class Fn>
static std::exception_ptr hybrid_object_iter_joined(Depsgraph *depsgraph, Fn &&fn)
{
  std::exception_ptr error;
  DRW_render_object_iter(nullptr, depsgraph,
      [&](draw::ObjectRef &ref, RenderEngine *, Depsgraph *) {
        if (error) { return; }
        try { fn(ref); }
        catch (...) { error = std::current_exception(); }
      });
  return error;
}

/* Read the actual parent IBO on the GPU. IndexBuf::read is deliberately not used:
 * it exposes backend storage bytes, not decoded uint32 subrange values. */
/* A bounded row is part of the production decoder, not a diagnostic override.
 * NVIDIA can report INT_MAX X groups: waiting for that physical limit would
 * make 2D unreachable within our signed range/storage contract. Keep flattening
 * and dispatch dimensions bounded for every real scene IBO on every backend. */
static uint32_t source_index_dispatch_row_limit()
{
  return std::min<uint32_t>(GPU_max_work_group_count(0), 65535u);
}
struct SourceIndexDispatch { uint32_t x = 0, y = 0; };
static bool source_index_readback(gpu::IndexBuf &indices,
                                  std::vector<uint32_t> &corners,
                                  std::string &error,
                                  SourceIndexDispatch *dispatch = nullptr)
{
  if (!indices.is_init()) { error = "SourceIndexBufferNotInitialized"; return false; }
  const uint64_t count = indices.index_len_get();
  const uint64_t start = indices.index_start_get();
  const uint64_t base = indices.index_base_get();
  if (count == 0) { corners.clear(); return true; }
  if (count > INT_MAX || start + count > INT_MAX || base > INT_MAX ||
      count * sizeof(uint32_t) > GPU_max_storage_buffer_size()) {
    error = "SourceIndexReadbackRangeOrStorageUnsupported"; return false;
  }
  const uint64_t groups = (count + 63) / 64;
  const uint64_t max_x = GPU_max_work_group_count(0);
  const uint64_t max_y = GPU_max_work_group_count(1);
  if (!max_x || !max_y) { error = "SourceIndexReadbackComputeUnavailable"; return false; }
  const uint64_t groups_x = std::min(groups, uint64_t(source_index_dispatch_row_limit()));
  const uint64_t groups_y = (groups + groups_x - 1) / groups_x;
  if (groups_y > max_y) { error = "SourceIndexReadbackDispatchUnsupported"; return false; }
  gpu::Shader *shader = GPU_shader_create_from_info_name("eevee_hybrid_source_index_readback");
  if (!shader) { error = "SourceIndexReadbackShaderUnavailable"; return false; }
  QueryScopeExit shader_cleanup([&]() { GPU_shader_unbind(); GPU_shader_free(shader); });
  gpu::StorageBuf *output = GPU_storagebuf_create_ex(count * sizeof(uint32_t), nullptr,
      GPU_USAGE_DYNAMIC, "Original Source IBO decoded corners");
  if (!output) { error = "SourceIndexReadbackStorageUnavailable"; return false; }
  QueryScopeExit output_cleanup([&]() { GPU_storagebuf_unbind(output); GPU_storagebuf_free(output); });
  GPU_shader_bind(shader);
  GPU_shader_uniform_1i(shader, "source_index_start", int(start));
  GPU_shader_uniform_1i(shader, "source_index_count", int(count));
  GPU_shader_uniform_1i(shader, "source_index_base", int(base));
  GPU_shader_uniform_1i(shader, "source_index_is_32bit", indices.is_32bit() ? 1 : 0);
  GPU_memory_barrier(GPU_BARRIER_SHADER_STORAGE);
  GPU_indexbuf_bind_as_ssbo(&indices, 0);
  GPU_storagebuf_bind(output, 1);
  if (dispatch) { *dispatch = {uint32_t(groups_x), uint32_t(groups_y)}; }
  GPU_compute_dispatch(shader, groups_x, groups_y, 1);
  GPU_memory_barrier(GPU_BARRIER_BUFFER_UPDATE);
  corners.resize(count);
  GPU_storagebuf_read(output, corners.data());
  return true;
}

static thread_local Depsgraph *active_query_depsgraph = nullptr;

struct HybridQueryContext::State {
  bool owned_gpu_context = false;
  bool gpu_released_for_cancel_wait = false;
  decltype(GPU_context_active_get()) released_gpu_context = nullptr;
  /* UI must keep its original pool, including retained viewport textures.
   * A cancelled query can hold acquired textures across a UI draw only if its
   * entire lifetime uses a separate pool. Never zero pool counters, release
   * live textures or suppress the original pool's reset validation. */
  std::unique_ptr<gpu::TexturePool> cancel_wait_pool;
  gpu::TexturePool *previous_texture_pool = nullptr;
  std::unique_ptr<DRWContext> draw_context;
  explicit State(Depsgraph *depsgraph, bool isolate_cancel_wait_pool)
  {
    if (DRWContext::is_active()) { return; }
    owned_gpu_context = !DRW_gpu_context_is_enabled();
    if (owned_gpu_context) { DRW_gpu_context_enable(); }
    if (isolate_cancel_wait_pool && !owned_gpu_context) { return; }
    if (GPU_context_active_get()) {
      if (isolate_cancel_wait_pool) {
        cancel_wait_pool.reset(gpu::GPUBackend::get()->texturepool_alloc());
        if (!cancel_wait_pool) { return; }
        auto *context = gpu::unwrap(GPU_context_active_get());
        previous_texture_pool = context->texture_pool;
        context->texture_pool = cancel_wait_pool.get();
      }
      draw_context = std::make_unique<DRWContext>(DRWContext::CUSTOM, depsgraph, int2(1, 1));
      DRW_custom_pipeline_begin(*draw_context, depsgraph);
      active_query_depsgraph = depsgraph;
    }
  }
  ~State()
  {
    /* Exception safety for an explicit cancelled wait, never a normal draw
     * continuation. GPU-owned destructors below require an active context. */
    if (gpu_released_for_cancel_wait) {
      DRW_gpu_context_enable();
      gpu::unwrap(GPU_context_active_get())->texture_pool = cancel_wait_pool.get();
      gpu_released_for_cancel_wait = false;
    }
    if (draw_context) { active_query_depsgraph = nullptr; DRW_custom_pipeline_end(*draw_context); draw_context.reset(); }
    if (cancel_wait_pool) {
      auto *context = gpu::unwrap(GPU_context_active_get());
      BLI_assert(context->texture_pool == cancel_wait_pool.get());
      context->texture_pool = previous_texture_pool;
      cancel_wait_pool.reset();
    }
    if (owned_gpu_context) { DRW_gpu_context_disable(); }
  }
};
HybridQueryContext::HybridQueryContext(Depsgraph *depsgraph, bool isolate_cancel_wait_pool)
    : state_(std::make_unique<State>(depsgraph, isolate_cancel_wait_pool)) {}
HybridQueryContext::~HybridQueryContext() = default;
bool HybridQueryContext::ready() const
{
  return state_->draw_context != nullptr && !state_->gpu_released_for_cancel_wait;
}

bool HybridQueryContext::release_owned_gpu_for_cancel_wait()
{
  if (!state_->draw_context || !state_->owned_gpu_context ||
      state_->gpu_released_for_cancel_wait || !DRW_gpu_context_is_enabled() ||
      !state_->cancel_wait_pool || !state_->previous_texture_pool ||
      gpu::unwrap(GPU_context_active_get())->texture_pool != state_->cancel_wait_pool.get()) {
    return false;
  }
  /* Original ContextShared::disable releases both draw_mutex and its GPU
   * context mutex. Merely deactivating GL would leave the main UI deadlocked.
   * Every shader/preflight and readback has already finished at this gate. */
  state_->released_gpu_context = GPU_context_active_get();
  GPU_finish();
  gpu::unwrap(state_->released_gpu_context)->texture_pool = state_->previous_texture_pool;
  DRW_gpu_context_disable();
  state_->gpu_released_for_cancel_wait = true;
  return true;
}

bool HybridQueryContext::reacquire_owned_gpu_after_cancel_wait()
{
  if (!state_->draw_context || !state_->owned_gpu_context ||
      !state_->gpu_released_for_cancel_wait) {
    return false;
  }
  DRW_gpu_context_enable();
  state_->gpu_released_for_cancel_wait = false;
  const bool restored = GPU_context_active_get() == state_->released_gpu_context &&
                        DRW_gpu_context_is_enabled() &&
                        gpu::unwrap(GPU_context_active_get())->texture_pool == state_->previous_texture_pool;
  if (restored) {
    gpu::unwrap(GPU_context_active_get())->texture_pool = state_->cancel_wait_pool.get();
  }
  state_->released_gpu_context = nullptr;
  return restored;
}

/* This endpoint does not alter scene batches or substitute IDs. It exercises the
 * exact decoder above on real GPU IndexBuf storage, including native compression
 * and a count strictly larger than the bounded production row (not a fake device limit). */
HybridSourceIndexBoundaryResult hybrid_source_index_boundaries(Depsgraph *depsgraph)
{
  HybridSourceIndexBoundaryResult result;
  if (!depsgraph || DEG_get_mode(depsgraph) != DAG_EVAL_RENDER) {
    result.status = "SourceIndexBoundaryRequiresRenderDepsgraph"; return result;
  }
  HybridQueryContext context(depsgraph);
  if (!context.ready()) { result.status = "SourceIndexBoundaryGPUContextUnavailable"; return result; }
  result.max_groups_x = GPU_max_work_group_count(0);
  result.max_groups_y = GPU_max_work_group_count(1);
  result.production_row_groups = source_index_dispatch_row_limit();
  result.max_storage_bytes = GPU_max_storage_buffer_size();
  /* Exceed the real production row policy using the identical scene decoder.
   * Report physical limits unchanged; this is NOT a physical-X-overflow test. */
  const uint64_t large_count = (uint64_t(result.production_row_groups) * 64 / 3 + 1) * 3;
  if (!result.max_groups_x || result.max_groups_y < 2 || large_count + 6 > INT_MAX ||
      large_count * sizeof(uint32_t) > result.max_storage_bytes ||
      (large_count + 6) * sizeof(uint32_t) > (256ull << 20)) {
    result.status = "SourceIndexBoundaryProduction2DEnvironmentUnsupported"; return result;
  }
  const auto run = [&](const char *name, uint32_t count, uint32_t base,
                       uint32_t range, uint32_t start, uint32_t length) {
    HybridSourceIndexBoundaryCase test;
    test.name = name;
    if (count < 3 || count % 3 != 0 || start + length > count) {
      test.status = "SourceIndexBoundaryInvalidNativeFixtureRange";
      result.cases.push_back(std::move(test)); return;
    }
    std::vector<uint32_t> original(count);
    for (uint32_t i = 0; i < count; i++) {
      original[i] = base + uint32_t((uint64_t(i) * 7919 + 17) % range);
    }
    original[0] = base; original[1] = base + range - 1;
    /* This native API's data_len is a primitive count, NOT an index count. */
    gpu::IndexBufPtr parent(GPU_indexbuf_build_from_memory(
        GPU_PRIM_TRIS, original.data(), int32_t(count / 3), int32_t(base),
        int32_t(base + range - 1), false));
    if (!parent) { test.status = "SourceIndexBoundaryNativeAllocationFailed";
      result.cases.push_back(std::move(test)); return; }
    if (parent->index_len_get() != count) {
      test.status = "SourceIndexBoundaryNativeParentCountMismatch";
      result.cases.push_back(std::move(test)); return;
    }
    gpu::IndexBufPtr subrange;
    gpu::IndexBuf *indices = parent.get();
    if (start != 0 || length != count) {
      subrange.reset(GPU_indexbuf_create_subrange(indices, start, length));
      indices = subrange.get();
    }
    if (!indices) { test.status = "SourceIndexBoundarySubrangeAllocationFailed";
      result.cases.push_back(std::move(test)); return; }
    test.index_count = indices->index_len_get();
    test.index_start = indices->index_start_get();
    test.index_base = indices->index_base_get();
    test.index_bits = indices->is_32bit() ? 32 : 16;
    std::vector<uint32_t> decoded;
    std::string error;
    SourceIndexDispatch dispatch;
    if (!source_index_readback(*indices, decoded, error, &dispatch)) { test.status = error; }
    else {
      test.groups_x = dispatch.x; test.groups_y = dispatch.y;
      test.compared_count = decoded.size();
      if (decoded.size() != length) { test.mismatch_count++; }
      for (size_t i = 0; i < decoded.size() && i < length; i++) {
        test.mismatch_count += decoded[i] != original[start + i];
      }
      if (!decoded.empty()) {
        test.expected_first = original[start]; test.actual_first = decoded.front();
        test.expected_last = original[start + length - 1]; test.actual_last = decoded.back();
      }
      test.status = test.mismatch_count ? "SourceIndexBoundaryDecodedMismatch" :
                                         "CompleteActualGPUIndexDecode";
    }
    result.cases.push_back(std::move(test));
  };
  run("native16_high_base_parent", 30, 100003, 65519, 0, 30);
  run("native16_high_base_odd_subrange", 30, 100003, 65519, 3, 21);
  run("native16_high_base_empty_subrange", 30, 100003, 65519, 3, 0);
  run("native16_last_compressible_range", 99, 100003, 65535, 3, 93);
  run("native32_first_uncompressible_range", 99, 100003, 65536, 3, 93);
  run("native32_wide_odd_subrange", 99, 100003, 262139, 3, 93);
  run("native16_production_2D_row_boundary", uint32_t(large_count + 6),
      100003, 65519, 3, uint32_t(large_count));
  run("native32_production_2D_row_boundary", uint32_t(large_count + 6),
      100003, 262139, 3, uint32_t(large_count));
  {
    gpu::IndexBufPtr uninitialized(GPU_indexbuf_calloc());
    HybridSourceIndexBoundaryCase test; test.name = "native_uninitialized_rejected";
    std::vector<uint32_t> decoded; std::string error;
    if (!uninitialized) { test.status = "SourceIndexBoundaryNativeAllocationFailed"; }
    else if (!source_index_readback(*uninitialized, decoded, error) &&
             error == "SourceIndexBufferNotInitialized" && decoded.empty()) {
      test.status = "ExpectedNativeUninitializedRejection";
    }
    else { test.status = "SourceIndexBoundaryInvalidInputNotRejected"; }
    result.cases.push_back(std::move(test));
  }
  const bool complete = result.cases.size() == 9 &&
      std::all_of(result.cases.begin(), result.cases.end(), [](const auto &test) {
        return test.status == "CompleteActualGPUIndexDecode" ||
               test.status == "ExpectedNativeUninitializedRejection";
      });
  result.status = complete ? "CompleteActualSourceIndexBoundariesNotP1" :
                             "SourceIndexBoundaryFailed";
  return result;
}

/* Conservative, read-only capability scan of reachable bump operations. It never
 * removes nodes or changes the graph. Real derivative support remains required. */
static bool query_reachable_node_type(const bNodeTree &tree, const bNode &node,
                                         std::set<const bNode *> &visited, int node_type)
{
  if (!visited.insert(&node).second) { return false; }
  if (node.type_legacy == node_type) { return true; }
  if (node.is_group() && node.id) {
    const bNodeTree &group = *reinterpret_cast<const bNodeTree *>(node.id);
    for (const bNode &output : group.nodes) {
      if (output.is_group_output() && (output.flag & NODE_DO_OUTPUT) &&
          query_reachable_node_type(group, output, visited, node_type)) { return true; }
    }
  }
  for (const bNodeLink &link : tree.links) {
    if (link.tonode == &node && link.fromnode &&
        query_reachable_node_type(tree, *link.fromnode, visited, node_type)) { return true; }
  }
  return false;
}

/* Window coordinates additionally need declared query camera UV/crop uniforms.
 * Those are not provided by this local point adapter yet. Reject a used output,
 * including reachable groups, rather than execute an unbound zero uniform. */
static bool query_needs_screen_uniform(const bNodeTree &tree, const bNode &node,
                                      std::set<const bNode *> &visited)
{
  if (!visited.insert(&node).second) { return false; }
  if (node.is_group() && node.id) {
    const bNodeTree &group = *reinterpret_cast<const bNodeTree *>(node.id);
    for (const bNode &output : group.nodes) {
      if (output.is_group_output() && (output.flag & NODE_DO_OUTPUT) &&
          query_needs_screen_uniform(group, output, visited)) { return true; }
    }
  }
  for (const bNodeLink &link : tree.links) {
    if (link.tonode != &node || !link.fromnode) { continue; }
    if (link.fromnode->type_legacy == SH_NODE_TEX_COORD && link.fromsock &&
        StringRef(link.fromsock->identifier) == "Window") { return true; }
    if (query_needs_screen_uniform(tree, *link.fromnode, visited)) { return true; }
  }
  return false;
}

/* Adapter-owned native resource instance. Its query view is unrelated to the
 * main camera. The original renderer builds light tables, shadow pages and the
 * world/probe data; no empty/dummy "lighting" textures are invented here. */
struct HybridLightingResources {
  std::unique_ptr<Instance> instance = std::make_unique<Instance>();
  View3D v3d = {};
  RegionView3D rv3d = {};
  bool acquired_buffers = false;
  int2 extent;
  int2 pixel;
  draw::Framebuffer receiver_depth_fb{ "Alloy query receiver depth" };
  draw::Texture source_primitive_tx{ "Source owned exact primitive sidecar" };
  std::unique_ptr<Prepass> source_prepass;
  Map<draw::ObjectKey, uint64_t> source_instance_keys;
  std::set<uint64_t> source_seen_instances;
  draw::ResourceHandle source_caller;
  Map<uint64_t, draw::ResourceHandle> source_draw_handles;
  Map<uint64_t, const render::hybrid::InstanceRecord *> source_instance_records;
  uint32_t source_reserved_resources = 0;
  const render::hybrid::SceneSyncResult *source_scene = nullptr;
  const HybridSurfaceQuery *source_query = nullptr;
  uint32_t source_cycles_primitives = 0, source_cycles_shader_evaluations = 0;
  HybridSourceShadowPageStats source_shadow_pages;
  render::hybrid::ProbePublication probe_publication;
  HybridProbePublicationStats probe_stats;
  HybridShadowPageCallbacks source_shadow_callbacks;
  uint64_t source_shadow_batch = 0;
  uint64_t source_caller_instance = 0;
  std::string source_error;
  struct SourceBatchRequest {
    gpu::Batch *batch = nullptr;
    blender::Material *material = nullptr;
    uint32_t material_slot = 0;
    std::vector<uint64_t> instances;
    uint64_t prepass_shader_uuid = 0;
  };
  std::vector<SourceBatchRequest> source_batches;
  std::vector<HybridSourcePrimitiveBinding> source_primitive_bindings;
  uint32_t source_index_readbacks = 0, source_uuid_keys_validated = 0;
  std::vector<int2> source_common_raster_keys;
  std::map<std::tuple<uint32_t,uint32_t,uint32_t>, size_t> source_raster_bindings;
  std::vector<uint32_t> source_gpu_object_ids;
  std::vector<uint2> source_gpu_primitive_keys;
  explicit HybridLightingResources(Depsgraph *depsgraph, draw::View &view, int2 extent_, int2 pixel_)
      : extent(extent_), pixel(pixel_)
  {
    v3d.shading.type = OB_RENDER;
    v3d.shading.flag = V3D_SHADING_SCENE_LIGHTS_RENDER | V3D_SHADING_SCENE_WORLD_RENDER;
    v3d.shading.render_pass = EEVEE_RENDER_PASS_COMBINED;
    rv3d.viewcamtexcofac[0] = rv3d.viewcamtexcofac[1] = 1.0f;
    rcti rect{0, extent.x, 0, extent.y};
    instance->is_hybrid_query = true;
    instance->hybrid_native_slot_filter = true;
    instance->init(extent, &rect, &rect, nullptr, depsgraph, nullptr, nullptr,
                   &view, &v3d, &rv3d);
  }
  ~HybridLightingResources()
  {
    instance->hybrid_shadow_page_callbacks = nullptr;
    if (acquired_buffers) { instance->render_buffers.release(); }
    /* Native velocity batches borrow draw-cache buffers. Release before the
     * custom DRW context ends, exactly as a normal render instance does. */
    instance->velocity.step_swap();
  }
  void begin_source_sync(const render::hybrid::SceneSyncResult &scene, uint64_t caller_instance)
  {
    source_caller_instance = caller_instance;
    source_scene = &scene;
    source_prepass = std::make_unique<Prepass>(*instance);
    source_prepass->init(DRW_STATE_NO_DRAW, false, true, {}, true);
    source_uuid_keys_validated = ShaderModule::hybrid_source_uuid_key_count_validate();
    if (source_uuid_keys_validated != 1280) { source_error = "SourcePrepassUUIDPackingInvalid"; return; }
    using FullKey = std::tuple<uint32_t, uint32_t, bool, std::array<int, 8>>;
    std::map<FullKey, uint64_t> full_keys;
    for (const auto &record : scene.instances) {
      if (record.id == 0 || source_instance_records.contains(record.id) ||
          !full_keys.emplace(FullKey(record.object_uid, record.parent_uid, record.is_instance,
                                     record.persistent_id), record.id).second) {
        source_error = "SourceViewDuplicateFullInstanceKey"; return;
      }
      source_instance_records.add_new(record.id, &record);
    }
    DEGObjectIterSettings settings = {instance->depsgraph, DEG_OBJECT_ITER_FOR_RENDER_ENGINE_FLAGS};
    DEG_OBJECT_ITER_BEGIN (&settings, object) {
      if (object->type != OB_MESH ||
          !(BKE_object_visibility(object, DEG_get_mode(instance->depsgraph)) & OB_VISIBLE_SELF))
      { continue; }
      const DupliObject *dupli = data_.dupli_object_current;
      const Object *original = DEG_get_original(dupli ? dupli->ob : object);
      const Object *parent = dupli ? DEG_get_original(data_.dupli_parent) : nullptr;
      std::array<int, 8> persistent_id{};
      if (dupli) { std::copy_n(dupli->persistent_id, persistent_id.size(), persistent_id.begin()); }
      const auto found = full_keys.find(FullKey(original->id.session_uid,
          parent ? parent->id.session_uid : 0, bool(dupli), persistent_id));
      if (found == full_keys.end()) { source_error = "SourceViewInstanceKeyUnbound"; break; }
      const draw::ObjectRef ref(object, data_.dupli_parent, data_.dupli_object_current);
      const draw::ObjectKey key(ref);
      if (source_instance_keys.contains(key)) { source_error = "SourceViewDuplicateInstanceKey"; break; }
      source_instance_keys.add_new(key, found->second);
    }
    DEG_OBJECT_ITER_END;
  }
  void reserve_source_gap(draw::Manager &manager, uint32_t gap)
  {
    if (!gap || source_reserved_resources) { return; }
    if (gap != 65535) { throw std::runtime_error("InvalidSourceResourceGap"); }
    const auto *caller = source_instance_records.lookup_ptr(source_caller_instance);
    /* The ordinary-object alias fixture keeps the caller's low index and
     * inserts the real allocation gap after it. An instanced caller can be
     * preceded by its covered neighbour, and native sync can allocate an
     * entire dupli range at once. Reserve before that allocation for the
     * instanced high-domain fixture; a gap after the caller could otherwise
     * move only off-view instances, never the actual SSS scratch values.
     * No resource index is rewritten, and ordinary gap=0 sync is unchanged. */
    if (!source_caller.is_valid() && (!caller || !(*caller)->is_instance)) { return; }
    /* Allocate genuine matrix/bounds/info records. Never replace an index or
     * remove a logical scene object to produce the controlled alias. */
    for (uint32_t i = 0; i < gap; i++) {
      manager.resource_handle(float4x4::identity());
    }
    source_reserved_resources = gap;
  }
  void sync_source_mesh(draw::ObjectRef &ref, draw::Manager &manager)
  {
    if (ref.object->type != OB_MESH || !source_error.empty()) { return; }
    const auto handles = manager.unique_handle(ref);
    /* MaterialModule's viewport sync is allowed to return the queued default
     * material. A Source resource view must not consume that fallback: compile
     * the actual original slot's depth graph synchronously and use its actual
     * attribute requests to build the original mesh batches. */
    Vector<GPUMaterial *> depth_materials;
    Vector<blender::Material *> original_materials;
    const int material_count = BKE_object_material_used_with_fallback_eval(*ref.object);
    for (int i = 0; i < material_count; i++) {
      blender::Material *material = BKE_object_material_get(ref.object, i + 1);
      if (!material || !material->nodetree || !ELEM(material->hybrid_backend, MA_HYBRID_EEVEE, MA_HYBRID_CYCLES)) {
        source_error = "SourceViewOriginalSlotMaterialUnavailable"; return;
      }
      if (material->hybrid_backend == MA_HYBRID_CYCLES) {
        /* No alternate EV output, including mixed slots on one mesh. Native
         * coverage owns these primitives; nullptr only requests mesh batches. */
        depth_materials.append(nullptr); original_materials.append(material); continue;
      }
      const eMaterialPipeline pipeline = material->surface_render_method == MA_SURFACE_METHOD_FORWARD ?
          MAT_PIPE_PREPASS_FORWARD : MAT_PIPE_PREPASS_DEFERRED;
      GPUMaterial *depth_material = ShaderModule::module_get()->material_shader_get(
          material, material->nodetree, pipeline, MAT_GEOM_MESH, false, nullptr, true, bool(instance->hybrid_raster_context));
      if (!depth_material || GPU_material_status(depth_material) != GPU_MAT_SUCCESS ||
          GPU_material_get_material(depth_material) != material ||
          !shader_uuid_is_source_prepass(GPU_material_uuid_get(depth_material))) {
        source_error = "SourceViewOriginalPrepassShaderUnavailable"; return;
      }
      depth_materials.append(depth_material); original_materials.append(material);
    }
    const auto batches = DRW_cache_object_surface_material_get(ref.object, depth_materials);
    if (batches.size() != depth_materials.size()) {
      source_error = "SourceViewNativeMeshBatchCountMismatch"; return;
    }
    Vector<GPUMaterial *> ev_materials;
    for (GPUMaterial *m : depth_materials) { if (m) { ev_materials.append(m); } }
    manager.extract_object_attributes(handles, ref, ev_materials);
    for (int i : depth_materials.index_range()) {
      if (!batches[i] || !depth_materials[i]) { continue; }
      blender::Material *material = original_materials[i];
      GPUMaterial *depth_material = depth_materials[i];
      const bool hidden = (ref.object->visibility_flag & OB_HIDE_RAYCAST) ||
                          material->surface_render_method == MA_SURFACE_METHOD_FORWARD;
      auto *sub = source_prepass->add(material, depth_material, false, hidden, true);
      sub->material_set(manager, depth_material);
      sub->push_constant("source_material_slot", i + 1);
      if (instance->hybrid_raster_context) {
        hybrid_raster_context_bind(*sub,*instance->hybrid_raster_context,int(material->hybrid_node_semantics));
      }

      sub->draw(batches[i], handles);
    }
    std::vector<uint64_t> batch_instances;
    for (int i = 0; i < ref.instances_count(); i++) {
      const uint64_t *identity = source_instance_keys.lookup_ptr(draw::ObjectKey(ref, i));
      if (!identity || !source_seen_instances.insert(*identity).second) {
        source_error = "SourceViewNativeDrawInstanceUnboundOrDuplicate"; return;
      }
      source_draw_handles.add_new(*identity, handles.sub_handle(i));
      batch_instances.push_back(*identity);
      if (*identity == source_caller_instance) {
        if (source_caller.is_valid()) { source_error = "SourceViewDuplicateCallerDrawHandle"; return; }
        source_caller = handles.sub_handle(i);
      }
    }
    for (int i : batches.index_range()) {
      if (batches[i]) { source_batches.push_back({batches[i], original_materials[i], uint32_t(i), batch_instances,
          depth_materials[i] ? GPU_material_uuid_get(depth_materials[i]) : 0}); }
    }
  }
  bool end_source_sync(size_t expected_instances)
  {
    if (!source_error.empty()) { return false; }
    if (!source_caller.is_valid() || source_seen_instances.size() != expected_instances) {
      source_error = "SourceViewIncompleteNativeDrawInstanceSet"; return false;
    }
    instance->pipelines.has_raycast = true;
    source_prepass->end_sync();
    return true;
  }

  bool map_source_primitives()
  {
    if (!source_scene) { source_error = "SourceIndexMapOwnerMissing"; return false; }
    const auto &scene = *source_scene;
    using CornerKey = std::tuple<uint64_t, uint32_t, std::array<int, 3>>;
    std::map<CornerKey, size_t> expected;
    source_common_raster_keys.resize(scene.snapshot.triangles.size(), int2(0));
    for (size_t i = 0; i < scene.snapshot.triangles.size(); i++) {
      const auto &native = scene.runtime_primitives[i];
      const auto &primitive = scene.primitives[i];
      const auto slots = native.mesh->attributes().lookup_or_default<int>(
          "material_index", bke::AttrDomain::Face, 0);
      const int slot = slots.varray[primitive.face_index];
      if (slot < 0 || !expected.emplace(CornerKey(scene.snapshot.triangles[i].instance_id,
                                                uint32_t(slot), primitive.corners), i).second) {
        source_error = "SourceIndexMapDuplicateOrInvalidCommonPrimitive"; return false;
      }
    }
    std::map<gpu::IndexBuf *, std::vector<uint32_t>> decoded;
    std::set<size_t> seen;
    for (const auto &request : source_batches) {
      if (request.batch->prim_type != GPU_PRIM_TRIS || !request.batch->elem ||
          !request.batch->elem->is_init()) {
        source_error = "SourceIndexMapOriginalTriangleBatchUnavailable"; return false;
      }
      auto &ibo = *request.batch->elem;
      auto [found, inserted] = decoded.try_emplace(&ibo);
      if (inserted) {
        if (!source_index_readback(ibo, found->second, source_error)) { return false; }
        source_index_readbacks++;
      }
      const auto &corners = found->second;
      if (corners.size() % 3 != 0) { source_error = "SourceIndexMapInvalidTriangleCount"; return false; }
      const uint32_t material_uid = DEG_get_original(request.material)->id.session_uid;
      for (uint64_t instance_id : request.instances) {
        const auto *handle = source_draw_handles.lookup_ptr(instance_id);
        if (!handle) { source_error = "SourceIndexMapFullInstanceUnbound"; return false; }
        for (size_t local = 0; local < corners.size() / 3; local++) {
          if (corners[3*local] > INT_MAX || corners[3*local+1] > INT_MAX ||
              corners[3*local+2] > INT_MAX) {
            source_error = "SourceIndexMapCornerOutOfRange"; return false;
          }
          const std::array<int,3> triple{int(corners[3*local]), int(corners[3*local+1]),
                                        int(corners[3*local+2])};
          const auto common = expected.find(CornerKey(instance_id, request.material_slot, triple));
          if (common == expected.end()) { source_error = "SourceIndexMapUnknownNativeCornerTriple"; return false; }
          const size_t i = common->second;
          const auto &tri = scene.snapshot.triangles[i];
          const auto &mat = scene.snapshot.materials[tri.material_index];
          if (mat.id != material_uid || !seen.insert(i).second) {
            source_error = "SourceIndexMapMaterialMismatchOrDuplicate"; return false;
          }
          source_primitive_bindings.push_back({instance_id, tri.primitive_id, mat.id,
              handle->index(), request.material_slot, uint32_t(local), ibo.index_start_get(),
              ibo.index_base_get(), ibo.is_32bit() ? 32u : 16u, int(mat.backend), triple, request.prepass_shader_uuid});
          source_common_raster_keys[i] = int2(request.material_slot + 1, local + 1);
        }
      }
    }
    if (seen.size() != expected.size()) { source_error = "SourceIndexMapIncompleteCommonPrimitiveSet"; return false; }
    std::sort(source_primitive_bindings.begin(), source_primitive_bindings.end(),
        [](const auto &a, const auto &b) {
          return std::tie(a.resource_index,a.material_slot,a.batch_primitive) <
                 std::tie(b.resource_index,b.material_slot,b.batch_primitive);
        });
    for (size_t i = 0; i < source_primitive_bindings.size(); i++) {
      const auto &b = source_primitive_bindings[i];
      if (!source_raster_bindings.emplace(std::make_tuple(b.resource_index, b.material_slot + 1,
                                                        b.batch_primitive + 1), i).second) {
        source_error = "SourceRasterIdentityDuplicate"; return false;
      }
    }
    return true;
  }

  bool render_cycles_coverage(draw::View &view)
  {
    const auto fail = [&](const char *message) { source_error = message; return false; };
    if (!source_scene || !source_query) { return fail("SourceCoverageOwnerMissing"); }
    const auto &scene = *source_scene;
    const auto &query = *source_query;
    if (std::none_of(scene.snapshot.materials.begin(), scene.snapshot.materials.end(),
        [](const auto &m) { return m.backend == render::hybrid::Backend::Cycles; })) { return true; }
    const auto *service = query.source_coverage_service;
    if (!service || service->epoch != scene.snapshot.epoch || service->time != scene.snapshot.time ||
        !service->generation || !service->evaluate || !service->current || !service->current()) {
      return fail("EeveeSourceViewNativeCyclesCoverageUnavailable");
    }
    gpu::Shader *shader = GPU_shader_create_from_info_name("eevee_hybrid_source_coverage");
    gpu::Shader *capture_shader = GPU_shader_create_from_info_name("eevee_hybrid_source_coverage_capture");
    QueryScopeExit shader_cleanup([&]() {
      if (shader) { GPU_shader_free(shader); }
      if (capture_shader) { GPU_shader_free(capture_shader); }
    });
    if (!shader || !capture_shader) { return fail("SourceCoverageRasterShaderUnavailable"); }
    const size_t texels = size_t(extent.x) * extent.y;
    if (!texels || texels > SIZE_MAX / sizeof(HybridSourceCoverageFragment) ||
        texels * sizeof(HybridSourceCoverageFragment) > GPU_max_storage_buffer_size()) {
      return fail("SourceCoverageFullViewStorageUnavailable");
    }
    gpu::StorageBuf *fragment_buf = GPU_storagebuf_create_ex(
        texels * sizeof(HybridSourceCoverageFragment), nullptr, GPU_USAGE_DYNAMIC,
        "Actual native CY Source raster fragments");
    QueryScopeExit storage_cleanup([&]() { if (fragment_buf) { GPU_storagebuf_free(fragment_buf); } });
    if (!fragment_buf) { return fail("SourceCoverageFullViewStorageAllocationFailed"); }
    draw::Texture capture_dummy{"Source coverage capture raster attachment"};
    draw::Framebuffer capture_fb{"Source coverage isolated raster capture"};
    capture_dummy.ensure_2d(gpu::TextureFormat::UNORM_8, extent, GPU_TEXTURE_USAGE_ATTACHMENT);
    capture_fb.ensure(GPU_ATTACHMENT_NONE, GPU_ATTACHMENT_TEXTURE(capture_dummy));
    gpu::FrameBuffer *previous_fb = GPU_framebuffer_active_get();
    QueryScopeExit framebuffer_cleanup([&]() {
      if (previous_fb) { GPU_framebuffer_bind(previous_fb); }
      GPU_scissor_test(false);
    });
    const float3 origin = math::invert(view.viewmat()).location();
    for (size_t i = 0; i < scene.snapshot.triangles.size(); i++) {
      const auto &triangle = scene.snapshot.triangles[i];
      const auto &binding = scene.runtime_primitives[i];
      if (scene.snapshot.materials[triangle.material_index].backend != render::hybrid::Backend::Cycles ||
          (binding.object->visibility_flag & OB_HIDE_RAYCAST) ||
          binding.material->surface_render_method == MA_SURFACE_METHOD_FORWARD) { continue; }
      const auto *handle = source_draw_handles.lookup_ptr(triangle.instance_id);
      if (!handle) { return fail("SourceCoverageFullInstanceUnbound"); }
      if (i >= source_common_raster_keys.size() || source_common_raster_keys[i].x < 1 ||
          source_common_raster_keys[i].y < 1) { return fail("SourceCoveragePrimitiveUnbound"); }
      if (!service->current()) { return fail("SourceCoverageCancelledBeforeCapture"); }
      GPUVertFormat format = {};
      const uint pos = GPU_vertformat_attr_add(&format, "pos", gpu::VertAttrType::SFLOAT_32_32_32);
      const uint nor = GPU_vertformat_attr_add(&format, "nor", gpu::VertAttrType::SFLOAT_32_32_32);
      const uint bary = GPU_vertformat_attr_add(&format, "barycentric", gpu::VertAttrType::SFLOAT_32_32);
      const uint triangle0 = GPU_vertformat_attr_add(&format, "triangle_v0", gpu::VertAttrType::SFLOAT_32_32_32);
      const uint triangle1 = GPU_vertformat_attr_add(&format, "triangle_v1", gpu::VertAttrType::SFLOAT_32_32_32);
      const uint triangle2 = GPU_vertformat_attr_add(&format, "triangle_v2", gpu::VertAttrType::SFLOAT_32_32_32);
      const float3 vertex0(triangle.vertices[0][0],triangle.vertices[0][1],triangle.vertices[0][2]);
      const float3 vertex1(triangle.vertices[1][0],triangle.vertices[1][1],triangle.vertices[1][2]);
      const float3 vertex2(triangle.vertices[2][0],triangle.vertices[2][1],triangle.vertices[2][2]);
      gpu::VertBuf *vbo = GPU_vertbuf_create_with_format(format);
      GPU_vertbuf_data_alloc(*vbo, 3);
      const float3x3 normal_matrix = math::transpose(math::invert(float3x3(binding.object_to_world)));
      const float2 barycentrics[3] = {float2(0, 0), float2(1, 0), float2(0, 1)};
      for (int v = 0; v < 3; v++) {
        const int corner = scene.primitives[i].corners[v];
        const float3 P = binding.mesh->vert_positions()[binding.mesh->corner_verts()[corner]];
        const float3 N = math::normalize(normal_matrix * binding.mesh->corner_normals()[corner]);
        GPU_vertbuf_attr_set(vbo, pos, v, &P); GPU_vertbuf_attr_set(vbo, nor, v, &N);
        GPU_vertbuf_attr_set(vbo, bary, v, &barycentrics[v]);
        GPU_vertbuf_attr_set(vbo, triangle0, v, &vertex0);
        GPU_vertbuf_attr_set(vbo, triangle1, v, &vertex1);
        GPU_vertbuf_attr_set(vbo, triangle2, v, &vertex2);
      }
      gpu::Batch *batch = GPU_batch_create_ex(GPU_PRIM_TRIS, vbo, nullptr, GPU_BATCH_OWNS_VBO);
      QueryScopeExit batch_cleanup([&]() { GPU_batch_discard(batch); });
      const uint64_t batch_id = uint64_t(i) + 1;
      const uint4 token(uint32_t(query.hit.query_id), uint32_t(query.hit.query_id >> 32),
                        uint32_t(batch_id), uint32_t(batch_id >> 32));
      DRWState culling = DRW_STATE_NO_DRAW;
      if (binding.material->blend_flag & MA_BL_CULL_BACKFACE) {
        culling = math::determinant(float3x3(binding.object_to_world)) < 0 ?
                      DRW_STATE_CULL_FRONT : DRW_STATE_CULL_BACK;
      }
      /* Rasterize the actual triangle independently of scene depth. Do not
       * decide GPU edge ownership by a differently rounded CPU intersection.
       * Full-view slots, not an append queue, make every raster pixel exact. */
      GPU_storagebuf_clear_to_zero(fragment_buf);
      GPU_framebuffer_bind(capture_fb);
      GPU_framebuffer_viewport_set(capture_fb, 0, 0, extent.x, extent.y);
      GPU_scissor_test(false);
      draw::PassSimple capture("Original Source view CY primitive capture"); capture.init();
      capture.state_set(DRW_STATE_WRITE_COLOR | DRW_STATE_CLIP_CONTROL_UNIT_RANGE | culling);
      capture.shader_set(capture_shader);
      capture.bind_ssbo("source_fragments", fragment_buf);
      capture.push_constant("source_model", binding.object_to_world);
      capture.push_constant("source_view", view.viewmat());
      capture.push_constant("source_projection", view.winmat());
      capture.push_constant("source_view_origin", origin);
      capture.push_constant("source_capture_extent", extent);
      capture.push_constant("source_capture_token", std::bit_cast<int4>(token));
      capture.draw(batch); instance->manager->submit(capture, view);
      GPU_memory_barrier(GPU_BARRIER_SHADER_STORAGE | GPU_BARRIER_BUFFER_UPDATE);
      HybridSourceCoverageRequest request;
      request.epoch = scene.snapshot.epoch; request.time = scene.snapshot.time;
      request.generation = service->generation; request.query_id = query.hit.query_id;
      request.batch_id = batch_id;
      request.instance_id = triangle.instance_id; request.primitive_id = triangle.primitive_id;
      request.material_id = scene.snapshot.materials[triangle.material_index].id;
      request.extent = extent; request.caller_context = query.node_path; request.origin = origin;
      request.fragments.resize(texels); GPU_storagebuf_read(fragment_buf, request.fragments.data());
      for (size_t pixel = 0; pixel < texels; pixel++) {
        const auto &fragment = request.fragments[pixel];
        if (fragment.identity.w == 0) {
          if (fragment.identity != uint4(0) || fragment.token != uint4(0)) {
            return fail("SourceCoverageBlankFragmentIdentityMismatch");
          }
          continue;
        }
        if (fragment.identity != uint4(uint32_t(pixel % extent.x), uint32_t(pixel / extent.x), 0, 2) ||
            fragment.token != token) { return fail("SourceCoverageExactRasterIdentityMismatch"); }
      }
      if (!service->current()) { return fail("SourceCoverageCancelledAfterCapture"); }
      const auto response = service->evaluate(request);
      if (response.status != "CompleteOriginalNativeCyclesViewCoverage") {
        source_error = response.status; return false;
      }
      if (response.epoch != request.epoch || response.time != request.time ||
          response.generation != request.generation || response.query_id != request.query_id ||
          response.batch_id != request.batch_id || response.instance_id != request.instance_id ||
          response.primitive_id != request.primitive_id || response.material_id != request.material_id ||
          response.extent != request.extent || response.pixels.size() != texels) {
        return fail("SourceCoverageNativeResponseIdentityMismatch");
      }
      uint32_t evaluated = 0;
      for (size_t pixel = 0; pixel < texels; pixel++) {
        const float4 &p = response.pixels[pixel];
        if (!std::isfinite(p.x) || !std::isfinite(p.y) || !std::isfinite(p.z) ||
            (p.w != 0.0f && p.w != 1.0f) ||
            (p.w == 1.0f && request.fragments[pixel].identity.w != 2)) {
          return fail("SourceCoverageNativeResponseNonFiniteOrInvalid");
        }
        evaluated += p.w == 1.0f;
      }
      if (response.shader_evaluations != evaluated) {
        return fail("SourceCoverageNativeResponseEvaluationCountMismatch");
      }
      gpu::Texture *native = GPU_texture_create_2d("Original CY Source raster response",
          extent.x, extent.y, 1, gpu::TextureFormat::SFLOAT_32_32_32_32,
          GPU_TEXTURE_USAGE_SHADER_READ, reinterpret_cast<const float *>(response.pixels.data()));
      QueryScopeExit tex_cleanup([&]() { if (native) { GPU_texture_free(native); } });
      if (!native) { return fail("SourceCoverageTextureAllocationFailed"); }
      if (!service->current()) { return fail("SourceCoverageCancelledBeforeCommit"); }
      GPU_framebuffer_bind(previous_fb);
      GPU_framebuffer_viewport_set(previous_fb, 0, 0, extent.x, extent.y);
      draw::PassSimple coverage("Original CY Source view primitive"); coverage.init();
      coverage.state_set(DRW_STATE_WRITE_COLOR | DRW_STATE_WRITE_DEPTH |
                         DRW_STATE_DEPTH_GREATER_EQUAL | DRW_STATE_CLIP_CONTROL_UNIT_RANGE | culling);
      coverage.shader_set(shader); coverage.bind_texture("source_native_response", native);
      coverage.push_constant("source_model", binding.object_to_world);
      coverage.push_constant("source_view", view.viewmat());
      coverage.push_constant("source_projection", view.winmat());
      coverage.push_constant("source_object_id", int(handle->index()));
      coverage.push_constant("source_primitive_key", source_common_raster_keys[i]);
      coverage.push_constant("source_hash_scale", instance->uniform_data.pipeline.alpha_hash_scale);
      coverage.push_constant("source_hash_offset", instance->sampling.rng_get(SAMPLING_TRANSPARENCY));
      coverage.draw(batch); instance->manager->submit(coverage, view);
      source_cycles_primitives++; source_cycles_shader_evaluations += response.shader_evaluations;
    }
    return true;
  }
  bool render_cycles_shadow_pages(draw::View &view, gpu::StorageBuf *views_buf,
      gpu::StorageBuf *map_buf, gpu::Texture *atlas, int view_count, int page_size, bool debug_cost)
  {
    const auto fail=[&](const char *message){source_error=message;return false;};
    if(!source_scene || !source_query || !source_query->source_shadow_page_service) {
      return fail("SourceShadowPageOwnerUnavailable");
    }
    const auto &scene=*source_scene;const auto &query=*source_query;
    const auto &service=*query.source_shadow_page_service;
    if(service.epoch!=scene.snapshot.epoch || service.time!=scene.snapshot.time ||
        service.query_id!=query.hit.query_id || !service.generation || !service.current ||
        !service.evaluate || !service.complete || !service.current() ||
        page_size!=SHADOW_PAGE_RES || view_count<0 || view_count>SHADOW_VIEW_MAX) {
      return fail("SourceShadowPageServiceContextInvalid");
    }
    source_shadow_pages.native_update_rounds++;source_shadow_pages.native_views+=view_count;
    std::vector<ShadowRenderView> native_views(SHADOW_VIEW_MAX);
    std::vector<uint32_t> native_map(SHADOW_RENDER_MAP_SIZE);
    GPU_memory_barrier(GPU_BARRIER_BUFFER_UPDATE | GPU_BARRIER_SHADER_STORAGE);
    GPU_storagebuf_read(views_buf,native_views.data());GPU_storagebuf_read(map_buf,native_map.data());
    /* Native finalize allocates view slots through atomicAdd. A GPU append
     * ordinal is not the identity of a tilemap/LOD. Keep every original slot,
     * matrix and physical-page address intact, but visit the complete native
     * set by its authoritative tilemap/LOD key. In particular, the precommit
     * checkpoint must not choose a different first page after a cold start.
     * Never sort/match by depth, direction, position, transparency or colour. */
    std::vector<int> ordered_views;
    ordered_views.reserve(view_count);
    for (int v=0;v<view_count;v++) {
      if (native_views[v].tilemap_tiles_index<0 || native_views[v].tilemap_lod<0 ||
          native_views[v].tilemap_lod>SHADOW_TILEMAP_LOD) {
        return fail("SourceShadowPageNativeTilemapIdentityInvalid");
      }
      ordered_views.push_back(v);
    }
    const auto native_key=[&](int v) {
      return std::pair(native_views[v].tilemap_tiles_index,native_views[v].tilemap_lod);
    };
    std::sort(ordered_views.begin(),ordered_views.end(),[&](int a,int b) {
      return native_key(a)<native_key(b);
    });
    for(size_t v=1;v<ordered_views.size();v++) {
      if(native_key(ordered_views[v-1])==native_key(ordered_views[v])) {
        return fail("SourceShadowPageDuplicateNativeTilemapLODIdentity");
      }
    }
    gpu::Shader *capture=GPU_shader_create_from_info_name("eevee_hybrid_shadow_page_capture");
    gpu::Shader *validate=GPU_shader_create_from_info_name("eevee_hybrid_shadow_page_validate");
    gpu::Shader *replay=GPU_shader_create_from_info_name("eevee_hybrid_shadow_page_replay");
    QueryScopeExit shaders_cleanup([&](){GPU_shader_unbind();
      if(capture)GPU_shader_free(capture);if(validate)GPU_shader_free(validate);if(replay)GPU_shader_free(replay);});
    if(!capture || !validate || !replay){return fail("SourceShadowPageGPUShaderUnavailable");}
    gpu::FrameBuffer *native_fb=GPU_framebuffer_active_get();
    QueryScopeExit state_cleanup([&](){GPU_scissor_test(false);if(native_fb)GPU_framebuffer_bind(native_fb);});
    draw::StorageBuffer<HybridShadowPageHeader> header("Original VSM CY fragment batch header");
    for(size_t i=0;i<scene.snapshot.triangles.size();i++) {
      const auto &triangle=scene.snapshot.triangles[i];const auto &binding=scene.runtime_primitives[i];
      const auto &material=scene.snapshot.materials[triangle.material_index];
      if(material.backend!=render::hybrid::Backend::Cycles){continue;}
      /* Preserve the original EV shadow visibility and shadow-only cull flag.
       * CY native shadow linking/visibility is independently authorized below. */
      if(binding.object->visibility_flag & OB_HIDE_SHADOW){continue;}
      GPUVertFormat format={};
      const uint pos=GPU_vertformat_attr_add(&format,"pos",gpu::VertAttrType::SFLOAT_32_32_32);
      const uint bary=GPU_vertformat_attr_add(&format,"barycentric",gpu::VertAttrType::SFLOAT_32_32);
      gpu::VertBuf *vbo=GPU_vertbuf_create_with_format(format);GPU_vertbuf_data_alloc(*vbo,3);
      const float2 barycentrics[3]={{0,0},{1,0},{0,1}};
      for(int v=0;v<3;v++) {
        const float3 P=binding.mesh->vert_positions()[binding.mesh->corner_verts()[scene.primitives[i].corners[v]]];
        GPU_vertbuf_attr_set(vbo,pos,v,&P);GPU_vertbuf_attr_set(vbo,bary,v,&barycentrics[v]);
      }
      gpu::Batch *batch=GPU_batch_create_ex(GPU_PRIM_TRIS,vbo,nullptr,GPU_BATCH_OWNS_VBO);
      QueryScopeExit batch_cleanup([&](){GPU_batch_discard(batch);});
      for(const int v:ordered_views) {
        const auto &native_view=native_views[v];
        if(native_view.viewport_index>=16){return fail("SourceShadowPageViewportInvalid");}
        const int side=std::min(1<<native_view.viewport_index,SHADOW_TILEMAP_RES);
        for(int y=0;y<side;y++)for(int x=0;x<side;x++) {
          const uint32_t physical=native_map[v*SHADOW_TILEMAP_LOD0_LEN+y*SHADOW_TILEMAP_RES+x];
          if(physical>=SHADOW_MAX_PAGE){continue;}
          if(!service.current()){return fail("SourceShadowPageCancelledBeforeCapture");}
          if(source_shadow_batch==UINT64_MAX){return fail("SourceShadowPageBatchIdentityExhausted");}
          const uint64_t batch_id=++source_shadow_batch;
          const uint4 identity(uint32_t(batch_id),uint32_t(batch_id>>32),
                               uint32_t(query.hit.query_id),uint32_t(query.hit.query_id>>32));
          /* OpenGL Draw push constants use glUniform*iv, not glUniform*uiv.
           * Transport all 128 identity bits in int4, then recover uint4 in the
           * shader; never cast any epoch/query identity through float. */
          const int4 uniform_identity=std::bit_cast<int4>(identity);
          std::vector<HybridShadowPageFragment> fragments;
          int capacity=16;
          gpu::StorageBuf *fragment_buf=nullptr;
          QueryScopeExit buffer_cleanup([&](){if(fragment_buf)GPU_storagebuf_free(fragment_buf);});
          while(true) {
            if(uint64_t(capacity)*sizeof(HybridShadowPageFragment)>GPU_max_storage_buffer_size()) {
              return fail("SourceShadowPageStorageCapacityUnavailable");
            }
            if(fragment_buf)GPU_storagebuf_free(fragment_buf);
            fragment_buf=GPU_storagebuf_create_ex(size_t(capacity)*sizeof(HybridShadowPageFragment),
                nullptr,GPU_USAGE_DYNAMIC,"Actual native VSM CY raster fragments");
            if(!fragment_buf){return fail("SourceShadowPageStorageAllocationFailed");}
            header.count=0;header.overflow=0;header.invalid=0;header.abi=1;header.token=identity;header.push_update();
            draw::PassSimple draw("Original VSM CY primitive capture");draw.init();
            /* WRITE_NONE enables GL_RASTERIZER_DISCARD, even for an SSBO-only
             * fragment shader. Match the original attachment-less shadow pass. */
            DRWState state=DRW_STATE_WRITE_DEPTH | DRW_STATE_DEPTH_LESS;
            if(binding.material->blend_flag & MA_BL_CULL_BACKFACE_SHADOW) {
              state|=math::determinant(float3x3(binding.object_to_world))<0 ? DRW_STATE_CULL_FRONT : DRW_STATE_CULL_BACK;
            }
            draw.state_set(state);draw.shader_set(capture);
            draw.bind_ssbo("page_render_views",views_buf);draw.bind_ssbo("page_render_map",map_buf);
            draw.bind_ssbo("page_header",&header);draw.bind_ssbo("page_fragments",fragment_buf);
            draw.bind_resources(instance->sampling);
            draw.push_constant("page_model",binding.object_to_world);draw.push_constant("page_view_index",v);
            draw.push_constant("page_capture_capacity",capacity);draw.push_constant("page_expected_token",uniform_identity);
            draw.draw(batch);
            GPU_scissor(x*page_size,y*page_size,page_size,page_size);GPU_scissor_test(true);
            instance->manager->submit(draw,view);source_shadow_pages.capture_draws++;GPU_scissor_test(false);
            GPU_memory_barrier(GPU_BARRIER_SHADER_STORAGE|GPU_BARRIER_BUFFER_UPDATE);header.read();
            if(header.invalid || header.abi!=1 || header.token!=identity){
              std::ostringstream detail;detail<<"SourceShadowPageCaptureIdentityInvalid:count="<<header.count
                  <<",invalid="<<header.invalid<<",abi="<<header.abi<<",token=";
              for(int k=0;k<4;k++)detail<<header.token[k]<<":"<<identity[k]<<";";
              source_error=detail.str();return false;
            }
            if(header.overflow) {
              /* Repeat the ORIGINAL raster with more storage; never truncate
               * fragments or change resolution/coverage/depth/sample count. */
              if(header.count<=uint32_t(capacity) || header.count>uint32_t(INT_MAX)) {
                return fail("SourceShadowPageCaptureOverflowInvalid");
              }
              capacity=int(header.count);source_shadow_pages.overflow_replays++;continue;
            }
            fragments.resize(capacity);GPU_storagebuf_read(fragment_buf,fragments.data());
            if(header.count>uint32_t(capacity)){return fail("SourceShadowPageCaptureCountInvalid");}
            fragments.resize(header.count);break;
          }
          if(fragments.empty()){continue;}
          HybridSourceShadowPageRequest request;
          request.epoch=scene.snapshot.epoch;request.time=scene.snapshot.time;
          request.generation=service.generation;request.query_id=query.hit.query_id;request.batch_id=batch_id;
          request.instance_id=triangle.instance_id;request.primitive_id=triangle.primitive_id;request.material_id=material.id;
          request.shadow_policy=query.shadow_policy;request.caller_context=query.node_path;
          request.shadow_set_membership=native_view.shadow_set_membership;
          request.view_index=v;request.page_x=x;request.page_y=y;request.physical_page=physical;
          request.fragments=std::move(fragments);
          const uint3 physical_page=shadow_page_unpack(physical);
          for(const auto &fragment:request.fragments) {
            const uint pixel_x=fragment.identity.y,pixel_y=fragment.identity.z;
            const uint3 expected((physical_page.x<<SHADOW_PAGE_LOD)|(pixel_x&(SHADOW_PAGE_RES-1)),
                                 (physical_page.y<<SHADOW_PAGE_LOD)|(pixel_y&(SHADOW_PAGE_RES-1)),physical_page.z);
            if(fragment.identity.x!=uint(v) || fragment.identity.w!=1 ||
                (pixel_x>>SHADOW_PAGE_LOD)!=uint(x) || (pixel_y>>SHADOW_PAGE_LOD)!=uint(y) ||
                fragment.atlas_depth.xyz()!=expected || !std::isfinite(fragment.origin.w) || fragment.origin.w<0 ||
                fragment.atlas_depth.w!=std::bit_cast<uint32_t>(fragment.origin.w)+2u) {
              return fail("SourceShadowPageExactNativeAtlasAddressOrDepthMismatch");
            }
          }
          const auto response=service.evaluate(request);
          if(response.status!="CompleteOriginalNativeCyclesShadowPage") {source_error=response.status;return false;}
          if(response.epoch!=request.epoch || response.time!=request.time || response.generation!=request.generation ||
              response.query_id!=request.query_id || response.batch_id!=request.batch_id ||
              response.instance_id!=request.instance_id || response.primitive_id!=request.primitive_id ||
              response.material_id!=request.material_id || response.transparency.size()!=request.fragments.size() ||
              response.shader_evaluations+response.declared_opaque+response.declared_excluded!=request.fragments.size()) {
            return fail("SourceShadowPageResponseIdentityMismatch");
          }
          for(const auto &T:response.transparency) {
            if(!std::isfinite(T.x)||!std::isfinite(T.y)||!std::isfinite(T.z)||T.w!=1) {
              return fail("SourceShadowPageResponseNonFiniteOrUnauthorized");
            }
          }
          /* Count the actual authenticated native shader work even if generation
           * changes before the atlas commit. Never claim an evaluated batch was
           * submitted merely because GPU preflight accepted its identities. */
          source_shadow_pages.fragments+=request.fragments.size();
          source_shadow_pages.shader_evaluations+=response.shader_evaluations;
          source_shadow_pages.declared_opaque+=response.declared_opaque;
          source_shadow_pages.declared_excluded+=response.declared_excluded;
          std::vector<float4> padded_transparency(capacity,float4(0));
          std::copy(response.transparency.begin(),response.transparency.end(),padded_transparency.begin());
          gpu::StorageBuf *rgb=GPU_storagebuf_create_ex(size_t(capacity)*sizeof(float4),
              padded_transparency.data(),GPU_USAGE_DYNAMIC,"Original native CY shadow RGB");
          if(!rgb){return fail("SourceShadowPageResponseStorageUnavailable");}
          QueryScopeExit rgb_cleanup([&](){GPU_storagebuf_free(rgb);});
          draw::StorageBuffer<HybridShadowPageReplayStats> replay_stats("Native VSM actual CY atlas writes");
          replay_stats=HybridShadowPageReplayStats{};replay_stats.push_update();
          const auto run=[&](gpu::Shader *shader) {
            draw::PassSimple pass("Native VSM CY authorization/replay");pass.init();pass.shader_set(shader);
            pass.bind_ssbo("page_header",&header);pass.bind_ssbo("page_fragments",fragment_buf);
            pass.bind_ssbo("page_native_transparency",rgb);pass.bind_image("page_atlas_img",atlas);
            if(shader==replay){pass.bind_ssbo("page_replay_stats",&replay_stats);}
            pass.push_constant("page_response_count",int(request.fragments.size()));
            pass.push_constant("page_expected_token",uniform_identity);pass.push_constant("page_debug_cost",debug_cost);
            pass.dispatch(int3((request.fragments.size()+63)/64,1,1));instance->manager->submit(pass);
            GPU_memory_barrier(GPU_BARRIER_SHADER_STORAGE|GPU_BARRIER_BUFFER_UPDATE|GPU_BARRIER_SHADER_IMAGE_ACCESS);
            header.read();return !header.invalid && header.token==identity && header.count==request.fragments.size();
          };
          if(!run(validate)){return fail("SourceShadowPageGPUPreflightFailed");}
          source_shadow_pages.preflight_batches++;
          if(service.precommit && !service.precommit(request,source_shadow_pages)) {
            return fail("SourceShadowPageOwnerPrecommitRejected");
          }
          if(!service.current()){return fail("SourceShadowPageCancelledBeforeAtlasCommit");}
          if(!run(replay)){return fail("SourceShadowPageGPUReplayFailed");}
          replay_stats.read();
          if(uint64_t(replay_stats.depth_writes)+replay_stats.transparent_discards!=request.fragments.size() ||
              replay_stats.depth_changed>replay_stats.depth_writes) {
            return fail("SourceShadowPageActualAtlasWriteAccountingMismatch");
          }
          source_shadow_pages.depth_writes+=replay_stats.depth_writes;
          source_shadow_pages.depth_changed+=replay_stats.depth_changed;
          source_shadow_pages.transparent_discards+=replay_stats.transparent_discards;
          source_shadow_pages.batches++;
          source_shadow_pages.submitted_fragments+=request.fragments.size();
        }
      }
    }
    return true;
  }
  bool bind_cycles_shadow_page_callbacks()
  {
    const bool required=source_scene && source_query &&
        source_query->shadow_policy.id==render::hybrid::ShadowPolicy::SourceCompatible &&
        std::any_of(source_scene->snapshot.materials.begin(),source_scene->snapshot.materials.end(),
            [](const auto &m){return m.backend==render::hybrid::Backend::Cycles;});
    if(!required){instance->hybrid_shadow_page_callbacks=nullptr;return true;}
    const auto *service=source_query->source_shadow_page_service;
    if(!service || !service->begin || !service->complete) {
      source_error="SourceNativeCyclesShadowPagesUnavailable";return false;
    }
    /* Member-owned callbacks live through the ENTIRE owned query, including
     * DeferredLayer::render's subsequent native ShadowModule::render. A
     * prepare-local callback leaves pages cleared by transparent EV casters
     * without their CY contributors on that second update. */
    source_shadow_callbacks.begin=[this]() {
      source_shadow_pages.ready=false;
      if(!source_error.empty()){return false;}
      const auto &service=*source_query->source_shadow_page_service;
      if(!service.begin || !service.begin()) {
        source_error="SourceShadowPageBeginCancelledOrStale";return false;
      }
      return true;
    };
    source_shadow_callbacks.render=[this](View &view,gpu::StorageBuf *views,gpu::StorageBuf *map,
                                          gpu::Texture *atlas,int count,int size,bool cost) {
      return render_cycles_shadow_pages(view,views,map,atlas,count,size,cost);
    };
    source_shadow_callbacks.complete=[this]() {
      if(!source_error.empty()){return false;}
      const auto &service=*source_query->source_shadow_page_service;
      if(!service.complete || !service.complete(source_shadow_pages)) {
        source_error="SourceShadowPageCompletionRejected";return false;
      }
      source_shadow_pages.ready=true;return true;
    };
    instance->hybrid_shadow_page_callbacks=&source_shadow_callbacks;
    return true;
  }
  bool capture_versioned_probes()
  {
    namespace hybrid = render::hybrid;
    /* Reference-generation utilities have no common scene and keep their exact
     * old render loop. Every real scene query passes through this gate. */
    if (!source_scene || !source_query) {
      instance->capture_view.render_world();
      instance->capture_view.render_probes();
      return true;
    }
    const auto *service = source_query->probe_publication_service;
    const auto current = [&]() {
      return !service || (service->epoch == source_scene->snapshot.epoch &&
          service->time == source_scene->snapshot.time && service->generation != 0 &&
          service->current && service->current());
    };
    if (service && (service->epoch != source_scene->snapshot.epoch ||
        service->time != source_scene->snapshot.time || !service->generation || !service->current)) {
      source_error = "NativeProbeInvalidOwnerContext"; return false;
    }
    const blender::World *world = instance->scene->world;
    const hybrid::ProbeDependencies dependencies{source_scene->snapshot.epoch,
        world ? DEG_get_original(world)->id.session_uid : 0, source_scene->snapshot.time};
    if (probe_publication.begin(dependencies) != hybrid::ProbePublicationStatus::Ready) {
      source_error = "NativeProbeInvalidDependencies"; return false;
    }
    probe_stats.ticket = probe_publication.submit();
    const auto previous_observer = hybrid_probe_observer;
    std::function<void(HybridProbeOperation)> observe = [&](HybridProbeOperation operation) {
      auto &gpu = probe_stats.gpu;
      switch (operation) {
        case HybridProbeOperation::WorldFace: ++gpu.world_faces; break;
        case HybridProbeOperation::WorldRemap: ++gpu.world_remaps; break;
        case HybridProbeOperation::WorldIrradiance: ++gpu.world_irradiance_updates; break;
        case HybridProbeOperation::ProbeFace: ++gpu.probe_faces; break;
        case HybridProbeOperation::ProbeRemap: ++gpu.probe_remaps; break;
      }
      if (previous_observer) { (*previous_observer)(operation); }
    };
    hybrid_probe_observer = &observe;
    QueryScopeExit restore_observer([&]() { hybrid_probe_observer = previous_observer; });
    instance->capture_view.render_world();
    instance->capture_view.render_probes();
    GPUFence *fence = GPU_fence_create();
    if (!fence) { source_error = "NativeProbeGpuFenceUnavailable"; return false; }
    QueryScopeExit free_fence([&]() { GPU_fence_free(fence); });
    GPU_fence_signal(fence);
    GPU_fence_wait(fence);
    probe_stats.gpu.gpu_fence_waited = true;
    /* OpenGL's native fence wait is server-side glWaitSync, not a CPU completion
     * observation. The P1 reference explicitly finishes on its GPU owner thread
     * before claiming a completed private resource. No inferred sleep/hit count. */
    GPU_finish();
    probe_stats.gpu.gpu_finished = true;
    probe_stats.completed = probe_publication.complete(probe_stats.ticket, probe_stats.gpu) ==
        hybrid::ProbePublicationStatus::Ready;
    if (!probe_stats.completed) { source_error = "NativeProbeOriginalCaptureIncomplete"; return false; }
    /* Completed private textures are NOT yet a valid published result. */
    if (probe_publication.access(dependencies, true) != hybrid::ProbePublicationStatus::Pending) {
      source_error = "NativeProbePrematurePublication"; return false;
    }
    if (service && service->before_publish) { service->before_publish(probe_stats.ticket, probe_stats.gpu); }
    probe_stats.external_current_before_publish = current();
    if (!probe_stats.external_current_before_publish) {
      probe_publication.cancel();
      source_error = "NativeProbeCancelledOrStaleBeforePublication"; return false;
    }
    probe_stats.published = probe_publication.publish(probe_stats.ticket) == hybrid::ProbePublicationStatus::Ready &&
        probe_publication.access(dependencies, true) == hybrid::ProbePublicationStatus::Ready;
    if (!probe_stats.published) { source_error = "NativeProbePublicationRejected"; return false; }
    return true;
  }
  void prepare(draw::View &view,
               const float3 &position,
               uint32_t sample,
               bool material_uses_shadow_maps = true)
  {
    Instance &inst = *instance;
    /* A native final frame captures its world/sphere resources on the first
     * sample, then reuses them for subsequent shading samples. Rebuilding an
     * owned query at its parent sample must NOT rebake that resource with a
     * different GBuffer quantization/shadow RNG. Keep this resource domain
     * independent of the parent's actual camera/filter sample; camera rays are
     * NOT forced to pixel centers. This is not proof of matched-view appearance.
     * Keep the complete probe capture at sample0, then advance the ORIGINAL
     * sampler to the requested query sample. No shading samples are removed. */
    if (inst.sampling.sample_index() != 0) {
      source_error = "NativeProbeCaptureRequiresFreshSamplingState"; return;
    }
    inst.sampling.step();
    probe_stats.capture_sample = inst.sampling.sample_index() - 1;
    if (source_prepass) {
      /* The screen marcher consumes view/extent-derived thickness, not the
       * Instance's default raytrace values. Match ShadingView::render before
       * the first prepass as well as the actual query material evaluation. */
      inst.raytracing.thickness_parameters_setup(view.winmat(), extent);
    }
    inst.uniform_data.push_update();
    if (!capture_versioned_probes()) { return; }
    for (uint32_t i = 0; i < sample; i++) { inst.sampling.step(); }
    probe_stats.query_sample = inst.sampling.sample_index() - 1;
    if (probe_stats.capture_sample != 0 || probe_stats.query_sample != sample) {
      source_error = "NativeProbeCaptureAndQuerySamplingDomainsMismatch"; return;
    }
    inst.uniform_data.push_update();
    if (inst.hybrid_raster_context) {
      inst.uniform_data.pipeline.ray_type=RayPipelineType(int(inst.hybrid_raster_context->path.x));
      inst.uniform_data.pipeline.is_main_view_inverted=view.is_inverted();
    }
    /* Keep ordinary world/probe capture in its original identity domain. Only
     * this owned Source prepass/query uses full GPU resource indices. */
    inst.uniform_data.pipeline.hybrid_source_identity = bool(source_prepass);
    inst.uniform_data.pipeline.push_update();
    inst.shadows.set_view(view, extent);
    inst.uniform_data.data.push_update();
    inst.planar_probes.set_view(view, extent);
    inst.render_buffers.acquire(extent, RenderBuffers::depth_format,
        source_prepass ? gpu::TextureFormat::UINT_32 : RenderBuffers::object_id_format);
    acquired_buffers = true;
    /* Shadow page usage is tagged at the supplied actual surface depth, not at
     * a main-camera visible pixel. All caster geometry was synced beforehand. */
    const float4 clip = view.winmat() * view.viewmat() * float4(position, 1.0f);
    const float depth = 0.5f * (1.0f - clip.z / clip.w); /* Native Reverse-Z storage. */
    /* Only this query pixel is a receiver. Unqueried pixels stay native
     * Reverse-Z background, rather than inventing a constant-depth plane. */
    /* DEPTH32F_STENCIL8 cannot be uploaded as a GL_FLOAT colour texture.
     * Use the native depth attachment clear, scoped to this owned framebuffer. */
    gpu::FrameBuffer *previous_fb = GPU_framebuffer_active_get();
    if (source_prepass) {
      source_primitive_tx.ensure_2d(gpu::TextureFormat::UINT_32_32, extent,
          GPU_TEXTURE_USAGE_ATTACHMENT | GPU_TEXTURE_USAGE_SHADER_READ | GPU_TEXTURE_USAGE_HOST_READ);
      receiver_depth_fb.ensure(GPU_ATTACHMENT_TEXTURE(inst.render_buffers.depth_tx),
                               GPU_ATTACHMENT_TEXTURE(inst.render_buffers.prepass_normal_tx),
                               GPU_ATTACHMENT_TEXTURE(inst.render_buffers.object_id_tx),
                               GPU_ATTACHMENT_TEXTURE(source_primitive_tx));
      GPU_framebuffer_bind(receiver_depth_fb);
      GPU_framebuffer_viewport_set(receiver_depth_fb, 0, 0, extent.x, extent.y);
      GPU_scissor_test(false);
      GPU_framebuffer_clear_depth_stencil(receiver_depth_fb, inst.film.depth.clear_value, 0);
      GPU_framebuffer_clear_color(receiver_depth_fb, double4(0.0));
      /* The original full ray-visible/hidden passes copy the actual visible
       * depth before hidden surfaces. No receiver-only or constant plane. */
      if (!render_cycles_coverage(view)) { return; }
      source_prepass->render(view, inst.render_buffers.depth_tx, true);
      inst.uniform_data.pipeline.can_raycast = true;
    }
    else {
      receiver_depth_fb.ensure(GPU_ATTACHMENT_TEXTURE(inst.render_buffers.depth_tx));
      GPU_framebuffer_bind(receiver_depth_fb);
      GPU_scissor_test(false);
      GPU_framebuffer_clear_depth_stencil(receiver_depth_fb, 0.0f, 0);
      GPU_scissor(pixel.x, pixel.y, 1, 1);
      GPU_scissor_test(true);
      GPU_framebuffer_clear_depth(receiver_depth_fb, depth);
      GPU_scissor_test(false);
    }
    if (previous_fb) { GPU_framebuffer_bind(previous_fb); }
    inst.hiz_buffer.set_source(&inst.render_buffers.depth_tx);
    inst.lights.set_view(view, extent);
    if (material_uses_shadow_maps) {
      if (!bind_cycles_shadow_page_callbacks()) { return; }
      inst.shadows.render(view, extent);
      if (!source_error.empty()) { return; }
    }
    inst.volume_probes.set_view(view);
    inst.sphere_probes.set_view(view);
    inst.uniform_data.push_update();
  }
};


HybridSubsurfaceReplayResult hybrid_subsurface_replay(Depsgraph *depsgraph,
                                                     const char *original_metadata_file)
{
  namespace serial = io::serialize;
  HybridSubsurfaceReplayResult result;
  if (!depsgraph || DEG_get_mode(depsgraph) != DAG_EVAL_RENDER) {
    result.status = "HybridSubsurfaceReplayRequiresRenderDepsgraph"; return result;
  }
  if (!original_metadata_file || !original_metadata_file[0]) {
    result.status = "HybridSubsurfaceReplayMetadataPathUnavailable"; return result;
  }
  const std::filesystem::path meta_path = std::filesystem::u8path(original_metadata_file);
  const std::string name = meta_path.filename().string();
  const std::string suffix = "meta.json";
  if (!name.ends_with(suffix) || name.size() <= suffix.size()) {
    result.status = "HybridSubsurfaceReplayInvalidMetadataName"; return result;
  }
  const auto prefix = meta_path.parent_path() / name.substr(0, name.size()-suffix.size());
  std::ifstream meta_stream(meta_path);
  if (!meta_stream) { result.status = "HybridSubsurfaceReplayMetadataUnavailable"; return result; }
  serial::JsonFormatter formatter;
  const auto meta_value = formatter.deserialize(meta_stream);
  const auto *meta = meta_value ? meta_value->as_dictionary_value() : nullptr;
  const auto read_int = [&](const char *key, int &out) {
    const auto value = meta ? meta->lookup_int(key) : std::nullopt;
    if (!value || *value < 0 || *value > INT_MAX) { return false; }
    out = int(*value); return true;
  };
  const auto read_array = [&](const char *key, auto &out, size_t count) {
    const auto *array = meta ? meta->lookup_array(key) : nullptr;
    if (!array || size_t(array->elements().size()) != count) { return false; }
    for (size_t i = 0; i < count; i++) {
      const auto &value = *array->elements()[i];
      double number;
      if (const auto *v = value.as_double_value()) { number = v->value(); }
      else if (const auto *v = value.as_int_value()) { number = double(v->value()); }
      else { return false; }
      if (!std::isfinite(number)) { return false; }
      out[i] = float(number);
    }
    return true;
  };
  int version=0, sample_len=0, header_layers=0, closure_layers=0, normal_layers=0;
  float extent_value[2], indirect_extent_value[2], view_value[16], projection_value[16];
  float min_radius_value[1];
  const auto split = meta ? meta->lookup_bool("use_split_radiance") : std::nullopt;
  /* min_radius is a scalar, not a defaultable zero. */
  const auto *radius_item = meta ? meta->lookup("min_radius") : nullptr;
  if (!meta || !read_int("version",version) || version!=1 || !read_int("sample_len",sample_len) || sample_len!=16 ||
      !read_int("header_layers",header_layers) || header_layers<2 ||
      !read_int("closure_layers",closure_layers) || closure_layers<2 ||
      !read_int("normal_layers",normal_layers) || normal_layers<1 || !split.has_value() ||
      !read_array("extent",extent_value,2) || !read_array("indirect_extent",indirect_extent_value,2) ||
      !read_array("view_matrix",view_value,16) || !read_array("projection_matrix",projection_value,16) ||
      !radius_item) {
    result.status = "HybridSubsurfaceReplayInvalidOriginalMetadata"; return result;
  }
  double radius;
  if (const auto *v = (*radius_item)->as_double_value()) { radius = v->value(); }
  else if (const auto *v = (*radius_item)->as_int_value()) { radius = double(v->value()); }
  else { result.status = "HybridSubsurfaceReplayInvalidOriginalMinRadius"; return result; }
  if (!std::isfinite(radius) || radius < double(1e-4f) || radius > 1) {
    result.status = "HybridSubsurfaceReplayInvalidOriginalMinRadius"; return result;
  }
  min_radius_value[0] = float(radius);
  HybridQueryContext context(depsgraph);
  if (!context.ready()) { result.status = "HybridSubsurfaceReplayGPUContextUnavailable"; return result; }
  const auto valid_dimension = [](float x) { return x>=1 && x<=GPU_max_texture_size() && std::trunc(x)==x; };
  if (!valid_dimension(extent_value[0]) || !valid_dimension(extent_value[1]) ||
      !valid_dimension(indirect_extent_value[0]) || !valid_dimension(indirect_extent_value[1])) {
    result.status = "HybridSubsurfaceReplayTextureExtentUnsupported"; return result;
  }
  const int2 extent{int(extent_value[0]),int(extent_value[1])};
  const int2 indirect_extent{int(indirect_extent_value[0]),int(indirect_extent_value[1])};
  const uint64_t pixels=uint64_t(extent.x)*extent.y;
  const uint64_t indirect_pixels=uint64_t(indirect_extent.x)*indirect_extent.y;
  const uint64_t total_bytes=(pixels*(uint64_t(header_layers)+4ull*closure_layers+2ull*normal_layers+3)+6ull*indirect_pixels)*4;
  /* Explicit storage rejection, not reducing texels, samples, radii or precision. */
  if (total_bytes>GPU_max_storage_buffer_size() || (indirect_extent!=extent && indirect_extent!=int2(1))) {
    result.status = "HybridSubsurfaceReplayOriginalStorageUnsupported"; return result;
  }
  const auto read_file = [&](const char *part, auto &out, size_t count) {
    using Value = typename std::remove_reference_t<decltype(out)>::value_type;
    const auto path = std::filesystem::path(prefix.string()+part);
    std::ifstream stream(path,std::ios::binary|std::ios::ate);
    const uint64_t bytes=uint64_t(count)*sizeof(Value);
    if (!stream || stream.tellg()!=std::streampos(bytes)) { return false; }
    stream.seekg(0); out.resize(count);
    stream.read(reinterpret_cast<char *>(out.data()),std::streamsize(bytes));
    return bool(stream);
  };
  std::vector<uint32_t> header,direct,expected_direct;
  std::vector<float> closure,normal,depth,indirect,expected_indirect,samples;
  if (!read_file("header.bin",header,size_t(pixels)*header_layers) ||
      !read_file("closure.bin",closure,size_t(pixels)*closure_layers*4) ||
      !read_file("normal.bin",normal,size_t(pixels)*normal_layers*2) ||
      !read_file("depth.bin",depth,size_t(pixels)) ||
      !read_file("direct_before.bin",direct,size_t(pixels)) ||
      !read_file("indirect_before.bin",indirect,size_t(indirect_pixels)*3) ||
      !read_file("direct_after.bin",expected_direct,size_t(pixels)) ||
      !read_file("indirect_after.bin",expected_indirect,size_t(indirect_pixels)*3) ||
      !read_file("samples.bin",samples,16*4)) {
    result.status = "HybridSubsurfaceReplayOriginalBufferMissingOrSizeMismatch"; return result;
  }
  View view("Original native SSS query replay");
  float4x4 view_matrix,projection_matrix;
  std::memcpy(view_matrix.ptr(),view_value,sizeof(view_value));
  std::memcpy(projection_matrix.ptr(),projection_value,sizeof(projection_value));
  view.sync(view_matrix,projection_matrix);
  HybridLightingResources resources(depsgraph,view,extent,int2(0));
  Instance &inst=*resources.instance;
  if (!(inst.shaders.static_shaders_wait_ready(SUBSURFACE_SHADERS)&SUBSURFACE_SHADERS)) {
    result.status = "HybridSubsurfaceReplayNativeShaderUnavailable"; return result;
  }
  inst.manager->begin_sync(); inst.begin_sync(); inst.end_sync(); inst.manager->end_sync();
  inst.gbuffer.acquire(extent,header_layers,closure_layers,normal_layers);
  QueryScopeExit gbuffer_cleanup([&]() { inst.gbuffer.release(); });
  GPU_texture_update(inst.gbuffer.header_tx,GPU_DATA_UINT,header.data());
  GPU_texture_update(inst.gbuffer.closure_tx,GPU_DATA_FLOAT,closure.data());
  GPU_texture_update(inst.gbuffer.normal_tx,GPU_DATA_FLOAT,normal.data());
  inst.render_buffers.depth_tx.ensure_2d(gpu::TextureFormat::SFLOAT_32_DEPTH,extent,
      GPU_TEXTURE_USAGE_SHADER_READ|GPU_TEXTURE_USAGE_HOST_READ);
  GPU_texture_update(inst.render_buffers.depth_tx,GPU_DATA_FLOAT,depth.data());
  gpu::Texture *direct_tx=GPU_texture_create_2d("Native original diffuse direct replay",extent.x,extent.y,1,
      gpu::TextureFormat::DEFERRED_RADIANCE_FORMAT,
      GPU_TEXTURE_USAGE_SHADER_READ|GPU_TEXTURE_USAGE_SHADER_WRITE|GPU_TEXTURE_USAGE_HOST_READ,nullptr);
  QueryScopeExit direct_cleanup([&]() { if (direct_tx) { GPU_texture_free(direct_tx); } });
  gpu::Texture *indirect_tx=GPU_texture_create_2d("Native original diffuse indirect replay",indirect_extent.x,indirect_extent.y,1,
      gpu::TextureFormat::RAYTRACE_RADIANCE_FORMAT,
      GPU_TEXTURE_USAGE_SHADER_READ|GPU_TEXTURE_USAGE_SHADER_WRITE|GPU_TEXTURE_USAGE_HOST_READ,nullptr);
  QueryScopeExit indirect_cleanup([&]() { if (indirect_tx) { GPU_texture_free(indirect_tx); } });
  if (!direct_tx || !indirect_tx) { result.status = "HybridSubsurfaceReplayTextureAllocationFailed"; return result; }
  GPU_texture_update(direct_tx,GPU_DATA_UINT,direct.data());
  GPU_texture_update(indirect_tx,GPU_DATA_FLOAT,indirect.data());
  if (!inst.subsurface.hybrid_end_sync(result.status)) { return result; }
  if (inst.subsurface.hybrid_uses_split_radiance()!=*split) {
    result.status = "HybridSubsurfaceReplayOriginalSplitRadianceMismatch"; return result;
  }
  SubsurfaceData native_samples{}; native_samples.sample_len=16; native_samples.min_radius=min_radius_value[0];
  std::memcpy(native_samples.samples,samples.data(),16*sizeof(float4));
  inst.uniform_data.push_update();
  GPU_memory_barrier(GPU_BARRIER_TEXTURE_FETCH|GPU_BARRIER_SHADER_IMAGE_ACCESS);
  if (!inst.subsurface.hybrid_render_replay(direct_tx,indirect_tx,view,extent,native_samples,result.status)) { return result; }
  GPU_memory_barrier(GPU_BARRIER_TEXTURE_FETCH|GPU_BARRIER_SHADER_IMAGE_ACCESS);
  auto *actual_direct=static_cast<uint32_t *>(GPU_texture_read(direct_tx,GPU_DATA_UINT,0));
  QueryScopeExit direct_read_cleanup([&]() { if (actual_direct) { MEM_delete(actual_direct); } });
  auto *actual_indirect=static_cast<float *>(GPU_texture_read(indirect_tx,GPU_DATA_FLOAT,0));
  QueryScopeExit indirect_read_cleanup([&]() { if (actual_indirect) { MEM_delete(actual_indirect); } });
  if (!actual_direct || !actual_indirect) { result.status = "HybridSubsurfaceReplayReadbackUnavailable"; return result; }
  result.width=extent.x; result.height=extent.y; result.sample_len=16; result.object_id_bits=32;
  result.use_split_radiance=*split;
  result.direct_compared=expected_direct.size(); result.indirect_compared=expected_indirect.size();
  for (size_t i=0; i<expected_direct.size(); i++) { result.direct_mismatches += actual_direct[i]!=expected_direct[i]; }
  for (size_t i=0; i<expected_indirect.size(); i++) {
    result.indirect_mismatches += std::bit_cast<uint32_t>(actual_indirect[i])!=std::bit_cast<uint32_t>(expected_indirect[i]);
  }
  result.status=(result.direct_mismatches || result.indirect_mismatches) ?
      "HybridSubsurfaceReplayOriginalKernelMismatch" : "CompleteOriginalNativeSubsurfaceReplayNotP1";
  return result;
}

HybridSubsurfaceGenerateResult hybrid_subsurface_generate(
    Depsgraph *depsgraph, const HybridSubsurfaceGenerateRequest &request)
{
  HybridSubsurfaceGenerateResult result;
  if (!depsgraph || DEG_get_mode(depsgraph) != DAG_EVAL_RENDER) {
    result.status = "HybridSubsurfaceGenerateRequiresRenderDepsgraph"; return result;
  }
  if (request.extent.x < 1 || request.extent.y < 1 || !request.sample_count ||
      request.output_directory.empty()) {
    result.status = "HybridSubsurfaceGenerateInvalidRequest"; return result;
  }
  for (int i = 0; i < 16; i++) {
    if (!std::isfinite(request.view_matrix.base_ptr()[i]) ||
        !std::isfinite(request.projection_matrix.base_ptr()[i])) {
      result.status = "HybridSubsurfaceGenerateNonFiniteView"; return result;
    }
  }
  const auto destination = std::filesystem::u8path(request.output_directory);
  if (!destination.is_absolute() || std::filesystem::exists(destination)) {
    result.status = "HybridSubsurfaceGenerateRequiresNewAbsoluteDirectory"; return result;
  }
  const auto scene = render::hybrid::sync_depsgraph(depsgraph);
  if (!scene.ok() || scene.snapshot.triangles.empty()) {
    result.status = "HybridSubsurfaceGenerateFinalSceneUnavailable"; return result;
  }
  /* This first generator is not a licence to send mixed depth, media or
   * Enhanced node context through an ordinary all-EV prepass. */
  for (const auto &material : scene.snapshot.materials) {
    if (material.backend != render::hybrid::Backend::Eevee) {
      result.status = "HybridSubsurfaceGenerateMixedCoverageNotConnected"; return result;
    }
  }
  Scene *evaluated_scene = DEG_get_evaluated_scene(depsgraph);
  if (evaluated_scene->r.mode & R_MBLUR) {
    result.status = "HybridSubsurfaceGenerateCommonShutterNotConnected"; return result;
  }
  for (const auto &binding : scene.runtime_primitives) {
    const char *error = nullptr;
    const bNode *output = BKE_material_hybrid_output_get(binding.material, &error);
    if (!output) { result.status = error ? error : "MissingOriginalSurfaceOutput"; return result; }
    std::set<const bNode *> visited;
    if (query_reachable_node_type(*binding.material->nodetree, *output, visited, SH_NODE_RAYCAST)) {
      result.status = "HybridSubsurfaceGenerateOrderedScreenDependencyNotConnected"; return result;
    }
    visited.clear();
    if (binding.material->hybrid_node_semantics == MA_HYBRID_NODE_ENHANCED &&
        query_reachable_node_type(*binding.material->nodetree, *output, visited, SH_NODE_LIGHT_PATH)) {
      result.status = "HybridSubsurfaceGenerateEnhancedFragmentContextNotConnected"; return result;
    }
  }
  HybridQueryContext context(depsgraph);
  if (!context.ready()) { result.status = "HybridSubsurfaceGenerateGPUContextUnavailable"; return result; }
  if (request.extent.x > GPU_max_texture_size() || request.extent.y > GPU_max_texture_size()) {
    result.status = "HybridSubsurfaceGenerateTextureExtentUnsupported"; return result;
  }
  View view("Owned native SSS neighbourhood generation");
  view.sync(request.view_matrix, request.projection_matrix);
  view.visibility_test(false);
  HybridLightingResources resources(depsgraph, view, request.extent, int2(0));
  Instance &inst = *resources.instance;
  if (!inst.is_loaded(inst.needed_shaders) ||
      !(inst.shaders.static_shaders_wait_ready(SUBSURFACE_SHADERS) & SUBSURFACE_SHADERS)) {
    result.status = "HybridSubsurfaceGenerateNativeShaderUnavailable"; return result;
  }
  if (inst.sampling.sample_count() != request.sample_count ||
      inst.film.render_extent_get() != request.extent) {
    result.status = "HybridSubsurfaceGenerateMustRetainCompleteDeclaredSampleExtent"; return result;
  }
  inst.manager->begin_sync(); inst.begin_sync();
  const std::exception_ptr sync_error = hybrid_object_iter_joined(depsgraph, [&](draw::ObjectRef &ref) {
    inst.object_sync(ref, *inst.manager);
  });
  inst.velocity.geometry_steps_fill(); inst.end_sync(); inst.manager->end_sync();
  if (sync_error) { std::rethrow_exception(sync_error); }
  if (inst.info_get()[0]) {
    result.status = std::string("HybridSubsurfaceGenerateNativeResourceError:") + inst.info_get(); return result;
  }
  if (!(inst.pipelines.deferred.closure_bits_get() & CLOSURE_SSS)) {
    result.status = "HybridSubsurfaceGenerateOriginalSSSRootUnavailable"; return result;
  }
  if (!inst.subsurface.hybrid_end_sync(result.status)) { return result; }
  const auto write_texture = [&](const std::filesystem::path &prefix, const char *suffix,
                                  gpu::Texture *texture, eGPUDataFormat type, int channels) {
    const size_t layers = std::max(1, GPU_texture_layer_count(texture));
    const size_t bytes = size_t(GPU_texture_width(texture)) * GPU_texture_height(texture) *
                         layers * channels * sizeof(uint32_t);
    if (GPU_texture_read_size_get(texture, type, 0) < bytes) {
      throw std::runtime_error("HybridSubsurfaceGenerateReadbackStorageMismatch");
    }
    GPU_memory_barrier(GPU_BARRIER_TEXTURE_FETCH | GPU_BARRIER_SHADER_IMAGE_ACCESS);
    void *values = GPU_texture_read(texture, type, 0);
    if (!values) { throw std::runtime_error("HybridSubsurfaceGenerateReadbackUnavailable"); }
    QueryScopeExit cleanup([&]() { MEM_delete_void(values); });
    std::ofstream file(std::filesystem::path(prefix.string() + suffix), std::ios::binary);
    file.write(static_cast<const char *>(values), std::streamsize(bytes));
    if (!file) { throw std::runtime_error("HybridSubsurfaceGenerateReadbackWriteFailed"); }
  };
  std::filesystem::create_directories(destination);
  uint32_t before_count = 0, after_count = 0;
  if (!inst.subsurface.hybrid_native_observer_set(
      [&](bool after, gpu::Texture *direct, gpu::Texture *indirect, View &actual_view,
          int2 actual_extent, const SubsurfaceData &samples) {
        const uint32_t sample = inst.sampling.sample_index() - 1;
        const auto prefix = destination / ("sss_" + std::to_string(sample) + "_");
        if (actual_extent != request.extent || samples.sample_len != 16 ||
            (after ? after_count : before_count) != sample) {
          throw std::runtime_error("HybridSubsurfaceGenerateNativeSequenceMismatch");
        }
        write_texture(prefix, after ? "direct_after.bin" : "direct_before.bin", direct, GPU_DATA_UINT, 1);
        write_texture(prefix, after ? "indirect_after.bin" : "indirect_before.bin", indirect, GPU_DATA_FLOAT, 3);
        if (after) { after_count++; return; }
        before_count++;
        write_texture(prefix, "header.bin", inst.gbuffer.header_tx, GPU_DATA_UINT, 1);
        write_texture(prefix, "closure.bin", inst.gbuffer.closure_tx, GPU_DATA_FLOAT, 4);
        write_texture(prefix, "normal.bin", inst.gbuffer.normal_tx, GPU_DATA_FLOAT, 2);
        write_texture(prefix, "depth.bin", inst.render_buffers.depth_tx, GPU_DATA_FLOAT, 1);
        std::ofstream table(std::filesystem::path(prefix.string() + "samples.bin"), std::ios::binary);
        table.write(reinterpret_cast<const char *>(samples.samples), 16 * sizeof(float4));
        if (!table) { throw std::runtime_error("HybridSubsurfaceGenerateSampleWriteFailed"); }
        std::ofstream meta(std::filesystem::path(prefix.string() + "meta.json"));
        meta << std::setprecision(9) << "{\"version\":1,\"sample\":" << sample
             << ",\"extent\":[" << actual_extent.x << "," << actual_extent.y << "]"
             << ",\"header_layers\":" << GPU_texture_layer_count(inst.gbuffer.header_tx)
             << ",\"closure_layers\":" << GPU_texture_layer_count(inst.gbuffer.closure_tx)
             << ",\"normal_layers\":" << GPU_texture_layer_count(inst.gbuffer.normal_tx)
             << ",\"indirect_extent\":[" << GPU_texture_width(indirect) << "," << GPU_texture_height(indirect) << "]"
             << ",\"sample_len\":16,\"object_id_bits\":32,\"min_radius\":" << samples.min_radius
             << ",\"use_split_radiance\":" << (inst.subsurface.hybrid_uses_split_radiance() ? "true" : "false")
             << ",\"native_ev_slot_syncs\":" << inst.hybrid_ev_slot_syncs
             << ",\"native_cy_slot_exclusions\":0,\"reference_buffers_loaded\":false"
             << ",\"view_matrix\":[";
        for (int i = 0; i < 16; i++) { if (i) { meta << ","; } meta << actual_view.viewmat().base_ptr()[i]; }
        meta << "],\"projection_matrix\":[";
        for (int i = 0; i < 16; i++) { if (i) { meta << ","; } meta << actual_view.winmat().base_ptr()[i]; }
        meta << "]}";
        if (!meta) { throw std::runtime_error("HybridSubsurfaceGenerateMetadataWriteFailed"); }
      }, result.status)) { return result; }
  QueryScopeExit observer_cleanup([&]() {
    std::string unused; inst.subsurface.hybrid_native_observer_set({}, unused);
  });
  RayTraceBuffer rt_opaque, rt_refract;
  /* Persistent native per-view history is owned by this synchronous generator,
   * not by the main camera or an independently rendered Beauty. */
  for (uint32_t sample = 0; sample < request.sample_count; sample++) {
    inst.sampling.step(); inst.uniform_data.push_update();
    inst.capture_view.render_world(); inst.capture_view.render_probes();
    inst.shadows.set_view(view, request.extent);
    inst.volume.set_view(view); inst.uniform_data.data.push_update();
    inst.raytracing.thickness_parameters_setup(view.winmat(), request.extent);
    inst.uniform_data.raytrace.push_update(); inst.planar_probes.set_view(view, request.extent);
    inst.render_buffers.acquire(request.extent); resources.acquired_buffers = true;
    inst.gbuffer.acquire(request.extent, inst.pipelines.deferred.header_layer_count(),
                        inst.pipelines.deferred.closure_layer_count(),
                        inst.pipelines.deferred.normal_layer_count());
    QueryScopeExit gbuffer_cleanup([&]() { inst.gbuffer.release(); });
    RenderBuffers &rb = inst.render_buffers;
    Framebuffer combined_fb("Owned native neighbourhood combined"), prepass_fb("Owned native neighbourhood prepass"), gbuffer_fb("Owned native neighbourhood GBuffer");
    combined_fb.ensure(GPU_ATTACHMENT_TEXTURE(rb.depth_tx), GPU_ATTACHMENT_TEXTURE(rb.combined_tx));
    const bool raycast = inst.pipelines.has_raycast;
    prepass_fb.ensure(GPU_ATTACHMENT_TEXTURE(rb.depth_tx),
        raycast ? GPU_ATTACHMENT_TEXTURE(rb.prepass_normal_tx) : GPU_ATTACHMENT_NONE,
        raycast ? GPU_ATTACHMENT_TEXTURE(rb.object_id_tx) : GPU_ATTACHMENT_NONE,
        GPU_ATTACHMENT_TEXTURE(rb.vector_tx));
    gbuffer_fb.ensure(GPU_ATTACHMENT_TEXTURE(rb.depth_tx), GPU_ATTACHMENT_TEXTURE(rb.combined_tx),
        GPU_ATTACHMENT_TEXTURE_LAYER(inst.gbuffer.header_tx.layer_view(0), 0),
        GPU_ATTACHMENT_TEXTURE_LAYER(inst.gbuffer.normal_tx.layer_view(0), 0),
        GPU_ATTACHMENT_TEXTURE_LAYER(inst.gbuffer.closure_tx.layer_view(0), 0),
        GPU_ATTACHMENT_TEXTURE_LAYER(inst.gbuffer.closure_tx.layer_view(1), 0));
    const float4 zero(0); GPU_texture_clear(rb.vector_tx, GPU_DATA_FLOAT, &zero);
    if (raycast) { rb.object_id_tx.clear(uint4(0)); rb.prepass_normal_tx.clear(zero); }
    GPU_framebuffer_bind(combined_fb);
    GPU_framebuffer_clear_color_depth(combined_fb, {0.0, 0.0, 0.0, 1.0}, inst.film.depth.clear_value);
    inst.pipelines.background.clear(view);
    inst.lights.set_view(view, request.extent); inst.hiz_buffer.set_source(&rb.depth_tx);
    inst.pipelines.deferred.render(view, view, prepass_fb, combined_fb, gbuffer_fb, request.extent,
                                  rt_opaque, rt_refract);
    /* No Film accumulation, post-effects or background Beauty is returned. */
    inst.render_buffers.release(); resources.acquired_buffers = false;
  }
  result.width = request.extent.x; result.height = request.extent.y;
  result.sample_count = request.sample_count; result.observed_samples = after_count;
  result.sample_len = 16; result.object_id_bits = 32;
  result.native_ev_slot_syncs = inst.hybrid_ev_slot_syncs;
  result.status = before_count == request.sample_count && after_count == request.sample_count ?
      "CompleteNativeSubsurfaceNeighbourhoodGenerationAllEVNotCYParentOrP1" :
      "HybridSubsurfaceGenerateIncompleteNativeObservations";
  return result;
}

/* Value-only common observer: forward AND deferred actual material domains. */
static void hybrid_query_view_observe(
    const render::hybrid::SceneSyncResult &scene, const HybridSurfaceQuery &query,
    const draw::View &view)
{
  /* Coordinates-only observer for independent ORIGINAL renderer view control.
   * Never consumes a reference or substitutes/quantizes any shaded value. */
  const char *probe_view_dump = std::getenv("BLENDERPP_NATIVE_PROBE_QUERY_VIEWS");
  if (probe_view_dump && probe_view_dump[0] && query.native_eevee_lighting) {
    if (query.lighting_extent != int2(16,16) ||
        !std::filesystem::path(probe_view_dump).is_absolute() ||
        !std::filesystem::is_directory(std::filesystem::path(probe_view_dump))) {
      throw std::runtime_error("NativeProbeQueryViewObserverDomainMismatch");
    }
    static std::atomic<uint64_t> sequence{0};
    const auto file = std::filesystem::path(probe_view_dump) /
        ("query_" + std::to_string(sequence.fetch_add(1, std::memory_order_relaxed)) +
         "_meta.json");
    if (std::filesystem::exists(file)) { throw std::runtime_error("NativeProbeViewObserverWouldOverwrite"); }
    std::ofstream meta(file);
    meta << std::setprecision(17) << "{\"version\":1,\"coordinates_only\":true,"
         << "\"candidate_radiance_or_texture_inputs\":false,\"epoch\":" << scene.snapshot.epoch
         << ",\"frame_time\":" << scene.snapshot.time << ",\"sample\":" << query.lighting_sample
         << ",\"pixel\":[" << query.lighting_pixel.x << "," << query.lighting_pixel.y
         << "],\"extent\":[16,16],\"view_matrix\":[" << std::setprecision(9);
    for (int i=0;i<16;i++) { if(i){meta<<",";}meta<<view.viewmat().base_ptr()[i]; }
    meta << "],\"projection_matrix\":[";
    for (int i=0;i<16;i++) { if(i){meta<<",";}meta<<view.winmat().base_ptr()[i]; }
    meta << "]}";
    if (!meta) { throw std::runtime_error("NativeProbeQueryViewObserverWriteFailed"); }
  }
}

/* Actual waiting parent -> original raster/deferred, plus SSS16 ONLY when required. */
static HybridSurfaceResponse hybrid_deferred_parent_query(
    const render::hybrid::SceneSyncResult &scene, const HybridSurfaceQuery &query,
    const bool require_subsurface)
{
  namespace hybrid = render::hybrid;
  HybridSurfaceResponse response;
  response.shadow_policy = query.shadow_policy;
  response.node_semantics=int(scene.snapshot.materials[query.hit.material_index].node_semantics);
  response.node_path=query.node_path;
  if (!active_query_depsgraph || !query.native_eevee_lighting || !query.joint_shadow_service ||
      !query.source_coverage_service || !query.node_path.available ||
      !hybrid::node_path_context_valid(query.node_path)) {
    response.status="EeveeSubsurfaceParentResourcesOrPathUnavailable"; return response;
  }
  if (!std::isfinite(query.lighting_ray_width) || query.lighting_ray_width<0.0f) {
    response.status="EeveeSubsurfaceParentRayConeWidthInvalid"; return response;
  }
  /* The original compact native ray cone includes width accumulated before a
   * mirror/refraction. It is not the primary camera pixel footprint. */
  const float angular=query.lighting_pixel_spread + query.lighting_ray_width/float(query.hit.distance);
  if (!std::isfinite(angular) || angular<=0 || angular>2) {
    response.status="EeveeSubsurfaceParentFootprintInvalid"; return response;
  }
  const int2 extent=query.lighting_extent, pixel=query.lighting_pixel;
  View view("Actual CY parent SSS owned query view");
  float4x4 inverse=float4x4::identity();
  const float3 direction=math::normalize(float3(query.ray.direction[0],query.ray.direction[1],query.ray.direction[2]));
  inverse.z_axis()=-direction;
  const float3 up=std::abs(direction.z)>0.9f?float3(0,1,0):float3(0,0,1);
  inverse.x_axis()=math::normalize(math::cross(up,inverse.z_axis()));
  inverse.y_axis()=math::cross(inverse.z_axis(),inverse.x_axis());
  inverse.location()=float3(query.ray.origin[0],query.ray.origin[1],query.ray.origin[2]);
  const float near_clip=std::min(0.1f,float(query.hit.distance)*0.1f);
  const float far_clip=std::max(1000.0f,float(query.hit.distance)*2.0f);
  const float2 half=near_clip*angular*float2(extent)*0.5f;
  const float2 ndc=2.0f*(float2(pixel)+0.5f)/float2(extent)-1.0f, center=-ndc*half;
  view.sync(math::invert(inverse),math::projection::perspective(center.x-half.x,center.x+half.x,
      center.y-half.y,center.y+half.y,near_clip,far_clip));
  view.visibility_test(false);
  hybrid_query_view_observe(scene, query, view);
  /* Optional value-only native-view observer. These are actual request/view
   * coordinates, never GBuffer/light/radiance inputs for an independent gold.
   * Used to establish per-sample visibility before accepting or changing any
   * non-vacuity test. No view, material, resource or path state is modified. */
  const char *parent_view_dump = std::getenv("BLENDERPP_HYBRID_SSS_PARENT_VIEW_DUMP");
  if (parent_view_dump && parent_view_dump[0]) {
    const std::filesystem::path directory(parent_view_dump);
    std::filesystem::create_directories(directory);
    static thread_local uint64_t sequence = 0;
    const auto file = directory / ("parent_" + std::to_string(sequence++) + "_meta.json");
    if (std::filesystem::exists(file)) {
      throw std::runtime_error("HybridSubsurfaceParentViewObserverRefusesOverwrite");
    }
    std::ofstream meta(file);
    meta << std::setprecision(17) << "{\"version\":1,\"diagnostic_only\":true,"
         << "\"reference_texture_inputs\":false,\"epoch\":" << scene.snapshot.epoch
         << ",\"query_id\":" << query.hit.query_id << ",\"instance_id\":" << query.hit.instance_id
         << ",\"material_id\":" << scene.snapshot.materials[query.hit.material_index].id
         << ",\"sample\":" << query.lighting_sample << ",\"resource_gap\":" << query.source_resource_gap
         << ",\"node_semantics\":" << response.node_semantics
         << ",\"extent\":[" << extent.x << "," << extent.y << "],\"pixel\":[" << pixel.x << "," << pixel.y
         << "],\"distance\":" << query.hit.distance
         << ",\"lighting_pixel_spread\":" << query.lighting_pixel_spread
         << ",\"lighting_ray_width\":" << query.lighting_ray_width
         << ",\"ray_origin\":[" << query.ray.origin[0] << "," << query.ray.origin[1] << "," << query.ray.origin[2]
         << "],\"ray_direction\":[" << query.ray.direction[0] << "," << query.ray.direction[1] << "," << query.ray.direction[2]
         << "],\"view_matrix\":[" << std::setprecision(9);
    for (int i=0;i<16;i++) { if(i){meta<<",";}meta<<view.viewmat().base_ptr()[i]; }
    meta << "],\"projection_matrix\":[";
    for (int i=0;i<16;i++) { if(i){meta<<",";}meta<<view.winmat().base_ptr()[i]; }
    meta << "]}";
    if (!meta) { throw std::runtime_error("HybridSubsurfaceParentViewObserverWriteFailed"); }
  }

  gpu::Texture *covered_objects = nullptr, *covered_primitives = nullptr;
  HybridRasterContext raster;
  raster.covered_objects = &covered_objects; raster.covered_primitives = &covered_primitives;
  raster.node_flags=int4(0,int(query.node_path.visibility),int(query.node_path.flags),1);
  const auto &b=query.node_path.bounces;
  raster.bounces=float4(b[0],b[1],b[2],b[3]); raster.bounces_extra=float4(b[4],b[5],b[6],0);
  raster.path=float4(query.ray.kind==hybrid::RayKind::Transmission?float(RAY_TYPE_GLOSSY):float(query.ray.kind),
                     float(query.path_depth),float(query.hit.distance),query.closure_random);
  HybridLightingResources resources(active_query_depsgraph,view,extent,pixel);
  Instance &inst=*resources.instance;
  inst.hybrid_raster_context=&raster;
  response.raster_uuid_keys_validated=ShaderModule::hybrid_raster_uuid_key_count_validate();
  if (response.raster_uuid_keys_validated!=2560 || !inst.is_loaded(inst.needed_shaders) ||
      query.lighting_sample>=inst.sampling.sample_count()) {
    response.status="EeveeSubsurfaceParentNativeShaderSampleOrUUIDUnavailable"; return response;
  }
  draw::StorageBuffer<HybridShadowCaptureHeader> header("Deferred native shadow capture ABI3");
  draw::StorageArrayBuffer<HybridShadowRayRecord,1> records("Deferred native shadow full samples ABI3");
  int capacity=int(query.shadow_capture_capacity), mode=1;
  records.resize(capacity);
  std::array<gpu::Shader *,3> light_shaders{};
  QueryScopeExit shader_cleanup([&](){for(auto *shader:light_shaders){if(shader)GPU_shader_free(shader);}});
  const auto light_shader=[&](int index)->gpu::Shader * {
    if (index<0 || index>2) { throw std::runtime_error("HybridDeferredNativeClosureIndexInvalid"); }
    if (light_shaders[index]) { return light_shaders[index]; }
    const char *names[]={"eevee_deferred_light_single","eevee_deferred_light_double","eevee_deferred_light_triple"};
    const auto *native=GPU_shader_create_info_get(names[index]);
    const auto *capture=GPU_shader_create_info_get("eevee_HybridShadowCapture");
    if(!native || !capture) { throw std::runtime_error("HybridDeferredNativeCaptureInfoUnavailable"); }
    using gpu::shader::ShaderCreateInfo;
    ShaderCreateInfo info=*reinterpret_cast<const ShaderCreateInfo *>(native);
    const auto &extra=*reinterpret_cast<const ShaderCreateInfo *>(capture);
    info.name_+="_owned_joint_query";
    /* The native descriptor is already finalized. Retain all original guard
     * dependencies, and merge the actual extra SRT bindings once, not a define
     * without its SSBO/push-constant resources. */
    info.additional_info("eevee_HybridShadowCapture");
    info.pass_resources_.extend(extra.pass_resources_);
    info.batch_resources_.extend(extra.batch_resources_);
    info.geometry_resources_.extend(extra.geometry_resources_);
    info.push_constants_.extend_non_duplicates(extra.push_constants_);
    info.typedef_sources_.extend_non_duplicates(extra.typedef_sources_);
    info.defines_.extend_non_duplicates(extra.defines_);
    info.interface_names_size_+=extra.interface_names_size_;
    info.define("MAT_HYBRID_LIGHTING");
    light_shaders[index]=GPU_shader_create_from_info(reinterpret_cast<const GPUShaderCreateInfo *>(&info));
    if(!light_shaders[index]) {throw std::runtime_error("HybridDeferredNativeJointShaderCompilationFailed");}
    const int header_binding = GPU_shader_get_ssbo_binding(light_shaders[index], "native_shadow_header");
    const int records_binding = GPU_shader_get_ssbo_binding(light_shaders[index], "native_shadow_records");
    const int mode_location = GPU_shader_get_uniform(light_shaders[index], "native_shadow_capture_enabled");
    const int capacity_location = GPU_shader_get_uniform(light_shaders[index], "native_shadow_capture_capacity");
    if (header_binding < 0 || records_binding < 0 || mode_location < 0 || capacity_location < 0) {
      throw std::runtime_error("HybridDeferredNativeJointCaptureInterfaceUnavailable:" +
          std::to_string(header_binding) + ":" + std::to_string(records_binding) + ":" +
          std::to_string(mode_location) + ":" + std::to_string(capacity_location));
    }
    return light_shaders[index];
  };
  const auto reset_header=[&](){header=HybridShadowCaptureHeader{};header.push_update();};
  HybridDeferredCallbacks callbacks;
  callbacks.light_shader=light_shader;
  callbacks.bind_light_capture=[&](PassSimple::Sub &pass){
    pass.bind_ssbo("native_shadow_header",&header); pass.bind_ssbo("native_shadow_records",&records);
    pass.push_constant("native_shadow_capture_enabled",&mode);
    pass.push_constant("native_shadow_capture_capacity",&capacity);
  };
  callbacks.evaluate_lighting=[&](PassSimple &pass,View &actual_view,Framebuffer &framebuffer,std::string &error){
    if(!resources.source_error.empty()){error=resources.source_error;return false;}
    if(!inst.lights.hybrid_culled_sources(response.native_light_sources,error))return false;
    const auto restore=[&](int x,int y){
      GPU_framebuffer_bind(framebuffer);GPU_framebuffer_viewport_set(framebuffer,0,0,extent.x,extent.y);
      GPU_scissor(x,y,1,1);GPU_scissor_test(true);
    };
    QueryScopeExit scissor_cleanup([&](){GPU_scissor_test(false);});
    for(int y=0;y<extent.y;y++)for(int x=0;x<extent.x;x++){
      const size_t offset=size_t(y)*extent.x+x;
      const auto oid=resources.source_gpu_object_ids[offset];const auto key=resources.source_gpu_primitive_keys[offset];
      if(!oid)continue;
      const auto found=resources.source_raster_bindings.find(std::make_tuple(oid,key.x,key.y));
      if(found==resources.source_raster_bindings.end()){error="HybridDeferredNeighbourPrimitiveUnbound";return false;}
      const auto &receiver=resources.source_primitive_bindings[found->second];
      if(receiver.backend!=int(hybrid::Backend::Eevee))continue;
      mode=1;
      for(;;){
        reset_header();restore(x,y);inst.manager->submit(pass,actual_view);
        GPU_memory_barrier(GPU_BARRIER_SHADER_STORAGE|GPU_BARRIER_BUFFER_UPDATE);header.read();
        if(header.count<=uint(capacity))break;
        if(header.count>GPU_max_storage_buffer_size()/sizeof(HybridShadowRayRecord) || header.count>INT_MAX){
          error="HybridDeferredCompleteSamplesExceedDeviceStorage";return false;
        }
        capacity=int(header.count);records.resize(capacity);response.shadow_capture_replays++;
      }
      records.read();const uint count=header.count;
      if (count == 0 && x == pixel.x && y == pixel.y && query.lighting_sample == 0) {
        const size_t shadow_sources = std::count_if(response.native_light_sources.begin(),
            response.native_light_sources.end(), [](const HybridCulledLightSource &source) {
              return source.native_data.tilemap_index != LIGHT_NO_SHADOW;
            });
        /* Value-only diagnostic; never manufactures rays or substitutes lighting. */
        std::fprintf(stderr, "HybridDeferredZeroCenterShadowCapture: sources=%zu shadow_sources=%zu mode=%d\n",
                     response.native_light_sources.size(), shadow_sources, mode);
      }
      std::vector<HybridShadowRayRecord> owned(count);
      for(uint i=0;i<count;i++)owned[i]=records[i];
      for(uint i=0;i<count;i++){
        auto &record=owned[i];
        bool finite=true;for(int c=0;c<4;c++)finite&=std::isfinite(record.origin[c])&&std::isfinite(record.direction[c]);
        if(!finite || record.origin.w!=1 || record.direction.w<=0 || record.identity.z==0 ||
            record.identity.y>=record.identity.z || record.evaluation.w!=3 || record.evaluation.x>1){
          error="HybridDeferredNativeShadowRecordInvalid";return false;
        }
        const auto source=std::find_if(response.native_light_sources.begin(),response.native_light_sources.end(),
            [&](const auto &v){return v.culled_index==record.identity.x;});
        if(source==response.native_light_sources.end() || uint(source->native_data.type)!=record.evaluation.z){
          error="HybridDeferredNativeLightUnbound";return false;
        }
        const auto rgb=source->native_data.color;
        if(std::max(std::abs(rgb.x),std::max(std::abs(rgb.y),std::abs(rgb.z)))!=record.parameters.y){
          error="HybridDeferredNativeSourceColorMismatch";return false;
        }
        const auto &service=*query.joint_shadow_service;
        HybridJointShadowRequest request;
        request.shadow_policy = service.shadow_policy;
        request.epoch=service.epoch;request.time=service.time;request.generation=service.generation;
        request.query_id=query.hit.query_id;request.light_sample_id=response.native_shadow_rays.size()+1;
        request.receiver_id=receiver.instance_id;request.receiver_primitive_id=receiver.primitive_id;
        request.receiver_material_id=receiver.material_id;request.native_ray=record;request.native_light=*source;request.path=service.path;
        const auto answer=service.evaluate(request);
        if(answer.status!=hybrid::shadow_policy_sample_status(request.shadow_policy)){error=answer.status;return false;}
        if(!hybrid::shadow_policy_response_valid(request.shadow_policy,answer.shadow_policy,answer.shadow_owner,answer.status)){
          error="HybridDeferredShadowPolicyIdentityMismatch";return false;
        }
        response.shadow_owner=answer.shadow_owner;
        if(answer.epoch!=request.epoch || answer.time!=request.time || answer.generation!=request.generation ||
            answer.query_id!=request.query_id || answer.light_sample_id!=request.light_sample_id ||
            answer.source_id!=source->source.id || answer.receiver_id!=request.receiver_id){
          error="HybridDeferredNeighbourShadowIdentityMismatch";return false;
        }
        for(int c=0;c<3;c++)if(!std::isfinite(answer.visibility[c])){error="HybridDeferredJointVisibilityNonFinite";return false;}
        record.joint_visibility=float4(answer.visibility,1);
        response.native_shadow_rays.push_back(record);response.joint_shadow_segments.push_back(answer);
        response.subsurface_shadow_receivers.push_back({uint64_t(x),uint64_t(y),receiver.instance_id,receiver.primitive_id,receiver.material_id});
        records[i]=record;
      }
      records.push_update();mode=2;reset_header();restore(x,y);inst.manager->submit(pass,actual_view);
      GPU_memory_barrier(GPU_BARRIER_SHADER_STORAGE|GPU_BARRIER_BUFFER_UPDATE);header.read();
      if(header.replay_mismatch || header.count!=count){error="HybridDeferredOriginalShadowReplayMismatch";return false;}
      response.subsurface_light_texels++;
    }
    response.joint_visibility_replayed=true;return true;
  };
  inst.hybrid_deferred_callbacks=&callbacks;
  inst.manager->begin_sync();inst.begin_sync();resources.begin_source_sync(scene,query.hit.instance_id);
  resources.source_query=&query;
  const std::exception_ptr sync_error = hybrid_object_iter_joined(active_query_depsgraph,
      [&](draw::ObjectRef &ref) {
        resources.reserve_source_gap(*inst.manager, query.source_resource_gap);
        inst.object_sync(ref, *inst.manager);
        resources.sync_source_mesh(ref, *inst.manager);
      });
  if (!sync_error && resources.source_error.empty()) { resources.map_source_primitives(); }
  /* An aborted sync owns no deferred work to evaluate. Disable only the
   * query callbacks while finalizing resources; never submit or accept it. */
  if (sync_error) { inst.hybrid_deferred_callbacks = nullptr; }
  inst.velocity.geometry_steps_fill(); inst.end_sync();
  const bool source_synced = !sync_error && resources.end_source_sync(scene.instances.size());
  inst.manager->end_sync();
  if (sync_error) { std::rethrow_exception(sync_error); }
  if (!source_synced) { response.status = resources.source_error; return response; }
  if (require_subsurface && !inst.subsurface.hybrid_end_sync(response.status)) { return response; }
  const float3 position(query.hit.position[0],query.hit.position[1],query.hit.position[2]);
  resources.prepare(view,position,query.lighting_sample);
  response.probe_publication=resources.probe_stats;
  response.source_shadow_pages=resources.source_shadow_pages;
  if(!resources.source_error.empty()){response.status=resources.source_error;return response;}
  covered_objects = inst.render_buffers.object_id_tx;
  covered_primitives = resources.source_primitive_tx;
  if (!covered_objects || !covered_primitives ||
      GPU_texture_format(covered_objects) != gpu::TextureFormat::UINT_32 ||
      GPU_texture_format(covered_primitives) != gpu::TextureFormat::UINT_32_32)
  { response.status="HybridDeferredCoveredAttachmentFormatMismatch"; return response; }
  GPU_memory_barrier(GPU_BARRIER_TEXTURE_FETCH | GPU_BARRIER_SHADER_IMAGE_ACCESS);
  const size_t texels=size_t(extent.x)*extent.y;
  auto *objects=static_cast<uint32_t *>(GPU_texture_read(inst.render_buffers.object_id_tx,GPU_DATA_UINT,0));
  auto *primitives=static_cast<uint32_t *>(GPU_texture_read(resources.source_primitive_tx,GPU_DATA_UINT,0));
  QueryScopeExit ids_cleanup([&](){if(objects)MEM_delete(objects);if(primitives)MEM_delete(primitives);});
  if(!objects || !primitives){response.status="HybridSubsurfaceParentFullIdentityReadbackUnavailable";return response;}
  resources.source_gpu_object_ids.assign(objects,objects+texels);resources.source_gpu_primitive_keys.resize(texels);
  std::set<uint32_t> observed;std::set<std::array<uint32_t,3>> observed_prims;
  for(size_t i=0;i<texels;i++){
    const uint2 key(primitives[2*i],primitives[2*i+1]);resources.source_gpu_primitive_keys[i]=key;
    if((objects[i]==0 && (key.x || key.y)) || (objects[i] && !resources.source_raster_bindings.contains(std::make_tuple(objects[i],key.x,key.y)))){
      response.status="HybridSubsurfaceParentForeignGPUCoveredIdentity";return response;
    }
    observed.insert(objects[i]);observed_prims.insert({objects[i],key.x,key.y});
  }
  const size_t center_offset=size_t(pixel.y)*extent.x+pixel.x;
  const auto found=resources.source_raster_bindings.find(std::make_tuple(objects[center_offset],primitives[2*center_offset],primitives[2*center_offset+1]));
  if(found==resources.source_raster_bindings.end()) {response.status="HybridSubsurfaceParentCenterNotCovered";return response;}
  const auto &center_binding=resources.source_primitive_bindings[found->second];
  if(center_binding.instance_id!=query.hit.instance_id || center_binding.primitive_id!=query.hit.primitive_id ||
      center_binding.material_id!=scene.snapshot.materials[query.hit.material_index].id){
    response.status="HybridSubsurfaceParentCenterPrimitiveMismatch";return response;
  }
  response.source_view_reserved_resources = resources.source_reserved_resources;
  if (response.source_view_reserved_resources != query.source_resource_gap) {
    response.status = "HybridSubsurfaceParentResourceGapNotFullyReserved"; return response;
  }
  response.source_view_ready=true;response.source_view_resource_id=resources.source_caller.raw();
  response.source_view_instances=resources.source_seen_instances.size();response.source_view_object_id_bits=32;
  response.source_view_extent=extent;response.source_view_pixel=pixel;response.source_view_primitive_id_bits=32;
  response.source_view_primitive_readback_texels=texels;response.source_cycles_primitives=resources.source_cycles_primitives;
  response.source_cycles_shader_evaluations=resources.source_cycles_shader_evaluations;
  response.source_shadow_pages=resources.source_shadow_pages;
  response.source_primitive_bindings=resources.source_primitive_bindings;response.source_index_readbacks=resources.source_index_readbacks;
  response.source_uuid_keys_validated=resources.source_uuid_keys_validated;
  response.source_observed_object_ids.assign(observed.begin(),observed.end());
  response.source_observed_primitive_keys.assign(observed_prims.begin(),observed_prims.end());
  for(const auto &item:resources.source_draw_handles.items()){
    const auto &record=**resources.source_instance_records.lookup_ptr(item.key);
    response.source_object_bindings.push_back({record.id,item.value.index(),record.object_uid,record.parent_uid,record.persistent_id,record.is_instance});
    response.source_view_max_resource_index=std::max(response.source_view_max_resource_index,item.value.index());
  }
  std::sort(response.source_object_bindings.begin(),response.source_object_bindings.end(),[](const auto&a,const auto&b){return a.resource_index<b.resource_index;});
  response.native_ev_slot_syncs=inst.hybrid_ev_slot_syncs;response.native_cy_slot_exclusions=inst.hybrid_cy_slot_exclusions;
  response.native_cy_bound_syncs=inst.hybrid_cy_bound_syncs;response.native_slot_filter_active=inst.hybrid_native_slot_filter;
  inst.gbuffer.acquire(extent,inst.pipelines.deferred.header_layer_count(),inst.pipelines.deferred.closure_layer_count(),inst.pipelines.deferred.normal_layer_count());
  QueryScopeExit gbuffer_cleanup([&](){inst.gbuffer.release();});
  Texture combined("Owned native deferred FP32 transport");
  combined.ensure_2d(gpu::TextureFormat::SFLOAT_32_32_32_32,extent,GPU_TEXTURE_USAGE_ATTACHMENT|GPU_TEXTURE_USAGE_HOST_READ|GPU_TEXTURE_USAGE_SHADER_READ);
  Framebuffer combined_fb("Native deferred FP32 transport"),prepass_fb("Owned immutable EV/CY depth"),gbuf_fb("Native query GBuffer");
  combined_fb.ensure(GPU_ATTACHMENT_TEXTURE(inst.render_buffers.depth_tx),GPU_ATTACHMENT_TEXTURE(combined));
  prepass_fb.ensure(GPU_ATTACHMENT_TEXTURE(inst.render_buffers.depth_tx));
  gbuf_fb.ensure(GPU_ATTACHMENT_TEXTURE(inst.render_buffers.depth_tx),GPU_ATTACHMENT_TEXTURE(combined),
      GPU_ATTACHMENT_TEXTURE_LAYER(inst.gbuffer.header_tx.layer_view(0),0),GPU_ATTACHMENT_TEXTURE_LAYER(inst.gbuffer.normal_tx.layer_view(0),0),
      GPU_ATTACHMENT_TEXTURE_LAYER(inst.gbuffer.closure_tx.layer_view(0),0),GPU_ATTACHMENT_TEXTURE_LAYER(inst.gbuffer.closure_tx.layer_view(1),0));
  combined.clear(float4(0));
  /* Value-only stage observation for independent original-parent comparison.
   * Never loads reference data or changes SSS/raster/light/RNG/Film values. */
  const char *stage_root = std::getenv("BLENDERPP_HYBRID_SSS_PARENT_STAGE_DUMP");
  std::filesystem::path stage_prefix;
  if (stage_root && stage_root[0]) {
    std::filesystem::create_directories(stage_root);
    stage_prefix = std::filesystem::path(stage_root) /
                   ("sss_" + std::to_string(query.lighting_sample) + "_");
    if (std::filesystem::exists(stage_prefix.string() + "meta.json")) {
      throw std::runtime_error("HybridSubsurfaceParentStageObserverRefusesOverwrite");
    }
  }
  const auto stage_texture = [&](const char *suffix, gpu::Texture *texture,
                                  eGPUDataFormat type, int channels) {
    if (stage_prefix.empty()) { return; }
    const size_t layers = std::max(1, GPU_texture_layer_count(texture));
    const size_t bytes = size_t(GPU_texture_width(texture)) * GPU_texture_height(texture) *
                         layers * size_t(channels) * sizeof(uint32_t);
    if (GPU_texture_read_size_get(texture, type, 0) < bytes) {
      throw std::runtime_error("HybridSubsurfaceParentStageReadbackStorageMismatch");
    }
    GPU_memory_barrier(GPU_BARRIER_TEXTURE_FETCH | GPU_BARRIER_SHADER_IMAGE_ACCESS);
    void *data = GPU_texture_read(texture, type, 0);
    if (!data) { throw std::runtime_error("HybridSubsurfaceParentStageReadbackUnavailable"); }
    QueryScopeExit cleanup([&]() { MEM_delete_void(data); });
    std::ofstream output(stage_prefix.string() + suffix, std::ios::binary);
    output.write(static_cast<const char *>(data), std::streamsize(bytes));
    if (!output) { throw std::runtime_error("HybridSubsurfaceParentStageWriteFailed"); }
  };
  if (require_subsurface && !inst.subsurface.hybrid_identity_observer_set(
          [&](gpu::Texture *identity, int2 actual) {
            if (actual != extent || GPU_texture_format(identity) != gpu::TextureFormat::UINT_32 ||
                GPU_texture_width(identity) != extent.x || GPU_texture_height(identity) != extent.y) {
              throw std::runtime_error("HybridSubsurfaceParentActualScratchFormatOrExtentMismatch");
            }
            auto *values = static_cast<uint32_t *>(GPU_texture_read(identity, GPU_DATA_UINT, 0));
            if (!values) {
              throw std::runtime_error("HybridSubsurfaceParentActualScratchReadbackUnavailable");
            }
            QueryScopeExit cleanup([&]() { MEM_delete(values); });
            stage_texture("object_scratch32.bin", identity, GPU_DATA_UINT, 1);
            response.subsurface_object_ids.assign(values, values + texels);
            for (size_t i = 0; i < texels; i++) {
              if (values[i] != 0 && values[i] != resources.source_gpu_object_ids[i]) {
                throw std::runtime_error("HybridSubsurfaceParentScratchCoveredIdentityMismatch");
              }
            }
          }, response.status)) { return response; }
  std::vector<uint32_t> before;
  if(require_subsurface && !inst.subsurface.hybrid_native_observer_set([&](bool after,gpu::Texture *direct,gpu::Texture *indirect,View &actual_view,int2 actual,const SubsurfaceData &samples){
    if(actual!=extent || samples.sample_len!=16)throw std::runtime_error("HybridSubsurfaceParentNativeExtentOrSamplesChanged");
    stage_texture(after ? "direct_after.bin" : "direct_before.bin", direct, GPU_DATA_UINT, 1);
    stage_texture(after ? "indirect_after.bin" : "indirect_before.bin", indirect, GPU_DATA_FLOAT, 3);
    if (!after && !stage_prefix.empty()) {
      stage_texture("header.bin", inst.gbuffer.header_tx, GPU_DATA_UINT, 1);
      stage_texture("closure.bin", inst.gbuffer.closure_tx, GPU_DATA_FLOAT, 4);
      stage_texture("normal.bin", inst.gbuffer.normal_tx, GPU_DATA_FLOAT, 2);
      stage_texture("depth.bin", inst.render_buffers.depth_tx, GPU_DATA_FLOAT, 1);
      std::ofstream table(stage_prefix.string() + "samples.bin", std::ios::binary);
      table.write(reinterpret_cast<const char *>(samples.samples), 16 * sizeof(float4));
      if (!table) { throw std::runtime_error("HybridSubsurfaceParentStageSampleWriteFailed"); }
      std::ofstream meta(stage_prefix.string() + "meta.json");
      meta << std::setprecision(9) << "{\"version\":1,\"sample\":" << query.lighting_sample
           << ",\"extent\":[" << extent.x << "," << extent.y << "]"
           << ",\"sample_len\":16,\"object_id_bits\":32,\"min_radius\":" << samples.min_radius
           << ",\"reference_buffers_loaded\":false,\"view_matrix\":[";
      for (int i=0;i<16;i++) { if(i){meta<<",";}meta<<actual_view.viewmat().base_ptr()[i]; }
      meta << "],\"projection_matrix\":[";
      for (int i=0;i<16;i++) { if(i){meta<<",";}meta<<actual_view.winmat().base_ptr()[i]; }
      meta << "]}";
      if (!meta) { throw std::runtime_error("HybridSubsurfaceParentStageMetadataWriteFailed"); }
    }
    auto *values=static_cast<uint32_t *>(GPU_texture_read(direct,GPU_DATA_UINT,0));
    if(!values)throw std::runtime_error("HybridSubsurfaceParentNativeConvolutionReadbackUnavailable");
    QueryScopeExit cleanup([&](){MEM_delete(values);});
    if(!after){before.assign(values,values+texels);}else{
      if(before.size()!=texels)throw std::runtime_error("HybridSubsurfaceParentNativeStageOrderInvalid");
      for(size_t i=0;i<texels;i++)response.subsurface_changed_direct_elements+=before[i]!=values[i];
      response.subsurface_sample_len=samples.sample_len;
    }
  },response.status))return response;
  RayTraceBuffer rt;
  response.probe_publication.dependent_draw_started = true;
  const bool rendered=inst.pipelines.deferred.hybrid_render_owned(view,prepass_fb,combined_fb,gbuf_fb,extent,rt,response.status);
  response.source_shadow_pages=resources.source_shadow_pages;
  if(!rendered)return response;
  if(!resources.source_error.empty()){response.status=resources.source_error;return response;}
  if(query.source_shadow_page_service && !resources.source_shadow_pages.ready) {
    response.status="HybridDeferredSourceShadowPagesNotReadyAfterNativeUpdates";return response;
  }
  stage_texture("combine_rgba32.bin", combined, GPU_DATA_FLOAT, 4);
  float value[4];GPU_framebuffer_bind(combined_fb);GPU_framebuffer_read_color(combined_fb,pixel.x,pixel.y,1,1,4,0,GPU_DATA_FLOAT,value);
  for(float v:value)if(!std::isfinite(v)){response.status="HybridSubsurfaceParentNonFiniteTransport";return response;}
  if (!response.subsurface_light_texels || (require_subsurface &&
      (response.subsurface_sample_len != 16 || response.subsurface_object_ids.size() != texels))) {
    response.status = "HybridSubsurfaceParentNativeNeighbourhoodIncomplete"; return response;
  }
  response.native_subsurface_neighbourhood = require_subsurface;
  response.subsurface_object_id_bits=32;response.subsurface_transport_bits=32;
  /* Actual immutable GPU coverage key and original deferred result. Ordinary
   * deferred shading must not pretend that an SSS convolution was executed. */
  response.native_deferred_view_evaluated = true;
  response.native_deferred_view_key = uint4(objects[center_offset], primitives[2*center_offset],
                                            primitives[2*center_offset+1], 1);
  response.subsurface_full_texels=texels;response.radiance=float3(value[0],value[1],value[2]);
  response.transmittance=float3(0);response.coverage=1;response.status="EvaluatedEeveeGPU";
  return response;
}
HybridSurfaceResponse hybrid_surface_query(const render::hybrid::SceneSyncResult &scene,
                                           const HybridSurfaceQuery &query)
{
  namespace hybrid = render::hybrid;
  HybridSurfaceResponse response;
  response.shadow_policy = query.shadow_policy;
  if (!hybrid::shadow_policy_valid(query.shadow_policy)) {
    response.status = "InvalidEeveeShadowPolicy"; return response;
  }
  const bool joint = query.joint_shadow_service != nullptr;
  const bool capture = query.capture_native_shadows || joint;
  if (query.node_path.available && (!hybrid::node_path_context_valid(query.node_path) ||
      query.node_path.bounces[0] != uint32_t(query.path_depth))) {
    response.status = "InvalidEeveeNodePathContext"; return response;
  }
  if (joint && (!query.native_eevee_lighting ||
      query.joint_shadow_service->epoch != scene.snapshot.epoch ||
      query.joint_shadow_service->time != scene.snapshot.time ||
      query.joint_shadow_service->generation == 0 || !query.joint_shadow_service->evaluate ||
      query.joint_shadow_service->shadow_policy != query.shadow_policy)) {
    response.status = "InvalidJointShadowServiceContext"; return response;
  }
  if (!GPU_context_active_get()) {
    response.status = "MissingGPUContext";
    return response;
  }
  if (!scene.ok() || query.hit.status != hybrid::Status::Ready ||
      query.hit.epoch != scene.snapshot.epoch || query.hit.time != scene.snapshot.time)
  {
    response.status = "InvalidHitContext";
    return response;
  }
  size_t tri_index = scene.snapshot.triangles.size();
  for (size_t i = 0; i < scene.snapshot.triangles.size(); i++) {
    const hybrid::Triangle &tri = scene.snapshot.triangles[i];
    if (tri.instance_id == query.hit.instance_id && tri.primitive_id == query.hit.primitive_id) {
      tri_index = i;
      break;
    }
  }
  if (tri_index >= scene.runtime_primitives.size()) {
    response.status = "UnboundPrimitive";
    return response;
  }
  const auto &binding = scene.runtime_primitives[tri_index];
  blender::Material *material = binding.material;
  if (material->hybrid_backend != MA_HYBRID_EEVEE) {
    response.status = "NotEeveeMaterial";
    return response;
  }
  if (material->hybrid_node_semantics != MA_HYBRID_NODE_SOURCE_COMPATIBLE &&
      material->hybrid_node_semantics != MA_HYBRID_NODE_ENHANCED) {
    response.status = "InvalidEeveeNodeSemanticsProfile"; return response;
  }
  if (query.hit.material_index >= scene.snapshot.materials.size() ||
      int(scene.snapshot.materials[query.hit.material_index].node_semantics) != int(material->hybrid_node_semantics)) {
    response.status = "EeveeNodeProfileChangedRequiresSceneResync"; return response;
  }
  response.node_semantics = int(material->hybrid_node_semantics);
  response.node_path = query.node_path;
  const char *output_error = nullptr;
  const bNode *output_node = BKE_material_hybrid_output_get(material, &output_error);
  std::set<const bNode *> visited_nodes;
  if (!output_node) { response.status = output_error ? output_error : "MissingOutput"; return response; }
  if (material->hybrid_node_semantics == MA_HYBRID_NODE_ENHANCED &&
      query_reachable_node_type(*material->nodetree, *output_node, visited_nodes, SH_NODE_LIGHT_PATH)) {
    if (!query.node_path.available || !hybrid::node_path_context_valid(query.node_path) ||
        query.node_path.bounces[0] != uint32_t(query.path_depth)) {
      response.status = "EeveeNodePathContextUnavailableOrInvalid"; return response;
    }
  }
  visited_nodes.clear();
  const bool point_bump_needs_differentials=query_reachable_node_type(*material->nodetree,*output_node,visited_nodes,SH_NODE_BUMP);
  visited_nodes.clear();
  if (query_reachable_node_type(*material->nodetree, *output_node, visited_nodes, SH_NODE_SCRIPT)) {
    response.status = "EeveeOSLServiceUnavailable"; return response;
  }
  visited_nodes.clear();
  const bool point_needs_screen_uniform=query_needs_screen_uniform(*material->nodetree,*output_node,visited_nodes);
  visited_nodes.clear();
  /* Select each hit material's ORIGINAL raster domain. A neighbouring
   * DITHERED material remains deferred, not forced to forward or sent to
   * a synthetic local-point or ordinary Cycles material evaluator. */
  const bool forward_raster = query.native_forward_view &&
      material->surface_render_method == MA_SURFACE_METHOD_FORWARD;
  const bool deferred_raster = query.native_forward_view &&
      material->surface_render_method == MA_SURFACE_METHOD_DEFERRED;
  if (query.native_forward_view && (!query.native_eevee_lighting || !joint ||
      (!forward_raster && !deferred_raster) ||
      !query.node_path.available || !hybrid::node_path_context_valid(query.node_path) ||
      query.node_path.bounces[0] != uint32_t(query.path_depth))) {
    response.status = "NativeForwardViewRequiresForwardLightingAndRealPath"; return response;
  }
  const bool source_query_view = query.native_forward_view ||
      (material->hybrid_node_semantics == MA_HYBRID_NODE_SOURCE_COMPATIBLE &&
       query.source_auxiliary_view &&
       query_reachable_node_type(*material->nodetree, *output_node, visited_nodes, SH_NODE_RAYCAST));
  if (query.source_resource_gap != 0 && query.source_resource_gap != 65535) {
    response.status = "InvalidSourceResourceGap"; return response;
  }
  if (source_query_view) {
    if (!active_query_depsgraph || !query.node_query_service ||
        query.node_query_service->epoch != scene.snapshot.epoch ||
        query.node_query_service->time != scene.snapshot.time || !query.node_query_service->generation) {
      response.status = "InvalidEeveeSourceViewContext"; return response;
    }
    if (query.hit.distance <= 0 || !std::isfinite(query.hit.distance) ||
        query.lighting_extent.x <= 0 || query.lighting_extent.y <= 0 ||
        query.lighting_extent.x > GPU_max_texture_size() || query.lighting_extent.y > GPU_max_texture_size() ||
        query.lighting_pixel.x < 0 || query.lighting_pixel.y < 0 ||
        query.lighting_pixel.x >= query.lighting_extent.x || query.lighting_pixel.y >= query.lighting_extent.y ||
        !std::isfinite(query.lighting_pixel_spread) || query.lighting_pixel_spread <= 0 || query.lighting_pixel_spread > 2) {
      response.status = "InvalidEeveeSourceViewPixelFootprint"; return response;
    }
    if (DEG_get_evaluated_scene(active_query_depsgraph)->r.mode & R_MBLUR) {
      response.status = "EeveeQueryCommonShutterServiceUnavailable"; return response;
    }
    const bool cycles_needed = std::any_of(scene.runtime_primitives.begin(), scene.runtime_primitives.end(),
        [](const auto &p) { return p.material->hybrid_backend == MA_HYBRID_CYCLES; });
    if (cycles_needed && !query.source_coverage_service) {
      response.status = "EeveeSourceViewNativeCyclesCoverageUnavailable"; return response;
    }
  }
  if (query.capture_native_shadows && !query.native_eevee_lighting) {
    response.status = "EeveeNativeShadowCaptureRequiresLighting"; return response;
  }
  if (query.native_eevee_lighting) {
    if (query.shadow_capture_capacity == 0 ||
        query.shadow_capture_capacity > GPU_max_storage_buffer_size() / sizeof(HybridShadowRayRecord) ||
        query.shadow_capture_capacity > INT_MAX) {
      response.status = "InvalidNativeShadowCaptureCapacity"; return response;
    }
    if (GPU_max_shader_storage_buffer_bindings() <= 11) {
      response.status = "NativeShadowCaptureStorageBindingsUnavailable"; return response;
    }
    if (query.domain != hybrid::Domain::ShadedRadiance) {
      response.status = "EeveeLightingQueryDomainUnavailable"; return response;
    }
    if (!active_query_depsgraph) { response.status = "MissingNativeEeveeResourceContext"; return response; }
    if (query.hit.distance <= 0 || !std::isfinite(query.hit.distance)) { response.status = "EeveeQueryViewRangeUnavailable"; return response; }
    if (query.lighting_extent.x <= 0 || query.lighting_extent.y <= 0 ||
        query.lighting_extent.x > GPU_max_texture_size() || query.lighting_extent.y > GPU_max_texture_size() ||
        query.lighting_pixel.x < 0 || query.lighting_pixel.y < 0 ||
        query.lighting_pixel.x >= query.lighting_extent.x || query.lighting_pixel.y >= query.lighting_extent.y) {
      response.status = "InvalidEeveeQueryScreenContext"; return response;
    }
    if (!std::isfinite(query.lighting_pixel_spread) || query.lighting_pixel_spread <= 0 || query.lighting_pixel_spread > 2) {
      response.status = "MissingEeveeQueryPixelFootprint"; return response;
    }
    const Scene *evaluated_scene = DEG_get_evaluated_scene(active_query_depsgraph);
    if (evaluated_scene->r.mode & R_MBLUR) {
      response.status = "EeveeQueryCommonShutterServiceUnavailable"; return response;
    }
    /* The native EV resource increment does not evaluate CY graphs in shadow
     * pages or probes. The mixed CPU shadow service must be wired separately. */
    std::set<const blender::Material *> verified_shadow_materials;
    for (const auto &primitive_binding : scene.runtime_primitives) {
      if (primitive_binding.material->hybrid_backend != MA_HYBRID_EEVEE) {
        if (joint && primitive_binding.material->hybrid_backend == MA_HYBRID_CYCLES) { continue; }
        response.status = "EeveeQueryMixedLightingServiceUnavailable"; return response;
      }
      if (verified_shadow_materials.insert(primitive_binding.material).second) {
        const char *caster_error = nullptr;
        if (!BKE_material_hybrid_output_get(primitive_binding.material, &caster_error)) {
          response.status = caster_error ? caster_error : "MissingCasterOutput"; return response;
        }
        GPUMaterial *caster = ShaderModule::module_get()->material_shader_get(
            primitive_binding.material, primitive_binding.material->nodetree,
            MAT_PIPE_SHADOW, MAT_GEOM_MESH, false, nullptr);
        if (!caster || GPU_material_status(caster) != GPU_MAT_SUCCESS) {
          response.status = std::string("EeveeCasterShaderCompilationFailed: ") + primitive_binding.material->id.name;
          return response;
        }
      }
    }
  }
  GPUMaterial *gpu_material = ShaderModule::module_get()->material_shader_get(
      material, material->nodetree,
      forward_raster ? MAT_PIPE_FORWARD : deferred_raster ? MAT_PIPE_DEFERRED : query.native_eevee_lighting ?
          (source_query_view ? MAT_PIPE_HYBRID_QUERY_SOURCE_LIT : MAT_PIPE_HYBRID_QUERY_LIT) :
          source_query_view ? MAT_PIPE_HYBRID_QUERY_SOURCE : MAT_PIPE_HYBRID_QUERY,
      MAT_GEOM_MESH, false, nullptr, false, query.native_forward_view);
  if (!gpu_material || GPU_material_status(gpu_material) != GPU_MAT_SUCCESS) {
    response.status = "EeveeShaderCompilationFailed";
    return response;
  }
  const bool native_source_forward = forward_raster &&
      material->hybrid_node_semantics == MA_HYBRID_NODE_SOURCE_COMPATIBLE;
  if (shader_uuid_is_native_source_forward(GPU_material_uuid_get(gpu_material)) !=
          native_source_forward ||
      GPU_material_hybrid_query_get(gpu_material) != !native_source_forward ||
      !GPU_material_hybrid_query_error(gpu_material).empty()) {
    response.status = "EeveeQueryCompilerContextMismatch"; return response;
  }
  const bool native_subsurface_query = !forward_raster && query.native_eevee_lighting &&
      query.domain == hybrid::Domain::ShadedRadiance &&
      GPU_material_flag_get(gpu_material, GPU_MATFLAG_SUBSURFACE);
  /* A bounded gap requires an actual owned raster domain. A local Enhanced
   * point graph still cannot allocate Source records. Check the compiled SSS
   * capability rather than guessing from a node name or accepting a default. */
  if (query.source_resource_gap && !source_query_view && !native_subsurface_query) {
    response.status = "SourceResourceGapRequiresSourceView"; return response;
  }
  if (deferred_raster || native_subsurface_query) {
    if (GPU_material_flag_get(gpu_material,GPU_MATFLAG_SHADER_TO_RGBA|GPU_MATFLAG_RAYCAST|GPU_MATFLAG_TRANSPARENT|
                               GPU_MATFLAG_HOLDOUT|GPU_MATFLAG_AOV) ||
        GPU_material_has_volume_output(gpu_material) || material->surface_render_method!=MA_SURFACE_METHOD_DEFERRED ||
        (material->blend_flag&MA_BL_THICKNESS_FROM_SHADOW)) {
      response.status="EeveeSubsurfaceOrderedDependencyLayerOrThicknessServiceUnavailable";return response;
    }
    HybridSurfaceResponse deferred = hybrid_deferred_parent_query(scene, query, native_subsurface_query);
    if (deferred.status == "EvaluatedEeveeGPU") {
      deferred.native_deferred_view_shader_uuid = GPU_material_uuid_get(gpu_material);
    }
    return deferred;
  }
  if(!forward_raster && point_bump_needs_differentials){response.status="EeveeBumpDifferentialsUnavailable";return response;}
  if(point_needs_screen_uniform){response.status="EeveeQueryCameraUniformUnavailable";return response;}
  const auto node_items = GPU_material_hybrid_raycast_items(gpu_material);
  const bool node_queries = !node_items.is_empty();
  if (native_source_forward &&
      (node_queries || ShaderModule::hybrid_native_source_forward_uuid_key_count_validate() != 5120))
  {
    response.status = "NativeSourceForwardGraphConstructionOrUUIDMismatch";
    return response;
  }
  if (native_source_forward && GPU_material_flag_get(gpu_material, GPU_MATFLAG_RAYCAST) &&
      query.shadow_policy.id != hybrid::ShadowPolicy::SourceCompatible)
  {
    /* Enhanced RGB shadow replay still lacks the helper-lane responses needed
     * by derivative-dependent graphs. Never give helpers original-map values
     * while the owner consumes a different estimator and claim equivalence. */
    response.status = "NativeSourceForwardRaycastRequiresOriginalFullViewShadowPolicy";
    return response;
  }
  /* Source consumes the original complete-view GPU screen service, not the
   * owner-only response tape. Preserve the Enhanced/holdout/AOV boundary until
   * their full quad/continuation services are implemented and proven. */
  if (forward_raster && (node_queries ||
      GPU_material_flag_get(gpu_material, GPU_MATFLAG_HOLDOUT | GPU_MATFLAG_AOV) ||
      (!native_source_forward && GPU_material_flag_get(gpu_material, GPU_MATFLAG_RAYCAST)))) {
    response.status="NativeForwardViewOrderedScreenOrHoldoutServiceUnavailable"; return response;
  }
  if (node_queries) {
    if ((material->hybrid_node_semantics != MA_HYBRID_NODE_ENHANCED && !source_query_view) || !query.node_query_service) {
      /* Source auxiliary-view resources are still required. Never route Source
       * to world geometry or expose Enhanced attributes as Source-compatible. */
      response.status = "EeveeLightingOrNonlocalServiceUnavailable"; return response;
    }
    const auto &service = *query.node_query_service;
    if (service.epoch != scene.snapshot.epoch || service.time != scene.snapshot.time ||
        !service.generation || !service.evaluate || !query.node_query_capacity ||
        query.node_query_capacity > GPU_max_storage_buffer_size()/sizeof(HybridNodeQueryRecord) ||
        query.node_query_capacity > INT_MAX) {
      response.status = "InvalidEeveeNativeNodeServiceContext"; return response;
    }
    for (const auto &item : node_items) {
      if (item.dynamic_attribute_name && !source_query_view) {
        response.status = "EeveeRaycastDynamicAttributeNameServiceUnavailable: " + item.compiled_node_name; return response;
      }
    }
    if (query.native_eevee_lighting && !joint) {
      response.status = "EeveeRaycastLightingDependencyServiceUnavailable"; return response;
    }
  }
  if (query.domain != hybrid::Domain::ShadowTransmittance &&
      query.domain != hybrid::Domain::ShadedRadiance)
  { response.status = "EeveeQueryDomainUnavailable"; return response; }
  /* Emission/transparent positive path integration is deliberately separate
   * from still-required real EV lighting. Never return black for an unlit BSDF. */
  if (!query.native_eevee_lighting && query.domain == hybrid::Domain::ShadedRadiance &&
      GPU_material_flag_get(gpu_material, GPU_MATFLAG_DIFFUSE | GPU_MATFLAG_GLOSSY |
          GPU_MATFLAG_REFRACT | GPU_MATFLAG_COAT | GPU_MATFLAG_TRANSLUCENT |
          GPU_MATFLAG_HOLDOUT | GPU_MATFLAG_AOV))
  { response.status = "EeveeSurfaceLightingServiceUnavailable"; return response; }
  if (query.native_eevee_lighting &&
      GPU_material_flag_get(gpu_material, GPU_MATFLAG_HOLDOUT | GPU_MATFLAG_AOV)) {
    response.status = "EeveeQueryHoldoutOrAOVServiceUnavailable"; return response;
  }
  /* Explicit capability boundary of this increment, not a final P1 exemption. */
  if ((!query.native_eevee_lighting && GPU_material_flag_get(gpu_material, GPU_MATFLAG_SHADER_TO_RGBA)) ||
      GPU_material_flag_get(gpu_material, GPU_MATFLAG_AO) ||
      (GPU_material_flag_get(gpu_material, GPU_MATFLAG_SUBSURFACE) &&
       (query.domain != hybrid::Domain::ShadowTransmittance ||
        GPU_material_flag_get(gpu_material, GPU_MATFLAG_SHADER_TO_RGBA | GPU_MATFLAG_RAYCAST))) ||
      (!node_queries && !native_source_forward && GPU_material_flag_get(gpu_material, GPU_MATFLAG_RAYCAST)))
  {
    response.status = "EeveeLightingOrNonlocalServiceUnavailable";
    return response;
  }
  if (GPU_material_has_volume_output(gpu_material) || GPU_material_has_displacement_output(gpu_material) ||
      GPU_material_flag_get(gpu_material, GPU_MATFLAG_BARYCENTRIC | GPU_MATFLAG_SCENE_TIME) ||
      (!forward_raster && (GPU_material_uniform_attributes(gpu_material) != nullptr ||
                           GPU_material_layer_attributes(gpu_material) != nullptr)))
  {
    response.status = "EeveeQueryContextUnavailable";
    return response;
  }
  if (GPU_material_flag_get(gpu_material, GPU_MATFLAG_OBJECT_INFO)) {
    for (const auto &instance : scene.instances) {
      if (instance.id == query.hit.instance_id && instance.is_instance) {
        response.status = "EeveeInstanceInfoContextUnavailable"; return response;
      }
    }
  }
  if (query.native_eevee_lighting &&
      GPU_material_flag_get(gpu_material, GPU_MATFLAG_SHADER_TO_RGBA) &&
      GPU_material_flag_get(gpu_material, GPU_MATFLAG_TRANSPARENT)) {
    response.status = "EeveeQueryPreviousLayerServiceUnavailable"; return response;
  }
  const Mesh &mesh = *binding.mesh;
  const auto &primitive = scene.primitives[tri_index];
  const Span<int> corner_verts = mesh.corner_verts();
  const Span<float3> positions = mesh.vert_positions();
  const Span<float3> normals = mesh.corner_normals();
  const float3 weights(query.hit.barycentrics[0], query.hit.barycentrics[1],
                       query.hit.barycentrics[2]);
  float3 local_position(0), local_normal(0);
  for (int v = 0; v < 3; v++) {
    const int corner = primitive.corners[v];
    local_position += positions[corner_verts[corner]] * weights[v];
    local_normal += normals[corner] * weights[v];
  }
  local_normal = math::normalize(local_normal);

  gpu::Batch *batch = nullptr;
  bool owns_batch = false;
  if (!forward_raster) {
    GPUVertFormat format = {};
    const uint position_id = GPU_vertformat_attr_add(&format, "pos", gpu::VertAttrType::SFLOAT_32_32_32);
    const uint normal_id = GPU_vertformat_attr_add(&format, "nor", gpu::VertAttrType::SFLOAT_32_32_32);
    struct AttributeValue { uint id; float4 value; };
    Vector<AttributeValue> values;
    for (const GPUMaterialAttribute &attribute_ref : GPU_material_attributes(gpu_material))
    {
      const GPUMaterialAttribute *attribute = &attribute_ref;
      if (format.attr_len >= GPU_VERT_ATTR_MAX_LEN) {
        response.status = "EeveeQueryAttributeCapacity";
        return response;
      }
      float4 value(0);
      bool uv_attribute = false;
      StringRef name(attribute->name);
      if (attribute->type == CD_ORCO) {
        /* Match the native extract_orco float4 layout and native attr_load_orco.
         * Existing original-coordinate data must not be replaced with a current
         * deformed bounding-box coordinate. */
        const auto *orco = static_cast<const float3 *>(CustomData_get_layer(&mesh.vert_data, CD_ORCO));
        if (orco) {
          for (int v = 0; v < 3; v++) {
            const float3 sample = orco[corner_verts[primitive.corners[v]]];
            value.x += sample.x * weights[v]; value.y += sample.y * weights[v]; value.z += sample.z * weights[v];
          }
        }
        else {
          if (!binding.object->modifiers.is_empty() || mesh.key || mesh.texcomesh) {
            response.status = "EeveeGeneratedCoordinatesUnavailable"; return response;
          }
          /* Native on-the-fly texspace mapping is valid for this undeformed mesh. */
          value.w = 1.0f;
        }
      }
      else if (attribute->type == CD_MTFACE || attribute->type == CD_AUTO_FROM_NAME) {
        if (name.is_empty()) { name = mesh.default_uv_map_name(); }
        uv_attribute = true;
        const auto metadata = mesh.attributes().lookup_meta_data(name);
        if (!metadata || metadata->data_type != bke::AttrType::Float2) {
          response.status = "EeveeAttributeDomainUnavailable"; return response;
        }
        const auto uv = mesh.attributes().lookup<float2>(name, bke::AttrDomain::Corner);
        if (!uv) { response.status = "MissingUVAttribute"; return response; }
        for (int v = 0; v < 3; v++) {
          const float2 sample = uv.varray[primitive.corners[v]];
          value.x += sample.x * weights[v];
          value.y += sample.y * weights[v];
        }
      }
      else {
        response.status = "EeveeAttributeDomainUnavailable";
        return response;
      }
      const gpu::VertAttrType type = attribute->type == CD_ORCO ?
                                        gpu::VertAttrType::SFLOAT_32_32_32_32 :
                                    uv_attribute || attribute->gputype == GPU_VEC2 ?
                                        gpu::VertAttrType::SFLOAT_32_32 :
                                    attribute->gputype == GPU_VEC3 ?
                                        gpu::VertAttrType::SFLOAT_32_32_32 :
                                        gpu::VertAttrType::SFLOAT_32_32_32_32;
      values.append({GPU_vertformat_attr_add(&format, attribute->input_name, type), value});
    }
    /* No fake texture footprint: this initial local probe has no ray differentials.
     * Image textures remain required follow-up; color ramps/procedural functions are native. */
    for (const GPUMaterialTexture &texture_ref : GPU_material_textures(gpu_material))
    {
      const GPUMaterialTexture *texture = &texture_ref;
      if (texture->ima) { response.status = "EeveeTextureDifferentialsUnavailable"; return response; }
    }

    gpu::VertBuf *vbo = GPU_vertbuf_create_with_format(format);
    GPU_vertbuf_data_alloc(*vbo, 3);
    for (int v = 0; v < 3; v++) {
      GPU_vertbuf_attr_set(vbo, position_id, v, &local_position);
      GPU_vertbuf_attr_set(vbo, normal_id, v, &local_normal);
      for (const AttributeValue &attribute : values) {
        GPU_vertbuf_attr_set(vbo, attribute.id, v, &attribute.value);
      }
    }
    batch = GPU_batch_create_ex(GPU_PRIM_TRIS, vbo, nullptr, GPU_BATCH_OWNS_VBO);
    owns_batch = true;
  }
  QueryScopeExit batch_cleanup([&]() { if (owns_batch) { GPU_batch_discard(batch); } });
  const int2 target_extent = source_query_view ? query.lighting_extent : int2(1);
  const int2 target_pixel = source_query_view ? query.lighting_pixel : int2(0);
  gpu::Texture *target = GPU_texture_create_2d("Alloy EV query", target_extent.x, target_extent.y, 1,
      gpu::TextureFormat::SFLOAT_32_32_32_32, GPU_TEXTURE_USAGE_ATTACHMENT | GPU_TEXTURE_USAGE_HOST_READ, nullptr);
  if (!target) { response.status = "EeveeQueryAllocationFailed"; return response; }
  QueryScopeExit target_cleanup([&]() { GPU_texture_free(target); });
  gpu::Texture *radiance_target = GPU_texture_create_2d("Alloy EV query radiance", target_extent.x, target_extent.y, 1,
      gpu::TextureFormat::SFLOAT_32_32_32_32, GPU_TEXTURE_USAGE_ATTACHMENT | GPU_TEXTURE_USAGE_HOST_READ, nullptr);
  if (!radiance_target) { response.status = "EeveeQueryAllocationFailed"; return response; }
  QueryScopeExit radiance_cleanup([&]() { GPU_texture_free(radiance_target); });
  gpu::Texture *native_storage_target = nullptr;
  if (query.native_eevee_lighting) {
    native_storage_target = GPU_texture_create_2d("Alloy original EV forward storage", target_extent.x, target_extent.y, 1,
        RenderBuffers::color_format, GPU_TEXTURE_USAGE_ATTACHMENT | GPU_TEXTURE_USAGE_HOST_READ, nullptr);
    if (!native_storage_target) { response.status = "EeveeQueryAllocationFailed"; return response; }
  }
  QueryScopeExit native_storage_cleanup([&]() { if (native_storage_target) { GPU_texture_free(native_storage_target); } });
  gpu::Texture *forward_identity_target = nullptr;
  if (forward_raster) {
    forward_identity_target = GPU_texture_create_2d("Owned native forward exact identity",
        target_extent.x,target_extent.y,1,gpu::TextureFormat::UINT_32_32_32_32,
        GPU_TEXTURE_USAGE_ATTACHMENT | GPU_TEXTURE_USAGE_HOST_READ,nullptr);
    if (!forward_identity_target) { response.status="NativeForwardViewIdentityAllocationFailed"; return response; }
  }
  QueryScopeExit forward_identity_cleanup([&]() { if (forward_identity_target) { GPU_texture_free(forward_identity_target); } });
  gpu::FrameBuffer *framebuffer = nullptr;
  GPU_framebuffer_ensure_config(&framebuffer, {GPU_ATTACHMENT_NONE, GPU_ATTACHMENT_TEXTURE(target),
                                             GPU_ATTACHMENT_TEXTURE(radiance_target),
                                             native_storage_target ? GPU_ATTACHMENT_TEXTURE(native_storage_target) : GPU_ATTACHMENT_NONE,
                                             forward_identity_target ? GPU_ATTACHMENT_TEXTURE(forward_identity_target) : GPU_ATTACHMENT_NONE});
  QueryScopeExit framebuffer_cleanup([&]() { GPU_framebuffer_free(framebuffer); GPU_framebuffer_restore(); });
  GPU_framebuffer_bind(framebuffer);
  GPU_framebuffer_viewport_set(framebuffer, 0, 0, target_extent.x, target_extent.y);
  const double4 clear(NAN, NAN, NAN, NAN);
  if (forward_raster) {
    const float4 unset(NAN); const uint4 empty(0);
    GPU_texture_clear(target,GPU_DATA_FLOAT,&unset);
    GPU_texture_clear(radiance_target,GPU_DATA_FLOAT,&unset);
    GPU_texture_clear(native_storage_target,GPU_DATA_FLOAT,&unset);
    GPU_texture_clear(forward_identity_target,GPU_DATA_UINT,&empty);
  }
  else { GPU_framebuffer_clear_color(framebuffer, clear); }

  draw::View view("Alloy query view");
  float4x4 view_inverse = float4x4::identity();
  /* Contract distances are world-space even for nonunit incoming directions.
   * The query camera must be an orthonormal frame, not scaled by ray magnitude. */
  const float3 direction = math::normalize(float3(query.ray.direction[0], query.ray.direction[1], query.ray.direction[2]));
  view_inverse.z_axis() = -direction;
  const float3 up = std::abs(direction.z) > 0.9f ? float3(0, 1, 0) : float3(0, 0, 1);
  view_inverse.x_axis() = math::normalize(math::cross(up, view_inverse.z_axis()));
  view_inverse.y_axis() = math::cross(view_inverse.z_axis(), view_inverse.x_axis());
  view_inverse.location() = float3(query.ray.origin[0], query.ray.origin[1], query.ray.origin[2]);
  float4x4 projection = float4x4::identity();
  projection[3][3] = 0; projection[2][3] = -1; projection[2][2] = -1; projection[3][2] = -0.2f;
  if (query.native_eevee_lighting || source_query_view) {
    const float near_clip = std::min(0.1f, float(query.hit.distance) * 0.1f);
    const float far_clip = std::max(1000.0f, float(query.hit.distance) * 2.0f);
    const float angular = forward_raster ?
        query.lighting_pixel_spread + query.lighting_ray_width / float(query.hit.distance) :
        query.lighting_pixel_spread;
    if (!std::isfinite(angular) || angular <= 0.0f || angular > 2.0f ||
        (forward_raster && (!std::isfinite(query.lighting_ray_width) || query.lighting_ray_width < 0.0f))) {
      response.status="NativeForwardViewRayConeUnavailable"; return response;
    }
    const float2 half_size = near_clip * angular * float2(query.lighting_extent) * 0.5f;
    const float2 target_ndc = 2.0f * (float2(query.lighting_pixel) + 0.5f) / float2(query.lighting_extent) - 1.0f;
    const float2 center = -target_ndc * half_size;
    projection = math::projection::perspective(center.x-half_size.x, center.x+half_size.x,
        center.y-half_size.y, center.y+half_size.y, near_clip, far_clip);
  }
  view.sync(math::invert(view_inverse), projection);
  hybrid_query_view_observe(scene, query, view);
  view.visibility_test(false);
  HybridRasterContext forward_context;
  if (forward_raster) {
    forward_context.node_flags=int4(int(material->hybrid_node_semantics),int(query.node_path.visibility),
                                    int(query.node_path.flags),1);
    const auto &b=query.node_path.bounces;
    forward_context.bounces=float4(b[0],b[1],b[2],b[3]);
    forward_context.bounces_extra=float4(b[4],b[5],b[6],0);
    forward_context.path=float4(query.ray.kind==hybrid::RayKind::Transmission ? float(RAY_TYPE_GLOSSY) : float(query.ray.kind),
                                float(query.path_depth),float(query.hit.distance),query.closure_random);
    if (ShaderModule::hybrid_raster_uuid_key_count_validate()!=2560) {
      response.status="NativeForwardViewRasterUUIDPackingInvalid"; return response;
    }
  }
  std::unique_ptr<HybridLightingResources> lighting;
  if (query.native_eevee_lighting || source_query_view) {
    lighting = std::make_unique<HybridLightingResources>(active_query_depsgraph, view, query.lighting_extent, query.lighting_pixel);
    if (forward_raster) { lighting->instance->hybrid_raster_context=&forward_context; }
    if (!lighting->instance->is_loaded(lighting->instance->needed_shaders)) {
      response.status = "EeveeLightingResourceShaderUnavailable"; return response;
    }
    if (query.lighting_sample >= lighting->instance->sampling.sample_count()) {
      response.status = "InvalidEeveeLightingSample"; return response;
    }
  }
  draw::Manager local_manager;
  draw::Manager &manager = lighting ? *lighting->instance->manager : local_manager;
  manager.begin_sync();
  if (lighting) {
    lighting->instance->begin_sync();
    lighting->source_scene=&scene; lighting->source_query=&query;
    if (source_query_view) {
      lighting->begin_source_sync(scene, query.hit.instance_id); lighting->source_query = &query;
    }
    const std::exception_ptr sync_error = hybrid_object_iter_joined(active_query_depsgraph,
        [&](draw::ObjectRef &ob_ref) {
          if (source_query_view) {
            lighting->reserve_source_gap(manager, query.source_resource_gap);
          }
          /* Sync every native EV slot (surface/shadow/probe/attributes), even
           * when another slot of the same mesh is CY. MaterialModule excludes
           * CY graphs before compilation; native coverage owns those slots. */
          lighting->instance->object_sync(ob_ref, manager);
          if (source_query_view) { lighting->sync_source_mesh(ob_ref, manager); }
        });
    if (sync_error) {
      lighting->instance->velocity.geometry_steps_fill();
      lighting->instance->end_sync();
      manager.end_sync();
      std::rethrow_exception(sync_error);
    }
    /* DRW_render_object_iter has joined the original batch extraction graph. */
    if (source_query_view && lighting->source_error.empty()) { lighting->map_source_primitives(); }
    if (source_query_view && (!lighting->source_error.empty() || !lighting->source_caller.is_valid())) {
      response.status = lighting->source_error.empty() ? "SourceViewCallerDrawHandleUnbound" : lighting->source_error;
      lighting->instance->velocity.geometry_steps_fill();
      lighting->instance->end_sync();
      manager.end_sync();
      return response;
    }
  }
  draw::ObjectRef object_ref(binding.object);
  const draw::ResourceHandleRange resource = source_query_view ?
      draw::ResourceHandleRange(lighting->source_caller) :
      manager.resource_handle(object_ref, &binding.object_to_world, nullptr, nullptr);

  int4 forward_expected_key(0);
  if (forward_raster) {
    const auto binding_it = std::find_if(lighting->source_primitive_bindings.begin(),
        lighting->source_primitive_bindings.end(),[&](const HybridSourcePrimitiveBinding &value) {
          return value.instance_id==query.hit.instance_id && value.primitive_id==query.hit.primitive_id &&
              value.material_id==scene.snapshot.materials[query.hit.material_index].id;
        });
    if (binding_it==lighting->source_primitive_bindings.end() ||
        binding_it->resource_index!=lighting->source_caller.index() ||
        binding_it->resource_index>INT_MAX || binding_it->material_slot>=INT_MAX ||
        binding_it->batch_primitive>=INT_MAX) {
      response.status="NativeForwardViewCallerPrimitiveUnbound"; return response;
    }
    for (const auto &candidate : lighting->source_batches) {
      if (candidate.material==material && candidate.material_slot==binding_it->material_slot &&
          std::find(candidate.instances.begin(),candidate.instances.end(),query.hit.instance_id)!=candidate.instances.end()) {
        if (batch) { response.status="NativeForwardViewDuplicateOriginalBatch"; return response; }
        batch=candidate.batch;
      }
    }
    if (!batch || batch->prim_type!=GPU_PRIM_TRIS) {
      response.status="NativeForwardViewOriginalBatchUnavailable"; return response;
    }
    forward_expected_key=int4(binding_it->resource_index,binding_it->material_slot+1,
                              binding_it->batch_primitive+1,1);
    response.native_forward_view_shader_uuid=GPU_material_uuid_get(gpu_material);
  }
  std::unique_ptr<draw::StorageBuffer<HybridShadowCaptureHeader>> shadow_header;
  std::unique_ptr<draw::StorageArrayBuffer<HybridShadowRayRecord, 1>> shadow_records;
  int shadow_capacity = int(query.shadow_capture_capacity);
  int shadow_mode = capture ? 1 : 0;
  std::unique_ptr<draw::StorageBuffer<HybridNodeQueryHeader>> node_header;
  std::unique_ptr<draw::StorageArrayBuffer<HybridNodeQueryRecord, 1>> node_records;
  std::vector<HybridNodeQueryRecord> authorized_prefix;
  int node_capacity = int(query.node_query_capacity);
  if (node_queries) {
    node_header = std::make_unique<draw::StorageBuffer<HybridNodeQueryHeader>>("Ordered native node header ABI1");
    node_records = std::make_unique<draw::StorageArrayBuffer<HybridNodeQueryRecord,1>>("Ordered native node records ABI1");
    node_records->resize(node_capacity); node_header->clear_to_zero();
  }
  if (lighting && query.native_eevee_lighting && !node_queries) {
    shadow_header = std::make_unique<draw::StorageBuffer<HybridShadowCaptureHeader>>("Native EV shadow sample header");
    shadow_records = std::make_unique<draw::StorageArrayBuffer<HybridShadowRayRecord, 1>>("Native EV shadow samples");
    shadow_records->resize(capture ? shadow_capacity : 1);
    shadow_header->clear_to_zero();
  }

  draw::PassSimple pass("Alloy EV native surface");
  pass.init();
  pass.state_set(forward_raster ?
      DRW_STATE_WRITE_COLOR | DRW_STATE_DEPTH_EQUAL | DRW_STATE_CLIP_CONTROL_UNIT_RANGE :
      DRW_STATE_WRITE_COLOR);
  pass.material_set(manager, gpu_material);
  if (lighting) {
    Instance &inst = *lighting->instance;
    pass.bind_texture(RBUFS_UTILITY_TEX_SLOT, inst.pipelines.utility_tx);
    pass.bind_resources(inst.uniform_data);
    pass.bind_resources(inst.lights);
    pass.bind_resources(inst.shadows);
    pass.bind_resources(inst.sampling);
    pass.bind_resources(inst.volume_probes);
    pass.bind_resources(inst.sphere_probes);
    pass.bind_resources(inst.planar_probes);
    if (forward_raster) { pass.bind_resources(inst.volume.result); }
    if (source_query_view) {
      pass.bind_texture(RAYCAST_DEPTH_TEX_SLOT, &inst.render_buffers.raycast_depth_tx);
      pass.bind_texture(OBJECT_ID_TEX_SLOT, &inst.render_buffers.object_id_tx);
      pass.bind_texture(PREPASS_NORMAL_TEX_SLOT, &inst.render_buffers.prepass_normal_tx);
    }
    if (query.native_eevee_lighting && !node_queries) {
      pass.bind_ssbo("native_shadow_header", &*shadow_header);
      pass.bind_ssbo("native_shadow_records", &*shadow_records);
      pass.push_constant("native_shadow_capture_enabled", &shadow_mode);
      pass.push_constant("native_shadow_capture_capacity", &shadow_capacity);
    }
  }
  if (source_query_view && !forward_raster) {
    pass.bind_texture("source_primitive_tx", &lighting->source_primitive_tx);
  }
  if (node_queries) {
    pass.bind_ssbo("node_query_header", &*node_header);
    pass.bind_ssbo("node_query_records", &*node_records);
    pass.push_constant("node_query_capacity", &node_capacity);
  }
  const float4 position(float3(query.hit.position[0], query.hit.position[1], query.hit.position[2]), 1);
  if (forward_raster) {
    hybrid_raster_context_bind(pass,forward_context,int(material->hybrid_node_semantics));
    pass.push_constant("forward_expected_key",forward_expected_key);
    pass.push_constant("forward_pixel",target_pixel);
  }
  else {
    float3 normal = math::normalize(math::transpose(math::invert(float3x3(binding.object_to_world))) * local_normal);
    const float3 geometric_normal(query.hit.geometric_normal[0], query.hit.geometric_normal[1],
                                   query.hit.geometric_normal[2]);
    const float3 incoming(query.ray.direction[0], query.ray.direction[1], query.ray.direction[2]);
    if (math::dot(incoming, geometric_normal) > 0) { normal = -normal; }
    const float4 shading_normal(normal, 0);
    /* Compensate DRW's per-resource front-face inversion: the synthetic primitive
     * itself is not transformed by the object's matrix. */
    const bool reverse_primitive = (math::dot(incoming, geometric_normal) > 0) !=
                                    resource.has_inverted_handedness();
    const float4 geometric(geometric_normal, reverse_primitive ? 1.0f : 0.0f);
    const float4 barycentrics(weights, 0);
    const int native_kind = query.ray.kind == hybrid::RayKind::Transmission ? 3 : int(query.ray.kind);
    const float4 path(float(native_kind), float(query.path_depth), float(query.hit.distance), query.closure_random);
    pass.push_constant("query_position", position);
    pass.push_constant("query_normal", shading_normal);
    pass.push_constant("query_geometric_normal", geometric);
    pass.push_constant("query_barycentrics", barycentrics);
    pass.push_constant("query_path", path);
    const float4 screen(float2(query.lighting_pixel)+0.5f, float(query.lighting_extent.x), float(query.lighting_extent.y));
    pass.push_constant("query_screen", screen);
    const auto &node_path = query.node_path;
    const int4 node_flags(int(material->hybrid_node_semantics), int(node_path.visibility), int(node_path.flags),
                          node_path.available ? 1 : 0);
    const float4 bounce_data(float(node_path.bounces[0]), float(node_path.bounces[1]),
                            float(node_path.bounces[2]), float(node_path.bounces[3]));
    const float4 bounce_extra(float(node_path.bounces[4]), float(node_path.bounces[5]),
                             float(node_path.bounces[6]), 0.0f);
    pass.push_constant("query_node_flags", node_flags);
    pass.push_constant("query_bounces", bounce_data);
    pass.push_constant("query_bounces_extra", bounce_extra);
  }
  pass.draw(batch, resource);
  if (lighting) {
    lighting->instance->velocity.geometry_steps_fill();
    lighting->instance->end_sync();
    if (source_query_view && !lighting->end_source_sync(scene.instances.size())) {
      response.status = lighting->source_error; return response;
    }
  }
  manager.end_sync();
  if (lighting) {
    /* For this exact graph domain the original forward shader specializes
     * BOTH light_closure_eval_count_reflect/transmit to zero. Its iterator
     * cannot call foreach_visible, hence cannot consume any shadow map.
     * Screen Raycast still consumes the complete original depth/normal/ID
     * prepass, including ALL native CY surface evaluations. Keep probes,
     * sampler advancement, material execution and every query unchanged.
     * Any lit/transparent/Shader-to-RGB graph retains full shadow preparation;
     * this is NOT a material-color fit, disabled node, or light-zero shortcut. */
    const bool unlit_native_source_screen = native_source_forward &&
        GPU_material_flag_get(gpu_material, GPU_MATFLAG_RAYCAST) &&
        GPU_material_flag_get(gpu_material, GPU_MATFLAG_EMISSION) &&
        !GPU_material_flag_get(gpu_material,
            GPU_MATFLAG_DIFFUSE | GPU_MATFLAG_GLOSSY | GPU_MATFLAG_REFRACT |
            GPU_MATFLAG_COAT | GPU_MATFLAG_TRANSLUCENT | GPU_MATFLAG_SUBSURFACE |
            GPU_MATFLAG_SHADER_TO_RGBA | GPU_MATFLAG_AO | GPU_MATFLAG_TRANSPARENT |
            GPU_MATFLAG_HOLDOUT | GPU_MATFLAG_AOV);
    lighting->prepare(view, position.xyz(), query.lighting_sample,
                      !unlit_native_source_screen);
    if (forward_raster && lighting->source_error.empty()) {
      lighting->instance->volume.set_view(view);
      lighting->instance->uniform_data.push_update();
    }
    response.source_shadow_pages=lighting->source_shadow_pages;
    response.probe_publication=lighting->probe_stats;
    response.native_ev_slot_syncs = lighting->instance->hybrid_ev_slot_syncs;
    response.native_cy_slot_exclusions = lighting->instance->hybrid_cy_slot_exclusions;
    response.native_cy_bound_syncs = lighting->instance->hybrid_cy_bound_syncs;
    response.native_slot_filter_active = lighting->instance->hybrid_native_slot_filter;
    if (!lighting->source_error.empty()) { response.status = lighting->source_error; return response; }
    if (source_query_view) {
      if (GPU_texture_format(lighting->instance->render_buffers.object_id_tx) !=
              gpu::TextureFormat::UINT_32 ||
          !lighting->instance->uniform_data.pipeline.hybrid_source_identity) {
        response.status = "SourceViewFullObjectIdentityDomainUnavailable";
        return response;
      }
      response.source_view_ready = true;
      response.source_primitive_bindings = lighting->source_primitive_bindings;
      response.source_index_readbacks = lighting->source_index_readbacks;
      response.source_uuid_keys_validated = lighting->source_uuid_keys_validated;

      response.source_view_resource_id = lighting->source_caller.raw();
      response.source_view_object_id_bits = 32;
      response.source_view_reserved_resources = lighting->source_reserved_resources;
      if (query.source_resource_gap != response.source_view_reserved_resources) {
        response.status = "SourceResourceGapNotApplied"; return response;
      }
      std::set<uint32_t> mapped_indices;
      for (const auto &item : lighting->source_draw_handles.items()) {
        const auto *record_ptr = lighting->source_instance_records.lookup_ptr(item.key);
        if (!record_ptr || !mapped_indices.insert(item.value.index()).second) {
          response.status = "SourceViewFullResourceBindingInvalid"; return response;
        }
        const auto &record = **record_ptr;
        response.source_object_bindings.push_back({record.id, item.value.index(), record.object_uid,
            record.parent_uid, record.persistent_id, record.is_instance});
        response.source_view_max_resource_index = std::max(
            response.source_view_max_resource_index, item.value.index());
      }
      std::sort(response.source_object_bindings.begin(), response.source_object_bindings.end(),
          [](const auto &a, const auto &b) { return a.resource_index < b.resource_index; });
      uint32_t *readback = static_cast<uint32_t *>(GPU_texture_read(
          lighting->instance->render_buffers.object_id_tx, GPU_DATA_UINT, 0));
      if (!readback) { response.status = "SourceViewObjectIdentityReadbackUnavailable"; return response; }
      QueryScopeExit readback_cleanup([&]() { MEM_delete(readback); });
      std::set<uint32_t> observed;
      for (int i=0; i<query.lighting_extent.x * query.lighting_extent.y; i++) {
        if (readback[i] != 0 && !mapped_indices.contains(readback[i])) {
          response.status = "SourceViewForeignGPUObjectIdentity"; return response;
        }
        observed.insert(readback[i]);
      }
      response.source_observed_object_ids.assign(observed.begin(), observed.end());
      if (GPU_texture_format(lighting->source_primitive_tx) != gpu::TextureFormat::UINT_32_32) {
        response.status = "SourceViewPrimitiveIdentityFormatUnavailable"; return response;
      }
      uint32_t *primitive_readback = static_cast<uint32_t *>(GPU_texture_read(
          lighting->source_primitive_tx, GPU_DATA_UINT, 0));
      if (!primitive_readback) { response.status = "SourceViewPrimitiveReadbackUnavailable"; return response; }
      QueryScopeExit primitive_cleanup([&]() { MEM_delete(primitive_readback); });
      const size_t texels = size_t(query.lighting_extent.x) * query.lighting_extent.y;
      lighting->source_gpu_object_ids.assign(readback, readback + texels);
      lighting->source_gpu_primitive_keys.resize(texels);
      std::set<std::array<uint32_t,3>> observed_primitives;
      for (size_t i = 0; i < texels; i++) {
        const uint32_t object = readback[i], slot = primitive_readback[2*i], primitive = primitive_readback[2*i+1];
        lighting->source_gpu_primitive_keys[i] = uint2(slot, primitive);
        if ((object == 0 && (slot || primitive)) ||
            (object && !lighting->source_raster_bindings.contains(std::make_tuple(object,slot,primitive)))) {
          response.status = "SourceViewForeignOrUnsynchronizedGPUPrimitive"; return response;
        }
        observed_primitives.insert({object,slot,primitive});
      }
      response.source_observed_primitive_keys.assign(observed_primitives.begin(),observed_primitives.end());
      response.source_view_primitive_id_bits = 32;
      response.source_view_primitive_readback_texels = texels;
      response.source_view_instances = lighting->source_seen_instances.size();
      response.source_cycles_primitives = lighting->source_cycles_primitives;
      response.source_cycles_shader_evaluations = lighting->source_cycles_shader_evaluations;
      response.source_view_extent = query.lighting_extent; response.source_view_pixel = query.lighting_pixel;
    }
    if (lighting->instance->info_get()[0]) {
      response.status = std::string("EeveeLightingResourceError: ") + lighting->instance->info_get();
      return response;
    }
    GPU_framebuffer_bind(framebuffer);
    GPU_framebuffer_viewport_set(framebuffer, 0, 0, target_extent.x, target_extent.y);
  }
  if (forward_raster) {
    GPU_framebuffer_ensure_config(&framebuffer,{
        GPU_ATTACHMENT_TEXTURE(lighting->instance->render_buffers.depth_tx),
        GPU_ATTACHMENT_TEXTURE(target),GPU_ATTACHMENT_TEXTURE(radiance_target),
        GPU_ATTACHMENT_TEXTURE(native_storage_target),GPU_ATTACHMENT_TEXTURE(forward_identity_target)});
  }
  if (node_queries && lighting) {
    std::string source_error;
    if (!lighting->instance->lights.hybrid_culled_sources(response.native_light_sources,source_error)) {
      response.status = source_error; return response;
    }
  }
  const auto upload_prefix = [&]() {
    for (size_t i=0;i<authorized_prefix.size();i++) { (*node_records)[i]=authorized_prefix[i]; }
    node_records->push_update();
    /* clear_to_zero() clears ONLY the device allocation. A previous read()
     * leaves count/pending in the host mirror; pushing that mirror back would
     * start every replay after its prefix and make resolution nonterminating. */
    *node_header = HybridNodeQueryHeader{};
    node_header->prefix_size = uint(authorized_prefix.size());
    node_header->push_update();
  };
  for (;;) {
    GPU_framebuffer_bind(framebuffer); GPU_framebuffer_viewport_set(framebuffer,0,0,target_extent.x,target_extent.y);
    GPU_scissor_test(source_query_view && !forward_raster);
    if (source_query_view && !forward_raster) { GPU_scissor(target_pixel.x, target_pixel.y, 1, 1); }
    if (lighting) { response.probe_publication.dependent_draw_started = true; }
    manager.submit(pass, view);
    GPU_scissor_test(false);
    if (node_queries) {
      response.node_query_submissions++;
      GPU_memory_barrier(GPU_BARRIER_SHADER_STORAGE | GPU_BARRIER_BUFFER_UPDATE);
      node_header->read();
      if (node_header->replay_mismatch || node_header->prefix_size != authorized_prefix.size()) {
        response.status="EeveeNativeNodePrefixReplayMismatch"; return response;
      }
      const uint count=node_header->count;
      if (count > uint(node_capacity)) {
        if (count > GPU_max_storage_buffer_size()/sizeof(HybridNodeQueryRecord) || count > INT_MAX) {
          response.status="EeveeNativeNodeTapeExceedsDeviceBuffer"; return response;
        }
        node_capacity=int(count); node_records->resize(node_capacity); upload_prefix(); continue;
      }
      if (!node_header->pending) {
        if (count != authorized_prefix.size()) { response.status="EeveeNativeNodePrefixCountMismatch"; return response; }
        response.node_query_prefix_replayed=true;
        response.joint_visibility_replayed=joint;
        break;
      }
      if (count <= authorized_prefix.size()) { response.status="EeveeNativeNodeTapeNoProgress"; return response; }
      node_records->read();
      /* Resolve only the first unknown operation. Its downstream captures used
       * provisional values and are deliberately discarded, not made into gold. */
      const uint index=uint(authorized_prefix.size());
      const HybridNodeQueryRecord original=(*node_records)[index];
      if (original.identity.w!=1 || original.identity.x<1 || original.identity.x>4 || original.result.w!=0.0f) {
        response.status="InvalidEeveeNativeNodeTapeRecord"; return response;
      }
      HybridNodeQueryResponse answer;
      const auto &node_service=*query.node_query_service;
      if (original.identity.x==4) {
        /* Read-only Source observation. No call to node_service.evaluate and no
         * world hit inferred from the original approximate hit_position. */
        if (!source_query_view || !lighting || original.identity.y>=node_items.size() ||
            original.identity.z!=0xffffffffu) {
          response.status="SourceNodeObservationContextInvalid"; return response;
        }
        const auto &item=node_items[original.identity.y];
        if (item.operation!=GPUHybridRaycastOperation::Geometry ||
            original.shadow.evaluation.z!=uint(query.lighting_extent.x) ||
            original.shadow.evaluation.w!=uint(query.lighting_extent.y)) {
          response.status="SourceNodeObservationCompilerOrExtentMismatch"; return response;
        }
        bool finite=true;
        for (int c=0;c<4;c++) {
          finite &= std::isfinite(original.origin[c]) && std::isfinite(original.direction[c]) &&
                    std::isfinite(original.result[c]) && std::isfinite(original.hit_position[c]) &&
                    std::isfinite(original.hit_normal[c]);
        }
        if (!finite || (original.result.x!=0.0f && original.result.x!=1.0f) ||
            (original.result.y!=0.0f && original.result.y!=1.0f) ||
            (original.direction.w!=0.0f && original.direction.w!=1.0f)) {
          response.status="InvalidSourceOriginalNodeObservation"; return response;
        }
        answer.epoch=node_service.epoch; answer.time=node_service.time;
        answer.generation=node_service.generation; answer.query_id=query.hit.query_id;
        answer.caller_instance=query.hit.instance_id; answer.caller_primitive=query.hit.primitive_id;
        answer.caller_material=scene.snapshot.materials[query.hit.material_index].id;
        answer.item=item; answer.record=original; answer.record.result.w=1.0f;
        if (original.result.x==1.0f) {
          const auto &key=original.shadow.identity; const auto &texel=original.shadow.evaluation;
          if (key.w!=1 || !key.x || !key.y || !key.z ||
              texel.x>=texel.z || texel.y>=texel.w) {
            response.status="SourceHitIdentityOrTexelInvalid"; return response;
          }
          const size_t offset=size_t(texel.y)*texel.z+texel.x;
          if (offset>=lighting->source_gpu_object_ids.size() ||
              lighting->source_gpu_object_ids[offset]!=key.x ||
              lighting->source_gpu_primitive_keys[offset]!=uint2(key.y,key.z)) {
            response.status="SourceHitNotSameGPUCoveredTexel"; return response;
          }
          const auto found=lighting->source_raster_bindings.find(std::make_tuple(key.x,key.y,key.z));
          if (found==lighting->source_raster_bindings.end()) {
            response.status="SourceHitPrimitiveUnbound"; return response;
          }
          const auto &target=lighting->source_primitive_bindings[found->second];
          if (original.direction.w==1.0f && key.x!=lighting->source_caller.index()) {
            response.status="SourceLocalHitChangedInstance"; return response;
          }
          if ((original.result.y==1.0f) != (original.direction.w==1.0f ||
              key.x==lighting->source_caller.index())) {
            response.status="SourceHitSelfIdentityMismatch"; return response;
          }
          answer.target_instance=target.instance_id; answer.target_primitive=target.primitive_id;
          answer.target_material=target.material_id; answer.target_backend=target.backend;
        }
        else if (original.result.y!=0.0f || original.shadow.identity!=uint4(0) ||
                 original.shadow.evaluation.x || original.shadow.evaluation.y) {
          response.status="SourceMissCarriesForeignIdentity"; return response;
        }
        answer.status="CompleteOriginalSourceNodeObservation";
      }
      else if (original.identity.x==3) {
        if (!joint || !lighting) { response.status="EeveeNativeNodeShadowDependencyUnavailable"; return response; }
        const auto &record=original.shadow;
        bool finite=true;
        for (int i=0;i<4;i++) { finite &= std::isfinite(record.origin[i]) && std::isfinite(record.direction[i]); }
        if (!finite || !std::isfinite(record.parameters.x) || !std::isfinite(record.parameters.y) ||
            record.parameters.y<0 || record.origin.w!=1.0f || record.direction.w<=0 ||
            !record.identity.z || record.identity.y>=record.identity.z || record.evaluation.x>1 || record.evaluation.w!=3) {
          response.status="InvalidNativeNodeShadowRecord"; return response;
        }
        const auto source=std::find_if(response.native_light_sources.begin(),response.native_light_sources.end(),[&](const auto &item) {
          return item.culled_index==record.identity.x;
        });
        if (source==response.native_light_sources.end() || uint(source->native_data.type)!=record.evaluation.z) {
          response.status="UnboundNativeNodeShadowLight"; return response;
        }
        const auto &rgb=source->native_data.color;
        if (std::max(std::abs(rgb.x),std::max(std::abs(rgb.y),std::abs(rgb.z)))!=record.parameters.y) {
          response.status="NativeNodeShadowSourceRGBMismatch"; return response;
        }
        const auto &service=*query.joint_shadow_service;
        HybridJointShadowRequest request;
        request.shadow_policy = service.shadow_policy;
        request.epoch=service.epoch; request.time=service.time; request.generation=service.generation;
        request.query_id=query.hit.query_id; request.light_sample_id=response.native_shadow_rays.size()+1;
        request.receiver_id=query.hit.instance_id; request.receiver_primitive_id=query.hit.primitive_id;
        request.receiver_material_id=scene.snapshot.materials[query.hit.material_index].id;
        request.native_ray=record; request.native_light=*source; request.path=service.path;
        const auto segment=service.evaluate(request);
        if (segment.status!=hybrid::shadow_policy_sample_status(request.shadow_policy)) { response.status=segment.status; return response; }
        if (!hybrid::shadow_policy_response_valid(request.shadow_policy,segment.shadow_policy,segment.shadow_owner,segment.status)) {
          response.status="NativeNodeShadowPolicyIdentityMismatch"; return response;
        }
        response.shadow_owner=segment.shadow_owner;
        if (segment.epoch!=request.epoch || segment.time!=request.time || segment.generation!=request.generation ||
            segment.query_id!=request.query_id || segment.light_sample_id!=request.light_sample_id ||
            segment.source_id!=source->source.id || segment.receiver_id!=request.receiver_id) {
          response.status="NativeNodeShadowIdentityMismatch"; return response;
        }
        for (int component=0;component<3;component++) { if (!std::isfinite(segment.visibility[component])) { response.status="NonFiniteNativeNodeShadowResponse"; return response; } }
        answer.epoch=request.epoch; answer.time=request.time; answer.generation=request.generation;
        answer.query_id=request.query_id; answer.caller_instance=request.receiver_id;
        answer.caller_primitive=request.receiver_primitive_id; answer.caller_material=request.receiver_material_id;
        answer.record=original; answer.record.result=float4(segment.visibility,1.0f);
        answer.status="CompleteOriginalNativeNodeQuery";
        auto observation=record; observation.joint_visibility=float4(segment.visibility,1.0f);
        response.native_shadow_rays.push_back(observation); response.joint_shadow_segments.push_back(segment);
      }
      else {
        if (original.identity.y>=node_items.size()) { response.status="NativeNodeCompilerIndexUnbound"; return response; }
        const auto &item=node_items[original.identity.y];
        if (uint(item.operation)!=original.identity.x) { response.status="NativeNodeCompilerOperationMismatch"; return response; }
        for (int i=0;i<4;i++) {
          if (!std::isfinite(original.origin[i]) || !std::isfinite(original.direction[i])) {
            response.status="NonFiniteNativeNodeInput"; return response;
          }
        }
        if (original.identity.x==1) {
          if (original.identity.z!=0xffffffffu) { response.status="NativeNodeGeometryParentInvalid"; return response; }
        }
        else {
          const uint parent=original.identity.z;
          if (parent>=authorized_prefix.size() || authorized_prefix[parent].identity.x!=1 ||
              authorized_prefix[parent].identity.y>=node_items.size() ||
              node_items[authorized_prefix[parent].identity.y].compiled_node_identifier!=item.compiled_node_identifier ||
              std::memcmp(&original.origin,&authorized_prefix[parent].origin,sizeof(float4)*2)!=0) {
            std::fprintf(stderr,"BLENDERPP_NODE_PARENT_MISMATCH index=%u parent=%u prefix=%zu count=%u op=%u compiler=%u parentop=%u parentcompiler=%u\n",
                index,parent,authorized_prefix.size(),count,original.identity.x,original.identity.y,
                parent<authorized_prefix.size()?authorized_prefix[parent].identity.x:0u,
                parent<authorized_prefix.size()?authorized_prefix[parent].identity.y:0u);
            response.status="NativeNodeAttributeParentMismatch"; return response;
          }
        }
        HybridNodeQueryRequest request;
        request.epoch=node_service.epoch; request.time=node_service.time; request.generation=node_service.generation;
        request.query_id=query.hit.query_id; request.caller_instance=query.hit.instance_id;
        request.caller_primitive=query.hit.primitive_id; request.caller_material=scene.snapshot.materials[query.hit.material_index].id;
        request.item=item; request.record=original;
        answer=node_service.evaluate(request);
        if (answer.status!="CompleteOriginalNativeNodeQuery") { response.status=answer.status; return response; }
        if (answer.epoch!=request.epoch || answer.time!=request.time || answer.generation!=request.generation ||
            answer.query_id!=request.query_id || answer.caller_instance!=request.caller_instance ||
            answer.caller_primitive!=request.caller_primitive || answer.caller_material!=request.caller_material) {
          response.status="NativeNodeResultIdentityMismatch"; return response;
        }
        if (answer.item.operation != item.operation ||
            answer.item.compiled_node_identifier != item.compiled_node_identifier ||
            answer.item.compiled_node_name != item.compiled_node_name ||
            answer.item.item_identifier != item.item_identifier ||
            answer.item.native_output_type != item.native_output_type ||
            answer.item.attribute_name != item.attribute_name ||
            answer.item.dynamic_attribute_name != item.dynamic_attribute_name) {
          response.status="NativeNodeResultCompilerMetadataMismatch"; return response;
        }
        const bool native_hit = answer.record.result.x == 1.0f;
        if ((answer.record.result.x != 0.0f && !native_hit) ||
            (answer.record.result.y != 0.0f && answer.record.result.y != 1.0f) ||
            (!native_hit && answer.record.result.y != 0.0f) ||
            (answer.record.attribute_value.w != 0.0f && answer.record.attribute_value.w != 1.0f) ||
            (native_hit && (!answer.target_instance || !answer.target_material ||
                (answer.target_backend != 1 && answer.target_backend != 2))) ||
            (!native_hit && (answer.target_instance || answer.target_primitive || answer.target_material ||
                answer.target_backend || answer.record.attribute_value.w != 0.0f))) {
          response.status="NativeNodeResultTargetOrTypeInvalid"; return response;
        }
        if (original.identity.x==2) {
          const auto &geometry=response.node_query_results[original.identity.z];
          if (answer.target_instance!=geometry.target_instance || answer.target_primitive!=geometry.target_primitive ||
              answer.target_material!=geometry.target_material || answer.target_backend!=geometry.target_backend) {
            response.status="NativeNodeAttributeTargetChanged"; return response;
          }
        }
      }
      if (answer.record.result.w!=1.0f || std::memcmp(&answer.record,&original,offsetof(HybridNodeQueryRecord,result))!=0) {
        response.status="NativeNodeResponseChangedOriginalInputs"; return response;
      }
      for (int i=0;i<4;i++) {
        if (!std::isfinite(answer.record.result[i]) || !std::isfinite(answer.record.hit_position[i]) ||
            !std::isfinite(answer.record.hit_normal[i]) || !std::isfinite(answer.record.attribute_value[i])) {
          response.status="NonFiniteNativeNodeAuthorizedResult"; return response;
        }
      }
      authorized_prefix.push_back(answer.record); response.node_query_results.push_back(answer);
      upload_prefix(); continue;
    }
    if (!capture) { break; }
    GPU_memory_barrier(GPU_BARRIER_SHADER_STORAGE | GPU_BARRIER_BUFFER_UPDATE);
    shadow_header->read();
    const uint count = shadow_header->count;
    if (count <= uint(shadow_capacity)) {
      shadow_records->read();
      response.native_shadow_rays.assign(shadow_records->data(), shadow_records->data() + count);
      for (int record_index = 0; record_index < int(response.native_shadow_rays.size()); record_index++) {
        const HybridShadowRayRecord &record = response.native_shadow_rays[record_index];
        bool finite = true;
        for (int i = 0; i < 4; i++) {
          finite &= std::isfinite(record.origin[i]) && std::isfinite(record.direction[i]);
        }
        if (!finite || !std::isfinite(record.parameters.x) || !std::isfinite(record.parameters.y) ||
            record.parameters.y < 0 || record.origin.w != 1.0f || record.direction.w <= 0 ||
            record.identity.z == 0 || record.identity.y >= record.identity.z ||
            record.evaluation.x > 1 || record.evaluation.w != 3)
        {
          response.invalid_shadow_record_index = record_index;
          response.status = "InvalidNativeShadowCaptureRecord"; return response;
        }
      }
      break;
    }
    /* Capacity is backpressure, not a light/ray/nesting limit. Re-run the same
     * original GPU graph, with unchanged view/resources/RNG; no Film is written. */
    if (count > GPU_max_storage_buffer_size() / sizeof(HybridShadowRayRecord) || count > INT_MAX) {
      response.status = "NativeShadowCaptureExceedsDeviceBuffer"; return response;
    }
    shadow_capacity = int(count);
    shadow_records->resize(shadow_capacity);
    shadow_header->clear_to_zero();
    response.shadow_capture_replays++;
  }
  if (capture && !node_queries) {
    std::string source_error;
    if (!lighting->instance->lights.hybrid_culled_sources(response.native_light_sources, source_error)) {
      response.status = source_error; return response;
    }
    for (const auto &record : response.native_shadow_rays) {
      const auto source = std::find_if(response.native_light_sources.begin(), response.native_light_sources.end(),
          [&](const HybridCulledLightSource &item) { return item.culled_index == record.identity.x; });
      if (source == response.native_light_sources.end() || uint(source->native_data.type) != record.evaluation.z) {
        response.status = "UnboundNativeShadowLightSource"; return response;
      }
      const auto &rgb = source->native_data.color;
      const float magnitude = std::max(std::abs(rgb.x), std::max(std::abs(rgb.y), std::abs(rgb.z)));
      if (!std::isfinite(magnitude) || magnitude != record.parameters.y) {
        response.status = "NativeShadowLightSourceRGBMismatch"; return response;
      }
    }
  }
  if (joint && !node_queries) {
    const auto &service = *query.joint_shadow_service;
    for (size_t index = 0; index < response.native_shadow_rays.size(); index++) {
      auto &record = response.native_shadow_rays[index];
      const auto source = std::find_if(response.native_light_sources.begin(), response.native_light_sources.end(),
          [&](const auto &item) { return item.culled_index == record.identity.x; });
      HybridJointShadowRequest request;
      request.shadow_policy = service.shadow_policy;
      request.epoch = service.epoch; request.time = service.time; request.generation = service.generation;
      request.query_id = query.hit.query_id; request.light_sample_id = index + 1;
      request.receiver_id = query.hit.instance_id; request.receiver_primitive_id = query.hit.primitive_id;
      request.receiver_material_id = scene.snapshot.materials[query.hit.material_index].id;
      request.native_ray = record; request.native_light = *source; request.path = service.path;
      const HybridJointShadowResponse result = service.evaluate(request);
      if (result.status != hybrid::shadow_policy_sample_status(request.shadow_policy)) { response.status = result.status; return response; }
      if (!hybrid::shadow_policy_response_valid(request.shadow_policy,result.shadow_policy,result.shadow_owner,result.status)) {
        response.status="JointShadowPolicyIdentityMismatch"; return response;
      }
      response.shadow_owner=result.shadow_owner;
      if (result.epoch != request.epoch || result.time != request.time ||
          result.generation != request.generation || result.query_id != request.query_id ||
          result.light_sample_id != request.light_sample_id || result.source_id != source->source.id ||
          result.receiver_id != request.receiver_id) {
        response.status = "JointShadowResultIdentityMismatch"; return response;
      }
      for (int component = 0; component < 3; component++) {
        if (!std::isfinite(result.visibility[component])) { response.status = "NonFiniteJointShadowVisibility"; return response; }
      }
      record.joint_visibility = float4(result.visibility, 1.0f);
      (*shadow_records)[index] = record;
      response.joint_shadow_segments.push_back(result);
    }
    shadow_records->push_update();
    shadow_header->clear_to_zero();
    shadow_mode = 2;
    /* Nested local EV caster evaluations restore the framebuffer, but also
     * change its viewport. Explicitly restore this owned point-query target. */
    GPU_framebuffer_bind(framebuffer);
    GPU_framebuffer_viewport_set(framebuffer, 0, 0, target_extent.x, target_extent.y);
    if (lighting) { response.probe_publication.dependent_draw_started = true; }
    manager.submit(pass, view);
    GPU_memory_barrier(GPU_BARRIER_SHADER_STORAGE | GPU_BARRIER_BUFFER_UPDATE);
    shadow_header->read();
    if (shadow_header->replay_mismatch != 0 || shadow_header->count != response.native_shadow_rays.size()) {
      response.status = "NativeJointShadowReplayMismatch"; return response;
    }
    response.joint_visibility_replayed = true;
  }
  if (forward_raster) {
    GPU_memory_barrier(GPU_BARRIER_TEXTURE_FETCH | GPU_BARRIER_SHADER_IMAGE_ACCESS);
    /* The deprecated framebuffer reader only converts RED/UINT to an
     * integer GL format; RGBA/UINT would issue GL_INVALID_OPERATION. Read the
     * actual UINT32x4 texture using its native format, never via float or a
     * reduced identity key. Full storage/extent/pixel checks precede access. */
    const size_t identity_bytes=size_t(target_extent.x)*target_extent.y*4*sizeof(uint32_t);
    if (GPU_texture_format(forward_identity_target)!=gpu::TextureFormat::UINT_32_32_32_32 ||
        GPU_texture_read_size_get(forward_identity_target,GPU_DATA_UINT,0)<identity_bytes) {
      response.status="NativeForwardViewIdentityStorageMismatch"; return response;
    }
    auto *identity=static_cast<uint32_t *>(GPU_texture_read(forward_identity_target,GPU_DATA_UINT,0));
    if (!identity) { response.status="NativeForwardViewIdentityReadbackUnavailable"; return response; }
    QueryScopeExit identity_cleanup([&]() { MEM_delete(identity); });
    const size_t offset=(size_t(target_pixel.y)*target_extent.x+target_pixel.x)*4;
    const uint4 actual_key(identity[offset],identity[offset+1],identity[offset+2],identity[offset+3]);
    GPU_framebuffer_bind(framebuffer);
    response.native_forward_view_key=actual_key;
    if (actual_key!=uint4(forward_expected_key)) {
      float depth=0.0f;
      GPU_framebuffer_read_depth(framebuffer,target_pixel.x,target_pixel.y,1,1,GPU_DATA_FLOAT,&depth);
      std::ostringstream diagnostic;
      diagnostic << "NativeForwardViewActualCoveredPrimitiveMismatch:actual="
          << actual_key.x << "," << actual_key.y << "," << actual_key.z << "," << actual_key.w
          << ":expected=" << forward_expected_key.x << "," << forward_expected_key.y << ","
          << forward_expected_key.z << "," << forward_expected_key.w << ":depth="
          << std::setprecision(9) << depth;
      response.status=diagnostic.str(); return response;
    }
    response.native_forward_view_evaluated=true;
  }
  float pixel[4];
  GPU_framebuffer_read_color(framebuffer, target_pixel.x, target_pixel.y, 1, 1, 4, 0, GPU_DATA_FLOAT, pixel);
  for (const float value : pixel) {
    if (!std::isfinite(value)) { response.status = "NonFiniteEeveeResponse"; return response; }
  }
  float radiance_pixel[4];
  GPU_framebuffer_read_color(framebuffer, target_pixel.x, target_pixel.y, 1, 1, 4, 1, GPU_DATA_FLOAT, radiance_pixel);
  for (float value : radiance_pixel) {
    if (!std::isfinite(value)) { response.status = "NonFiniteEeveeRadiance"; return response; }
  }
  if (native_storage_target) {
    for (int i = 0; i < 3; i++) {
      response.native_forward_storage_range_exceeded |= std::abs(radiance_pixel[i]) > 65504.0f;
    }
    float stored_pixel[4];
    GPU_framebuffer_read_color(framebuffer, target_pixel.x, target_pixel.y, 1, 1, 4, 2, GPU_DATA_FLOAT, stored_pixel);
    response.native_forward_storage_finite = true;
    for (float value : stored_pixel) {
      response.native_forward_storage_finite &= std::isfinite(value);
    }
    /* The diagnostic original FP16 attachment must not cap valid FP32 HDR
     * transport. Report the original storage overflow separately, never output
     * an invalid JSON number or turn a correct raw result into adapter failure. */
    if (response.native_forward_storage_finite) {
      response.native_forward_storage_radiance = float3(stored_pixel[0], stored_pixel[1], stored_pixel[2]);
    }
  }
  response.radiance = float3(radiance_pixel[0], radiance_pixel[1], radiance_pixel[2]);
  response.transmittance = float3(pixel[0], pixel[1], pixel[2]);
  response.coverage = pixel[3];
  response.status = "EvaluatedEeveeGPU";
  return response;
}
HybridSurfaceResponse hybrid_surface_query_scheduled(
    const render::hybrid::SceneSyncResult &scene,
    const HybridSurfaceQuery &query,
    render::hybrid::ReferenceScheduler &scheduler,
    uint64_t generation,
    const render::hybrid::PathContinuation &path)
{
  namespace hybrid = render::hybrid;
  const hybrid::Capability caps[] = {
      {hybrid::Backend::Eevee, query.ray.kind, query.domain}};
  const hybrid::EvaluationRequest request = hybrid::request_evaluation(
      scene.snapshot, query.ray, query.hit, query.domain, caps, query.shadow_policy);
  HybridSurfaceResponse response;
  response.shadow_policy = query.shadow_policy;
  if (query.hit.material_index < scene.snapshot.materials.size() &&
      scene.snapshot.materials[query.hit.material_index].backend != hybrid::Backend::Eevee)
  { response.status = "NotEeveeMaterial"; return response; }
  if (request.status != hybrid::Status::Ready) { response.status = hybrid::status_name(request.status); return response; }
  const hybrid::SuspendedTask saved{request, path};
  const auto receipt = scheduler.submit_batch(generation, {&saved, 1});
  if (receipt.status != hybrid::BatchStatus::Accepted) { response.status = "HybridBatchSubmissionRejected"; return response; }
  hybrid::TaskToken token;
  const auto dispatch = scheduler.dispatch_batch(receipt.batch, [&](const hybrid::DispatchTask &task) {
    token = task.token;
    /* The mutex and all Cycles scene/Film locks are absent during real GPU work. */
    HybridSurfaceQuery authoritative = query;
    if (path.node_path.available) { authoritative.node_path = path.node_path; }
    response = hybrid_surface_query(scene, authoritative);
    hybrid::AdapterResult result{task.token, task.saved.request,
        response.status == "EvaluatedEeveeGPU",
        {response.transmittance.x, response.transmittance.y, response.transmittance.z},
        response.coverage, response.status};
    result.radiance = {response.radiance.x, response.radiance.y, response.radiance.z};
    if (query.domain == hybrid::Domain::ShadedRadiance) {
      result.semantic = query.native_eevee_lighting ? hybrid::ResultSemantic::EeveeLitRadiance : hybrid::ResultSemantic::LocalEmissionRadiance;
      result.owner = response.native_subsurface_neighbourhood ? hybrid::ContributionOwner::EeveeDeferredSubsurface :
          query.native_eevee_lighting ? hybrid::ContributionOwner::EeveeForwardLighting : hybrid::ContributionOwner::EeveeSurfaceEmission;
    }
    scheduler.complete(result);
  });
  hybrid::ResumeTask resumed;
  const auto consumed = scheduler.consume(token, resumed);
  if (dispatch != hybrid::BatchStatus::Accepted ||
      (consumed != hybrid::BatchStatus::Accepted && consumed != hybrid::BatchStatus::AdapterFailure) ||
      resumed.saved.path != path || scheduler.release_batch(receipt.batch) != hybrid::BatchStatus::Accepted)
  {
    scheduler.cancel_generation(generation);
    scheduler.release_batch(receipt.batch);
    response.status = "HybridBatchLifecycleFailure";
    return response;
  }
  if (consumed == hybrid::BatchStatus::AdapterFailure) { response.status = resumed.result.diagnostic; }
  response.task_token = token;
  return response;
}
/* Controlled point diagnostic only. The original GPU Film performs its own
 * YCoCg/luma/history/FP16 storage. CPU arithmetic and fitted rounding are not
 * substitutes for it. No diagnostic result is used by a transport path. */
static std::string hybrid_point_film_diagnostic(
    Depsgraph *depsgraph,
    Span<HybridSurfaceQuery> queries,
    Span<HybridSurfaceResponse> responses,
    float4 &rgba)
{
  namespace hybrid = render::hybrid;
  if (queries.is_empty() || queries.size() != responses.size()) {
    return "InvalidNativeFilmDiagnosticBatch";
  }
  const HybridSurfaceQuery &first = queries.first();
  Scene *scene = DEG_get_evaluated_scene(depsgraph);
  /* A point is not a spatial filter/neighborhood or a time/lens domain. */
  if (scene->r.gauss != 0 || (scene->r.mode & R_MBLUR)) {
    return "NativeFilmDiagnosticRequiresUnfilteredStaticPoint";
  }
  for (int i = 0; i < queries.size(); i++) {
    const auto &q = queries[i];
    const auto &r = responses[i];
    if (!q.native_eevee_lighting || q.domain != hybrid::Domain::ShadedRadiance ||
        q.ray.kind != hybrid::RayKind::Camera || q.path_depth != 0 ||
        q.lighting_sample != uint32_t(i) ||
        q.ray.epoch != first.ray.epoch || q.ray.time != first.ray.time ||
        q.ray.origin != first.ray.origin || q.ray.direction != first.ray.direction ||
        q.hit.instance_id != first.hit.instance_id || q.hit.primitive_id != first.hit.primitive_id ||
        q.hit.position != first.hit.position || q.hit.material_index != first.hit.material_index ||
        q.lighting_extent != first.lighting_extent || q.lighting_pixel != first.lighting_pixel ||
        q.lighting_pixel_spread != first.lighting_pixel_spread ||
        r.status != "EvaluatedEeveeGPU" || !r.native_forward_storage_finite ||
        r.native_forward_storage_range_exceeded ||
        r.transmittance != float3(0) || r.coverage != 1.0f)
    {
      return "InvalidNativeFilmDiagnosticBatch";
    }
  }
  draw::View view("Alloy native point Film diagnostic");
  view.sync(float4x4::identity(), math::projection::perspective(-.1f, .1f, -.1f, .1f, .1f, 1000.0f));
  view.visibility_test(false);
  HybridLightingResources resources(depsgraph, view, first.lighting_extent, first.lighting_pixel);
  Instance &inst = *resources.instance;
  if (queries.size() != inst.sampling.sample_count()) {
    return "NativeFilmDiagnosticRequiresCompleteOriginalSampleSequence";
  }
  if (!inst.is_loaded(inst.needed_shaders)) { return "NativeFilmDiagnosticShaderUnavailable"; }
  inst.manager->begin_sync();
  inst.begin_sync();
  inst.velocity.geometry_steps_fill();
  inst.end_sync();
  inst.manager->end_sync();
  if (inst.info_get()[0]) { return std::string("NativeFilmDiagnosticResourceError: ") + inst.info_get(); }
  inst.render_buffers.acquire(first.lighting_extent);
  resources.acquired_buffers = true;
  /* Only Combined is consumed. Unqueried texels have no semantic claim. */
  const float4 clear(0.0f);
  GPU_texture_clear(inst.render_buffers.combined_tx, GPU_DATA_FLOAT, &clear);
  for (int i = 0; i < queries.size(); i++) {
    inst.sampling.step();
    inst.film.update_sample_table();
    inst.uniform_data.push_update();
    /* Values were read from the actual native GPU attachment and remain exact
     * binary16 on re-upload; this is not FP32 transport quantization. */
    const float4 source(responses[i].native_forward_storage_radiance, 0.0f);
    GPU_texture_update_sub(inst.render_buffers.combined_tx, GPU_DATA_FLOAT, &source,
                           first.lighting_pixel.x, first.lighting_pixel.y, 0, 1, 1, 1);
    GPU_memory_barrier(GPU_BARRIER_TEXTURE_UPDATE | GPU_BARRIER_TEXTURE_FETCH);
    inst.film.accumulate(view, inst.render_buffers.combined_tx);
  }
  GPU_memory_barrier(GPU_BARRIER_TEXTURE_FETCH | GPU_BARRIER_SHADER_IMAGE_ACCESS);
  draw::Framebuffer readback("Alloy native point Film diagnostic readback");
  readback.ensure(GPU_ATTACHMENT_NONE,
                 GPU_ATTACHMENT_TEXTURE(inst.film.get_pass_texture(EEVEE_RENDER_PASS_COMBINED, 0)));
  gpu::FrameBuffer *previous_fb = GPU_framebuffer_active_get();
  GPU_framebuffer_bind(readback);
  GPU_framebuffer_read_color(readback, first.lighting_pixel.x, first.lighting_pixel.y,
                             1, 1, 4, 0, GPU_DATA_FLOAT, &rgba);
  if (previous_fb) { GPU_framebuffer_bind(previous_fb); }
  else { GPU_framebuffer_restore(); }
  for (int i = 0; i < 4; i++) {
    if (!std::isfinite(rgba[i])) { return "NonFiniteNativeFilmDiagnostic"; }
  }
  return "EvaluatedOriginalEeveeGPUFilmDiagnostic";
}
}  // namespace blender::eevee

namespace blender::render::hybrid {
namespace json = io::serialize;
static bool read_vector(const json::DictionaryValue &dict, StringRef key, Vec3 &vector)
{
  const auto *array = dict.lookup_array(key);
  if (!array || array->elements().size() != 3) { return false; }
  for (int i = 0; i < 3; i++) {
    const json::Value &value = *array->elements()[i];
    if (const auto *number = value.as_double_value()) { vector[i] = number->value(); }
    else if (const auto *number = value.as_int_value()) { vector[i] = number->value(); }
    else { return false; }
    if (!std::isfinite(vector[i])) { return false; }
  }
  return true;
}
static bool read_node_path(const json::DictionaryValue &dict, NodePathContext &context)
{
  const auto available = dict.lookup_bool("node_context");
  if (!dict.lookup("node_context")) { return true; }
  if (!available.has_value()) { return false; }
  context.available = *available;
  if (!context.available) { return true; }
  const auto visibility = dict.lookup_int("node_visibility");
  const auto flags = dict.lookup_int("node_flags");
  const auto *depths = dict.lookup_array("node_bounces");
  if (!visibility || !flags || *visibility <= 0 || *visibility > 63 || *flags < 0 || *flags > 15 ||
      !depths || depths->elements().size() != context.bounces.size()) { return false; }
  context.visibility = uint32_t(*visibility); context.flags = uint32_t(*flags);
  for (int i = 0; i < int(context.bounces.size()); i++) {
    const auto *number = depths->elements()[i]->as_int_value();
    if (!number || number->value() < 0 || number->value() > 16777216) { return false; }
    context.bounces[i] = uint32_t(number->value());
  }
  return node_path_context_valid(context);
}
static bool read_scalar(const json::DictionaryValue &dict, StringRef key, double fallback, double &number)
{
  const auto *item = dict.lookup(key);
  if (!item) { number = fallback; return true; }
  if (const auto *value = (*item)->as_double_value()) { number = value->value(); }
  else if (const auto *value = (*item)->as_int_value()) { number = value->value(); }
  else { return false; }
  return std::isfinite(number);
}
static bool read_boolean(const json::DictionaryValue &dict, StringRef key, bool fallback, bool &value)
{
  if (!dict.lookup(key)) { value = fallback; return true; }
  const std::optional<bool> parsed = dict.lookup_bool(key);
  if (!parsed.has_value()) { return false; }
  value = *parsed; return true;
}
static bool read_integer(const json::DictionaryValue &dict, StringRef key, int fallback, int &value)
{
  double number;
  if (!read_scalar(dict, key, fallback, number) || std::trunc(number) != number ||
      number < INT_MIN || number > INT_MAX) { return false; }
  value = int(number); return true;
}
std::string debug_depsgraph_eevee_queries(Depsgraph *depsgraph, const char *queries_json)
{
  json::DictionaryValue root;
  root.append_str("scope", "Native EV GPU surface-response subcheck; not hybrid Beauty or P1 completion");
  auto errors = root.append_array("errors");
  auto outputs = root.append_array("results");
  std::istringstream input(queries_json);
  json::JsonFormatter formatter;
  const auto parsed = formatter.deserialize(input);
  const auto *dict = parsed ? parsed->as_dictionary_value() : nullptr;
  const auto *requests = dict ? dict->lookup_array("rays") : nullptr;
  bool film_diagnostic = false;
  const bool valid_film_option = !dict || read_boolean(*dict, "native_film_diagnostic", false, film_diagnostic);
  const SceneSyncResult scene = sync_depsgraph(depsgraph);
  root.append_str("epoch", std::to_string(scene.snapshot.epoch));
  root.append_double("time", scene.snapshot.time);
  root.append_str("mode", scene.render_evaluation ? "RENDER" : "VIEWPORT");
  if (!scene.ok()) { for (const auto &e : scene.errors) { errors->append_str(e); } }
  else if (!valid_film_option) { errors->append_str("InvalidNativeFilmDiagnosticOption"); }
  else if (!requests || requests->elements().is_empty() || requests->elements().size() > 4096) {
    errors->append_str("InvalidQueryBatch: provide 1..4096 rays; larger work must be explicitly batched");
  }
  else {
    eevee::HybridQueryContext context(depsgraph);
    if (!context.ready()) { errors->append_str("MissingOrNestedGPUQueryContext"); }
    else {
      root.append_str("gpu_renderer", GPU_platform_renderer());
      root.append_int("graphics_backend", int(GPU_backend_get_type()));
      ReferenceScheduler scheduler(4096);
      const uint64_t generation = scheduler.begin_generation(scene.snapshot.epoch, scene.snapshot.time);
      root.append_int("batch_abi_version", HYBRID_BATCH_ABI_VERSION);
      root.append_str("scheduler_session", std::to_string(scheduler.session_id()));
      root.append_str("scheduler_generation", std::to_string(generation));
      Vector<eevee::HybridSurfaceQuery> film_queries;
      Vector<eevee::HybridSurfaceResponse> film_responses;
      for (int index = 0; index < requests->elements().size(); index++) {
        auto out = outputs->append_dict();
        out->append_int("query_id", index + 1);
        const auto *r = requests->elements()[index]->as_dictionary_value();
        RayQuery ray = {scene.snapshot.epoch, scene.snapshot.time, RayKind::Shadow, Backend::Cycles, {}, {}, 0, 1000, uint64_t(index + 1)};
        int kind = -1, receiver = 0, depth = -1, lighting_owner = 0, lighting_sample = 0, domain = 2;
        double pixel_spread = 0;
        bool capture_shadows = false;
        int shadow_capacity = 16;
        int lighting_width = 1, lighting_height = 1, lighting_x = 0, lighting_y = 0;
        if (!r || !read_integer(*r, "kind", 1, kind) ||
            !read_integer(*r, "receiver", 2, receiver) ||
            !read_integer(*r, "depth", 0, depth) ||
            !read_integer(*r, "lighting_owner", 0, lighting_owner) ||
            !read_integer(*r, "lighting_sample", 0, lighting_sample) ||
            !read_integer(*r, "domain", 2, domain) ||
            !read_scalar(*r, "lighting_pixel_spread", 0, pixel_spread) ||
            !read_integer(*r, "lighting_width", 1, lighting_width) ||
            !read_integer(*r, "lighting_height", 1, lighting_height) ||
            !read_integer(*r, "lighting_pixel_x", 0, lighting_x) ||
            !read_integer(*r, "lighting_pixel_y", 0, lighting_y) ||
            !read_boolean(*r, "lighting_shadow_capture", false, capture_shadows) ||
            !read_integer(*r, "lighting_shadow_capacity", 16, shadow_capacity) || shadow_capacity < 0 ||
            (lighting_owner != 0 && lighting_owner != 1) || lighting_sample < 0 ||
            (domain != 1 && domain != 2) ||
            kind < 0 || kind > 5 || (receiver != 1 && receiver != 2) || depth < 0 ||
            !read_vector(*r, "origin", ray.origin) || !read_vector(*r, "direction", ray.direction))
        { out->append_str("status", "InvalidQueryInput"); continue; }
        ray.kind = RayKind(kind); ray.receiver = Backend(receiver);
        if (!read_scalar(*r, "t_min", 0, ray.t_min) ||
            !read_scalar(*r, "t_max", 1000, ray.t_max) ||
            !read_scalar(*r, "time", scene.snapshot.time, ray.time))
        { out->append_str("status", "InvalidQueryInput"); continue; }
        const Hit hit = intersect(scene.snapshot, ray);
        if (hit.status != Status::Ready) { out->append_str("status", status_name(hit.status)); continue; }
        const auto &material = scene.snapshot.materials[hit.material_index];
        out->append_str("material_id", std::to_string(material.id));
        out->append_int("backend", int(material.backend));
        out->append_int("output_identifier", material.output.identifier);
        out->append_str("instance_id", std::to_string(hit.instance_id));
        out->append_double("distance", hit.distance);
        PathContinuation path;
        path.path_id = ray.query_id; path.bounces[0] = depth;
        if (!read_node_path(*r, path.node_path) ||
            (path.node_path.available && path.node_path.bounces[0] != uint32_t(depth))) {
          out->append_str("status", "InvalidQueryNodePathContext"); continue;
        }
        if (path.node_path.available) {
          std::copy_n(path.node_path.bounces.begin(), path.bounces.size(), path.bounces.begin());
        }
        eevee::HybridSurfaceQuery surface_query{ray, hit, depth};
        surface_query.node_path = path.node_path;
        surface_query.domain = Domain(domain);
        surface_query.native_eevee_lighting = lighting_owner == 1;
        surface_query.lighting_sample = uint32_t(lighting_sample);
        surface_query.lighting_pixel_spread = float(pixel_spread);
        surface_query.lighting_extent = int2(lighting_width, lighting_height);
        surface_query.lighting_pixel = int2(lighting_x, lighting_y);
        surface_query.capture_native_shadows = capture_shadows;
        surface_query.shadow_capture_capacity = uint32_t(shadow_capacity);
        const auto result = eevee::hybrid_surface_query_scheduled(scene, surface_query, scheduler, generation, path);
        if (film_diagnostic) {
          film_queries.append(surface_query);
          film_responses.append(result);
        }
        out->append_str("status", result.status);
        if (result.node_semantics >= 0) { out->append_int("node_semantics", result.node_semantics); }
        if (result.node_path.available) {
          out->append_int("node_visibility", result.node_path.visibility);
          out->append_int("node_flags", result.node_path.flags);
          auto counts = out->append_array("node_bounces");
          for (uint32_t count : result.node_path.bounces) { counts->append_int(count); }
        }
        if (result.task_token.batch) { out->append_str("scheduler_batch", std::to_string(result.task_token.batch)); }
        if (result.invalid_shadow_record_index >= 0) {
          /* Preserve raw invalid observations as integer IEEE754 bits. Never
           * serialize NaN/Inf numbers, invent a valid ray or hide the failure. */
          auto diagnostic = out->append_dict("invalid_native_shadow_record");
          diagnostic->append_int("index", result.invalid_shadow_record_index);
          diagnostic->append_int("record_count", result.native_shadow_rays.size());
          diagnostic->append_int("replays", result.shadow_capture_replays);
          const auto &record = result.native_shadow_rays[result.invalid_shadow_record_index];
          auto origin = diagnostic->append_array("origin_binary32_bits");
          auto direction = diagnostic->append_array("direction_binary32_bits");
          auto parameters = diagnostic->append_array("parameters_binary32_bits");
          auto shading_position = diagnostic->append_array("shading_position_binary32_bits");
          auto geometric_normal = diagnostic->append_array("geometric_normal_binary32_bits");
          auto shading_normal = diagnostic->append_array("shading_normal_binary32_bits");
          auto identity = diagnostic->append_array("identity");
          auto evaluation = diagnostic->append_array("evaluation");
          for (int i = 0; i < 4; i++) {
            origin->append_int(int64_t(std::bit_cast<uint32_t>(record.origin[i])));
            direction->append_int(int64_t(std::bit_cast<uint32_t>(record.direction[i])));
            parameters->append_int(int64_t(std::bit_cast<uint32_t>(record.parameters[i])));
            shading_position->append_int(int64_t(std::bit_cast<uint32_t>(record.shading_position[i])));
            geometric_normal->append_int(int64_t(std::bit_cast<uint32_t>(record.geometric_normal[i])));
            shading_normal->append_int(int64_t(std::bit_cast<uint32_t>(record.shading_normal[i])));
            identity->append_int(int64_t(record.identity[i]));
            evaluation->append_int(int64_t(record.evaluation[i]));
          }
        }
        if (result.status == "EvaluatedEeveeGPU") {
          auto rgb = out->append_array("transmittance");
          for (int i = 0; i < 3; i++) { rgb->append_double(result.transmittance[i]); }
          out->append_double("coverage", result.coverage);
          auto radiance = out->append_array("radiance");
          for (int i = 0; i < 3; i++) { radiance->append_double(result.radiance[i]); }
          if (lighting_owner == 1) {
            out->append_str("native_forward_storage_status", !result.native_forward_storage_finite ? "OriginalFP16AttachmentOverflow" :
                result.native_forward_storage_range_exceeded ? "OriginalFP16AttachmentRangeExceeded" : "FiniteOriginalAttachment");
            out->append_bool("native_forward_storage_input_in_range", !result.native_forward_storage_range_exceeded);
            if (result.native_forward_storage_finite) {
              auto stored = out->append_array("native_forward_storage_radiance");
              for (int i = 0; i < 3; i++) { stored->append_double(result.native_forward_storage_radiance[i]); }
            }
            out->append_str("native_forward_storage_format", "RenderBuffers::color_format=SFLOAT_16_16_16_16");
          }
          if (capture_shadows) {
            out->append_str("native_shadow_capture_status", "CompleteOriginalEeveeShadowSampleObservation");
            out->append_str("native_shadow_capture_semantic", "ORIGINAL_GPU_SHADOW_RAYS_NOT_MIXED_VISIBILITY");
            out->append_int("native_shadow_capture_replays", result.shadow_capture_replays);
            out->append_int("native_shadow_requested_capacity", shadow_capacity);
            out->append_str("native_light_source_status", "ResolvedOriginalGPUSelectSortFullIdentity");
            out->append_str("native_shadow_receiver_instance_id", std::to_string(hit.instance_id));
            out->append_str("native_shadow_receiver_material_id", std::to_string(material.id));
            auto light_sources = out->append_array("native_light_sources");
            for (const auto &binding : result.native_light_sources) {
              const auto &source = binding.source;
              const auto &light = binding.native_data;
              auto item = light_sources->append_dict();
              const char *kind = source.kind == eevee::HybridLightSourceKind::Object ? "OBJECT" :
                  source.kind == eevee::HybridLightSourceKind::WorldCombined ? "WORLD_COMBINED" :
                  source.kind == eevee::HybridLightSourceKind::WorldDiffuse ? "WORLD_DIFFUSE" : "WORLD_GLOSSY";
              item->append_str("source_kind", kind);
              item->append_str("source_id", std::to_string(source.id));
              item->append_str("object_id", std::to_string(source.object_uid));
              item->append_str("light_data_id", std::to_string(source.light_uid));
              item->append_str("parent_id", std::to_string(source.parent_uid));
              item->append_str("world_id", std::to_string(source.world_uid));
              item->append_str("object_name", source.object_name);
              item->append_bool("is_instance", source.is_instance);
              auto persistent_id = item->append_array("persistent_id");
              for (int pid : source.persistent_id) { persistent_id->append_int(pid); }
              item->append_int("native_input_light_index", binding.input_index);
              item->append_int("native_culled_light_index", binding.culled_index);
              item->append_int("native_select_index", binding.select_index);
              item->append_double("native_sort_distance", binding.native_sort_distance);
              item->append_int("native_light_type", int(light.type));
              const uint64_t light_set = uint64_t(light.light_set_membership.x) | (uint64_t(light.light_set_membership.y) << 32);
              const uint64_t shadow_set = uint64_t(light.shadow_set_membership.x) | (uint64_t(light.shadow_set_membership.y) << 32);
              item->append_str("native_light_link_membership", std::to_string(light_set));
              item->append_str("native_shadow_link_membership", std::to_string(shadow_set));
              item->append_bool("native_shadow_enabled", light.tilemap_index != LIGHT_NO_SHADOW);
              item->append_bool(
                  "native_shadow_jitter", (light.flags & eevee::LIGHT_USE_SHADOW_JITTER) != 0);
              item->append_double("native_shadow_filter_radius", light.filter_radius);
              auto color = item->append_array("native_color");
              color->append_double(light.color.x); color->append_double(light.color.y); color->append_double(light.color.z);
              auto power = item->append_array("native_power");
              for (int i = 0; i < 4; i++) {
                const float base_power = i == eevee::LIGHT_VOLUME ? light.point_power :
                                                                    light.shape_power;
                power->append_double(base_power * light.power_factor[i]);
              }
              auto matrix = item->append_array("source_object_to_world");
              for (int col = 0; col < 4; col++) {
                for (int row = 0; row < 4; row++) { matrix->append_double(source.object_to_world[col][row]); }
              }
              if (eevee::is_area_light(light.type)) {
                auto shape = item->append_array("native_area_half_size");
                shape->append_double(light.area().size.x); shape->append_double(light.area().size.y);
                item->append_double("native_area_shadow_scale", light.area().shadow_scale);
              }
            }
            auto records = out->append_array("native_shadow_rays");
            for (const auto &record : result.native_shadow_rays) {
              auto item = records->append_dict();
              auto origin = item->append_array("origin");
              auto direction = item->append_array("direction");
              for (int i = 0; i < 3; i++) {
                origin->append_double(record.origin[i]); direction->append_double(record.direction[i]);
              }
              item->append_double("length", record.direction.w);
              item->append_double("native_clip_near", record.parameters.x);
              item->append_double("native_light_color_magnitude", record.parameters.y);
              item->append_int("native_culled_light_index", record.identity.x);
              const auto source = std::find_if(result.native_light_sources.begin(), result.native_light_sources.end(),
                  [&](const auto &binding) { return binding.culled_index == record.identity.x; });
              item->append_str("light_source_id", std::to_string(source->source.id));
              item->append_int("native_ray_index", record.identity.y);
              item->append_int("native_ray_count", record.identity.z);
              item->append_int("native_step_count", record.identity.w);
              item->append_bool("original_map_hit", record.evaluation.x != 0);
              item->append_int("domain_flags", record.evaluation.y);
              item->append_int("native_light_type", record.evaluation.z);
              item->append_int("record_abi", record.evaluation.w);
            }
          }
          out->append_int("lighting_owner", lighting_owner);
          out->append_int("lighting_sample", lighting_sample);
          out->append_int("lighting_width", lighting_width);
          out->append_int("lighting_height", lighting_height);
          out->append_int("lighting_pixel_x", lighting_x);
          out->append_int("lighting_pixel_y", lighting_y);
          out->append_str("actual_executor", lighting_owner == 1 ? "EEVEE_GPU_NATIVE_FORWARD_LIGHTING" : "EEVEE_GPU_NODE_GRAPH");
        }
      }
      if (film_diagnostic) {
        auto film = root.append_dict("native_film_diagnostic");
        float4 rgba;
        const std::string status = film_queries.size() == requests->elements().size() ?
            eevee::hybrid_point_film_diagnostic(depsgraph, film_queries, film_responses, rgba) :
            "InvalidNativeFilmDiagnosticBatch";
        film->append_str("status", status);
        film->append_str("semantic", "DIAGNOSTIC_ORIGINAL_GPU_FILM_NOT_TRANSPORT");
        film->append_int("sample_count", film_queries.size());
        if (status == "EvaluatedOriginalEeveeGPUFilmDiagnostic") {
          auto result = film->append_array("rgba");
          for (int i = 0; i < 4; i++) { result->append_double(rgba[i]); }
        }
      }
    }
  }
  root.append_bool("ok", errors->elements().is_empty());
  std::ostringstream output; formatter.serialize(output, root);
  return output.str();
}
}  // namespace blender::render::hybrid
