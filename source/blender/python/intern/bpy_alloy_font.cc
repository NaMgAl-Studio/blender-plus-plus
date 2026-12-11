/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup pythonintern
 */

#include <Python.h>

#include <memory>
#include <string>

#include "BKE_global.hh"
#include "BKE_lib_id.hh"
#include "BKE_vfont.hh"
#include "DNA_vfont_types.h"
#include "RNA_access.hh"
#include "WM_api.hh"
#include "WM_types.hh"

#include "bpp_rust.h"
#include "bpy_alloy.hh"
#include "bpy_rna.hh"

namespace blender {
namespace {

PyObject *font_resolve(PyObject *, PyObject *args)
{
  const char *manifest, *root, *family, *style, *text;
  Py_ssize_t manifest_len, root_len, family_len, style_len, text_len;
  if (!bpy_alloy_check_main() ||
      !PyArg_ParseTuple(args,
                        "y#s#s#s#s#:font_resolve",
                        &manifest,
                        &manifest_len,
                        &root,
                        &root_len,
                        &family,
                        &family_len,
                        &style,
                        &style_len,
                        &text,
                        &text_len))
  {
    return nullptr;
  }
  const auto bytes = [](const char *data, const Py_ssize_t len) -> BppBytes {
    return {reinterpret_cast<const uint8_t *>(data), size_t(len)};
  };
  const BppFontRequest request = {bytes(manifest, manifest_len),
                                  bytes(root, root_len),
                                  bytes(family, family_len),
                                  bytes(style, style_len),
                                  bytes(text, text_len)};
  uint8_t error[BPP_FONT_ERROR_BYTES]{};
  std::unique_ptr<BppVerifiedFont, decltype(&bpp_ffi_font_close)> verified(
      bpp_ffi_font_resolve(request, error), bpp_ffi_font_close);
  if (!verified) {
    PyErr_SetString(PyExc_ValueError, reinterpret_cast<const char *>(error));
    return nullptr;
  }
  const BppFontView view = bpp_ffi_font_view(verified.get());
  const std::string filepath(reinterpret_cast<const char *>(view.path.data), view.path.len);
  bool exists;
  VFont *font = BKE_vfont_load_exists(
      G_MAIN, filepath.c_str(), {view.bytes.data, int64_t(view.bytes.len)}, &exists);
  if (!font) {
    PyErr_SetString(PyExc_ValueError, "Blender could not load the verified packed font");
    return nullptr;
  }
  PointerRNA pointer = RNA_id_pointer_create(&font->id);
  id_us_min(&font->id);
  PyObject *object = pyrna_struct_CreatePyObject(&pointer);
  if (!object) {
    if (!exists) {
      BKE_id_free(G_MAIN, &font->id);
    }
    return nullptr;
  }
  PyObject *result = Py_BuildValue(
      "(Oy#)", object, reinterpret_cast<const char *>(view.info.data), Py_ssize_t(view.info.len));
  Py_DECREF(object);
  if (!result && !exists) {
    BKE_id_free(G_MAIN, &font->id);
  }
  if (!result) {
    return nullptr;
  }
  if (!exists) {
    WM_main_add_notifier(NC_ID | NA_ADDED, nullptr);
  }
  return result;
}

}  // namespace

PyMethodDef *bpy_alloy_font_methods()
{
  static PyMethodDef methods[] = {
      {"font_resolve", font_resolve, METH_VARARGS, "Verify and pack a single local catalog font."},
      {nullptr, nullptr, 0, nullptr},
  };
  return methods;
}

}  // namespace blender
