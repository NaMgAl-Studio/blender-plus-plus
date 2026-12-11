/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup pythonintern
 */

#include <Python.h>

#include <memory>

#include "BKE_context.hh"
#include "BKE_scene.hh"
#include "BKE_sound.hh"
#include "BLI_listbase.h"
#include "DEG_depsgraph.hh"
#include "DEG_depsgraph_query.hh"
#include "DNA_scene_types.h"
#include "DNA_sequence_types.h"
#include "ED_alloy_studio.hh"
#include "RNA_prototypes.hh"
#include "RNA_types.hh"
#include "SEQ_relations.hh"
#include "SEQ_sequencer.hh"
#include "SEQ_transform.hh"
#include "WM_api.hh"
#include "WM_types.hh"

#include "bpp_rust.h"
#include "bpy_alloy.hh"
#include "bpy_capi_utils.hh"
#include "bpy_rna.hh"

namespace blender {
namespace {

using VseConvert = BppVsePayload (*)(uint32_t, BppBytes, uint8_t *);

PyObject *convert(PyObject *args, VseConvert function)
{
  const char *input;
  Py_ssize_t size;
  int mode;
  if (!bpy_alloy_check_main() || !PyArg_ParseTuple(args, "iy#", &mode, &input, &size)) {
    return nullptr;
  }
  uint8_t error[BPP_VSE_ERROR_BYTES]{};
  const BppVsePayload output = function(
      uint32_t(mode), {reinterpret_cast<const uint8_t *>(input), size_t(size)}, error);
  std::unique_ptr<BppVseBlob, decltype(&bpp_ffi_vse_free)> value(output.value, bpp_ffi_vse_free);
  if (!value) {
    PyErr_SetString(PyExc_ValueError, reinterpret_cast<const char *>(error));
    return nullptr;
  }
  return PyBytes_FromStringAndSize(reinterpret_cast<const char *>(output.bytes.data),
                                   Py_ssize_t(output.bytes.len));
}

PyObject *fcpxml(PyObject *, PyObject *args)
{
  return convert(args, bpp_ffi_vse_fcpxml);
}

PyObject *captions(PyObject *, PyObject *args)
{
  return convert(args, bpp_ffi_vse_captions);
}

PyObject *active_curve(PyObject *, PyObject *)
{
  if (!bpy_alloy_check_main()) {
    return nullptr;
  }
  PointerRNA pointer = ED_alloy_studio_active_curve(BPY_context_get());
  if (!pointer.data) {
    Py_RETURN_NONE;
  }
  return pyrna_struct_CreatePyObject(&pointer);
}

PyObject *spatial_status(PyObject *, PyObject *)
{
  if (!bpy_alloy_check_main()) {
    return nullptr;
  }
  const bContext *C = BPY_context_get();
  const Scene *scene = CTX_data_scene(C);
  const ViewLayer *layer = CTX_data_view_layer(C);
  const Depsgraph *depsgraph = scene && layer ? BKE_scene_get_depsgraph(scene, layer) : nullptr;
  return PyUnicode_FromString(
      BKE_sound_alloy_spatial_status(depsgraph ? DEG_get_evaluated_scene(depsgraph) : nullptr));
}

PyObject *resize_caption(PyObject *, PyObject *args)
{
  PyObject *object;
  int start, end;
  if (!bpy_alloy_check_main() ||
      !PyArg_ParseTuple(args, "Oii:vse_resize_caption", &object, &start, &end))
  {
    return nullptr;
  }
  const PointerRNA *ptr = pyrna_struct_as_ptr(object, RNA_TextStrip);
  if (!ptr) {
    return nullptr;
  }
  auto *scene = reinterpret_cast<Scene *>(ptr->owner_id);
  auto *strip = static_cast<Strip *>(ptr->data);
  if (!scene || !scene->ed || !strip || start >= end || start < -MAXFRAME || end > MAXFRAME ||
      ID_IS_LINKED(&scene->id) || ID_IS_OVERRIDE_LIBRARY(&scene->id) ||
      scene->ed->current_strips() != &scene->ed->seqbase ||
      seq::lookup_meta_by_strip(scene->ed, strip) ||
      seq::transform_is_locked(&scene->ed->channels, strip))
  {
    PyErr_SetString(PyExc_ValueError,
                    "Caption requires an editable top-level strip and valid range");
    return nullptr;
  }
  for (const Strip &other : scene->ed->seqbase) {
    if (&other != strip && other.channel == strip->channel && other.left_handle() < end &&
        other.right_handle(scene) > start)
    {
      PyErr_SetString(PyExc_ValueError, "Caption overlaps another strip on its channel");
      return nullptr;
    }
  }
  /* Apply both handles before cache invalidation; RNA between the two would shuffle overlaps. */
  if (start >= strip->right_handle(scene)) {
    strip->right_handle_set(scene, end);
    strip->left_handle_set(scene, start);
  }
  else {
    strip->left_handle_set(scene, start);
    strip->right_handle_set(scene, end);
  }
  seq::relations_invalidate_cache(scene, strip);
  DEG_id_tag_update(&scene->id, ID_RECALC_SEQUENCER_STRIPS);
  WM_main_add_notifier(NC_SCENE | ND_SEQUENCER, scene);
  Py_RETURN_NONE;
}

PyObject *exposure(PyObject *, PyObject *args)
{
  float stops, blend;
  if (!PyArg_ParseTuple(args, "ff:vse_exposure", &stops, &blend)) {
    return nullptr;
  }
  const BppVseExposure grade = bpp_ffi_vse_exposure(stops, blend);
  if (!grade.valid) {
    PyErr_SetString(PyExc_ValueError, "Invalid Alloy scene-linear exposure or blend");
    return nullptr;
  }
  return PyFloat_FromDouble(grade.effective_stops);
}

}  // namespace

PyMethodDef *bpy_alloy_vse_methods()
{
  static PyMethodDef methods[] = {
      {"vse_fcpxml",
       fcpxml,
       METH_VARARGS,
       "Convert between a local FCPXML timeline and an edit plan."},
      {"vse_exposure",
       exposure,
       METH_VARARGS,
       "Resolve a scene-linear exposure with a blend factor."},
      {"vse_captions",
       captions,
       METH_VARARGS,
       "Serialize native cue times and text as SRT or VTT."},
      {"vse_resize_caption",
       resize_caption,
       METH_VARARGS,
       "Set both native Text strip handles without channel shuffling."},
      {"studio_active_curve",
       active_curve,
       METH_NOARGS,
       "Get the active editable Graph Editor F-Curve."},
      {"studio_spatial_status",
       spatial_status,
       METH_NOARGS,
       "Report Steam Audio routing for the current scene."},
      {"vse_meter_start",
       bpy_alloy_meter_start,
       METH_O,
       "Start an offline native Sequencer role-bus measurement."},
      {"vse_meter_poll",
       bpy_alloy_meter_poll,
       METH_O,
       "Read role meter progress or all five results."},
      {"vse_meter_cancel",
       bpy_alloy_meter_cancel,
       METH_O,
       "Cancel a pending role-bus measurement."},
      {nullptr, nullptr, 0, nullptr},
  };
  return methods;
}

}  // namespace blender
