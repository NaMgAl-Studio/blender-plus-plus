/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup pythonintern
 */

#include <Python.h>

#include <cstdint>
#include <vector>

#include "bpp_rust.h"
#include "bpy_alloy.hh"

namespace blender {
namespace {

constexpr char cooker_name[] = "alloy.material_cooker";
constexpr char job_name[] = "alloy.material_job";

BppBytes bytes(const char *data, const Py_ssize_t size)
{
  return {reinterpret_cast<const uint8_t *>(data), size_t(size)};
}

PyObject *bytes_object(const BppBytes input)
{
  return PyBytes_FromStringAndSize(reinterpret_cast<const char *>(input.data), Py_ssize_t(input.len));
}

void close_cooker(PyObject *capsule)
{
  auto *cooker = static_cast<BppMaterialCooker *>(PyCapsule_GetPointer(capsule, cooker_name));
  if (cooker) {
    bpp_ffi_material_close(cooker);
  }
  else {
    PyErr_WriteUnraisable(capsule);
  }
}

void close_job(PyObject *capsule)
{
  auto *job = static_cast<BppMaterialJob *>(PyCapsule_GetPointer(capsule, job_name));
  if (job) {
    bpp_ffi_material_job_close(job);
  }
  else {
    PyErr_WriteUnraisable(capsule);
  }
}

PyObject *material_open(PyObject *, PyObject *args)
{
  const char *data;
  Py_ssize_t size;
  int format;
  if (!bpy_alloy_check_main() ||
      !PyArg_ParseTuple(args, "iy#:material_open", &format, &data, &size))
  {
    return nullptr;
  }
  uint8_t error[BPP_MATERIAL_ERROR_BYTES]{};
  BppMaterialCooker *cooker = bpp_ffi_material_open(uint32_t(format), bytes(data, size), error);
  if (!cooker) {
    PyErr_SetString(PyExc_ValueError, reinterpret_cast<const char *>(error));
    return nullptr;
  }
  PyObject *capsule = PyCapsule_New(cooker, cooker_name, close_cooker);
  if (!capsule) {
    bpp_ffi_material_close(cooker);
  }
  return capsule;
}

PyObject *material_outputs(PyObject *, PyObject *capsule)
{
  if (!bpy_alloy_check_main()) {
    return nullptr;
  }
  auto *cooker = static_cast<BppMaterialCooker *>(PyCapsule_GetPointer(capsule, cooker_name));
  return cooker ? bytes_object(bpp_ffi_material_outputs(cooker)) : nullptr;
}

PyObject *material_graph(PyObject *, PyObject *capsule)
{
  if (!bpy_alloy_check_main()) {
    return nullptr;
  }
  auto *cooker = static_cast<BppMaterialCooker *>(PyCapsule_GetPointer(capsule, cooker_name));
  return cooker ? bytes_object(bpp_ffi_material_graph(cooker)) : nullptr;
}

PyObject *material_package(PyObject *, PyObject *capsule)
{
  if (!bpy_alloy_check_main()) {
    return nullptr;
  }
  auto *cooker = static_cast<BppMaterialCooker *>(PyCapsule_GetPointer(capsule, cooker_name));
  if (!cooker) {
    return nullptr;
  }
  uint8_t error[BPP_MATERIAL_ERROR_BYTES]{};
  const BppBytes archive = bpp_ffi_material_package(cooker, error);
  if (!archive.data) {
    PyErr_SetString(PyExc_ValueError, reinterpret_cast<const char *>(error));
    return nullptr;
  }
  return bytes_object(archive);
}

enum class MaterialCall { Tile, Previews, Job };

template<MaterialCall call> PyObject *material_cook(PyObject *, PyObject *args)
{
  PyObject *capsule, *output, *params, *settings, *images;
  BppMaterialRequest request{};
  if (!bpy_alloy_check_main() ||
      !PyArg_ParseTuple(args,
                        "OO!O!O!O!:material_cook",
                        &capsule,
                        &PyUnicode_Type,
                        &output,
                        &PyBytes_Type,
                        &params,
                        &PyTuple_Type,
                        &settings,
                        &PyList_Type,
                        &images))
  {
    return nullptr;
  }
  if (PyTuple_GET_SIZE(settings) != 5 || !PyLong_CheckExact(PyTuple_GET_ITEM(settings, 0)) ||
      !PyLong_CheckExact(PyTuple_GET_ITEM(settings, 1)) ||
      !PyLong_CheckExact(PyTuple_GET_ITEM(settings, 2)) ||
      !PyLong_CheckExact(PyTuple_GET_ITEM(settings, 3)))
  {
    PyErr_SetString(PyExc_TypeError, "Expected width, height, UDIM, frame, and Non-Color flag");
    return nullptr;
  }
  PyObject *non_color;
  long width, height, tile;
  if (!PyArg_ParseTuple(settings,
                        "llliO!:material dimensions",
                        &width,
                        &height,
                        &tile,
                        &request.frame,
                        &PyBool_Type,
                        &non_color))
  {
    return nullptr;
  }
  if (width < 1 || width > 8192 || height < 1 || height > 8192 || tile < 1001 || tile > 2000) {
    PyErr_SetString(PyExc_ValueError, "Invalid Alloy material resolution or UDIM number");
    return nullptr;
  }
  request.width = uint32_t(width);
  request.height = uint32_t(height);
  request.tile = uint32_t(tile);
  auto *cooker = static_cast<BppMaterialCooker *>(PyCapsule_GetPointer(capsule, cooker_name));
  Py_ssize_t output_len;
  const char *output_utf8 = PyUnicode_AsUTF8AndSize(output, &output_len);
  if (!cooker || !output_utf8) {
    return nullptr;
  }
  request.output = bytes(output_utf8, output_len);
  request.parameters_json = bytes(PyBytes_AS_STRING(params), PyBytes_GET_SIZE(params));
  request.non_color = non_color == Py_True;
  const Py_ssize_t count = PyList_GET_SIZE(images);
  if (count > 16) {
    PyErr_SetString(PyExc_ValueError, "Alloy material accepts at most 16 image inputs");
    return nullptr;
  }
  std::vector<BppMaterialImage> inputs(count);
  for (Py_ssize_t i = 0; i < count; i++) {
    BppMaterialImage &input = inputs[i];
    PyObject *item = PyList_GET_ITEM(images, i);
    if (!PyTuple_CheckExact(item) || PyTuple_GET_SIZE(item) != 5 ||
        !PyLong_CheckExact(PyTuple_GET_ITEM(item, 2)) ||
        !PyLong_CheckExact(PyTuple_GET_ITEM(item, 3)))
    {
      PyErr_SetString(PyExc_TypeError, "Expected name, float RGBA bytes, dimensions and Non-Color flag");
      return nullptr;
    }
    PyObject *name, *pixels, *is_data;
    long image_width, image_height;
    if (!PyArg_ParseTuple(item,
                          "O!O!llO!:material image input",
                          &PyUnicode_Type,
                          &name,
                          &PyBytes_Type,
                          &pixels,
                          &image_width,
                          &image_height,
                          &PyBool_Type,
                          &is_data))
    {
      return nullptr;
    }
    if (image_width < 1 || image_width > 8192 || image_height < 1 || image_height > 8192) {
      PyErr_SetString(PyExc_ValueError, "Invalid Alloy material input resolution");
      return nullptr;
    }
    input.width = uint32_t(image_width);
    input.height = uint32_t(image_height);
    Py_ssize_t name_len;
    const char *name_utf8 = PyUnicode_AsUTF8AndSize(name, &name_len);
    if (!name_utf8) {
      return nullptr;
    }
    input.name = bytes(name_utf8, name_len);
    input.native_f32_rgba = bytes(PyBytes_AS_STRING(pixels), PyBytes_GET_SIZE(pixels));
    input.non_color = is_data == Py_True;
  }
  uint8_t error[BPP_MATERIAL_ERROR_BYTES]{};
  if constexpr (call == MaterialCall::Job) {
    BppMaterialJob *job = bpp_ffi_material_job_start(
        cooker, request, inputs.data(), inputs.size(), error);
    if (!job) {
      PyErr_SetString(PyExc_ValueError, reinterpret_cast<const char *>(error));
      return nullptr;
    }
    PyObject *result = PyCapsule_New(job, job_name, close_job);
    if (!result) {
      bpp_ffi_material_job_close(job);
    }
    return result;
  }
  const BppBytes result = (call == MaterialCall::Previews ? bpp_ffi_material_previews :
                                                        bpp_ffi_material_cook)(
      cooker, request, inputs.data(), inputs.size(), error);
  if (!result.data) {
    PyErr_SetString(PyExc_ValueError, reinterpret_cast<const char *>(error));
    return nullptr;
  }
  // Copy the borrowed Rust result before dispatching handlers that can re-enter Python.
  PyObject *pixels = bytes_object(result);
  if (pixels && PyErr_CheckSignals() < 0) {
    Py_CLEAR(pixels);
  }
  return pixels;
}

PyObject *material_job_poll(PyObject *, PyObject *capsule)
{
  if (!bpy_alloy_check_main()) {
    return nullptr;
  }
  auto *job = static_cast<BppMaterialJob *>(PyCapsule_GetPointer(capsule, job_name));
  if (!job) {
    return nullptr;
  }
  uint8_t error[BPP_MATERIAL_ERROR_BYTES]{};
  const BppMaterialJobPoll status = bpp_ffi_material_job_poll(job, error);
  if (status.state == BppMaterialJobState_Failed) {
    PyErr_SetString(PyExc_ValueError, reinterpret_cast<const char *>(error));
    return nullptr;
  }
  PyObject *pixels = status.pixels.data ? bytes_object(status.pixels) : Py_NewRef(Py_None);
  return pixels ? Py_BuildValue("(IIIN)", uint32_t(status.state), status.completed, status.total, pixels) :
                  nullptr;
}

PyObject *material_job_cancel(PyObject *, PyObject *capsule)
{
  if (!bpy_alloy_check_main()) {
    return nullptr;
  }
  auto *job = static_cast<BppMaterialJob *>(PyCapsule_GetPointer(capsule, job_name));
  if (!job) {
    return nullptr;
  }
  bpp_ffi_material_job_cancel(job);
  Py_RETURN_NONE;
}

}  // namespace

PyMethodDef *bpy_alloy_material_methods()
{
  static PyMethodDef methods[] = {
      {"material_open", material_open, METH_VARARGS, "Compile a bounded Alloy JSON, SBS, or MCMAT graph."},
      {"material_outputs", material_outputs, METH_O, "Read authored output identifiers as JSON."},
      {"material_graph", material_graph, METH_O, "Read the normalized procedural texture graph."},
      {"material_package", material_package, METH_O, "Export a procedural graph as an Alloy MCMAT package."},
      {"material_cook", material_cook<MaterialCall::Tile>, METH_VARARGS, "Cook a single UDIM output as float RGBA."},
      {"material_previews", material_cook<MaterialCall::Previews>, METH_VARARGS, "Cook bounded RGB node previews."},
      {"material_job_start", material_cook<MaterialCall::Job>, METH_VARARGS, "Start a cancellable UDIM cook."},
      {"material_job_poll", material_job_poll, METH_O, "Return cook state, topological progress, and completed pixels."},
      {"material_job_cancel", material_job_cancel, METH_O, "Cancel a running cook before publishing pixels."},
      {nullptr, nullptr, 0, nullptr},
  };
  return methods;
}

}  // namespace blender
