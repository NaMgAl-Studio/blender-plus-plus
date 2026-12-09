/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup pythonintern
 */

#include <Python.h>

#include <memory>

#include "bpp_rust.h"
#include "bpy_alloy.hh"

namespace blender {
namespace {

PyObject *fcpxml(PyObject *, PyObject *args)
{
  const char *input;
  Py_ssize_t size;
  int mode;
  if (!bpy_alloy_check_main() ||
      !PyArg_ParseTuple(args, "iy#:vse_fcpxml", &mode, &input, &size))
  {
    return nullptr;
  }
  uint8_t error[BPP_VSE_ERROR_BYTES]{};
  const BppVsePayload output = bpp_ffi_vse_fcpxml(
      uint32_t(mode), {reinterpret_cast<const uint8_t *>(input), size_t(size)}, error);
  std::unique_ptr<BppVseBlob, decltype(&bpp_ffi_vse_free)> value(output.value, bpp_ffi_vse_free);
  if (!value) {
    PyErr_SetString(PyExc_ValueError, reinterpret_cast<const char *>(error));
    return nullptr;
  }
  return PyBytes_FromStringAndSize(reinterpret_cast<const char *>(output.bytes.data),
                                   Py_ssize_t(output.bytes.len));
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
      {"vse_fcpxml", fcpxml, METH_VARARGS, "Convert between a local FCPXML timeline and an edit plan."},
      {"vse_exposure", exposure, METH_VARARGS, "Resolve a scene-linear exposure with a blend factor."},
      {nullptr, nullptr, 0, nullptr},
  };
  return methods;
}

}  // namespace blender
