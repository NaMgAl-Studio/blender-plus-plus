/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: Apache-2.0 */
#include <Python.h>
#include <exception>
#include "blender/hybrid_volume.h"
#include "blender/session.h"
#include "blender/util.h"

CCL_NAMESPACE_BEGIN

static bool volume_py_put(PyObject *dict, const char *name, PyObject *value)
{
  if (!value) { return false; }
  const int result = PyDict_SetItemString(dict, name, value);
  Py_DECREF(value);
  return result == 0;
}
static PyObject *volume_py_v3(const float3 &v)
{
  return Py_BuildValue("(fff)", v.x, v.y, v.z);
}
static PyObject *volume_py_entry(const HybridVolumeEntryCapture &entry)
{
  const auto &i = entry.input;
  const auto &o = entry.output;
  PyObject *dict = Py_BuildValue(
      "{s:I,s:s,s:K,s:K,s:K,s:K,s:K,s:K,s:i,s:i,s:i,s:i,s:f,s:I,s:I,s:f,s:I,"
      "s:K,s:K,s:K,s:K,s:K,s:K,s:O,s:O,s:O}",
      "version", o.version, "status", hybrid_volume_status_name(o.status),
      "epoch", static_cast<unsigned long long>(i.epoch),
      "generation", static_cast<unsigned long long>(i.generation),
      "request_id", static_cast<unsigned long long>(i.request_id),
      "medium_id", static_cast<unsigned long long>(i.medium_id),
      "instance_id", static_cast<unsigned long long>(entry.instance_id),
      "material_id", static_cast<unsigned long long>(entry.material_id),
      "authorized_backend", i.authorized_backend, "stack_index", i.stack_index,
      "object", i.expected_object, "shader", i.expected_shader, "distance", i.distance,
      "phase_count", o.phase_count, "required_phase_capacity", o.required_phase_capacity,
      "ray_time", o.ray_time, "shader_flags", o.shader_flags,
      "state_bytes", static_cast<unsigned long long>(entry.state_bytes),
      "film_bytes", static_cast<unsigned long long>(entry.film_bytes),
      "state_hash_before", static_cast<unsigned long long>(entry.state_hash_before),
      "state_hash_after", static_cast<unsigned long long>(entry.state_hash_after),
      "film_hash_before", static_cast<unsigned long long>(entry.film_hash_before),
      "film_hash_after", static_cast<unsigned long long>(entry.film_hash_after),
      "state_untouched_exact", entry.state_untouched_exact ? Py_True : Py_False,
      "film_untouched_exact", entry.film_untouched_exact ? Py_True : Py_False,
      "rejected_phase_storage_untouched_exact", entry.rejected_phase_storage_untouched_exact ? Py_True : Py_False);
  if (!dict) { return nullptr; }
  if (!volume_py_put(dict, "shader_execution_backend", PyLong_FromUnsignedLong(o.shader_execution_backend))) { Py_DECREF(dict); return nullptr; }
  if (!volume_py_put(dict, "position", volume_py_v3(o.position)) ||
      !volume_py_put(dict, "extinction", volume_py_v3(o.extinction)) ||
      !volume_py_put(dict, "scattering", volume_py_v3(o.scattering)) ||
      !volume_py_put(dict, "emission", volume_py_v3(o.emission)))
  { Py_DECREF(dict); return nullptr; }
  PyObject *phases = PyList_New(entry.phases.size());
  if (!phases) { Py_DECREF(dict); return nullptr; }
  for (size_t n = 0; n < entry.phases.size(); n++) {
    const auto &p = entry.phases[n];
    PyObject *phase = Py_BuildValue("{s:i,s:I,s:f,s:K,s:i,s:i}",
        "type", int(p.closure.type), "parameter_count", p.parameter_count,
        "sample_weight", p.closure.sample_weight,
        "medium_id", static_cast<unsigned long long>(p.medium_id),
        "object", p.object, "shader", p.shader);
    if (!phase || !volume_py_put(phase, "weight", volume_py_v3(float3(p.closure.weight))) ||
        !volume_py_put(phase, "parameters", Py_BuildValue("(fff)", p.closure.param[0],
                                                             p.closure.param[1], p.closure.param[2])))
    { Py_XDECREF(phase); Py_DECREF(phases); Py_DECREF(dict); return nullptr; }
    PyList_SET_ITEM(phases, n, phase);
  }
  if (!volume_py_put(dict, "phases", phases)) { Py_DECREF(dict); return nullptr; }
  /* Echo the actual result identities separately; do not merely serialize the
   * submitted input and claim that the kernel returned the same metadata. */
  PyObject *reply = Py_BuildValue("{s:K,s:K,s:K,s:K,s:i,s:i}",
      "epoch", static_cast<unsigned long long>(o.epoch),
      "generation", static_cast<unsigned long long>(o.generation),
      "request_id", static_cast<unsigned long long>(o.request_id),
      "medium_id", static_cast<unsigned long long>(o.medium_id),
      "object", o.object, "shader", o.shader);
  if (!volume_py_put(dict, "reply_identity", reply)) { Py_DECREF(dict); return nullptr; }
  return dict;
}

static PyObject *volume_py_capture(const HybridVolumeCapture &capture)
{
  PyObject *dict = Py_BuildValue("{s:s,s:(iii),s:K,s:K,s:d,s:O,s:i,s:(ffff),s:K,s:K}",
      "status", capture.status.c_str(), "pixel", capture.pixel.x, capture.pixel.y, capture.pixel.sample,
      "epoch", static_cast<unsigned long long>(capture.epoch),
      "generation", static_cast<unsigned long long>(capture.generation),
      "frame_time", capture.frame_time, "observer_enabled", capture.observer_enabled ? Py_True : Py_False,
      "fault", capture.fault, "combined", capture.combined.x, capture.combined.y,
      capture.combined.z, capture.combined.w,
      "final_state_hash", static_cast<unsigned long long>(capture.final_state_hash),
      "final_film_hash", static_cast<unsigned long long>(capture.final_film_hash));
  if (!dict) { return nullptr; }
  if (!volume_py_put(dict, "original_baseline_complete", PyBool_FromLong(capture.original_baseline_complete)) ||
      !volume_py_put(dict, "same_scene_original_state_exact", PyBool_FromLong(capture.same_scene_original_state_exact)) ||
      !volume_py_put(dict, "same_scene_original_film_exact", PyBool_FromLong(capture.same_scene_original_film_exact)) ||
      !volume_py_put(dict, "original_baseline_state_hash", PyLong_FromUnsignedLongLong(capture.original_baseline_state_hash)) ||
      !volume_py_put(dict, "original_baseline_film_hash", PyLong_FromUnsignedLongLong(capture.original_baseline_film_hash)) ||
      !volume_py_put(dict, "final_state_bytes_hex", PyUnicode_FromString(capture.final_state_bytes_hex.c_str())) ||
      !volume_py_put(dict, "original_baseline_state_bytes_hex", PyUnicode_FromString(capture.original_baseline_state_bytes_hex.c_str())))
  { Py_DECREF(dict); return nullptr; }
  PyObject *fields = PyList_New(capture.state_fields.size());
  if (!fields) { Py_DECREF(dict); return nullptr; }
  for (size_t i=0; i<capture.state_fields.size(); i++) {
    const auto &f = capture.state_fields[i];
    PyObject *field = Py_BuildValue("{s:s,s:s,s:K,s:K}", "name", f.name.c_str(), "type", f.type.c_str(),
        "offset", static_cast<unsigned long long>(f.offset), "size", static_cast<unsigned long long>(f.size));
    if (!field) { Py_DECREF(fields); Py_DECREF(dict); return nullptr; }
    PyList_SET_ITEM(fields, i, field);
  }
  if (!volume_py_put(dict, "state_fields", fields)) { Py_DECREF(dict); return nullptr; }
  PyObject *segments = PyList_New(capture.segments.size());
  if (!segments) { Py_DECREF(dict); return nullptr; }
  for (size_t n = 0; n < capture.segments.size(); n++) {
    const auto &s = capture.segments[n];
    PyObject *segment = Py_BuildValue("{s:i,s:i,s:i,s:f,s:f,s:f,s:I,s:I,s:I,s:I,s:I,s:I,s:I,s:I,s:I,s:O}",
        "queued_kernel", s.queued_kernel, "end_object", s.intersection.object,
        "end_primitive", s.intersection.prim, "ray_tmin", s.ray.tmin,
        "ray_tmax", s.ray.tmax, "end_distance", s.intersection.t,
        "bounce", s.bounce, "transparent_bounce", s.transparent_bounce, "volume_bounce", s.volume_bounce,
        "glossy_bounce", s.glossy_bounce, "transmission_bounce", s.transmission_bounce,
        "rng_pixel", s.rng_pixel, "rng_offset", s.rng_offset, "sample", s.sample,
        "flag", s.flag, "native_stack_initialized", s.native_stack_initialized ? Py_True : Py_False);
    if (!segment || !volume_py_put(segment, "ray_origin", volume_py_v3(s.ray.P)) ||
        !volume_py_put(segment, "ray_direction", volume_py_v3(s.ray.D)) ||
        !volume_py_put(segment, "ray_time", PyFloat_FromDouble(s.ray.time)))
    { Py_XDECREF(segment); Py_DECREF(segments); Py_DECREF(dict); return nullptr; }
    PyObject *entries = PyList_New(s.entries.size());
    if (!entries) { Py_DECREF(segment); Py_DECREF(segments); Py_DECREF(dict); return nullptr; }
    for (size_t j = 0; j < s.entries.size(); j++) {
      PyObject *entry = volume_py_entry(s.entries[j]);
      if (!entry) { Py_DECREF(entries); Py_DECREF(segment); Py_DECREF(segments); Py_DECREF(dict); return nullptr; }
      PyList_SET_ITEM(entries, j, entry);
    }
    if (!volume_py_put(segment, "entries", entries)) {
      Py_DECREF(segment); Py_DECREF(segments); Py_DECREF(dict); return nullptr;
    }
    PyList_SET_ITEM(segments, n, segment);
  }
  if (!volume_py_put(dict, "segments", segments)) { Py_DECREF(dict); return nullptr; }
  return dict;
}

PyObject *debug_hybrid_volume_capture_func(PyObject *, PyObject *args)
{
  PyObject *pyengine, *pypreferences, *pydata, *pydepsgraph, *pypixels;
  int observer = 1, fault = 0;
  if (!PyArg_ParseTuple(args, "OOOOO|ii", &pyengine, &pypreferences, &pydata, &pydepsgraph,
                        &pypixels, &observer, &fault)) { return nullptr; }
  if ((observer != 0 && observer != 1) || fault < 0 || fault > 9 || (fault && !observer)) {
    PyErr_SetString(PyExc_ValueError, "Explicit volume observer0/1, fault0..9; faults require observer1"); return nullptr;
  }
  auto *engine = static_cast<blender::RenderEngine *>(PyLong_AsVoidPtr(pyengine));
  auto *preferences = static_cast<blender::UserDef *>(PyLong_AsVoidPtr(pypreferences));
  auto *data = static_cast<blender::Main *>(PyLong_AsVoidPtr(pydata));
  auto *depsgraph = static_cast<blender::Depsgraph *>(PyLong_AsVoidPtr(pydepsgraph));
  if (PyErr_Occurred()) { return nullptr; }
  if (!engine || !preferences || !data || !depsgraph) {
    PyErr_SetString(PyExc_ValueError, "Volume requires valid render context pointers"); return nullptr;
  }
  PyObject *sequence = PySequence_Fast(pypixels, "Volume camera requests must be a sequence");
  if (!sequence) { return nullptr; }
  const Py_ssize_t count = PySequence_Fast_GET_SIZE(sequence);
  if (count < 1 || count > 4096) {
    Py_DECREF(sequence); PyErr_SetString(PyExc_ValueError, "Volume batch accepts1..4096 actual pixels, not a bounce limit"); return nullptr;
  }
  vector<HybridCameraSample> pixels;
  for (Py_ssize_t i = 0; i < count; i++) {
    HybridCameraSample sample;
    if (!PyArg_ParseTuple(PySequence_Fast_GET_ITEM(sequence, i), "iii", &sample.x, &sample.y, &sample.sample)) {
      Py_DECREF(sequence); return nullptr;
    }
    pixels.push_back(sample);
  }
  Py_DECREF(sequence);
  BlenderSession session(*engine, *preferences, *data, false);
  vector<HybridVolumeCapture> results;
  string error;
  bool success = false;
  python_thread_state_save(&session.python_thread_state);
  try { success = session.hybrid_volume_capture(*depsgraph, pixels, results, error, observer != 0, fault); }
  catch (const std::exception &e) { error = e.what(); }
  catch (...) { error = "Unknown native volume capture exception"; }
  python_thread_state_restore(&session.python_thread_state);
  if (!success) { PyErr_SetString(PyExc_RuntimeError, error.c_str()); return nullptr; }
  PyObject *list = PyList_New(results.size());
  if (!list) { return nullptr; }
  for (size_t i = 0; i < results.size(); i++) {
    PyObject *capture = volume_py_capture(results[i]);
    if (!capture) { Py_DECREF(list); return nullptr; }
    PyList_SET_ITEM(list, i, capture);
  }
  return list;
}

CCL_NAMESPACE_END
