/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#include "alloy_audio.hh"

#include <algorithm>
#include <array>
#include <atomic>
#include <cmath>
#include <condition_variable>
#include <cstdlib>
#include <map>
#include <mutex>
#include <optional>
#include <thread>
#include <utility>
#include <vector>

#include <Exception.h>
#include <fx/EffectReader.h>
#include <phonon.h>

#include "BLI_math_matrix.hh"
#include "BLI_math_rotation.h"

#include "BKE_idprop.hh"
#include "BKE_mesh_runtime.hh"
#include "BKE_object.hh"
#include "BKE_scene_runtime.hh"

#include "DNA_mesh_types.h"
#include "DNA_object_types.h"
#include "DNA_scene_types.h"
#include "DNA_speaker_types.h"

#include "DEG_depsgraph_query.hh"

#include "CLG_log.h"
#include "bpp_rust.h"

namespace blender::bke {
namespace {

static_assert(STEAMAUDIO_VERSION_MAJOR == 4 && STEAMAUDIO_VERSION_MINOR == 8 &&
              STEAMAUDIO_VERSION_PATCH == 1 && IPL_NUM_BANDS == 3);
CLG_LogRef LOG = {"alloy.audio"};
constexpr int sample_rate = 48000;
constexpr int block_size = 128;
constexpr size_t max_sources = 8;
constexpr int max_vertices = 32768;
constexpr int max_triangles = 16384;
using Taps = std::array<float, 2 * BPP_AUDIO_TAPS>;
using Coord = std::array<float, 3>;

bool finite(const Coord &v)
{
  return std::all_of(v.begin(), v.end(), [](float value) { return std::isfinite(value); });
}

Coord steam_position(const float3 &v)
{
  return {v.x, v.z, -v.y};
}

IPLVector3 ipl_vector(const Coord &v)
{
  return {v[0], v[1], v[2]};
}

struct Pose {
  Coord right, up, ahead, position;

  bool operator==(const Pose &) const = default;

  IPLCoordinateSpace3 sdk() const
  {
    return {ipl_vector(right), ipl_vector(up), ipl_vector(ahead), ipl_vector(position)};
  }
};

std::optional<Pose> object_pose(const Object &object, float meters)
{
  float quat[4], axis[3][3];
  mat4_to_quat(quat, object.object_to_world().ptr());
  quat_to_mat3(axis, quat);
  const Pose pose{steam_position(float3(axis[0])),
                  steam_position(float3(axis[1])),
                  steam_position(-float3(axis[2])),
                  steam_position(object.object_to_world().location() * meters)};
  if (!finite(pose.position) || !finite(pose.right) || !finite(pose.up) || !finite(pose.ahead)) {
    return std::nullopt;
  }
  return pose;
}

bool opted_in(const ID &id, const char *property)
{
  const IDProperty *prop = IDP_GetPropertyFromGroup_null(id.system_properties, property);
  return prop && prop->type == IDP_BOOLEAN && prop->data.val;
}

struct Geometry {
  std::vector<Coord> vertices;
  std::vector<std::array<int, 3>> triangles;
  bool operator==(const Geometry &) const = default;
};

struct Voice {
  std::atomic<uint64_t> sequence{0};
  std::atomic<uint64_t> epoch{0};
  std::array<std::atomic<float>, 2 * BPP_AUDIO_TAPS> taps{};

  void publish(const Taps &values, uint64_t generation)
  {
    sequence.fetch_add(1, std::memory_order_acq_rel);
    for (size_t i = 0; i < values.size(); i++) {
      taps[i].store(values[i], std::memory_order_relaxed);
    }
    epoch.store(generation, std::memory_order_relaxed);
    sequence.fetch_add(1, std::memory_order_release);
  }

  bool snapshot(Taps &values, uint64_t &last) const
  {
    const uint64_t before = sequence.load(std::memory_order_acquire);
    if (before == last || (before & 1) != 0) {
      return false;
    }
    for (size_t i = 0; i < values.size(); i++) {
      values[i] = taps[i].load(std::memory_order_relaxed);
    }
    std::atomic_thread_fence(std::memory_order_acquire);
    if (sequence.load(std::memory_order_relaxed) != before) {
      return false;
    }
    last = before;
    return true;
  }
};
static_assert(std::atomic<float>::is_always_lock_free &&
              std::atomic<uint64_t>::is_always_lock_free);

class SpatialReader final : public aud::EffectReader {
  std::shared_ptr<Voice> voice_;
  Taps history_{}, previous_{}, current_{};
  size_t cursor_ = 0, fade_ = 0;
  uint64_t last_ = 0;

 public:
  SpatialReader(std::shared_ptr<aud::IReader> reader, std::shared_ptr<Voice> voice)
      : aud::EffectReader(std::move(reader)), voice_(std::move(voice))
  {
    current_[0] = current_[BPP_AUDIO_TAPS] = 1.0f;
  }

  aud::Specs getSpecs() const override
  {
    return {aud::RATE_48000, aud::CHANNELS_STEREO};
  }

  void seek(int position) override
  {
    aud::EffectReader::seek(position);
    history_.fill(0.0f);
    cursor_ = fade_ = 0;
  }

  void read(int &length, bool &eos, aud::sample_t *output) override
  {
    const int requested = length;
    length = 0;
    eos = false;
    while (length < requested && !eos) {
      int count = std::min(block_size, requested - length);
      std::array<float, block_size> mono;
      m_reader->read(count, eos, mono.data());
      if (count <= 0) {
        break;
      }
      Taps next;
      const bool initial = last_ == 0;
      if (fade_ == 0 && voice_->snapshot(next, last_)) {
        previous_ = current_;
        current_ = next;
        fade_ = initial ? 0 : BPP_AUDIO_TRANSITION;
      }
      const bool ok = bpp_ffi_audio_convolve(history_.data(),
                                             &cursor_,
                                             previous_.data(),
                                             current_.data(),
                                             &fade_,
                                             mono.data(),
                                             output + 2 * length,
                                             size_t(count));
      BLI_assert(ok);
      if (!ok) {
        std::fill_n(output + 2 * length, 2 * count, 0.0f);
      }
      length += count;
    }
  }
};

class SpatialSound final : public aud::ISound {
  AUD_Sound original_;
  std::shared_ptr<Voice> voice_;

 public:
  SpatialSound(AUD_Sound original, std::shared_ptr<Voice> voice)
      : original_(std::move(original)), voice_(std::move(voice))
  {
  }

  std::shared_ptr<aud::IReader> createReader() override
  {
    return std::make_shared<SpatialReader>(original_->createReader(), voice_);
  }
};

struct Source {
  Pose pose;
  std::shared_ptr<Voice> voice;
  bool operator==(const Source &) const = default;
};

struct Snapshot {
  uint64_t epoch;
  Pose listener;
  std::map<unsigned int, Source> sources;
  std::shared_ptr<const Geometry> geometry;
  bool operator==(const Snapshot &) const = default;
};

/* The SDK and all its objects belong to the simulation worker, not an Audaspace reader. */
class Simulator {
#define IPL_ENTRIES(X) \
  X(iplContextCreate) \
  X(iplContextRelease) \
  X(iplSceneCreate) \
  X(iplSceneRelease) \
  X(iplSceneCommit) \
  X(iplStaticMeshCreate) \
  X(iplStaticMeshAdd) \
  X(iplStaticMeshRemove) \
  X(iplStaticMeshRelease) \
  X(iplSimulatorCreate) \
  X(iplSimulatorSetScene) \
  X(iplSimulatorCommit) \
  X(iplSimulatorSetSharedInputs) \
  X(iplSimulatorRunDirect) \
  X(iplSimulatorRelease) \
  X(iplSourceCreate) \
  X(iplSourceAdd) \
  X(iplSourceRemove) \
  X(iplSourceSetInputs) \
  X(iplSourceGetOutputs) \
  X(iplSourceRelease) \
  X(iplHRTFCreate) \
  X(iplHRTFRelease) \
  X(iplDirectEffectCreate) \
  X(iplDirectEffectReset) \
  X(iplDirectEffectApply) \
  X(iplDirectEffectRelease) \
  X(iplBinauralEffectCreate) \
  X(iplBinauralEffectReset) \
  X(iplBinauralEffectApply) \
  X(iplBinauralEffectRelease) \
  X(iplCalculateRelativeDirection)

#define DECLARE_ENTRY(name) decltype(&::name) name = nullptr;
  IPL_ENTRIES(DECLARE_ENTRY)
#undef DECLARE_ENTRY
  BppAudioSdk *library_ = nullptr;
  IPLContext context_ = nullptr;
  IPLScene scene_ = nullptr;
  IPLSimulator simulator_ = nullptr;
  IPLSource source_ = nullptr;
  bool source_added_ = false;
  IPLHRTF hrtf_ = nullptr;
  IPLStaticMesh mesh_ = nullptr;
  IPLDirectEffect direct_ = nullptr;
  IPLBinauralEffect binaural_ = nullptr;
  std::shared_ptr<const Geometry> geometry_;

 public:
  ~Simulator()
  {
    if (binaural_) {
      iplBinauralEffectRelease(&binaural_);
    }
    if (direct_) {
      iplDirectEffectRelease(&direct_);
    }
    if (hrtf_) {
      iplHRTFRelease(&hrtf_);
    }
    if (source_) {
      if (source_added_) {
        iplSourceRemove(source_, simulator_);
      }
      iplSourceRelease(&source_);
    }
    if (simulator_) {
      iplSimulatorRelease(&simulator_);
    }
    if (mesh_) {
      iplStaticMeshRemove(mesh_, scene_);
      iplStaticMeshRelease(&mesh_);
    }
    if (scene_) {
      iplSceneRelease(&scene_);
    }
    if (context_) {
      iplContextRelease(&context_);
    }
    bpp_ffi_audio_sdk_close(library_);
  }

  bool open(const std::string &path)
  {
    char error[BPP_AUDIO_ERROR_BYTES] = {};
    library_ = bpp_ffi_audio_sdk_open(
        {reinterpret_cast<const uint8_t *>(path.data()), path.size()}, error);
    if (!library_) {
      CLOG_WARN(&LOG, "%s; keeping native audio", error);
      return false;
    }
#define LOAD_ENTRY(name) \
  name = reinterpret_cast<decltype(name)>(bpp_ffi_audio_sdk_symbol(library_, #name)); \
  if (!name) { \
    CLOG_WARN(&LOG, "Incompatible Steam Audio SDK: %s is missing", #name); \
    return false; \
  }
    IPL_ENTRIES(LOAD_ENTRY)
#undef LOAD_ENTRY
#undef IPL_ENTRIES

    IPLContextSettings api{};
    api.version = STEAMAUDIO_VERSION;
    api.simdLevel = IPL_SIMDLEVEL_AVX2;
    IPLSceneSettings scene{};
    scene.type = IPL_SCENETYPE_DEFAULT;
    IPLSimulationSettings simulation{};
    simulation.flags = IPL_SIMULATIONFLAGS_DIRECT;
    simulation.sceneType = scene.type;
    simulation.maxNumOcclusionSamples = 1;
    simulation.maxNumSources = 1;
    simulation.numThreads = 1;
    simulation.samplingRate = sample_rate;
    simulation.frameSize = block_size;
    IPLSourceSettings source{IPL_SIMULATIONFLAGS_DIRECT};
    IPLAudioSettings audio{sample_rate, block_size};
    IPLHRTFSettings hrtf{};
    hrtf.type = IPL_HRTFTYPE_DEFAULT;
    hrtf.volume = 1.0f;
    IPLDirectEffectSettings direct{1};

    /* SDK initialization is not reentrant across scene workers. */
    static std::mutex init_mutex;
    std::lock_guard lock(init_mutex);
    if (iplContextCreate(&api, &context_) != IPL_STATUS_SUCCESS ||
        iplSceneCreate(context_, &scene, &scene_) != IPL_STATUS_SUCCESS ||
        iplSimulatorCreate(context_, &simulation, &simulator_) != IPL_STATUS_SUCCESS ||
        iplSourceCreate(simulator_, &source, &source_) != IPL_STATUS_SUCCESS ||
        iplHRTFCreate(context_, &audio, &hrtf, &hrtf_) != IPL_STATUS_SUCCESS ||
        iplDirectEffectCreate(context_, &audio, &direct, &direct_) != IPL_STATUS_SUCCESS)
    {
      CLOG_WARN(&LOG,
                "Steam Audio failed to initialize its 4.8.1 direct path; keeping native audio");
      return false;
    }
    IPLBinauralEffectSettings binaural{hrtf_};
    if (iplBinauralEffectCreate(context_, &audio, &binaural, &binaural_) != IPL_STATUS_SUCCESS) {
      CLOG_WARN(&LOG, "Steam Audio HRTF effect creation failed; keeping native audio");
      return false;
    }
    iplSceneCommit(scene_);
    iplSimulatorSetScene(simulator_, scene_);
    iplSourceAdd(source_, simulator_);
    source_added_ = true;
    iplSimulatorCommit(simulator_);
    return true;
  }

  bool set_geometry(const std::shared_ptr<const Geometry> &geometry)
  {
    if (geometry == geometry_) {
      return true;
    }
    IPLStaticMesh next = nullptr;
    if (!geometry->triangles.empty()) {
      std::vector<IPLVector3> vertices;
      vertices.reserve(geometry->vertices.size());
      for (const Coord &v : geometry->vertices) {
        vertices.push_back(ipl_vector(v));
      }
      std::vector<IPLTriangle> triangles;
      triangles.reserve(geometry->triangles.size());
      for (const auto &tri : geometry->triangles) {
        triangles.push_back({{tri[0], tri[1], tri[2]}});
      }
      std::vector<int> materials(triangles.size(), 0);
      IPLMaterial opaque{};
      IPLStaticMeshSettings settings{int(vertices.size()),
                                     int(triangles.size()),
                                     1,
                                     vertices.data(),
                                     triangles.data(),
                                     materials.data(),
                                     &opaque};
      if (iplStaticMeshCreate(scene_, &settings, &next) != IPL_STATUS_SUCCESS) {
        return false;
      }
      iplStaticMeshAdd(next, scene_);
    }
    if (mesh_) {
      iplStaticMeshRemove(mesh_, scene_);
      iplStaticMeshRelease(&mesh_);
    }
    mesh_ = next;
    iplSceneCommit(scene_);
    iplSimulatorCommit(simulator_);
    geometry_ = geometry;
    return true;
  }

  bool impulse(Pose listener, Pose pose, Taps &taps)
  {
    constexpr auto direct_flags = IPLDirectSimulationFlags(
        IPL_DIRECTSIMULATIONFLAGS_OCCLUSION | IPL_DIRECTSIMULATIONFLAGS_AIRABSORPTION |
        IPL_DIRECTSIMULATIONFLAGS_DISTANCEATTENUATION);
    IPLSimulationSharedInputs shared{};
    shared.listener = listener.sdk();
    iplSimulatorSetSharedInputs(simulator_, IPL_SIMULATIONFLAGS_DIRECT, &shared);
    IPLSimulationInputs in{};
    in.flags = IPL_SIMULATIONFLAGS_DIRECT;
    in.directFlags = direct_flags;
    in.source = pose.sdk();
    in.distanceAttenuationModel.minDistance = 1.0f;
    in.occlusionType = IPL_OCCLUSIONTYPE_RAYCAST;
    in.numOcclusionSamples = 1;
    iplSourceSetInputs(source_, IPL_SIMULATIONFLAGS_DIRECT, &in);
    iplSimulatorRunDirect(simulator_);
    IPLSimulationOutputs params{};
    iplSourceGetOutputs(source_, IPL_SIMULATIONFLAGS_DIRECT, &params);
    params.direct.flags = IPLDirectEffectFlags(IPL_DIRECTEFFECTFLAGS_APPLYOCCLUSION |
                                               IPL_DIRECTEFFECTFLAGS_APPLYAIRABSORPTION |
                                               IPL_DIRECTEFFECTFLAGS_APPLYDISTANCEATTENUATION);

    IPLBinauralEffectParams spatial{};
    spatial.direction = pose.position == listener.position ?
                            IPLVector3{0, 0, -1} :
                            iplCalculateRelativeDirection(context_,
                                                          in.source.origin,
                                                          shared.listener.origin,
                                                          shared.listener.ahead,
                                                          shared.listener.up);
    spatial.interpolation = IPL_HRTFINTERPOLATION_BILINEAR;
    spatial.spatialBlend = 1.0f;
    spatial.hrtf = hrtf_;
    std::array<float, block_size> impulse{}, filtered{};
    float *input = impulse.data(), *direct = filtered.data();
    IPLAudioBuffer src{1, block_size, &input}, mono{1, block_size, &direct};
    iplDirectEffectReset(direct_);
    iplBinauralEffectReset(binaural_);
    impulse[0] = 1.0f;
    for (size_t i = 0; i < BPP_AUDIO_TAPS; i += block_size) {
      float *ears[] = {taps.data() + i, taps.data() + BPP_AUDIO_TAPS + i};
      IPLAudioBuffer output{2, block_size, ears};
      iplDirectEffectApply(direct_, &params.direct, &src, &mono);
      iplBinauralEffectApply(binaural_, &spatial, &mono, &output);
      impulse[0] = 0.0f;
    }
    return std::all_of(
        taps.begin(), taps.end(), [](float sample) { return std::isfinite(sample); });
  }
};

class SpatialSequence final : public aud::Sequence {
  struct Route {
    AUD_Sound original;
    AUD_Sound spatial;
    std::shared_ptr<Voice> voice;
  };

  std::string path_;
  std::map<unsigned int, Route> routes_;
  std::map<unsigned int, Source> pending_;
  std::shared_ptr<const Geometry> geometry_;
  std::optional<Pose> listener_;
  std::optional<Snapshot> submitted_;
  int last_frame_ = 0;
  unsigned int camera_ = 0;
  float meters_ = 1.0f;
  bool geometry_prepared_ = false;
  bool rejected_geometry_ = false;
  std::atomic<uint64_t> epoch_{1};
  std::atomic<bool> failed_{false};
  std::mutex mutex_;
  std::condition_variable_any cv_;
  std::optional<Snapshot> next_;
  std::jthread worker_;

  void run(std::stop_token stop)
  {
    Simulator sim;
    bool opened = false;
    while (!stop.stop_requested()) {
      std::optional<Snapshot> snapshot;
      {
        std::unique_lock lock(mutex_);
        if (!cv_.wait(lock, stop, [&] { return next_.has_value(); })) {
          break;
        }
        snapshot = std::exchange(next_, std::nullopt);
      }
      if (snapshot->epoch != epoch_.load()) {
        continue;
      }
      if (!opened) {
        opened = sim.open(path_);
        if (!opened) {
          failed_.store(true);
          return;
        }
      }
      if (!sim.set_geometry(snapshot->geometry)) {
        CLOG_WARN(&LOG, "Steam Audio rejected acoustic geometry; keeping native audio");
        failed_.store(true);
        return;
      }
      for (const auto &[id, source] : snapshot->sources) {
        if (stop.stop_requested() || snapshot->epoch != epoch_.load()) {
          break;
        }
        Taps taps{};
        if (!sim.impulse(snapshot->listener, source.pose, taps)) {
          CLOG_WARN(&LOG, "Steam Audio produced a non-finite response for source %u", id);
          failed_.store(true);
          return;
        }
        if (snapshot->epoch == epoch_.load()) {
          source.voice->publish(taps, snapshot->epoch);
        }
      }
    }
  }

 public:
  SpatialSequence(aud::Specs specs, float fps, bool muted, std::string path)
      : aud::Sequence(specs, fps, muted), path_(std::move(path))
  {
  }

  void begin(const Scene &scene)
  {
    const int frame = scene.r.cfra;
    const unsigned int camera = scene.camera ? scene.camera->id.session_uid : 0;
    const float scale = scene.unit.scale_length;
    const float meters = std::isfinite(scale) && scale > 0.0f ? scale : 1.0f;
    if ((frame != last_frame_ && frame != last_frame_ + 1) || camera != camera_ ||
        meters != meters_)
    {
      epoch_.fetch_add(1);
    }
    last_frame_ = frame;
    camera_ = camera;
    meters_ = meters;
    pending_.clear();
    geometry_prepared_ = false;
    listener_ = scene.camera && getSpecs().channels == aud::CHANNELS_STEREO ?
                    object_pose(*scene.camera, meters_) :
                    std::nullopt;
  }

  AUD_Sound route(Depsgraph &depsgraph,
                  const Object &object,
                  const Speaker &speaker,
                  const AUD_Sound &sound,
                  bool &spatial)
  {
    const unsigned int id = object.id.session_uid;
    if (!sound || !listener_ || failed_.load() || !id ||
        !opted_in(speaker.id, "use_alloy_spatial_audio"))
    {
      return sound;
    }
    if (pending_.size() == max_sources && !pending_.contains(id)) {
      return sound;
    }
    const auto pose = object_pose(object, meters_);
    if (!pose) {
      return sound;
    }
    Route &route = routes_[id];
    if (sound != route.original) {
      route = {};
      route.original = sound;
      try {
        const aud::Specs specs = sound->createReader()->getSpecs();
        if (specs.rate == sample_rate && specs.channels == aud::CHANNELS_MONO) {
          route.voice = std::make_shared<Voice>();
          route.spatial = std::make_shared<SpatialSound>(sound, route.voice);
        }
        else {
          CLOG_INFO(&LOG, "Spatial audio requires a mono 48 kHz speaker source");
        }
      }
      catch (const aud::Exception &e) {
        CLOG_WARN(&LOG, "Could not read spatial speaker source: %s", e.what());
      }
    }
    if (!route.voice) {
      return sound;
    }
    if (!geometry_prepared_) {
      prepare_geometry(depsgraph);
    }
    pending_.try_emplace(id, Source{*pose, route.voice});
    spatial = !rejected_geometry_ &&
              route.voice->epoch.load(std::memory_order_acquire) == epoch_.load();
    return spatial ? route.spatial : sound;
  }

 private:
  void prepare_geometry(Depsgraph &depsgraph)
  {
    geometry_prepared_ = true;
    Geometry captured;
    bool valid = true;
    DEGObjectIterSettings iter{};
    iter.depsgraph = &depsgraph;
    iter.flags = DEG_ITER_OBJECT_FLAG_LINKED_DIRECTLY | DEG_ITER_OBJECT_FLAG_LINKED_INDIRECTLY |
                 DEG_ITER_OBJECT_FLAG_LINKED_VIA_SET;
    DEG_OBJECT_ITER_BEGIN (&iter, object) {
      if (!valid || object->type != OB_MESH || !opted_in(object->id, "alloy_acoustic_occluder")) {
        continue;
      }
      const Mesh *mesh = BKE_object_get_evaluated_mesh(object);
      if (!mesh) {
        continue;
      }
      if (mesh->verts_num > max_vertices - int(captured.vertices.size()) ||
          BKE_mesh_runtime_corner_tris_len(mesh) > max_triangles - int(captured.triangles.size()))
      {
        valid = false;
        continue;
      }
      const int base = int(captured.vertices.size());
      for (const float3 &p : mesh->vert_positions()) {
        const Coord v = steam_position(math::transform_point(object->object_to_world(), p) *
                                       meters_);
        if (!finite(v)) {
          valid = false;
          break;
        }
        captured.vertices.push_back(v);
      }
      if (!valid) {
        continue;
      }
      const Span<int> corners = mesh->corner_verts();
      for (const int3 &tri : mesh->corner_tris()) {
        captured.triangles.push_back(
            {base + corners[tri[0]], base + corners[tri[1]], base + corners[tri[2]]});
      }
    }
    DEG_OBJECT_ITER_END;
    if (!valid) {
      if (!rejected_geometry_) {
        CLOG_WARN(&LOG, "Acoustic geometry is non-finite or over budget; keeping native audio");
        epoch_.fetch_add(1);
      }
      rejected_geometry_ = true;
      return;
    }
    if (rejected_geometry_ || !geometry_ || captured != *geometry_) {
      geometry_ = std::make_shared<Geometry>(std::move(captured));
      epoch_.fetch_add(1);
    }
    rejected_geometry_ = false;
  }

 public:
  void submit()
  {
    std::erase_if(routes_, [&](const auto &route) { return !pending_.contains(route.first); });
    if (pending_.empty() || !listener_ || rejected_geometry_ || failed_.load()) {
      return;
    }
    Snapshot snapshot{epoch_.load(), *listener_, pending_, geometry_};
    if (submitted_ && *submitted_ == snapshot) {
      return;
    }
    if (!worker_.joinable()) {
      try {
        worker_ = std::jthread([this](std::stop_token stop) { run(stop); });
      }
      catch (const std::system_error &e) {
        CLOG_WARN(&LOG, "Could not start Steam Audio worker: %s", e.what());
        failed_.store(true);
        return;
      }
    }
    submitted_ = snapshot;
    {
      std::lock_guard lock(mutex_);
      next_ = std::move(snapshot);
    }
    cv_.notify_one();
  }

  const char *status() const
  {
    if (failed_.load()) {
      return "Steam Audio: Failed; using native audio";
    }
    if (rejected_geometry_) {
      return "Steam Audio: Geometry rejected; using native audio";
    }
    if (!listener_ || pending_.empty()) {
      return "Steam Audio: Waiting for a camera and an opt-in mono 48 kHz speaker";
    }
    const uint64_t epoch = epoch_.load();
    const bool ready = std::any_of(pending_.begin(), pending_.end(), [epoch](const auto &route) {
      return route.second.voice->epoch.load(std::memory_order_acquire) == epoch;
    });
    return ready ? "Steam Audio: Spatial response ready" : "Steam Audio: Preparing spatial response";
  }

  void shutdown()
  {
    if (worker_.joinable()) {
      worker_.request_stop();
      cv_.notify_all();
      worker_.join();
    }
  }
};

SpatialSequence *spatial_sequence(const AUD_Sequence &sequence)
{
  return dynamic_cast<SpatialSequence *>(sequence.get());
}

}  // namespace

AUD_Sequence alloy_audio_scene_create(aud::Specs specs, float fps, bool muted)
{
  const char *path = std::getenv("ALLOY_STEAM_AUDIO_LIBRARY");
  if (path && *path) {
    return std::make_shared<SpatialSequence>(specs, fps, muted, path);
  }
  return std::make_shared<aud::Sequence>(specs, fps, muted);
}

void alloy_audio_scene_begin(Scene &scene)
{
  if (SpatialSequence *spatial = spatial_sequence(scene.runtime->audio.sound_scene)) {
    spatial->begin(scene);
  }
}

void alloy_audio_scene_submit(Scene &scene)
{
  if (SpatialSequence *spatial = spatial_sequence(scene.runtime->audio.sound_scene)) {
    spatial->submit();
  }
}

void alloy_audio_scene_shutdown(const AUD_Sequence &sequence)
{
  if (SpatialSequence *spatial = spatial_sequence(sequence)) {
    spatial->shutdown();
  }
}

const char *alloy_audio_scene_status(const AUD_Sequence &sequence)
{
  if (const SpatialSequence *spatial = spatial_sequence(sequence)) {
    return spatial->status();
  }
  return "Steam Audio: Native audio (spatial SDK not configured for this scene)";
}

AUD_Sound alloy_audio_speaker_sound(Depsgraph &depsgraph,
                                    Scene &scene,
                                    const Object &object,
                                    const Speaker &speaker,
                                    const AUD_Sound &sound,
                                    bool &enabled)
{
  if (SpatialSequence *spatial = spatial_sequence(scene.runtime->audio.sound_scene)) {
    return spatial->route(depsgraph, object, speaker, sound, enabled);
  }
  return sound;
}

}  // namespace blender::bke
