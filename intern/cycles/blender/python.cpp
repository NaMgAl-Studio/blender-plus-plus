/* SPDX-FileCopyrightText: 2011-2022 Blender Foundation
 *
 * SPDX-License-Identifier: Apache-2.0 */

#include <Python.h>
#include <cmath>

#include "blender/CCL_api.h"

#include "blender/device.h"
#include "blender/hybrid_volume.h"
#include "blender/session.h"
#include "blender/sync.h"
#include "blender/util.h"

#include "session/denoising.h"
#include "session/merge.h"

#include "util/colorspace.h"
#include "util/debug.h"
#include "util/guiding.h"
#include "util/image_maketx.h"
#include "util/image_metadata.h"
#include "util/log.h"
#include "util/openimagedenoise.h"
#include "util/path.h"
#include "util/string.h"
#include "util/task.h"
#include "util/types.h"

#include "GPU_state.hh"
#include "eevee_hybrid_query.hh"

#include "DNA_screen_types.h"

#include "scene/osl.h"

#ifdef WITH_METAL
#  include "device/metal/device.h"
#endif

CCL_NAMESPACE_BEGIN

namespace {

/* Flag describing whether debug flags were synchronized from scene. */
bool debug_flags_set = false;

void *pylong_as_voidptr_typesafe(PyObject *object)
{
  if (object == Py_None) {
    return nullptr;
  }
  return PyLong_AsVoidPtr(object);
}

PyObject *pyunicode_from_string(const char *str)
{
  /* Ignore errors if device API returns invalid UTF8 strings. */
  return PyUnicode_DecodeUTF8(str, strlen(str), "ignore");
}

/* Synchronize debug flags from a given Blender scene.
 * Return truth when device list needs invalidation.
 */
void debug_flags_sync_from_scene(blender::Scene &b_scene)
{
  DebugFlagsRef flags = DebugFlags();
  blender::PointerRNA scene_rna_ptr = RNA_id_pointer_create(&b_scene.id);
  blender::PointerRNA cscene = RNA_pointer_get(&scene_rna_ptr, "cycles");
  /* Synchronize CPU flags. */
  flags.cpu.avx2 = get_boolean(cscene, "debug_use_cpu_avx2");
  flags.cpu.sse42 = get_boolean(cscene, "debug_use_cpu_sse42");
  flags.cpu.bvh_layout = (BVHLayout)get_enum(cscene, "debug_bvh_layout");
  /* Synchronize CUDA flags. */
  flags.cuda.adaptive_compile = get_boolean(cscene, "debug_use_cuda_adaptive_compile");
  flags.hip.adaptive_compile = get_boolean(cscene, "debug_use_hip_adaptive_compile");
  flags.metal.adaptive_compile = get_boolean(cscene, "debug_use_metal_adaptive_compile");
  /* Synchronize OptiX flags. */
  flags.optix.use_debug = get_boolean(cscene, "debug_use_optix_debug");
  /* Synchronize Texture Cache flags. */
  flags.texture_cache.use_eviction = get_boolean(cscene, "debug_use_texture_cache_eviction");
  flags.texture_cache.preserve_unused = get_int(cscene, "debug_texture_cache_preserve_unused");
}

/* Reset debug flags to default values.
 * Return truth when device list needs invalidation.
 */
void debug_flags_reset()
{
  DebugFlagsRef flags = DebugFlags();
  flags.reset();
}

} /* namespace */

void python_thread_state_save(void **python_thread_state)
{
  *python_thread_state = (void *)PyEval_SaveThread();
}

void python_thread_state_restore(void **python_thread_state)
{
  PyEval_RestoreThread((PyThreadState *)*python_thread_state);
  *python_thread_state = nullptr;
}

static const char *PyC_UnicodeAsBytes(PyObject *py_str, PyObject **coerce)
{
  const char *result = PyUnicode_AsUTF8(py_str);
  if (result) {
    /* 99% of the time this is enough but we better support non unicode
     * chars since blender doesn't limit this.
     */
    return result;
  }
  PyErr_Clear();
  if (PyBytes_Check(py_str)) {
    return PyBytes_AS_STRING(py_str);
  }

  *coerce = PyUnicode_EncodeFSDefault(py_str);
  if (*coerce) {
    return PyBytes_AS_STRING(*coerce);
  }
  /* Clear the error, so Cycles can be at least used without
   * GPU and OSL support,
   */
  PyErr_Clear();
  return "";
}

static PyObject *init_func(PyObject * /*self*/, PyObject *args)
{
  PyObject *path;
  PyObject *user_path;
  int headless;

  if (!PyArg_ParseTuple(args, "OOi", &path, &user_path, &headless)) {
    return nullptr;
  }

  PyObject *path_coerce = nullptr;
  PyObject *user_path_coerce = nullptr;
  path_init(PyC_UnicodeAsBytes(path, &path_coerce),
            PyC_UnicodeAsBytes(user_path, &user_path_coerce));
  Py_XDECREF(path_coerce);
  Py_XDECREF(user_path_coerce);

  BlenderSession::headless = headless;

  Py_RETURN_NONE;
}

static PyObject *exit_func(PyObject * /*self*/, PyObject * /*args*/)
{
#ifdef WITH_METAL
  device_metal_exit();
#endif

  ColorSpaceManager::free_memory();
  OSLManager::free_memory();
  TaskScheduler::free_memory();
  Device::free_memory();
  Py_RETURN_NONE;
}

static PyObject *create_func(PyObject * /*self*/, PyObject *args)
{
  PyObject *pyengine;
  PyObject *pypreferences;
  PyObject *pydata;
  PyObject *pyscreen;
  PyObject *pyregion;
  PyObject *pyv3d;
  PyObject *pyrv3d;
  int preview_osl;

  if (!PyArg_ParseTuple(args,
                        "OOOOOOOi",
                        &pyengine,
                        &pypreferences,
                        &pydata,
                        &pyscreen,
                        &pyregion,
                        &pyv3d,
                        &pyrv3d,
                        &preview_osl))
  {
    return nullptr;
  }

  /* RNA */
  blender::ID *bScreen = (blender::ID *)PyLong_AsVoidPtr(pyscreen);

  blender::RenderEngine *engine = static_cast<blender::RenderEngine *>(PyLong_AsVoidPtr(pyengine));
  blender::UserDef *preferences = static_cast<blender::UserDef *>(PyLong_AsVoidPtr(pypreferences));
  blender::Main *data = static_cast<blender::Main *>(PyLong_AsVoidPtr(pydata));
  blender::View3D *v3d = static_cast<blender::View3D *>(pylong_as_voidptr_typesafe(pyv3d));
  blender::ARegion *region = static_cast<blender::ARegion *>(pylong_as_voidptr_typesafe(pyregion));

  /* create session */
  BlenderSession *session;

  if (region) {
    blender::RegionView3D *rv3d = static_cast<blender::RegionView3D *>(region->regiondata);
    /* interactive viewport session */
    const int width = region->winx;
    const int height = region->winy;

    session = new BlenderSession(*engine,
                                 *preferences,
                                 *data,
                                 blender::id_cast<blender::bScreen *>(bScreen),
                                 v3d,
                                 rv3d,
                                 width,
                                 height);
  }
  else {
    /* offline session or preview render */
    session = new BlenderSession(*engine, *preferences, *data, preview_osl);
  }

  return PyLong_FromVoidPtr(session);
}

static PyObject *free_func(PyObject * /*self*/, PyObject *value)
{
  delete (BlenderSession *)PyLong_AsVoidPtr(value);

  Py_RETURN_NONE;
}

static PyObject *render_func(PyObject * /*self*/, PyObject *args)
{
  PyObject *pysession;
  PyObject *pydepsgraph;

  if (!PyArg_ParseTuple(args, "OO", &pysession, &pydepsgraph)) {
    return nullptr;
  }

  BlenderSession *session = (BlenderSession *)PyLong_AsVoidPtr(pysession);
  blender::Depsgraph *b_depsgraph = static_cast<blender::Depsgraph *>(
      PyLong_AsVoidPtr(pydepsgraph));

  /* Allow Blender to execute other Python scripts. */
  python_thread_state_save(&session->python_thread_state);

  session->render(*b_depsgraph);

  python_thread_state_restore(&session->python_thread_state);

  Py_RETURN_NONE;
}

/* The prototype owns a fresh Cycles session, so it cannot mutate an existing render or
 * accidentally leave placeholder EV shaders in a subsequent production Cycles render.
 * Queries are (Px,Py,Pz,Dx,Dy,Dz,tmin,tmax,time,dP,dD,seed,sample,bounce,transparent,
 *              diffuse,glossy,transmission). Only shadow surface response is exposed. */
/* Real integrator camera samples, not caller-specified rays or bounce labels.
 * pixels are (x, y, sample); barriers 4/5 cancel/change epoch after native
 * CY shadow shader + GPU preflight but before the first atlas commit. */
static bool read_hybrid_raycast_probe(PyObject *value, HybridRaycastProbe &probe)
{
  if (!PyDict_Check(value)) { PyErr_SetString(PyExc_ValueError, "Raycast probe must be a dictionary"); return false; }
  const char *allowed[] = {"direction","length","caller_position","position","only_local","min_bounce","bump_filter_width","attributes","test_omit_attribute_sync"};
  Py_ssize_t cursor = 0; PyObject *key, *entry;
  while (PyDict_Next(value,&cursor,&key,&entry)) {
    const char *name = PyUnicode_Check(key) ? PyUnicode_AsUTF8(key) : nullptr;
    bool known = false; if (name) { for (const char *item : allowed) { known |= strcmp(name,item)==0; } }
    if (!known) { PyErr_SetString(PyExc_ValueError,"Unknown Raycast probe field"); return false; }
  }
  const auto number = [](PyObject *v, float &result) {
    if (!v || PyBool_Check(v) || (!PyLong_Check(v) && !PyFloat_Check(v))) { return false; }
    const double n = PyFloat_AsDouble(v); result = float(n);
    return !PyErr_Occurred() && std::isfinite(n) && std::isfinite(result);
  };
  const auto vec = [&](PyObject *v, float3 &result) {
    PyObject *s = v ? PySequence_Fast(v, "Raycast vector requires three numbers") : nullptr;
    if (!s) { return false; }
    bool valid = PySequence_Fast_GET_SIZE(s) == 3;
    for (int i = 0; valid && i < 3; i++) { valid = number(PySequence_Fast_GET_ITEM(s,i), result[i]); }
    Py_DECREF(s); return valid;
  };
  if (!vec(PyDict_GetItemString(value,"direction"),probe.direction) ||
      !number(PyDict_GetItemString(value,"length"),probe.distance)) {
    if (!PyErr_Occurred()) { PyErr_SetString(PyExc_ValueError,"Raycast direction/length must be finite explicit values"); }
    return false;
  }
  for (const auto &[key, target] : {std::pair{"caller_position", &probe.use_caller_position},
                                   std::pair{"only_local", &probe.only_local}}) {
    PyObject *v = PyDict_GetItemString(value,key);
    if (v) {
      if (!PyBool_Check(v)) { PyErr_SetString(PyExc_ValueError,"Raycast flags must be bool"); return false; }
      *target = v == Py_True;
    }
  }
  PyObject *min = PyDict_GetItemString(value,"min_bounce");
  if (min) {
    if (!PyLong_Check(min) || PyBool_Check(min)) { PyErr_SetString(PyExc_ValueError,"Raycast min_bounce must be integer"); return false; }
    const long long n = PyLong_AsLongLong(min);
    if (PyErr_Occurred() || n < 0 || n > UINT32_MAX) { if (!PyErr_Occurred()) { PyErr_SetString(PyExc_ValueError,"Invalid Raycast min_bounce"); } return false; }
    probe.min_bounce = uint32_t(n);
  }
  if (!probe.use_caller_position && !vec(PyDict_GetItemString(value,"position"),probe.position)) {
    if (!PyErr_Occurred()) { PyErr_SetString(PyExc_ValueError,"Explicit raycast position required"); } return false;
  }
  PyObject *bump = PyDict_GetItemString(value,"bump_filter_width");
  if (bump && (!number(bump,probe.bump_filter_width) || probe.bump_filter_width < 0)) {
    PyErr_SetString(PyExc_ValueError,"Invalid Raycast bump_filter_width"); return false;
  }
  PyObject *items = PyDict_GetItemString(value,"attributes");
  if (items) {
    PyObject *s = PySequence_Fast(items,"Raycast attributes must be a sequence"); if (!s) { return false; }
    for (Py_ssize_t i = 0; i < PySequence_Fast_GET_SIZE(s); i++) {
      const char *name = nullptr; PyObject *type_object = nullptr;
      if (!PyArg_ParseTuple(PySequence_Fast_GET_ITEM(s,i),"sO",&name,&type_object) ||
          !name[0] || !PyLong_Check(type_object) || PyBool_Check(type_object)) {
        Py_DECREF(s); if (!PyErr_Occurred()) { PyErr_SetString(PyExc_ValueError,"Raycast attribute requires name and native integer type 0-vector/1-float/2-alpha (not bool)"); } return false;
      }
      const long type = PyLong_AsLong(type_object);
      if (PyErr_Occurred() || type < 0 || type > 2) {
        Py_DECREF(s); if (!PyErr_Occurred()) { PyErr_SetString(PyExc_ValueError,"Invalid Raycast attribute native type"); } return false;
      }
      probe.attributes.push_back({name,uint8_t(type)});
    }
    Py_DECREF(s);
  }
  /* Fault injection is confined to this explicit debug endpoint's fresh session.
   * It removes a real native descriptor, not a forged result or a default value. */
  PyObject *omit = PyDict_GetItemString(value,"test_omit_attribute_sync");
  if (omit) {
    Py_ssize_t length = 0;
    const char *name = PyUnicode_Check(omit) ? PyUnicode_AsUTF8AndSize(omit,&length) : nullptr;
    if (!name || length == 0 || size_t(length) != strlen(name)) {
      if (!PyErr_Occurred()) { PyErr_SetString(PyExc_ValueError,"Raycast test omission requires a nonempty attribute name"); } return false;
    }
    probe.test_omit_attribute_sync = name;
  }
  return true;
}
static PyObject *debug_hybrid_subsurface_generate_func(PyObject * /*self*/, PyObject *args)
{
  PyObject *pydepsgraph, *pyview, *pyprojection, *pydirectory;
  int width, height, samples;
  if (!PyArg_ParseTuple(args, "OiiOOiO", &pydepsgraph, &width, &height, &pyview,
                        &pyprojection, &samples, &pydirectory)) { return nullptr; }
  auto *depsgraph = static_cast<blender::Depsgraph *>(PyLong_AsVoidPtr(pydepsgraph));
  Py_ssize_t length = 0;
  const char *directory = PyUnicode_Check(pydirectory) ? PyUnicode_AsUTF8AndSize(pydirectory, &length) : nullptr;
  if (PyErr_Occurred()) { return nullptr; }
  if (!depsgraph || width < 1 || height < 1 || samples < 1 || !directory ||
      length < 1 || size_t(length) != strlen(directory)) {
    PyErr_SetString(PyExc_ValueError, "Native SSS generation requires positive extent/samples, render depsgraph and output path"); return nullptr;
  }
  blender::eevee::HybridSubsurfaceGenerateRequest request;
  request.extent = blender::int2(width, height); request.sample_count = samples;
  request.output_directory = directory;
  const auto read_matrix = [](PyObject *value, blender::float4x4 &matrix) {
    PyObject *seq = PySequence_Fast(value, "Matrix must contain16 finite column-major values");
    if (!seq) { return false; }
    if (PySequence_Fast_GET_SIZE(seq) != 16) {
      Py_DECREF(seq); PyErr_SetString(PyExc_ValueError, "Matrix must contain exactly16 values"); return false;
    }
    for (int i = 0; i < 16; i++) {
      matrix.base_ptr()[i] = float(PyFloat_AsDouble(PySequence_Fast_GET_ITEM(seq, i)));
      if (PyErr_Occurred()) { Py_DECREF(seq); return false; }
    }
    Py_DECREF(seq); return true;
  };
  if (!read_matrix(pyview, request.view_matrix) || !read_matrix(pyprojection, request.projection_matrix)) { return nullptr; }
  blender::eevee::HybridSubsurfaceGenerateResult result;
  string error; void *thread_state = nullptr; python_thread_state_save(&thread_state);
  try { result = blender::eevee::hybrid_subsurface_generate(depsgraph, request); }
  catch (const std::exception &exception) { error = exception.what(); }
  python_thread_state_restore(&thread_state);
  if (!error.empty()) { PyErr_SetString(PyExc_RuntimeError, error.c_str()); return nullptr; }
  return Py_BuildValue("{s:s,s:I,s:I,s:I,s:I,s:I,s:I,s:I,s:O}", "status", result.status.c_str(),
      "width", result.width, "height", result.height, "sample_count", result.sample_count,
      "observed_samples", result.observed_samples, "sample_len", result.sample_len,
      "object_id_bits", result.object_id_bits, "native_ev_slot_syncs", result.native_ev_slot_syncs,
      "reference_buffers_loaded", Py_False);
}

static PyObject *debug_hybrid_subsurface_replay_func(PyObject * /*self*/, PyObject *args)
{
  PyObject *pydepsgraph,*pymeta;
  if (!PyArg_ParseTuple(args,"OO",&pydepsgraph,&pymeta)) { return nullptr; }
  auto *depsgraph=static_cast<blender::Depsgraph *>(PyLong_AsVoidPtr(pydepsgraph));
  Py_ssize_t length=0;
  const char *meta=PyUnicode_Check(pymeta) ? PyUnicode_AsUTF8AndSize(pymeta,&length) : nullptr;
  if (PyErr_Occurred()) { return nullptr; }
  if (!depsgraph || !meta || length<1 || size_t(length)!=strlen(meta)) {
    PyErr_SetString(PyExc_ValueError,"Original SSS replay requires a render depsgraph and nonempty metadata path"); return nullptr;
  }
  blender::eevee::HybridSubsurfaceReplayResult result;
  string error; void *thread_state=nullptr;
  python_thread_state_save(&thread_state);
  try { result=blender::eevee::hybrid_subsurface_replay(depsgraph,meta); }
  catch (const std::exception &exception) { error=exception.what(); }
  python_thread_state_restore(&thread_state);
  if (!error.empty()) { PyErr_SetString(PyExc_RuntimeError,error.c_str()); return nullptr; }
  return Py_BuildValue("{s:s,s:I,s:I,s:I,s:I,s:O,s:K,s:K,s:K,s:K}",
      "status",result.status.c_str(),"width",result.width,"height",result.height,
      "sample_len",result.sample_len,"object_id_bits",result.object_id_bits,
      "use_split_radiance",result.use_split_radiance?Py_True:Py_False,
      "direct_compared",static_cast<unsigned long long>(result.direct_compared),
      "direct_mismatches",static_cast<unsigned long long>(result.direct_mismatches),
      "indirect_compared",static_cast<unsigned long long>(result.indirect_compared),
      "indirect_mismatches",static_cast<unsigned long long>(result.indirect_mismatches));
}

static PyObject *debug_hybrid_source_index_boundaries_func(PyObject * /*self*/, PyObject *args)
{
  PyObject *pydepsgraph;
  if (!PyArg_ParseTuple(args, "O", &pydepsgraph)) { return nullptr; }
  auto *depsgraph = static_cast<blender::Depsgraph *>(PyLong_AsVoidPtr(pydepsgraph));
  if (PyErr_Occurred()) { return nullptr; }
  if (!depsgraph) { PyErr_SetString(PyExc_ValueError, "Render depsgraph pointer is required"); return nullptr; }
  blender::eevee::HybridSourceIndexBoundaryResult result;
  string error;
  void *thread_state = nullptr;
  python_thread_state_save(&thread_state);
  try { result = blender::eevee::hybrid_source_index_boundaries(depsgraph); }
  catch (const std::exception &exception) { error = exception.what(); }
  python_thread_state_restore(&thread_state);
  if (!error.empty()) { PyErr_SetString(PyExc_RuntimeError, error.c_str()); return nullptr; }
  PyObject *cases = PyList_New(result.cases.size());
  if (!cases) { return nullptr; }
  for (size_t i = 0; i < result.cases.size(); i++) {
    const auto &test = result.cases[i];
    PyObject *item = Py_BuildValue(
        "{s:s,s:s,s:I,s:I,s:I,s:I,s:I,s:I,s:I,s:I,s:I,s:I,s:K,s:K}",
        "name", test.name.c_str(), "status", test.status.c_str(),
        "index_count", test.index_count, "index_start", test.index_start,
        "index_base", test.index_base, "index_bits", test.index_bits,
        "groups_x", test.groups_x, "groups_y", test.groups_y,
        "expected_first", test.expected_first, "actual_first", test.actual_first,
        "expected_last", test.expected_last, "actual_last", test.actual_last,
        "compared_count", static_cast<unsigned long long>(test.compared_count),
        "mismatch_count", static_cast<unsigned long long>(test.mismatch_count));
    if (!item) { Py_DECREF(cases); return nullptr; }
    PyList_SET_ITEM(cases, i, item);
  }
  PyObject *dict = Py_BuildValue("{s:s,s:I,s:I,s:I,s:K,s:O}",
      "status", result.status.c_str(), "max_groups_x", result.max_groups_x,
      "max_groups_y", result.max_groups_y, "production_row_groups", result.production_row_groups,
      "max_storage_bytes", static_cast<unsigned long long>(result.max_storage_bytes),
      "cases", cases);
  Py_DECREF(cases);
  return dict;
}

static PyObject *debug_hybrid_native_paths_func(PyObject * /*self*/, PyObject *args)
{
  PyObject *pyengine, *pypreferences, *pydata, *pydepsgraph, *pypixels, *pyraycast = Py_None;
  int barrier = 0, light_owner = 0, eevee_lighting = 0, source_coverage = 1, source_resource_gap = 0;
  int shadow_policy_id = 1, shadow_policy_version = 1, world_owner = 0, probe_diagnostic = 0;
  int forward_view = 0;
  if (!PyArg_ParseTuple(args, "OOOOO|iiiOiiiiiii", &pyengine, &pypreferences, &pydata, &pydepsgraph, &pypixels, &barrier, &light_owner, &eevee_lighting, &pyraycast, &source_coverage, &source_resource_gap, &shadow_policy_id, &shadow_policy_version, &world_owner, &probe_diagnostic, &forward_view)) {
    return nullptr;
  }
  if (forward_view != 0 && forward_view != 1) {
    PyErr_SetString(PyExc_ValueError,"Native forward view must be explicit0 or1"); return nullptr;
  }
  if (probe_diagnostic < 0 || probe_diagnostic > 3) {
    PyErr_SetString(PyExc_ValueError,"Native probe diagnostic must be 0(normal),1(delayed),2(cancel),3(resync)"); return nullptr;
  }
  if (world_owner != 0 && world_owner != 2) {
    PyErr_SetString(PyExc_ValueError,"Native world owner must be explicit0(unassigned) or2(canonical CPU with contribution ledger)"); return nullptr;
  }
  if ((shadow_policy_id != 0 && shadow_policy_id != 1) || shadow_policy_version != 1) {
    PyErr_SetString(PyExc_ValueError,"Shadow policy must be explicit Source0/Enhanced1 at version1");return nullptr;
  }
  if (source_resource_gap != 0 && source_resource_gap != 65535) {
    PyErr_SetString(PyExc_ValueError, "Source resource gap must be explicitly 0 or 65535"); return nullptr;
  }
  if (source_coverage != 0 && source_coverage != 1) {
    PyErr_SetString(PyExc_ValueError, "Native Source coverage control must be explicitly 0 or 1"); return nullptr;
  }
  if (barrier < 0 || barrier > 5) { PyErr_SetString(PyExc_ValueError, "Unknown native path waiting barrier"); return nullptr; }
  if (light_owner != 0 && light_owner != 2) {
    PyErr_SetString(PyExc_ValueError, "Native light owner must be explicitly 2 (canonical CPU Cycles prototype) or 0 (unassigned)"); return nullptr;
  }
  if (eevee_lighting != 0 && eevee_lighting != 1) {
    PyErr_SetString(PyExc_ValueError, "Native EV lighting mode must be explicitly 0 or 1"); return nullptr;
  }
  auto *engine = static_cast<blender::RenderEngine *>(PyLong_AsVoidPtr(pyengine));
  auto *preferences = static_cast<blender::UserDef *>(PyLong_AsVoidPtr(pypreferences));
  auto *data = static_cast<blender::Main *>(PyLong_AsVoidPtr(pydata));
  auto *depsgraph = static_cast<blender::Depsgraph *>(PyLong_AsVoidPtr(pydepsgraph));
  if (PyErr_Occurred()) { return nullptr; }
  if (!engine || !preferences || !data || !depsgraph) {
    PyErr_SetString(PyExc_ValueError, "Native path context pointers must be valid"); return nullptr;
  }
  PyObject *sequence = PySequence_Fast(pypixels, "Native pixels must be a sequence");
  if (!sequence) { return nullptr; }
  const Py_ssize_t count = PySequence_Fast_GET_SIZE(sequence);
  if (count < 1 || count > 4096) {
    Py_DECREF(sequence); PyErr_SetString(PyExc_ValueError, "Native path batch accepts 1..4096 pixels, not a depth limit"); return nullptr;
  }
  vector<HybridCameraSample> pixels;
  for (Py_ssize_t i = 0; i < count; i++) {
    HybridCameraSample pixel;
    if (!PyArg_ParseTuple(PySequence_Fast_GET_ITEM(sequence, i), "iii", &pixel.x, &pixel.y, &pixel.sample)) {
      Py_DECREF(sequence); return nullptr;
    }
    if (pixel.x < 0 || pixel.y < 0 || pixel.sample < 0) {
      Py_DECREF(sequence); PyErr_SetString(PyExc_ValueError, "Pixel coordinates/sample must be nonnegative"); return nullptr;
    }
    pixels.push_back(pixel);
  }
  Py_DECREF(sequence);
  vector<HybridRaycastProbe> probes;
  if (pyraycast != Py_None) {
    PyObject *s = PySequence_Fast(pyraycast,"Raycast probes must match native pixels"); if (!s) { return nullptr; }
    if (PySequence_Fast_GET_SIZE(s) != count) { Py_DECREF(s); PyErr_SetString(PyExc_ValueError,"Raycast probe count must equal native pixel count"); return nullptr; }
    for (Py_ssize_t i = 0; i < count; i++) {
      HybridRaycastProbe probe;
      if (!read_hybrid_raycast_probe(PySequence_Fast_GET_ITEM(s,i),probe)) { Py_DECREF(s); return nullptr; }
      probes.push_back(probe);
    }
    Py_DECREF(s);
  }
  BlenderSession session(*engine, *preferences, *data, false);
  vector<HybridNativePathResult> results;
  string error;
  python_thread_state_save(&session.python_thread_state);
  bool success = false;
  try { success = session.hybrid_native_paths(*depsgraph, pixels, results, error, barrier, light_owner, eevee_lighting != 0, pyraycast == Py_None ? nullptr : &probes, source_coverage != 0, uint32_t(source_resource_gap), uint32_t(shadow_policy_id), uint32_t(shadow_policy_version), world_owner, probe_diagnostic, forward_view); }
  catch (const std::exception &exception) { error = exception.what(); }
  python_thread_state_restore(&session.python_thread_state);
  if (!success) { PyErr_SetString(PyExc_RuntimeError, error.c_str()); return nullptr; }
  PyObject *list = PyList_New(results.size());
  if (!list) { return nullptr; }
  const auto set = [](PyObject *dict, const char *key, PyObject *value) {
    if (!value) { return false; }
    const bool ok = PyDict_SetItemString(dict, key, value) == 0; Py_DECREF(value); return ok;
  };
  for (size_t i = 0; i < results.size(); i++) {
    const auto &r = results[i];
    PyObject *item = PyDict_New(), *events = PyList_New(r.events.size());
    if (!item || !events) { Py_XDECREF(item); Py_XDECREF(events); Py_DECREF(list); return nullptr; }
    bool valid = set(item, "status", PyUnicode_FromString(r.status.c_str())) &&
        set(item, "epoch", PyLong_FromUnsignedLongLong(r.epoch)) && set(item, "time", PyFloat_FromDouble(r.time)) &&
        set(item, "pixel", Py_BuildValue("(iii)", r.pixel.x, r.pixel.y, r.pixel.sample)) &&
        set(item, "combined", Py_BuildValue("(ffff)", r.combined.x, r.combined.y, r.combined.z, r.combined.w));
    if (r.contribution_tracking && valid) {
      PyObject *ledger=PyDict_New(), *rows=PyList_New(r.contributions.records().size());
      if (!ledger || !rows) { Py_XDECREF(ledger); Py_XDECREF(rows); Py_DECREF(item); Py_DECREF(events); Py_DECREF(list); return nullptr; }
      valid=set(ledger,"version",PyLong_FromLong(1)) &&
          set(ledger,"world_owner",PyLong_FromLong(2)) &&
          set(ledger,"world_uid",PyLong_FromUnsignedLongLong(r.contribution_world_uid)) &&
          set(ledger,"semantic",PyUnicode_FromString("ORIGINAL_SINGLE_FILM_WRITE_OBSERVATIONS_NOT_EMISSIVE_REGISTRATION_OR_ADDITIVE_PASSES"));
      for (size_t n=0; n<r.contributions.records().size() && valid; n++) {
        const auto &c=r.contributions.records()[n];
        PyObject *row=PyDict_New(); if (!row) { valid=false; break; }
        valid=set(row,"operation",PyLong_FromUnsignedLongLong(c.operation)) &&
            set(row,"epoch",PyLong_FromUnsignedLongLong(c.epoch)) && set(row,"generation",PyLong_FromUnsignedLongLong(c.generation)) &&
            set(row,"path_id",PyLong_FromUnsignedLongLong(c.path_id)) && set(row,"sample",PyLong_FromUnsignedLong(c.sample)) &&
            set(row,"backend",PyLong_FromLong(c.backend)) && set(row,"estimator",PyLong_FromLong(uint8_t(c.estimator))) &&
            set(row,"material_id",PyLong_FromUnsignedLongLong(c.material_id)) && set(row,"world_uid",PyLong_FromUnsignedLongLong(c.world_uid)) &&
            set(row,"native_kernel",PyLong_FromLong(c.native_kernel)) && set(row,"shadow_state",PyLong_FromLong(c.shadow_state)) &&
            set(row,"native_light_object",PyLong_FromLong(c.native_light_object)) && set(row,"native_light_primitive",PyLong_FromLong(c.native_light_primitive)) &&
            set(row,"bounce",PyLong_FromUnsignedLong(c.bounce)) && set(row,"transparent_bounce",PyLong_FromUnsignedLong(c.transparent_bounce)) &&
            set(row,"flags",PyLong_FromUnsignedLong(c.flags)) && set(row,"rng_pixel",PyLong_FromUnsignedLong(c.rng_pixel)) &&
            set(row,"rng_dimension",PyLong_FromUnsignedLong(c.rng_dimension)) &&
            set(row,"frame_time",PyFloat_FromDouble(c.frame_time)) && set(row,"ray_time",PyFloat_FromDouble(c.ray_time)) && set(row,"mis_pdf",PyFloat_FromDouble(c.mis_pdf)) &&
            set(row,"before",Py_BuildValue("(ffff)",c.before[0],c.before[1],c.before[2],c.before[3])) &&
            set(row,"after",Py_BuildValue("(ffff)",c.after[0],c.after[1],c.after[2],c.after[3])) &&
            set(row,"delta",Py_BuildValue("(dddd)",c.delta[0],c.delta[1],c.delta[2],c.delta[3]));
        PyList_SET_ITEM(rows,n,row);
      }
      valid=set(ledger,"records",rows) && valid;
      valid=set(item,"contribution_ledger",ledger) && valid;
    }
    if (r.raycast_probe && valid) {
      const auto &q = r.raycast;
      PyObject *rc = PyDict_New(), *attrs = PyList_New(q.attributes.size());
      if (!rc || !attrs) { Py_XDECREF(rc); Py_XDECREF(attrs); Py_DECREF(item); Py_DECREF(events); Py_DECREF(list); return nullptr; }
      valid = set(rc,"status",PyUnicode_FromString(q.status.c_str())) &&
          set(rc,"actual_executor",PyUnicode_FromString("ORIGINAL_CYCLES_SVM_RAYCAST_AND_ATTRIBUTE_HELPER")) &&
          set(rc,"is_hit",PyBool_FromLong(q.native.status == HybridRaycastStatus::Hit)) &&
          set(rc,"self_hit",PyBool_FromLong(q.native.self_hit)) &&
          set(rc,"hit_distance",PyFloat_FromDouble(q.native.hit_distance)) &&
          set(rc,"position",Py_BuildValue("(fff)",q.native.hit_position.x,q.native.hit_position.y,q.native.hit_position.z)) &&
          set(rc,"normal",Py_BuildValue("(fff)",q.native.hit_normal.x,q.native.hit_normal.y,q.native.hit_normal.z)) &&
          set(rc,"instance_id",PyLong_FromUnsignedLongLong(q.instance_id)) &&
          set(rc,"primitive_id",PyLong_FromUnsignedLongLong(q.primitive_id)) &&
          set(rc,"material_id",PyLong_FromUnsignedLongLong(q.material_id)) &&
          set(rc,"backend",PyLong_FromLong(q.backend));
      for (size_t a = 0; a < q.attributes.size() && valid; a++) {
        PyObject *attr = PyDict_New(); if (!attr) { valid=false; break; }
        valid = set(attr,"name",PyUnicode_FromString(q.attribute_names[a].c_str())) &&
            set(attr,"found",PyBool_FromLong(q.attributes[a].found)) &&
            set(attr,"value",Py_BuildValue("(fff)",q.attributes[a].value.x,q.attributes[a].value.y,q.attributes[a].value.z));
        PyList_SET_ITEM(attrs,a,attr);
      }
      valid = set(rc,"attributes",attrs) && valid;
      valid = set(item,"raycast",rc) && valid;
    }
    for (size_t j = 0; j < r.events.size() && valid; j++) {
      const auto &e = r.events[j];
      PyObject *entry = PyDict_New();
      if (!entry) { valid = false; break; }
      valid = set(entry, "status", PyUnicode_FromString(e.status.c_str())) &&
          set(entry, "shadow_event", PyBool_FromLong(e.shadow_event)) &&
          set(entry, "joint_shadow_event", PyBool_FromLong(e.joint_shadow_event)) &&
          set(entry, "light_source_id", PyLong_FromUnsignedLongLong(e.light_source_id)) &&
          set(entry, "receiver_id", PyLong_FromUnsignedLongLong(e.receiver_id)) &&
          set(entry, "joint_shadow_segment_count", PyLong_FromUnsignedLong(e.joint_shadow_segment_count)) &&
          set(entry, "joint_visibility_replayed", PyBool_FromLong(e.joint_visibility_replayed)) &&
          set(entry, "shadow_state", PyLong_FromLong(e.shadow_state)) &&
          set(entry, "shadow_hit", PyLong_FromLong(e.shadow_hit)) &&
          set(entry, "light_sample_id", PyLong_FromUnsignedLongLong(e.light_sample_id)) &&
          set(entry, "light_object", PyLong_FromLong(e.light_object)) &&
          set(entry, "light_primitive", PyLong_FromLong(e.light_primitive)) &&
          set(entry, "shadow_policy_id", PyLong_FromUnsignedLong(e.shadow_policy_id)) &&
          set(entry, "shadow_policy_version", PyLong_FromUnsignedLong(e.shadow_policy_version)) &&
          set(entry, "shadow_owner", PyLong_FromUnsignedLong(e.shadow_owner)) &&
          set(entry, "shadow_sample_count", PyLong_FromUnsignedLong(e.shadow_sample_count)) &&
          set(entry, "node_semantics", PyLong_FromLong(e.node_semantics)) &&
          set(entry, "node_visibility", PyLong_FromUnsignedLong(e.node_visibility)) &&
          set(entry, "node_flags", PyLong_FromUnsignedLong(e.node_flags)) &&
          set(entry, "node_bounces", Py_BuildValue("(IIIIIII)", e.node_bounces[0], e.node_bounces[1], e.node_bounces[2], e.node_bounces[3], e.node_bounces[4], e.node_bounces[5], e.node_bounces[6])) &&
          set(entry, "backend", PyLong_FromLong(e.backend)) && set(entry, "shader", PyLong_FromLong(e.shader)) &&
          set(entry, "instance_id", PyLong_FromUnsignedLongLong(e.instance_id)) &&
          set(entry, "primitive_id", PyLong_FromUnsignedLongLong(e.primitive_id)) &&
          set(entry, "material_id", PyLong_FromUnsignedLongLong(e.material_id)) &&
          set(entry, "bounce", PyLong_FromLong(e.bounce)) &&
          set(entry, "transparent_bounce", PyLong_FromLong(e.transparent_bounce)) &&
          set(entry, "glossy_bounce", PyLong_FromLong(e.glossy_bounce)) &&
          set(entry, "transmission_bounce", PyLong_FromLong(e.transmission_bounce)) &&
          set(entry, "rng_pixel", PyLong_FromUnsignedLong(e.rng_pixel)) &&
          set(entry, "rng_offset", PyLong_FromUnsignedLong(e.rng_offset)) &&
          set(entry, "mis_pdf", PyFloat_FromDouble(e.mis_pdf)) && set(entry, "min_pdf", PyFloat_FromDouble(e.min_pdf)) &&
          set(entry, "ray_time", PyFloat_FromDouble(e.time)) && set(entry, "dP", PyFloat_FromDouble(e.dP)) &&
          set(entry, "dD", PyFloat_FromDouble(e.dD)) &&
          set(entry, "position", Py_BuildValue("(fff)", e.position.x, e.position.y, e.position.z)) &&
          set(entry, "direction", Py_BuildValue("(fff)", e.direction.x, e.direction.y, e.direction.z)) &&
          set(entry, "throughput", Py_BuildValue("(fff)", e.throughput.x, e.throughput.y, e.throughput.z)) &&
          set(entry, "radiance", Py_BuildValue("(fff)", e.radiance.x, e.radiance.y, e.radiance.z)) &&
          set(entry, "transmittance", Py_BuildValue("(fff)", e.transmittance.x, e.transmittance.y, e.transmittance.z)) &&
          set(entry, "invalidated_by_epoch", PyLong_FromUnsignedLongLong(e.invalidated_by_epoch)) &&
          set(entry, "waiting_geometry_changed", PyBool_FromLong(e.waiting_geometry_changed)) &&
          set(entry, "waiting_context_released", PyBool_FromLong(e.waiting_context_released)) &&
          set(entry, "waiting_geometry_delta", Py_BuildValue("(fff)", e.waiting_geometry_delta.x, e.waiting_geometry_delta.y, e.waiting_geometry_delta.z)) &&
          set(entry, "native_state_untouched", PyBool_FromLong(e.native_state_untouched)) &&
          set(entry, "stale_result_rejected", PyBool_FromLong(e.stale_result_rejected)) &&
          set(entry, "resumed_once", PyBool_FromLong(e.resumed_once));
      if (valid && e.probe_diagnostics) {
        PyObject *probe = PyDict_New();
        if (!probe) { Py_DECREF(entry); valid=false; break; }
        valid = set(probe,"capture_sample",PyLong_FromUnsignedLongLong(e.probe_capture_sample)) &&
            set(probe,"query_sample",PyLong_FromUnsignedLongLong(e.probe_query_sample)) &&
            set(probe,"owner",PyLong_FromUnsignedLongLong(e.probe_ticket.owner)) &&
            set(probe,"generation",PyLong_FromUnsignedLongLong(e.probe_ticket.generation)) &&
            set(probe,"job",PyLong_FromUnsignedLongLong(e.probe_ticket.job)) &&
            set(probe,"epoch",PyLong_FromUnsignedLongLong(e.probe_ticket.dependencies.epoch)) &&
            set(probe,"world_uid",PyLong_FromUnsignedLongLong(e.probe_ticket.dependencies.world_uid)) &&
            set(probe,"frame_time",PyFloat_FromDouble(e.probe_ticket.dependencies.time)) &&
            set(probe,"world_faces",PyLong_FromUnsignedLongLong(e.probe_gpu.world_faces)) &&
            set(probe,"world_remaps",PyLong_FromUnsignedLongLong(e.probe_gpu.world_remaps)) &&
            set(probe,"world_irradiance_updates",PyLong_FromUnsignedLongLong(e.probe_gpu.world_irradiance_updates)) &&
            set(probe,"probe_faces",PyLong_FromUnsignedLongLong(e.probe_gpu.probe_faces)) &&
            set(probe,"probe_remaps",PyLong_FromUnsignedLongLong(e.probe_gpu.probe_remaps)) &&
            set(probe,"gpu_fence_waited",PyBool_FromLong(e.probe_gpu.gpu_fence_waited)) &&
            set(probe,"gpu_finished",PyBool_FromLong(e.probe_gpu.gpu_finished)) &&
            set(probe,"barrier_reached",PyBool_FromLong(e.probe_barrier_reached)) &&
            set(probe,"waiting_state_and_film_unchanged",PyBool_FromLong(e.probe_waiting_state_and_film_unchanged)) &&
            set(probe,"completed",PyBool_FromLong(e.probe_completed)) &&
            set(probe,"published",PyBool_FromLong(e.probe_published)) &&
            set(probe,"dependent_draw_started",PyBool_FromLong(e.probe_dependent_draw_started)) &&
            set(probe,"external_current_before_publish",PyBool_FromLong(e.probe_external_current_before_publish));
        if (valid) { valid=PyDict_SetItemString(entry,"probe_publication",probe)==0; }
        Py_DECREF(probe);
      }
      if (valid && forward_view) {
        PyObject *forward = Py_BuildValue("{s:i,s:O,s:O,s:K,s:(IIII),s:f,s:(fff)}",
            "version",1,"requested",e.forward_view_requested ? Py_True : Py_False,
            "evaluated",e.forward_view_evaluated ? Py_True : Py_False,
            "shader_uuid",static_cast<unsigned long long>(e.forward_view_shader_uuid),
            "actual_gpu_key",e.forward_view_key[0],e.forward_view_key[1],e.forward_view_key[2],e.forward_view_key[3],
            "native_ray_length",e.forward_view_ray_length,
            "native_ray_origin",e.forward_view_ray_origin.x,e.forward_view_ray_origin.y,e.forward_view_ray_origin.z);
        if (!forward) { valid=false; }
        else { valid=PyDict_SetItemString(entry,"forward_query",forward)==0; Py_DECREF(forward); }
      }
      if (valid && forward_view) {
        PyObject *deferred = Py_BuildValue("{s:i,s:O,s:K,s:(IIII)}",
            "version", 1, "evaluated", e.deferred_view_evaluated ? Py_True : Py_False,
            "shader_uuid", static_cast<unsigned long long>(e.deferred_view_shader_uuid),
            "actual_gpu_key", e.deferred_view_key[0], e.deferred_view_key[1],
            e.deferred_view_key[2], e.deferred_view_key[3]);
        if (!deferred) { valid = false; }
        else { valid = PyDict_SetItemString(entry, "deferred_query", deferred) == 0; Py_DECREF(deferred); }
      }
      if (valid && e.ui_cancel_barrier_reached) {
        /* Ordinary legacy debug dictionaries retain their exact field set. */
        PyObject *ui=PyDict_New();
        if (!ui) { Py_DECREF(entry); valid=false; break; }
        valid=set(ui,"version",PyLong_FromLong(1)) &&
            set(ui,"actual_render_engine_break",PyBool_FromLong(e.ui_render_engine_break_observed)) &&
            set(ui,"barrier_reached",PyBool_FromLong(e.ui_cancel_barrier_reached)) &&
            set(ui,"gpu_context_released_while_waiting",PyBool_FromLong(e.ui_gpu_context_released_while_waiting)) &&
            set(ui,"gpu_context_reacquired_for_cleanup",PyBool_FromLong(e.ui_gpu_context_reacquired_for_cleanup)) &&
            set(ui,"state_bytes",PyLong_FromUnsignedLongLong(e.ui_cancel_state_bytes)) &&
            set(ui,"film_bytes",PyLong_FromUnsignedLongLong(e.ui_cancel_film_bytes)) &&
            set(ui,"state_hash_before",PyLong_FromUnsignedLongLong(e.ui_cancel_state_hash_before)) &&
            set(ui,"state_hash_after",PyLong_FromUnsignedLongLong(e.ui_cancel_state_hash_after)) &&
            set(ui,"film_hash_before",PyLong_FromUnsignedLongLong(e.ui_cancel_film_hash_before)) &&
            set(ui,"film_hash_after",PyLong_FromUnsignedLongLong(e.ui_cancel_film_hash_after));
        if (!valid) { Py_DECREF(ui); Py_DECREF(entry); break; }
        valid=set(entry,"ui_cancel_diagnostic",ui);
      }
      valid = set(entry,"node_query_submissions",PyLong_FromUnsignedLong(e.node_query_submissions)) &&
          set(entry,"node_query_prefix_replayed",PyBool_FromLong(e.node_query_prefix_replayed)) && valid;
      valid = set(entry,"source_view_ready",PyBool_FromLong(e.source_view_ready)) &&
          set(entry,"source_view_resource_id",PyLong_FromUnsignedLong(e.source_view_resource_id)) &&
          set(entry,"source_view_object_id_bits",PyLong_FromUnsignedLong(e.source_view_object_id_bits)) &&
          set(entry,"source_view_max_resource_index",PyLong_FromUnsignedLong(e.source_view_max_resource_index)) &&
          set(entry,"source_view_reserved_resources",PyLong_FromUnsignedLong(e.source_view_reserved_resources)) &&
          set(entry,"source_view_instances",PyLong_FromUnsignedLong(e.source_view_instances)) &&
          set(entry,"source_cycles_primitives",PyLong_FromUnsignedLong(e.source_cycles_primitives)) &&
          set(entry,"source_cycles_shader_evaluations",PyLong_FromUnsignedLong(e.source_cycles_shader_evaluations)) &&
          set(entry,"source_shadow_page_batches",PyLong_FromUnsignedLongLong(e.source_shadow_page_batches)) &&
          set(entry,"source_shadow_page_fragments",PyLong_FromUnsignedLongLong(e.source_shadow_page_fragments)) &&
          set(entry,"source_shadow_page_shader_evaluations",PyLong_FromUnsignedLongLong(e.source_shadow_page_shader_evaluations)) &&
          set(entry,"source_shadow_page_submitted_fragments",PyLong_FromUnsignedLongLong(e.source_shadow_page_submitted_fragments)) &&
          set(entry,"source_shadow_page_declared_opaque",PyLong_FromUnsignedLongLong(e.source_shadow_page_declared_opaque)) &&
          set(entry,"source_shadow_page_declared_excluded",PyLong_FromUnsignedLongLong(e.source_shadow_page_declared_excluded)) &&
          set(entry,"source_shadow_pages_ready",PyBool_FromLong(e.source_shadow_pages_ready)) &&
          set(entry,"source_shadow_page_preflight_batches",PyLong_FromUnsignedLongLong(e.source_shadow_page_preflight_batches)) &&
          set(entry,"source_shadow_precommit_barrier_reached",PyBool_FromLong(e.source_shadow_precommit_barrier_reached)) &&
          set(entry,"source_shadow_precommit_status",PyUnicode_FromString(e.source_shadow_precommit_status.c_str())) &&
          set(entry,"source_shadow_native_update_rounds",PyLong_FromUnsignedLongLong(e.source_shadow_native_update_rounds)) &&
          set(entry,"source_shadow_native_views",PyLong_FromUnsignedLongLong(e.source_shadow_native_views)) &&
          set(entry,"source_shadow_capture_draws",PyLong_FromUnsignedLongLong(e.source_shadow_capture_draws)) &&
          set(entry,"source_shadow_overflow_replays",PyLong_FromUnsignedLongLong(e.source_shadow_overflow_replays)) &&
          set(entry,"source_shadow_page_depth_writes",PyLong_FromUnsignedLongLong(e.source_shadow_page_depth_writes)) &&
          set(entry,"source_shadow_page_depth_changed",PyLong_FromUnsignedLongLong(e.source_shadow_page_depth_changed)) &&
          set(entry,"source_shadow_page_transparent_discards",PyLong_FromUnsignedLongLong(e.source_shadow_page_transparent_discards)) &&
          set(entry,"source_view_extent",Py_BuildValue("(ii)",e.source_view_width,e.source_view_height)) &&
          set(entry,"source_view_pixel",Py_BuildValue("(ii)",e.source_view_pixel_x,e.source_view_pixel_y)) && valid;
      valid=set(entry,"source_index_readbacks",PyLong_FromUnsignedLong(e.source_index_readbacks)) &&
          set(entry,"source_uuid_keys_validated",PyLong_FromUnsignedLong(e.source_uuid_keys_validated)) &&
          set(entry,"native_ev_slot_syncs",PyLong_FromUnsignedLong(e.native_ev_slot_syncs)) &&
          set(entry,"native_cy_slot_exclusions",PyLong_FromUnsignedLong(e.native_cy_slot_exclusions)) &&
          set(entry,"native_cy_bound_syncs",PyLong_FromUnsignedLong(e.native_cy_bound_syncs)) &&
          set(entry,"native_slot_filter_active",PyBool_FromLong(e.native_slot_filter_active)) &&
          set(entry,"native_subsurface_neighbourhood",PyBool_FromLong(e.native_subsurface_neighbourhood)) &&
          set(entry,"raster_uuid_keys_validated",PyLong_FromUnsignedLong(e.raster_uuid_keys_validated)) &&
          set(entry,"subsurface_sample_len",PyLong_FromUnsignedLong(e.subsurface_sample_len)) &&
          set(entry,"subsurface_object_id_bits",PyLong_FromUnsignedLong(e.subsurface_object_id_bits)) &&
          set(entry,"subsurface_transport_bits",PyLong_FromUnsignedLong(e.subsurface_transport_bits)) &&
          set(entry,"subsurface_light_texels",PyLong_FromUnsignedLong(e.subsurface_light_texels)) &&
          set(entry,"subsurface_full_texels",PyLong_FromUnsignedLongLong(e.subsurface_full_texels)) &&
          set(entry,"subsurface_changed_direct_elements",PyLong_FromUnsignedLongLong(e.subsurface_changed_direct_elements)) &&
          set(entry,"source_view_primitive_id_bits",PyLong_FromUnsignedLong(e.source_view_primitive_id_bits)) &&
          set(entry,"source_view_primitive_readback_texels",PyLong_FromUnsignedLong(e.source_view_primitive_readback_texels)) && valid;
      PyObject *sss_ids = PyList_New(e.subsurface_object_ids.size());
      if (!sss_ids) { Py_DECREF(entry); valid=false; break; }
      for (size_t k=0; k<e.subsurface_object_ids.size() && valid; k++) {
        PyObject *value = PyLong_FromUnsignedLong(e.subsurface_object_ids[k]);
        if (!value) { valid=false; break; }
        PyList_SET_ITEM(sss_ids, k, value);
      }
      if (!valid) { Py_DECREF(sss_ids); Py_DECREF(entry); break; }
      valid=set(entry, "subsurface_object_ids", sss_ids) && valid;
      PyObject *sss_receivers=PyList_New(e.subsurface_shadow_receivers.size());
      if (!sss_receivers) {Py_DECREF(entry);valid=false;break;}
      for(size_t k=0;k<e.subsurface_shadow_receivers.size() && valid;k++) {
        const auto &v=e.subsurface_shadow_receivers[k];
        PyObject *row=Py_BuildValue("(KKKKK)",v[0],v[1],v[2],v[3],v[4]);
        if(!row){valid=false;break;}PyList_SET_ITEM(sss_receivers,k,row);
      }
      if(!valid){Py_DECREF(sss_receivers);Py_DECREF(entry);break;}
      valid=set(entry,"subsurface_shadow_receivers",sss_receivers)&&valid;
      PyObject *primitive_keys=PyList_New(e.source_observed_primitive_keys.size());
      if (!primitive_keys) { Py_DECREF(entry); valid=false; break; }
      for (size_t j=0; j<e.source_observed_primitive_keys.size() && valid; j++) {
        const auto &key=e.source_observed_primitive_keys[j];
        PyObject *value=Py_BuildValue("(III)",key.object,key.slot,key.primitive);
        if (!value) { valid=false; break; } PyList_SET_ITEM(primitive_keys,j,value);
      }
      if (!valid) { Py_DECREF(primitive_keys); Py_DECREF(entry); break; }
      valid=set(entry,"source_view_observed_primitive_keys",primitive_keys) && valid;
      PyObject *source_primitives=PyList_New(e.source_primitive_bindings.size());
      if (!source_primitives) { Py_DECREF(entry); valid=false; break; }
      for (size_t j=0; j<e.source_primitive_bindings.size() && valid; j++) {
        const auto &b=e.source_primitive_bindings[j]; PyObject *binding=PyDict_New();
        if (!binding) { valid=false; break; }
        valid=set(binding,"instance_id",PyLong_FromUnsignedLongLong(b.instance_id)) &&
            set(binding,"primitive_id",PyLong_FromUnsignedLongLong(b.primitive_id)) &&
            set(binding,"material_id",PyLong_FromUnsignedLongLong(b.material_id)) &&
            set(binding,"resource_index",PyLong_FromUnsignedLong(b.resource_index)) &&
            set(binding,"material_slot",PyLong_FromUnsignedLong(b.material_slot)) &&
            set(binding,"batch_primitive",PyLong_FromUnsignedLong(b.batch_primitive)) &&
            set(binding,"index_start",PyLong_FromUnsignedLong(b.index_start)) &&
            set(binding,"index_base",PyLong_FromUnsignedLong(b.index_base)) &&
            set(binding,"index_bits",PyLong_FromUnsignedLong(b.index_bits)) &&
            set(binding,"backend",PyLong_FromLong(b.backend)) &&
            set(binding,"prepass_shader_uuid",PyLong_FromUnsignedLongLong(b.prepass_shader_uuid)) &&
            set(binding,"corners",Py_BuildValue("(iii)",b.corners[0],b.corners[1],b.corners[2]));
        if (!valid) { Py_DECREF(binding); break; }
        PyList_SET_ITEM(source_primitives,j,binding);
      }
      if (!valid) { Py_DECREF(source_primitives); Py_DECREF(entry); break; }
      valid=set(entry,"source_view_primitive_bindings",source_primitives) && valid;
      PyObject *source_bindings = PyList_New(e.source_object_bindings.size());
      PyObject *source_ids = PyList_New(e.source_observed_object_ids.size());
      if (!source_bindings || !source_ids) {
        Py_XDECREF(source_bindings); Py_XDECREF(source_ids); Py_DECREF(entry); valid=false; break;
      }
      for (size_t j=0; j<e.source_object_bindings.size() && valid; j++) {
        const auto &b=e.source_object_bindings[j]; PyObject *binding=PyDict_New();
        if (!binding) { valid=false; break; }
        valid=set(binding,"instance_id",PyLong_FromUnsignedLongLong(b.instance_id)) &&
            set(binding,"resource_index",PyLong_FromUnsignedLong(b.resource_index)) &&
            set(binding,"object_uid",PyLong_FromUnsignedLong(b.object_uid)) &&
            set(binding,"parent_uid",PyLong_FromUnsignedLong(b.parent_uid)) &&
            set(binding,"is_instance",PyBool_FromLong(b.is_instance)) &&
            set(binding,"persistent_id",Py_BuildValue("(iiiiiiii)",b.persistent_id[0],b.persistent_id[1],
                b.persistent_id[2],b.persistent_id[3],b.persistent_id[4],b.persistent_id[5],b.persistent_id[6],b.persistent_id[7]));
        if (!valid) { Py_DECREF(binding); break; } PyList_SET_ITEM(source_bindings,j,binding);
      }
      for (size_t j=0; j<e.source_observed_object_ids.size() && valid; j++) {
        PyObject *index=PyLong_FromUnsignedLong(e.source_observed_object_ids[j]);
        if (!index) { valid=false; break; } PyList_SET_ITEM(source_ids,j,index);
      }
      if (!valid) { Py_DECREF(source_bindings); Py_DECREF(source_ids); Py_DECREF(entry); break; }
      const bool bindings_valid=set(entry,"source_view_object_bindings",source_bindings);
      const bool ids_valid=set(entry,"source_view_observed_ids",source_ids);
      valid=bindings_valid && ids_valid && valid;
      PyObject *nodes=PyList_New(e.node_samples.size());
      if (!nodes) { Py_DECREF(entry); valid=false; break; }
      for (size_t k=0;k<e.node_samples.size() && valid;k++) {
        const auto &n=e.node_samples[k]; PyObject *node=PyDict_New();
        if (!node) { valid=false; break; }
        valid=set(node,"operation",PyLong_FromUnsignedLong(n.operation)) &&
            set(node,"compiler_index",PyLong_FromUnsignedLong(n.compiler_index)) &&
            set(node,"parent",PyLong_FromUnsignedLong(n.parent)) &&
            set(node,"output_type",PyLong_FromUnsignedLong(n.output_type)) &&
            set(node,"compiled_node_identifier",PyLong_FromLong(n.compiled_node_identifier)) &&
            set(node,"attribute_name",PyUnicode_FromString(n.attribute_name.c_str())) &&
            set(node,"status",PyUnicode_FromString(n.status.c_str())) &&
            set(node,"actual_executor",PyUnicode_FromString(n.operation==4 ? "ORIGINAL_GPU_SOURCE_SCREEN_HIT_IDENTITY" :
                n.operation==3 ? "ORIGINAL_GPU_LIGHT_SAMPLE_AND_NATIVE_JOINT_SHADOW" : "ORIGINAL_GPU_NODE_INPUT_AND_CYCLES_SVM_RAYCAST_ATTRIBUTE")) &&
            set(node,"source_identity",Py_BuildValue("(IIII)",n.source_identity[0],n.source_identity[1],n.source_identity[2],n.source_identity[3])) &&
            set(node,"source_texel",Py_BuildValue("(IIII)",n.source_texel[0],n.source_texel[1],n.source_texel[2],n.source_texel[3])) &&
            set(node,"target_instance",PyLong_FromUnsignedLongLong(n.target_instance)) &&
            set(node,"target_primitive",PyLong_FromUnsignedLongLong(n.target_primitive)) &&
            set(node,"target_material",PyLong_FromUnsignedLongLong(n.target_material)) &&
            set(node,"target_backend",PyLong_FromLong(n.target_backend)) &&
            set(node,"is_hit",PyBool_FromLong(n.is_hit)) && set(node,"self_hit",PyBool_FromLong(n.self_hit)) &&
            set(node,"only_local",PyBool_FromLong(n.only_local)) &&
            set(node,"found",PyBool_FromLong(n.found)) &&
            set(node,"length",PyFloat_FromDouble(n.length)) && set(node,"distance",PyFloat_FromDouble(n.distance)) &&
            set(node,"origin",Py_BuildValue("(fff)",n.origin.x,n.origin.y,n.origin.z)) &&
            set(node,"direction",Py_BuildValue("(fff)",n.direction.x,n.direction.y,n.direction.z)) &&
            set(node,"hit_position",Py_BuildValue("(fff)",n.hit_position.x,n.hit_position.y,n.hit_position.z)) &&
            set(node,"hit_normal",Py_BuildValue("(fff)",n.hit_normal.x,n.hit_normal.y,n.hit_normal.z)) &&
            set(node,"value",Py_BuildValue("(fff)",n.value.x,n.value.y,n.value.z));
        PyList_SET_ITEM(nodes,k,node);
      }
      if (valid) { valid=PyDict_SetItemString(entry,"node_queries",nodes)==0; }
      Py_DECREF(nodes);
      PyObject *samples = PyList_New(e.joint_samples.size());
      if (!samples) { Py_DECREF(entry); valid = false; break; }
      for (size_t k = 0; k < e.joint_samples.size() && valid; k++) {
        const auto &s = e.joint_samples[k]; PyObject *sample = PyDict_New();
        if (!sample) { valid = false; break; }
        valid = set(sample, "shadow_policy_id", PyLong_FromUnsignedLong(s.shadow_policy_id)) &&
            set(sample, "shadow_policy_version", PyLong_FromUnsignedLong(s.shadow_policy_version)) &&
            set(sample, "shadow_owner", PyLong_FromUnsignedLong(s.shadow_owner)) &&
            set(sample, "light_source_id", PyLong_FromUnsignedLongLong(s.light_source_id)) &&
            set(sample, "native_light_type", PyLong_FromUnsignedLong(s.light_type)) &&
            set(sample, "domain_flags", PyLong_FromUnsignedLong(s.flags)) &&
            set(sample, "native_ray_index", PyLong_FromUnsignedLong(s.ray_index)) &&
            set(sample, "native_ray_count", PyLong_FromUnsignedLong(s.ray_count)) &&
            set(sample, "original_map_hit", PyBool_FromLong(s.original_map_hit)) &&
            set(sample, "native_light_color_magnitude", PyFloat_FromDouble(s.color_magnitude)) &&
            set(sample, "length", PyFloat_FromDouble(s.length)) &&
            set(sample, "origin", Py_BuildValue("(fff)", s.origin.x, s.origin.y, s.origin.z)) &&
            set(sample, "direction", Py_BuildValue("(fff)", s.direction.x, s.direction.y, s.direction.z)) &&
            set(sample, "joint_visibility", Py_BuildValue("(fff)", s.visibility.x, s.visibility.y, s.visibility.z));
        PyList_SET_ITEM(samples, k, sample);
      }
      if (valid) { valid = PyDict_SetItemString(entry, "joint_samples", samples) == 0; }
      Py_DECREF(samples);
      PyList_SET_ITEM(events, j, entry);
    }
    if (valid) { valid = PyDict_SetItemString(item, "events", events) == 0; }
    Py_DECREF(events);
    if (!valid) { Py_DECREF(item); Py_DECREF(list); return nullptr; }
    PyList_SET_ITEM(list, i, item);
  }
  return list;
}

static PyObject *debug_hybrid_surface_probe_func(PyObject * /*self*/, PyObject *args)
{
  PyObject *pyengine, *pypreferences, *pydata, *pydepsgraph, *pyqueries;
  int receiver_backend = 2;
  int evaluate_eevee = 0, full_surface_segment = 0;
  if (!PyArg_ParseTuple(args,
                        "OOOOO|ipp",
                        &pyengine,
                        &pypreferences,
                        &pydata,
                        &pydepsgraph,
                        &pyqueries,
                        &receiver_backend,
                        &evaluate_eevee,
                        &full_surface_segment))
  {
    return nullptr;
  }
  if (receiver_backend != 1 && receiver_backend != 2) {
    PyErr_SetString(PyExc_ValueError, "Hybrid requester backend must be 1 (EV) or 2 (CY)");
    return nullptr;
  }
  auto *engine = static_cast<blender::RenderEngine *>(PyLong_AsVoidPtr(pyengine));
  auto *preferences = static_cast<blender::UserDef *>(PyLong_AsVoidPtr(pypreferences));
  auto *data = static_cast<blender::Main *>(PyLong_AsVoidPtr(pydata));
  auto *depsgraph = static_cast<blender::Depsgraph *>(PyLong_AsVoidPtr(pydepsgraph));
  if (PyErr_Occurred()) {
    return nullptr;
  }
  if (!engine || !preferences || !data || !depsgraph) {
    PyErr_SetString(PyExc_ValueError,
                    "Hybrid probe requires valid engine/preferences/data/depsgraph");
    return nullptr;
  }
  PyObject *sequence = PySequence_Fast(pyqueries, "Hybrid queries must be a sequence");
  if (!sequence) {
    return nullptr;
  }
  vector<HybridSurfaceInput> inputs;
  for (Py_ssize_t i = 0; i < PySequence_Fast_GET_SIZE(sequence); i++) {
    HybridSurfaceInput input;
    float px, py, pz, dx, dy, dz, tmin, tmax, time, dp, dd;
    int seed, sample, bounce, transparent, diffuse, glossy, transmission;
    PyObject *query = PySequence_Fast_GET_ITEM(sequence, i);
    if (!PyArg_ParseTuple(query,
                          "fffffffffffiiiiiii",
                          &px,
                          &py,
                          &pz,
                          &dx,
                          &dy,
                          &dz,
                          &tmin,
                          &tmax,
                          &time,
                          &dp,
                          &dd,
                          &seed,
                          &sample,
                          &bounce,
                          &transparent,
                          &diffuse,
                          &glossy,
                          &transmission))
    {
      Py_DECREF(sequence);
      return nullptr;
    }
    const float floats[] = {px, py, pz, dx, dy, dz, tmin, tmax, time, dp, dd};
    bool valid = true;
    for (float value : floats) {
      valid &= std::isfinite(value);
    }
    valid &= fabsf(dx * dx + dy * dy + dz * dz - 1.0f) < 1e-5f;
    valid &= tmin >= 0 && tmax > tmin && time >= 0 && time <= 1 && dp >= 0 && dd >= 0;
    valid &= seed >= 0 && sample >= 0;
    for (int depth : {bounce, transparent, diffuse, glossy, transmission}) {
      valid &= depth >= 0 && depth <= UINT16_MAX;
    }
    if (!valid) {
      Py_DECREF(sequence);
      PyErr_SetString(
          PyExc_ValueError,
          "Hybrid query must be finite, normalized, with ordered distances, "
          "shutter time in [0,1], nonnegative differentials/seed/sample and uint16 depths");
      return nullptr;
    }
    input.ray = {};
    input.ray.P = make_float3(px, py, pz);
    input.ray.D = make_float3(dx, dy, dz);
    input.ray.tmin = tmin;
    input.ray.tmax = tmax;
    input.ray.time = time;
    input.ray.dP = dp;
    input.ray.dD = dd;
    input.ray.self.object = OBJECT_NONE;
    input.ray.self.prim = PRIM_NONE;
    input.ray.self.light_object = OBJECT_NONE;
    input.ray.self.light_prim = PRIM_NONE;
    input.seed = seed;
    input.sample = sample;
    input.bounce = bounce;
    input.transparent_bounce = transparent;
    input.diffuse_bounce = diffuse;
    input.glossy_bounce = glossy;
    input.transmission_bounce = transmission;
    inputs.push_back(input);
  }
  Py_DECREF(sequence);

  BlenderSession session(*engine, *preferences, *data, false);
  vector<HybridProbeResult> results;
  string error;
  python_thread_state_save(&session.python_thread_state);
  bool success = false;
  try {
    success = session.hybrid_surface_probe(*depsgraph, inputs, results, error, receiver_backend, evaluate_eevee, full_surface_segment);
  }
  catch (const std::exception &exception) {
    error = exception.what();
  }
  python_thread_state_restore(&session.python_thread_state);
  if (!success) {
    PyErr_SetString(PyExc_RuntimeError, error.c_str());
    return nullptr;
  }
  PyObject *list = PyList_New(results.size());
  if (!list) {
    return nullptr;
  }
  for (size_t i = 0; i < results.size(); i++) {
    const auto &result = results[i];
    const auto &surface = result.surface;
    PyObject *rgb = (result.status == "EvaluatedCycles" || result.status == "EvaluatedEeveeGPU" ||
                     result.status == "CompleteSurfaceShadowSegment" || result.status == "SurfaceShadowTransparentLimit") ? Py_BuildValue("(fff)",
                                                                       surface.transmittance.x,
                                                                       surface.transmittance.y,
                                                                       surface.transmittance.z) :
                                                         Py_NewRef(Py_None);
    if (!rgb) {
      Py_DECREF(list);
      return nullptr;
    }
    PyObject *item = Py_BuildValue(
        "{s:s,s:i,s:K,s:d,s:K,s:K,s:K,s:i,s:i,s:i,s:i,s:i,s:f,s:(fff),s:(fff),s:(fff),s:(ff),s:O}",
        "status",
        result.status.c_str(),
        "requester_backend",
        receiver_backend,
        "scene_epoch",
        static_cast<unsigned long long>(result.scene_epoch),
        "scene_time",
        result.scene_time,
        "instance_id",
        static_cast<unsigned long long>(result.instance_id),
        "primitive_id",
        static_cast<unsigned long long>(result.primitive_id),
        "material_id",
        static_cast<unsigned long long>(result.material_id),
        "backend",
        result.backend,
        "output_identifier",
        result.output_identifier,
        "shader",
        surface.shader,
        "cycles_object",
        surface.intersection.object,
        "cycles_primitive",
        surface.intersection.prim,
        "distance",
        surface.intersection.t,
        "position",
        surface.position.x,
        surface.position.y,
        surface.position.z,
        "normal",
        surface.normal.x,
        surface.normal.y,
        surface.normal.z,
        "geometric_normal",
        surface.geometric_normal.x,
        surface.geometric_normal.y,
        surface.geometric_normal.z,
        "uv",
        surface.intersection.u,
        surface.intersection.v,
        "transmittance",
        rgb);
    Py_XDECREF(rgb);
    if (!item) {
      Py_DECREF(list);
      return nullptr;
    }
    if (full_surface_segment) {
      PyObject *steps = PyList_New(result.segment_steps.size());
      if (!steps) { Py_DECREF(item); Py_DECREF(list); return nullptr; }
      for (size_t j = 0; j < result.segment_steps.size(); j++) {
        const auto &step = result.segment_steps[j];
        PyObject *entry = Py_BuildValue("{s:s,s:i,s:K,s:K,s:K,s:f,s:(fff)}",
            "actual_executor", step.status.c_str(), "backend", step.backend,
            "instance_id", static_cast<unsigned long long>(step.instance_id),
            "primitive_id", static_cast<unsigned long long>(step.primitive_id),
            "material_id", static_cast<unsigned long long>(step.material_id),
            "distance", step.distance, "transmittance",
            step.transmittance.x, step.transmittance.y, step.transmittance.z);
        if (!entry) { Py_DECREF(steps); Py_DECREF(item); Py_DECREF(list); return nullptr; }
        PyList_SET_ITEM(steps, j, entry);
      }
      PyObject *policy = PyUnicode_FromString("ENHANCED_RGB_LOCAL_SURFACE_SEGMENT_NOT_LEGACY_EV_FILTER");
      if (!policy || PyDict_SetItemString(item, "segment_steps", steps) < 0 ||
          PyDict_SetItemString(item, "segment_policy", policy) < 0) {
        Py_XDECREF(policy); Py_DECREF(steps); Py_DECREF(item); Py_DECREF(list); return nullptr;
      }
      Py_DECREF(policy); Py_DECREF(steps);
    }
    PyList_SET_ITEM(list, i, item);
  }
  return list;
}

static PyObject *render_frame_finish_func(PyObject * /*self*/, PyObject *args)
{
  PyObject *pysession;

  if (!PyArg_ParseTuple(args, "O", &pysession)) {
    return nullptr;
  }

  BlenderSession *session = (BlenderSession *)PyLong_AsVoidPtr(pysession);

  /* Allow Blender to execute other Python scripts. */
  python_thread_state_save(&session->python_thread_state);

  session->render_frame_finish();

  python_thread_state_restore(&session->python_thread_state);

  Py_RETURN_NONE;
}

static PyObject *draw_func(PyObject * /*self*/, PyObject *args)
{
  PyObject *py_session;
  PyObject *py_graph;
  PyObject *py_screen;
  PyObject *py_space_image;

  if (!PyArg_ParseTuple(args, "OOOO", &py_session, &py_graph, &py_screen, &py_space_image)) {
    return nullptr;
  }

  BlenderSession *session = (BlenderSession *)PyLong_AsVoidPtr(py_session);

  blender::ID *b_screen = (blender::ID *)PyLong_AsVoidPtr(py_screen);

  blender::SpaceImage *b_space_image = static_cast<blender::SpaceImage *>(
      pylong_as_voidptr_typesafe(py_space_image));

  session->draw(blender::id_cast<blender::bScreen &>(*b_screen), *b_space_image);

  Py_RETURN_NONE;
}

/* pixel_array and result passed as pointers */
static PyObject *bake_func(PyObject * /*self*/, PyObject *args)
{
  PyObject *pysession;
  PyObject *pydepsgraph;
  PyObject *pyobject;
  const char *pass_type;
  int pass_filter;
  int width;
  int height;

  if (!PyArg_ParseTuple(args,
                        "OOOsiii",
                        &pysession,
                        &pydepsgraph,
                        &pyobject,
                        &pass_type,
                        &pass_filter,
                        &width,
                        &height))
  {
    return nullptr;
  }

  BlenderSession *session = (BlenderSession *)PyLong_AsVoidPtr(pysession);

  blender::Depsgraph *b_depsgraph = static_cast<blender::Depsgraph *>(
      PyLong_AsVoidPtr(pydepsgraph));
  blender::Object *b_object = static_cast<blender::Object *>(PyLong_AsVoidPtr(pyobject));

  python_thread_state_save(&session->python_thread_state);

  session->bake(*b_depsgraph, *b_object, pass_type, pass_filter, width, height);

  python_thread_state_restore(&session->python_thread_state);

  Py_RETURN_NONE;
}

static PyObject *view_draw_func(PyObject * /*self*/, PyObject *args)
{
  PyObject *pysession;
  PyObject *pygraph;
  PyObject *pyv3d;
  PyObject *pyrv3d;

  if (!PyArg_ParseTuple(args, "OOOO", &pysession, &pygraph, &pyv3d, &pyrv3d)) {
    return nullptr;
  }

  BlenderSession *session = (BlenderSession *)PyLong_AsVoidPtr(pysession);

  if (PyLong_AsVoidPtr(pyrv3d)) {
    /* 3d view drawing */
    int viewport[4];
    blender::GPU_viewport_size_get_i(viewport);

    session->view_draw(viewport[2], viewport[3]);
  }

  Py_RETURN_NONE;
}

static PyObject *reset_func(PyObject * /*self*/, PyObject *args)
{
  PyObject *pysession;
  PyObject *pydata;
  PyObject *pydepsgraph;

  if (!PyArg_ParseTuple(args, "OOO", &pysession, &pydata, &pydepsgraph)) {
    return nullptr;
  }

  BlenderSession *session = (BlenderSession *)PyLong_AsVoidPtr(pysession);

  blender::Main *b_data = static_cast<blender::Main *>(PyLong_AsVoidPtr(pydata));
  blender::Depsgraph *b_depsgraph = static_cast<blender::Depsgraph *>(
      PyLong_AsVoidPtr(pydepsgraph));

  python_thread_state_save(&session->python_thread_state);

  session->reset_session(*b_data, *b_depsgraph);

  python_thread_state_restore(&session->python_thread_state);

  Py_RETURN_NONE;
}

static PyObject *sync_func(PyObject * /*self*/, PyObject *args)
{
  PyObject *pysession;
  PyObject *pydepsgraph;

  if (!PyArg_ParseTuple(args, "OO", &pysession, &pydepsgraph)) {
    return nullptr;
  }

  BlenderSession *session = (BlenderSession *)PyLong_AsVoidPtr(pysession);

  blender::Depsgraph *b_depsgraph = static_cast<blender::Depsgraph *>(
      PyLong_AsVoidPtr(pydepsgraph));

  python_thread_state_save(&session->python_thread_state);

  session->synchronize(*b_depsgraph);

  python_thread_state_restore(&session->python_thread_state);

  Py_RETURN_NONE;
}

static PyObject *available_devices_func(PyObject * /*self*/, PyObject *args)
{
  const char *type_name;
  if (!PyArg_ParseTuple(args, "s", &type_name)) {
    return nullptr;
  }

  const DeviceType type = Device::type_from_string(type_name);
  /* "NONE" is defined by the add-on, see: `CyclesPreferences.get_device_types`. */
  if ((type == DEVICE_NONE) && (strcmp(type_name, "NONE") != 0)) {
    PyErr_Format(PyExc_ValueError, "Device \"%s\" not known.", type_name);
    return nullptr;
  }

  uint mask = (type == DEVICE_NONE) ? DEVICE_MASK_ALL : DEVICE_MASK(type);
  mask |= DEVICE_MASK_CPU;

  vector<DeviceInfo> devices = Device::available_devices(mask);
  PyObject *ret = PyTuple_New(devices.size());

  for (size_t i = 0; i < devices.size(); i++) {
    const DeviceInfo &device = devices[i];
    const string type_name = Device::string_from_type(device.type);
    PyObject *device_tuple = PyTuple_New(8);
    PyTuple_SET_ITEM(device_tuple, 0, pyunicode_from_string(device.description.c_str()));
    PyTuple_SET_ITEM(device_tuple, 1, pyunicode_from_string(type_name.c_str()));
    PyTuple_SET_ITEM(device_tuple, 2, pyunicode_from_string(device.id.c_str()));
    PyTuple_SET_ITEM(device_tuple, 3, PyBool_FromLong(device.has_peer_memory));
    PyTuple_SET_ITEM(device_tuple, 4, PyBool_FromLong(device.use_hardware_raytracing));
    PyTuple_SET_ITEM(
        device_tuple, 5, PyBool_FromLong(device.denoisers & DENOISER_OPENIMAGEDENOISE));
    PyTuple_SET_ITEM(device_tuple, 6, PyBool_FromLong(device.denoisers & DENOISER_OPTIX));
    PyTuple_SET_ITEM(device_tuple, 7, PyBool_FromLong(device.has_execution_optimization));
    PyTuple_SET_ITEM(ret, i, device_tuple);
  }

  return ret;
}

#ifdef WITH_OSL

static PyObject *osl_compile_func(PyObject * /*self*/, PyObject *args)
{
  const char *inputfile = nullptr;
  const char *outputfile = nullptr;

  if (!PyArg_ParseTuple(args, "ss", &inputfile, &outputfile)) {
    return nullptr;
  }

  /* return */
  if (!OSLManager::osl_compile(inputfile, outputfile)) {
    Py_RETURN_FALSE;
  }

  Py_RETURN_TRUE;
}
#endif

static PyObject *system_info_func(PyObject * /*self*/, PyObject * /*value*/)
{
  const string system_info = Device::device_capabilities();
  return pyunicode_from_string(system_info.c_str());
}

static bool image_parse_filepaths(PyObject *pyfilepaths, vector<string> &filepaths)
{
  if (PyUnicode_Check(pyfilepaths)) {
    const char *filepath = PyUnicode_AsUTF8(pyfilepaths);
    filepaths.push_back(filepath);
    return true;
  }

  PyObject *sequence = PySequence_Fast(pyfilepaths,
                                       "File paths must be a string or sequence of strings");
  if (sequence == nullptr) {
    return false;
  }

  for (Py_ssize_t i = 0; i < PySequence_Fast_GET_SIZE(sequence); i++) {
    PyObject *item = PySequence_Fast_GET_ITEM(sequence, i);
    const char *filepath = PyUnicode_AsUTF8(item);
    if (filepath == nullptr) {
      PyErr_SetString(PyExc_ValueError, "File paths must be a string or sequence of strings.");
      Py_DECREF(sequence);
      return false;
    }
    filepaths.push_back(filepath);
  }
  Py_DECREF(sequence);

  return true;
}

static PyObject *denoise_func(PyObject * /*self*/, PyObject *args, PyObject *keywords)
{
  static const char *keyword_list[] = {
      "preferences", "scene", "view_layer", "input", "output", nullptr};
  PyObject *pypreferences;
  PyObject *pyscene;
  PyObject *pyviewlayer;
  PyObject *pyinput;
  PyObject *pyoutput = nullptr;

  if (!PyArg_ParseTupleAndKeywords(args,
                                   keywords,
                                   "OOOO|O",
                                   (char **)keyword_list,
                                   &pypreferences,
                                   &pyscene,
                                   &pyviewlayer,
                                   &pyinput,
                                   &pyoutput))
  {
    return nullptr;
  }

  /* Get device specification from preferences and scene. */
  blender::UserDef *b_preferences = static_cast<blender::UserDef *>(
      PyLong_AsVoidPtr(pypreferences));
  blender::Scene *b_scene = static_cast<blender::Scene *>(PyLong_AsVoidPtr(pyscene));

  DeviceInfo preferences_device;
  const DeviceInfo pathtrace_device = blender_device_info(
      *b_preferences, *b_scene, true, true, preferences_device);

  /* Get denoising parameters from view layer. */
  blender::ViewLayer *b_view_layer = static_cast<blender::ViewLayer *>(
      PyLong_AsVoidPtr(pyviewlayer));

  DenoiseParams params = BlenderSync::get_denoise_params(
      *b_scene, b_view_layer, true, preferences_device);
  params.use = true;

  /* Parse file paths list. */
  vector<string> input;
  vector<string> output;

  if (!image_parse_filepaths(pyinput, input)) {
    return nullptr;
  }

  if (pyoutput) {
    if (!image_parse_filepaths(pyoutput, output)) {
      return nullptr;
    }
  }
  else {
    output = input;
  }

  if (input.empty()) {
    PyErr_SetString(PyExc_ValueError, "No input file paths specified.");
    return nullptr;
  }
  if (input.size() != output.size()) {
    PyErr_SetString(PyExc_ValueError, "Number of input and output file paths does not match.");
    return nullptr;
  }

  /* Create denoiser. */
  /* We are using preference device here, because path trace device will be identical to it unless
   * scene is setting CPU render or command line override render device. But both of this options
   * are for render, not for denoising. */
  DenoiserPipeline denoiser(preferences_device, params);
  denoiser.input = input;
  denoiser.output = output;

  /* Run denoiser. */
  if (!denoiser.run()) {
    PyErr_SetString(PyExc_ValueError, denoiser.error.c_str());
    return nullptr;
  }

  Py_RETURN_NONE;
}

static PyObject *merge_func(PyObject * /*self*/, PyObject *args, PyObject *keywords)
{
  static const char *keyword_list[] = {"input", "output", nullptr};
  PyObject *pyinput;
  PyObject *pyoutput = nullptr;

  if (!PyArg_ParseTupleAndKeywords(
          args, keywords, "OO", (char **)keyword_list, &pyinput, &pyoutput))
  {
    return nullptr;
  }

  /* Parse input list. */
  vector<string> input;
  if (!image_parse_filepaths(pyinput, input)) {
    return nullptr;
  }

  /* Parse output string. */
  if (!PyUnicode_Check(pyoutput)) {
    PyErr_SetString(PyExc_ValueError, "Output must be a string.");
    return nullptr;
  }
  const string output = PyUnicode_AsUTF8(pyoutput);

  /* Merge. */
  ImageMerger merger;
  merger.input = input;
  merger.output = output;

  if (!merger.run()) {
    PyErr_SetString(PyExc_ValueError, merger.error.c_str());
    return nullptr;
  }

  Py_RETURN_NONE;
}

static PyObject *debug_flags_update_func(PyObject * /*self*/, PyObject *args)
{
  PyObject *pyscene;
  if (!PyArg_ParseTuple(args, "O", &pyscene)) {
    return nullptr;
  }

  blender::Scene *b_scene = static_cast<blender::Scene *>(PyLong_AsVoidPtr(pyscene));

  debug_flags_sync_from_scene(*b_scene);

  debug_flags_set = true;

  Py_RETURN_NONE;
}

static PyObject *debug_flags_reset_func(PyObject * /*self*/, PyObject * /*args*/)
{
  debug_flags_reset();
  if (debug_flags_set) {
    debug_flags_set = false;
  }
  Py_RETURN_NONE;
}

static PyObject *enable_print_stats_func(PyObject * /*self*/, PyObject * /*args*/)
{
  BlenderSession::print_render_stats = true;
  Py_RETURN_NONE;
}

static PyObject *get_device_types_func(PyObject * /*self*/, PyObject * /*args*/)
{
  const vector<DeviceType> device_types = Device::available_types();
  bool has_cuda = false;
  bool has_optix = false;
  bool has_hip = false;
  bool has_metal = false;
  bool has_oneapi = false;
  bool has_hiprt = false;
  for (const DeviceType device_type : device_types) {
    has_cuda |= (device_type == DEVICE_CUDA);
    has_optix |= (device_type == DEVICE_OPTIX);
    has_hip |= (device_type == DEVICE_HIP);
    has_metal |= (device_type == DEVICE_METAL);
    has_oneapi |= (device_type == DEVICE_ONEAPI);
    has_hiprt |= (device_type == DEVICE_HIPRT);
  }
  PyObject *list = PyTuple_New(6);
  PyTuple_SET_ITEM(list, 0, PyBool_FromLong(has_cuda));
  PyTuple_SET_ITEM(list, 1, PyBool_FromLong(has_optix));
  PyTuple_SET_ITEM(list, 2, PyBool_FromLong(has_hip));
  PyTuple_SET_ITEM(list, 3, PyBool_FromLong(has_metal));
  PyTuple_SET_ITEM(list, 4, PyBool_FromLong(has_oneapi));
  PyTuple_SET_ITEM(list, 5, PyBool_FromLong(has_hiprt));
  return list;
}

static PyObject *set_device_override_func(PyObject * /*self*/, PyObject *arg)
{
  PyObject *override_string = PyObject_Str(arg);
  string override = PyUnicode_AsUTF8(override_string);
  Py_DECREF(override_string);

  bool include_cpu = false;
  const string cpu_suffix = "+CPU";
  if (string_endswith(override, cpu_suffix)) {
    include_cpu = true;
    override = override.substr(0, override.length() - cpu_suffix.length());
  }

  if (override == "CPU") {
    BlenderSession::device_override = DEVICE_MASK_CPU;
  }
  else if (override == "CUDA") {
    BlenderSession::device_override = DEVICE_MASK_CUDA;
  }
  else if (override == "OPTIX") {
    BlenderSession::device_override = DEVICE_MASK_OPTIX;
  }
  else if (override == "HIP") {
    BlenderSession::device_override = DEVICE_MASK_HIP;
  }
  else if (override == "METAL") {
    BlenderSession::device_override = DEVICE_MASK_METAL;
  }
  else if (override == "ONEAPI") {
    BlenderSession::device_override = DEVICE_MASK_ONEAPI;
  }
  else {
    LOG_ERROR << override << " is not a valid Cycles device.";
    Py_RETURN_FALSE;
  }

  if (include_cpu) {
    BlenderSession::device_override = (DeviceTypeMask)(BlenderSession::device_override |
                                                       DEVICE_MASK_CPU);
  }

  Py_RETURN_TRUE;
}

static PyObject *maketx_func(PyObject * /*self*/, PyObject *args, PyObject *keywords)
{
  static const char *keyword_list[] = {
      "filepath", "colorspace", "alpha_type", "cache_dir", nullptr};

  const char *filepath = nullptr;
  const char *colorspace = "auto";
  const char *alpha_type_str = "auto";
  const char *cache_dir = "";

  if (!PyArg_ParseTupleAndKeywords(args,
                                   keywords,
                                   "s|sss",
                                   (char **)keyword_list,
                                   &filepath,
                                   &colorspace,
                                   &alpha_type_str,
                                   &cache_dir))
  {
    return nullptr;
  }

  /* Alpha type. */
  ImageAlphaType alpha_type;
  if (strcmp(alpha_type_str, "straight") == 0) {
    alpha_type = IMAGE_ALPHA_UNASSOCIATED;
  }
  else if (strcmp(alpha_type_str, "premultiplied") == 0) {
    alpha_type = IMAGE_ALPHA_ASSOCIATED;
  }
  else if (strcmp(alpha_type_str, "channel_packed") == 0) {
    alpha_type = IMAGE_ALPHA_CHANNEL_PACKED;
  }
  else if (strcmp(alpha_type_str, "none") == 0) {
    alpha_type = IMAGE_ALPHA_IGNORE;
  }
  else if (strcmp(alpha_type_str, "auto") == 0) {
    alpha_type = IMAGE_ALPHA_AUTO;
  }
  else {
    PyErr_Format(PyExc_ValueError, "Unknown alpha type: %s", alpha_type_str);
    return nullptr;
  }

  /* Colorspace. */
  const ustring colorspace_ustring = (strcmp(colorspace, "auto") == 0) ? u_colorspace_auto :
                                                                         ustring(colorspace);

  /* Resolve output path, and check if tx file is already up to date. */
  string out_filepath;
  ccl::ImageMetaData out_metadata;
  const bool up_to_date = resolve_tx(filepath,
                                     cache_dir,
                                     colorspace_ustring,
                                     alpha_type,
                                     IMAGE_FORMAT_PLAIN,
                                     out_filepath,
                                     out_metadata);

  if (out_filepath.empty()) {
    LOG_ERROR << "Source image not found: " << filepath;
    PyErr_Format(PyExc_RuntimeError, "Source image not found");
    return nullptr;
  }

  /* Generate tx file if needed. */
  if (!up_to_date) {
    bool ok;
    Py_BEGIN_ALLOW_THREADS;
    ok = make_tx(filepath, out_filepath, colorspace_ustring, alpha_type, IMAGE_FORMAT_PLAIN);
    Py_END_ALLOW_THREADS;

    if (!ok) {
      LOG_ERROR << "Failed to generate tx file";
      PyErr_Format(PyExc_RuntimeError, "Failed to generate tx file");
      return nullptr;
    }
  }

  return pyunicode_from_string(out_filepath.c_str());
}

#ifdef __GNUC__
#  ifdef __clang__
#    pragma clang diagnostic push
#    pragma clang diagnostic ignored "-Wcast-function-type"
#  else
#    pragma GCC diagnostic push
#    pragma GCC diagnostic ignored "-Wcast-function-type"
#  endif
#endif

static PyMethodDef methods[] = {
    {"init", init_func, METH_VARARGS, ""},
    {"exit", exit_func, METH_VARARGS, ""},
    {"create", create_func, METH_VARARGS, ""},
    {"free", free_func, METH_O, ""},
    {"render", render_func, METH_VARARGS, ""},
    {"render_frame_finish", render_frame_finish_func, METH_VARARGS, ""},
    {"draw", draw_func, METH_VARARGS, ""},
    {"bake", bake_func, METH_VARARGS, ""},
    {"view_draw", view_draw_func, METH_VARARGS, ""},
    {"sync", sync_func, METH_VARARGS, ""},
    {"reset", reset_func, METH_VARARGS, ""},
#ifdef WITH_OSL
    {"osl_compile", osl_compile_func, METH_VARARGS, ""},
#endif
    {"available_devices", available_devices_func, METH_VARARGS, ""},
    {"system_info", system_info_func, METH_NOARGS, ""},

    /* Standalone denoising */
    {"denoise", (PyCFunction)denoise_func, METH_VARARGS | METH_KEYWORDS, ""},
    {"merge", (PyCFunction)merge_func, METH_VARARGS | METH_KEYWORDS, ""},

    /* Debugging routines */
    {"debug_hybrid_volume_capture", debug_hybrid_volume_capture_func, METH_VARARGS,
     "Actual all-CY camera/boundary/BSDF stack coefficient observer; not EV/mixed transport or P1"},
    {"debug_hybrid_subsurface_generate", debug_hybrid_subsurface_generate_func, METH_VARARGS,
     "Real scene native raster/deferred/SSS16 neighbour generation; no reference buffers, not CYparent/full P1"},
    {"debug_hybrid_subsurface_replay", debug_hybrid_subsurface_replay_func, METH_VARARGS,
     "Original native GBuffer/16sample SSS32 identity kernel replay; not CY parent/full P1"},
    {"debug_hybrid_source_index_boundaries", debug_hybrid_source_index_boundaries_func, METH_VARARGS,
     "Actual native GPU IBO compression/subrange/production 2D row diagnostic; not a renderer"},
    {"debug_hybrid_native_paths", debug_hybrid_native_paths_func, METH_VARARGS, "Actual CPU camera/BSDF path EV GPU suspend/resume prototype"},
    {"debug_hybrid_surface_probe",
     debug_hybrid_surface_probe_func,
     METH_VARARGS,
     "CPU-only native surface shadow probe; not a hybrid beauty renderer"},
    {"debug_flags_update", debug_flags_update_func, METH_VARARGS, ""},
    {"debug_flags_reset", debug_flags_reset_func, METH_NOARGS, ""},

    /* Statistics. */
    {"enable_print_stats", enable_print_stats_func, METH_NOARGS, ""},

    /* Compute Device selection */
    {"get_device_types", get_device_types_func, METH_VARARGS, ""},
    {"set_device_override", set_device_override_func, METH_O, ""},

    /* Texture cache */
    {"maketx", (PyCFunction)maketx_func, METH_VARARGS | METH_KEYWORDS, ""},

    {nullptr, nullptr, 0, nullptr},
};

#ifdef __GNUC__
#  ifdef __clang__
#    pragma clang diagnostic pop
#  else
#    pragma GCC diagnostic pop
#  endif
#endif

static struct PyModuleDef module = {
    /*m_base*/ PyModuleDef_HEAD_INIT,
    /*m_name*/ "_cycles",
    /*m_doc*/ "Blender cycles render integration",
    /*m_size*/ -1,
    /*m_methods*/ methods,
    /*m_slots*/ nullptr,
    /*m_traverse*/ nullptr,
    /*m_clear*/ nullptr,
    /*m_free*/ nullptr,
};

CCL_NAMESPACE_END

void *blender::CCL_python_module_init()
{
  PyObject *mod = PyModule_Create(&ccl::module);

#ifdef WITH_OSL
  /* TODO(sergey): This gives us library we've been linking against.
   *               In theory with dynamic OSL library it might not be
   *               accurate, but there's nothing in OSL API which we
   *               might use to get version in runtime.
   */
  const int curversion = OSL_LIBRARY_VERSION_CODE;
  PyModule_AddObjectRef(mod, "with_osl", Py_True);
  PyModule_AddObject(
      mod,
      "osl_version",
      Py_BuildValue("(iii)", curversion / 10000, (curversion / 100) % 100, curversion % 100));
  PyModule_AddObject(
      mod,
      "osl_version_string",
      PyUnicode_FromFormat(
          "%2d, %2d, %2d", curversion / 10000, (curversion / 100) % 100, curversion % 100));
#else
  PyModule_AddObjectRef(mod, "with_osl", Py_False);
  PyModule_AddStringConstant(mod, "osl_version", "unknown");
  PyModule_AddStringConstant(mod, "osl_version_string", "unknown");
#endif

  if (ccl::guiding_supported()) {
    PyModule_AddObjectRef(mod, "with_path_guiding", Py_True);
  }
  else {
    PyModule_AddObjectRef(mod, "with_path_guiding", Py_False);
  }

#ifdef WITH_EMBREE
  PyModule_AddObjectRef(mod, "with_embree", Py_True);
#else  /* WITH_EMBREE */
  PyModule_AddObjectRef(mod, "with_embree", Py_False);
#endif /* WITH_EMBREE */

#ifdef WITH_EMBREE_GPU
  PyModule_AddObjectRef(mod, "with_embree_gpu", Py_True);
#else  /* WITH_EMBREE_GPU */
  PyModule_AddObjectRef(mod, "with_embree_gpu", Py_False);
#endif /* WITH_EMBREE_GPU */

  if (ccl::openimagedenoise_supported()) {
    PyModule_AddObjectRef(mod, "with_openimagedenoise", Py_True);
  }
  else {
    PyModule_AddObjectRef(mod, "with_openimagedenoise", Py_False);
  }

#ifdef WITH_CYCLES_DEBUG
  PyModule_AddObjectRef(mod, "with_debug", Py_True);
#else  /* WITH_CYCLES_DEBUG */
  PyModule_AddObjectRef(mod, "with_debug", Py_False);
#endif /* WITH_CYCLES_DEBUG */

  return (void *)mod;
}
