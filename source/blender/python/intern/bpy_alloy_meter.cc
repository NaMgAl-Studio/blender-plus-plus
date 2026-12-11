/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#include <Python.h>

#include "bpy_alloy.hh"

#ifdef WITH_ALLOY_ROLE_METER

#  include <algorithm>
#  include <array>
#  include <atomic>
#  include <climits>
#  include <cmath>
#  include <memory>
#  include <stdexcept>
#  include <string>
#  include <thread>
#  include <vector>

#  include <Exception.h>
#  include <IReader.h>
#  include <sequence/Sequence.h>
#  include <sequence/SequenceEntry.h>

#  include "BKE_context.hh"
#  include "BKE_fcurve.hh"
#  include "BKE_global.hh"
#  include "BKE_layer.hh"
#  include "BKE_scene.hh"
#  include "BLI_listbase.h"
#  include "DEG_depsgraph_query.hh"
#  include "DNA_anim_types.h"
#  include "DNA_scene_types.h"
#  include "DNA_sequence_types.h"
#  include "RNA_access.hh"
#  include "RNA_prototypes.hh"
#  include "SEQ_sequencer.hh"
#  include "bpp_rust.h"
#  include "bpy_capi_utils.hh"
#  include "bpy_rna.hh"

namespace blender {
namespace {

constexpr int sample_rate = 48'000;
constexpr int role_count = 5;
constexpr int max_samples = sample_rate * 7200;
constexpr char capsule_type[] = "_alloy.role_meter";
using Buses = std::array<std::shared_ptr<aud::Sequence>, role_count>;

struct Measurement {
  std::array<BppVseLoudness, role_count> results{};
  std::atomic<int64_t> samples_read{0};
  int64_t total_samples = 0;
  std::atomic<bool> finished{false};
  std::string error;
  std::jthread worker;

  void run(const std::stop_token stop, const Buses &buses, const int start, const int length)
  {
    try {
      std::array<float, 8192> pcm;
      for (int i = 0; i < role_count && !stop.stop_requested(); i++) {
        if (!buses[i]) {
          continue;
        }
        const auto reader = buses[i]->createQualityReader(aud::ResampleQuality::HIGH);
        reader->seek(start);
        std::unique_ptr<BppVseMeter, decltype(&bpp_ffi_vse_meter_close)> meter(
            bpp_ffi_vse_meter_open(2), bpp_ffi_vse_meter_close);
        for (int offset = 0; offset < length && !stop.stop_requested();) {
          int frames = std::min(length - offset, int(pcm.size() / 2));
          const int wanted = frames;
          bool eos = false;
          reader->read(frames, eos, pcm.data());
          if (frames != wanted ||
              !bpp_ffi_vse_meter_push(meter.get(), pcm.data(), size_t(frames) * 2))
          {
            throw std::runtime_error("Audaspace could not supply complete finite role-bus audio");
          }
          offset += frames;
          samples_read.fetch_add(frames, std::memory_order_relaxed);
        }
        if (!stop.stop_requested()) {
          results[i] = bpp_ffi_vse_meter_finish(meter.release());
        }
      }
    }
    catch (const aud::Exception &exception) {
      error = exception.what();
    }
    catch (const std::exception &exception) {
      error = exception.what();
    }
    finished.store(true, std::memory_order_release);
  }
};

void close_meter(PyObject *capsule)
{
  delete static_cast<Measurement *>(PyCapsule_GetPointer(capsule, capsule_type));
}

Measurement *job_from_capsule(PyObject *capsule)
{
  if (!bpy_alloy_check_main()) {
    return nullptr;
  }
  return static_cast<Measurement *>(PyCapsule_GetPointer(capsule, capsule_type));
}

const FCurve *volume_or_pan(Scene &scene, Strip &strip, const char *name)
{
  PointerRNA pointer = RNA_pointer_create_discrete(
      &scene.id, strip.type == STRIP_TYPE_META ? RNA_MetaStrip : RNA_SoundStrip, &strip);
  PropertyRNA *property = RNA_struct_find_property(&pointer, name);
  if (!property) {
    return nullptr;
  }
  bool driven = false;
  const FCurve *curve = BKE_fcurve_find_by_rna(
      &pointer, property, 0, nullptr, nullptr, &driven, nullptr);
  if (driven) {
    throw std::runtime_error("Bake driven strip volume or pan before measuring role buses");
  }
  return curve;
}

void copy_automation(
    Scene &scene, Strip &strip, Strip *parent, aud::SequenceEntry &entry, size_t &budget)
{
  const FCurve *gain = volume_or_pan(scene, strip, "volume");
  const FCurve *meta_gain = parent ? volume_or_pan(scene, *parent, "volume") : nullptr;
  const FCurve *pan = volume_or_pan(scene, strip, "pan");
  if (scene.adt && scene.adt->nla_tracks.first) {
    throw std::runtime_error("Bake Sequencer NLA audio automation before measuring role buses");
  }
  if (!(gain || meta_gain || pan)) {
    return;
  }
  const int first = std::max(0, strip.left_handle());
  const int last = std::min(scene.r.efra + 1, strip.right_handle(&scene) + 1);
  if (last <= first) {
    return;
  }
  /* Audaspace indexes automation by absolute timeline frame. */
  const size_t bytes = size_t(last + 1) * sizeof(float) * 2;
  if (bytes > budget) {
    throw std::runtime_error("Role-bus strip automation exceeds the analysis memory limit");
  }
  budget -= bytes;
  std::vector<float> samples(size_t(last + 1), 0.0f);
  const auto sample = [](const FCurve *curve, float frame, float value) {
    return curve && !(curve->flag & FCURVE_MUTED) ? evaluate_fcurve(curve, frame) : value;
  };
  if (gain || meta_gain) {
    for (int i = first; i <= last; i++) {
      samples[i] = sample(gain, float(i), strip.volume) *
                   (parent ? sample(meta_gain, float(i), parent->volume) : 1.0f);
    }
    entry.getAnimProperty(aud::AP_VOLUME)->write(samples.data(), 0, int(samples.size()));
  }
  if (pan) {
    for (int i = first; i <= last; i++) {
      samples[i] = sample(pan, float(i), strip.pan);
    }
    entry.getAnimProperty(aud::AP_PANNING)->write(samples.data(), 0, int(samples.size()));
  }
}

void collect_buses(Scene &scene,
                   Scene &original,
                   ListBaseT<Strip> &strips,
                   Strip *parent,
                   Buses &buses,
                   size_t &budget,
                   int &count)
{
  for (Strip &strip : strips) {
    if (strip.type == STRIP_TYPE_META) {
      collect_buses(scene, original, strip.seqbase, &strip, buses, budget, count);
      continue;
    }
    if (strip.type != STRIP_TYPE_SOUND || !strip.runtime) {
      continue;
    }
    PointerRNA pointer = RNA_pointer_create_discrete(&scene.id, RNA_SoundStrip, &strip);
    const int role = RNA_enum_get(&pointer, "alloy_audio_role");
    if (role < 1 || role > role_count || strip.right_handle(&scene) <= scene.r.sfra ||
        strip.left_handle() > scene.r.efra)
    {
      continue;
    }
    const auto &entry = strip.runtime->scene_sound;
    if (!entry || !entry->getSound()) {
      throw std::runtime_error("A role-tagged sound strip has no evaluated audio");
    }
    if (entry->isMuted()) {
      continue;
    }
    if (strip.runtime->sound_time_stretch) {
      throw std::runtime_error("Bake pitch-corrected sound strips before measuring role buses");
    }
    if (++count > 1024) {
      throw std::runtime_error("Role measurement supports up to 1024 audible sound strips");
    }
    auto &bus = buses[role - 1];
    if (!bus) {
      aud::Specs specs;
      specs.channels = aud::CHANNELS_STEREO;
      specs.rate = sample_rate;
      bus = std::make_shared<aud::Sequence>(specs, float(scene.frames_per_second()), false);
    }
    const auto copy = bus->addSnapshot(entry, budget);
    if (!copy) {
      throw std::runtime_error("Role-bus clip snapshot exceeds the analysis memory limit");
    }
    Strip *source = seq::lookup_strip_by_name(original.ed, strip.name + 2);
    Strip *source_parent = parent ? seq::lookup_strip_by_name(original.ed, parent->name + 2) :
                                    nullptr;
    if (!source || (parent && !source_parent)) {
      throw std::runtime_error("The evaluated role-bus clip no longer matches the timeline");
    }
    copy_automation(original, *source, source_parent, *copy, budget);
  }
}

PyObject *meter_value(const BppVseLoudness &result)
{
  PyObject *lufs = result.has_lufs ? PyFloat_FromDouble(result.lufs) : Py_NewRef(Py_None);
  PyObject *dbtp = result.has_dbtp ? PyFloat_FromDouble(result.dbtp) : Py_NewRef(Py_None);
  PyObject *pair = lufs && dbtp ? PyTuple_Pack(2, lufs, dbtp) : nullptr;
  Py_XDECREF(lufs);
  Py_XDECREF(dbtp);
  return pair;
}

}  // namespace

PyObject *bpy_alloy_meter_start(PyObject *, PyObject *object)
{
  if (!bpy_alloy_check_main()) {
    return nullptr;
  }
  const PointerRNA *ptr = pyrna_struct_as_ptr(object, RNA_Scene);
  if (!ptr) {
    return nullptr;
  }
  Scene *scene = static_cast<Scene *>(ptr->data);
  if (DEG_get_original(scene) != scene || !scene->ed) {
    PyErr_SetString(PyExc_ValueError, "Select an original scene with a Sequencer timeline");
    return nullptr;
  }
  const double fps = scene->frames_per_second();
  const double scale = sample_rate / fps;
  const double first = std::round(scene->r.sfra * scale);
  const double end = std::round((double(scene->r.efra) + 1.0) * scale);
  if (!std::isfinite(end) || !std::isfinite(first) || first < 0.0 || end <= first ||
      end > INT_MAX || end - first > max_samples)
  {
    PyErr_SetString(PyExc_ValueError,
                    "Measure a nonnegative scene range no longer than two hours");
    return nullptr;
  }
  try {
    bContext *C = BPY_context_get();
    ViewLayer *layer = CTX_data_scene(C) == scene ? CTX_data_view_layer(C) :
                                                    BKE_view_layer_default_view(scene);
    Depsgraph *depsgraph = BKE_scene_ensure_depsgraph(G_MAIN, scene, layer);
    BKE_scene_graph_evaluated_ensure(depsgraph, G_MAIN);
    Scene *evaluated = DEG_get_evaluated_scene(depsgraph);
    if (!evaluated || !evaluated->ed) {
      throw std::runtime_error("No evaluated Sequencer scene is available");
    }
    Buses buses;
    size_t budget = 32 * 1024 * 1024;
    int count = 0;
    collect_buses(*evaluated, *scene, evaluated->ed->seqbase, nullptr, buses, budget, count);
    if (!count) {
      throw std::runtime_error("Assign audio roles to audible sound strips in the scene range");
    }
    auto job = std::make_unique<Measurement>();
    const int length = int(end - first);
    job->total_samples = int64_t(length) * std::count_if(buses.begin(),
                                                         buses.end(),
                                                         [](const auto &p) { return bool(p); });
    job->worker = std::jthread(
        [pointer = job.get(), buses = std::move(buses), first = int(first), length](
            std::stop_token stop) { pointer->run(stop, buses, first, length); });
    PyObject *capsule = PyCapsule_New(job.get(), capsule_type, close_meter);
    if (capsule) {
      job.release();
    }
    return capsule;
  }
  catch (const aud::Exception &error) {
    PyErr_SetString(PyExc_RuntimeError, error.what());
  }
  catch (const std::exception &error) {
    PyErr_SetString(PyExc_RuntimeError, error.what());
  }
  return nullptr;
}

PyObject *bpy_alloy_meter_poll(PyObject *, PyObject *capsule)
{
  const Measurement *job = job_from_capsule(capsule);
  if (!job) {
    return nullptr;
  }
  if (!job->finished.load(std::memory_order_acquire)) {
    return Py_BuildValue("(sdO)",
                         "running",
                         double(job->samples_read.load()) / double(job->total_samples),
                         Py_None);
  }
  if (job->worker.get_stop_token().stop_requested()) {
    return Py_BuildValue("(sdO)", "canceled", 0.0, Py_None);
  }
  if (!job->error.empty()) {
    PyErr_SetString(PyExc_RuntimeError, job->error.c_str());
    return nullptr;
  }
  PyObject *results = PyTuple_New(role_count);
  if (!results) {
    return nullptr;
  }
  for (int i = 0; i < role_count; i++) {
    PyObject *value = meter_value(job->results[i]);
    if (!value) {
      Py_DECREF(results);
      return nullptr;
    }
    PyTuple_SET_ITEM(results, i, value);
  }
  return Py_BuildValue("(sdN)", "ready", 1.0, results);
}

PyObject *bpy_alloy_meter_cancel(PyObject *, PyObject *capsule)
{
  Measurement *job = job_from_capsule(capsule);
  if (!job) {
    return nullptr;
  }
  job->worker.request_stop();
  Py_RETURN_NONE;
}

}  // namespace blender

#else

namespace blender {

PyObject *bpy_alloy_meter_start(PyObject *, PyObject *)
{
  PyErr_SetString(PyExc_NotImplementedError, "Role metering requires Blender's bundled Audaspace");
  return nullptr;
}

PyObject *bpy_alloy_meter_poll(PyObject *self, PyObject *capsule)
{
  return bpy_alloy_meter_start(self, capsule);
}

PyObject *bpy_alloy_meter_cancel(PyObject *self, PyObject *capsule)
{
  return bpy_alloy_meter_start(self, capsule);
}

}  // namespace blender

#endif
