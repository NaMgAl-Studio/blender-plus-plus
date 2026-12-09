/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup pythonintern
 */

#include <Python.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <memory>
#include <vector>

#include "BKE_global.hh"
#include "BKE_image.hh"
#include "BKE_lib_id.hh"
#include "BKE_main.hh"
#include "BKE_paint_types.hh"
#include "BKE_undo_system.hh"
#include "DEG_depsgraph.hh"
#include "DNA_image_types.h"
#include "ED_paint.hh"
#include "ED_undo.hh"
#include "IMB_colormanagement.hh"
#include "IMB_imbuf_types.hh"
#include "RNA_access.hh"
#include "RNA_prototypes.hh"
#include "WM_api.hh"
#include "WM_types.hh"

#include "bpp_rust.h"
#include "bpy_alloy.hh"
#include "bpy_rna.hh"

namespace blender {
namespace {

constexpr size_t max_region = 1024 * 1024;
constexpr size_t max_transaction = 4 * max_region;
constexpr int max_dimension = 8192;

bool tuple_size(PyObject *object, const Py_ssize_t count)
{
  if (PyTuple_CheckExact(object) && PyTuple_GET_SIZE(object) == count) {
    return true;
  }
  PyErr_Format(PyExc_TypeError, "Expected a tuple of %zd values", count);
  return false;
}

bool parse_index(PyObject *object, const uint32_t limit, uint32_t &value)
{
  if (!PyLong_CheckExact(object)) {
    PyErr_SetString(PyExc_TypeError, "Expected a plain integer for an Alloy image index");
    return false;
  }
  const unsigned long number = PyLong_AsUnsignedLong(object);
  if (PyErr_Occurred()) {
    return false;
  }
  if (number > limit) {
    PyErr_SetString(PyExc_ValueError, "Alloy image index is out of range");
    return false;
  }
  value = uint32_t(number);
  return true;
}

bool parse_float(PyObject *object, float &value)
{
  if (!PyFloat_CheckExact(object) && !PyLong_CheckExact(object)) {
    PyErr_SetString(PyExc_TypeError, "Expected a plain number for an Alloy paint parameter");
    return false;
  }
  value = float(PyFloat_AsDouble(object));
  if (PyErr_Occurred()) {
    return false;
  }
  if (!std::isfinite(value)) {
    PyErr_SetString(PyExc_ValueError, "Alloy paint values must be finite");
    return false;
  }
  return true;
}

bool parse_floats(PyObject *object, float *values, const int count)
{
  if (!tuple_size(object, count)) {
    return false;
  }
  for (int i = 0; i < count; i++) {
    if (!parse_float(PyTuple_GET_ITEM(object, i), values[i])) {
      return false;
    }
  }
  return true;
}

bool parse_rect(PyObject *object, BppPaintRect &rect)
{
  return tuple_size(object, 4) &&
         parse_index(PyTuple_GET_ITEM(object, 0), max_dimension, rect.x) &&
         parse_index(PyTuple_GET_ITEM(object, 1), max_dimension, rect.y) &&
         parse_index(PyTuple_GET_ITEM(object, 2), max_dimension, rect.width) &&
         parse_index(PyTuple_GET_ITEM(object, 3), max_dimension, rect.height);
}

Image *original_image(PyObject *object, const bool for_edit)
{
  const PointerRNA *ptr = pyrna_struct_as_ptr(object, RNA_Image);
  if (!ptr) {
    return nullptr;
  }
  Image *image = static_cast<Image *>(ptr->data);
  if (BKE_libblock_find_session_uid(G_MAIN, ID_IM, image->id.session_uid) != &image->id) {
    PyErr_SetString(PyExc_ValueError, "Alloy requires an original Blender image");
    return nullptr;
  }
  if (for_edit && (ID_IS_LINKED(image) || ID_IS_OVERRIDE_LIBRARY(image))) {
    PyErr_SetString(PyExc_PermissionError, "Alloy requires an editable local image");
    return nullptr;
  }
  return image;
}

bool data_channel(const uint32_t channel)
{
  return channel != 0 && channel != 5;
}

struct ImageTileView {
  Image *image = nullptr;
  ImageUser user{};
  ImageTile *tile = nullptr;
  ImBuf *buffer = nullptr;
  bool data = false;

  ImageTileView() = default;
  ImageTileView(const ImageTileView &) = delete;
  ImageTileView &operator=(const ImageTileView &) = delete;

  ~ImageTileView()
  {
    if (buffer) {
      BKE_image_release_ibuf(image, buffer, nullptr);
    }
  }

  bool acquire(PyObject *object, const uint32_t number, const bool for_edit)
  {
    image = original_image(object, for_edit);
    if (!image) {
      return false;
    }
    if (image->source != IMA_SRC_TILED || image->type == IMA_TYPE_MULTILAYER ||
        !(tile = BKE_image_get_tile(image, int(number))) || tile->tile_number != int(number))
    {
      PyErr_Format(
          PyExc_ValueError, "Image '%s' has no RGBA UDIM %d", image->id.name + 2, int(number));
      return false;
    }
    BKE_imageuser_default(&user);
    user.tile = int(number);
    buffer = BKE_image_acquire_ibuf(image, &user, nullptr);
    if (!buffer || !buffer->float_data() || (buffer->channels != 0 && buffer->channels != 4) ||
        buffer->color_mode != ImColorMode::RGBA || buffer->x <= 0 || buffer->x > max_dimension ||
        buffer->y <= 0 || buffer->y > max_dimension || (buffer->userflags & IB_HOST_BUFFER_INVALID))
    {
      PyErr_SetString(PyExc_ValueError, "Alloy requires a resident, four-channel float UDIM up to 8K");
      return false;
    }
    data = buffer->colorspace_is_data() ||
           IMB_colormanagement_space_name_is_data(image->colorspace_settings.name);
    if (!data) {
      const char *space = IMB_colormanagement_get_float_colorspace(buffer);
      const char *linear = IMB_colormanagement_role_colorspace_name_get(COLOR_ROLE_SCENE_LINEAR);
      if (image->alpha_mode == IMA_ALPHA_CHANNEL_PACKED ||
          (space && linear && std::strcmp(space, linear) != 0))
      {
        PyErr_SetString(PyExc_ValueError, "Color layers require scene-linear float RGBA");
        return false;
      }
    }
    return true;
  }

  bool check_role(const bool expect_data) const
  {
    if (data == expect_data) {
      return true;
    }
    PyErr_SetString(PyExc_ValueError, expect_data ? "This PBR channel requires a Non-Color image" :
                                                   "This PBR channel requires a scene-linear color image");
    return false;
  }

  bool check_rect(const BppPaintRect rect) const
  {
    if (rect.width && rect.height && rect.x + rect.width <= uint32_t(buffer->x) &&
        rect.y + rect.height <= uint32_t(buffer->y) &&
        size_t(rect.width) * rect.height <= max_region)
    {
      return true;
    }
    PyErr_SetString(PyExc_ValueError, "Alloy paint rectangle exceeds its tile or work limit");
    return false;
  }

  std::vector<float> read(const BppPaintRect rect) const
  {
    std::vector<float> pixels(size_t(rect.width) * rect.height * 4);
    const float *source = buffer->float_data() + (size_t(rect.y) * buffer->x + rect.x) * 4;
    for (uint32_t y = 0; y < rect.height; y++) {
      std::copy_n(source + size_t(y) * buffer->x * 4,
                  size_t(rect.width) * 4,
                  pixels.data() + size_t(y) * rect.width * 4);
    }
    if (!data) {
      for (size_t i = 0; i < pixels.size(); i += 4) {
        const float alpha = pixels[i + 3];
        for (int c = 0; c < 3; c++) {
          pixels[i + c] = alpha > 0.0f ? pixels[i + c] / alpha : 0.0f;
        }
      }
    }
    return pixels;
  }
};

struct TileEdit {
  ImageTileView view;
  BppPaintRect rect{};
  std::vector<float> pixels;
};

using Edits = std::vector<std::unique_ptr<TileEdit>>;

bool claim_pixels(const BppPaintRect rect, size_t &remaining)
{
  const size_t count = size_t(rect.width) * rect.height;
  if (count > remaining) {
    PyErr_SetString(PyExc_ValueError, "Alloy paint transaction exceeds the pixel budget");
    return false;
  }
  remaining -= count;
  return true;
}

bool valid_status(const BppPaintStatus status)
{
  switch (status) {
    case BppPaintStatus_Ok:
    case BppPaintStatus_NoChange:
      return true;
    case BppPaintStatus_Geometry:
      PyErr_SetString(PyExc_ValueError, "Invalid Alloy paint geometry");
      break;
    case BppPaintStatus_Buffer:
      PyErr_SetString(PyExc_ValueError, "Invalid Alloy paint buffer size");
      break;
    case BppPaintStatus_Value:
      PyErr_SetString(PyExc_ValueError, "Invalid Alloy brush or layer values");
      break;
    case BppPaintStatus_Limit:
      PyErr_SetString(PyExc_ValueError, "Alloy paint work limit exceeded");
      break;
  }
  return false;
}

bool append_edit(Edits &edits, std::unique_ptr<TileEdit> edit)
{
  for (const auto &existing : edits) {
    if (existing->view.image == edit->view.image && existing->view.tile == edit->view.tile) {
      PyErr_SetString(PyExc_ValueError, "An Alloy paint batch may edit each tile only once");
      return false;
    }
  }
  edits.push_back(std::move(edit));
  return true;
}

void write_edit(TileEdit &edit)
{
  ImageTileView &view = edit.view;
  const BppPaintRect rect = edit.rect;
  float *destination = view.buffer->float_data_for_write() +
                       (size_t(rect.y) * view.buffer->x + rect.x) * 4;
  const float *source = edit.pixels.data();
  for (uint32_t y = 0; y < rect.height; y++) {
    for (uint32_t x = 0; x < rect.width; x++, source += 4) {
      float *pixel = destination + (size_t(y) * view.buffer->x + x) * 4;
      const float alpha = view.data ? 1.0f : source[3];
      for (int c = 0; c < 3; c++) {
        pixel[c] = source[c] * alpha;
      }
      pixel[3] = source[3];
    }
  }
  view.buffer->userflags |= IB_RECT_INVALID | IB_DISPLAY_BUFFER_INVALID;
  BKE_image_mark_dirty(view.image, view.buffer);
  BKE_image_update_gputexture_delayed(
      view.image, view.tile, view.buffer, int(rect.x), int(rect.y), int(rect.width), int(rect.height));
  DEG_id_tag_update(&view.image->id, ID_RECALC_EDITORS | ID_RECALC_SOURCE);
  WM_main_add_notifier(NC_IMAGE | NA_EDITED, view.image);
}

PyObject *commit_edits(Edits &edits, const char *name)
{
  if (edits.empty()) {
    return PyLong_FromLong(0);
  }
  const UndoStack *stack = G_MAIN->wm.first ? ED_undo_stack_get() : nullptr;
  if (!stack || !stack->step_active || stack->step_init) {
    PyErr_SetString(PyExc_RuntimeError, "Alloy painting requires a ready Blender undo stack");
    return nullptr;
  }
  ED_image_undo_push_begin(name, PaintMode::Texture2D);
  PaintTileMap *undo = ED_image_paint_tile_map_get();
  for (const auto &edit : edits) {
    ImageTileView &view = edit->view;
    const BppPaintRect rect = edit->rect;
    for (uint32_t y = rect.y >> ED_IMAGE_UNDO_TILE_BITS;
         y <= ((rect.y + rect.height - 1) >> ED_IMAGE_UNDO_TILE_BITS);
         y++)
    {
      for (uint32_t x = rect.x >> ED_IMAGE_UNDO_TILE_BITS;
           x <= ((rect.x + rect.width - 1) >> ED_IMAGE_UNDO_TILE_BITS);
           x++)
      {
        ED_image_paint_tile_push(
            undo, view.image, view.buffer, &view.user, int(x), int(y), nullptr, nullptr, false, false);
      }
    }
    write_edit(*edit);
  }
  ED_image_undo_push_end();
  return PyLong_FromSize_t(edits.size());
}

bool batch_size(PyObject *object, const Py_ssize_t limit, const char *description)
{
  if (PyList_CheckExact(object) && PyList_GET_SIZE(object) > 0 && PyList_GET_SIZE(object) <= limit) {
    return true;
  }
  PyErr_Format(PyExc_ValueError, "Expected 1 to %zd %s in a list", limit, description);
  return false;
}

PyObject *paint_stroke(PyObject *, PyObject *args)
{
  if (!bpy_alloy_check_main()) {
    return nullptr;
  }
  PyObject *targets, *path, *brush;
  if (!PyArg_ParseTuple(args, "OOO:paint_stroke", &targets, &path, &brush) ||
      !batch_size(targets, 64, "paint targets") || !batch_size(path, 4096, "stroke points"))
  {
    return nullptr;
  }
  float settings[4];
  if (!parse_floats(brush, settings, 4)) {
    return nullptr;
  }
  std::vector<BppBrushPoint> points;
  points.reserve(PyList_GET_SIZE(path));
  for (Py_ssize_t i = 0; i < PyList_GET_SIZE(path); i++) {
    float point[3];
    if (!parse_floats(PyList_GET_ITEM(path, i), point, 3)) {
      return nullptr;
    }
    points.push_back({point[0], point[1], point[2]});
  }
  Edits edits;
  size_t budget = max_transaction;
  for (Py_ssize_t i = 0; i < PyList_GET_SIZE(targets); i++) {
    PyObject *target = PyList_GET_ITEM(targets, i);
    BppBrushInput input{};
    if (!tuple_size(target, 4) ||
        !parse_index(PyTuple_GET_ITEM(target, 1), IMA_UDIM_MAX, input.tile) ||
        !parse_index(PyTuple_GET_ITEM(target, 2), 6, input.channel) ||
        !parse_floats(PyTuple_GET_ITEM(target, 3), input.color, 4))
    {
      return nullptr;
    }
    auto edit = std::make_unique<TileEdit>();
    if (!edit->view.acquire(PyTuple_GET_ITEM(target, 0), input.tile, true) ||
        !edit->view.check_role(data_channel(input.channel)))
    {
      return nullptr;
    }
    input.width = uint32_t(edit->view.buffer->x);
    input.height = uint32_t(edit->view.buffer->y);
    input.radius = settings[0];
    input.hardness = settings[1];
    input.opacity = settings[2];
    input.spacing = settings[3];
    const BppPaintResult damage = bpp_ffi_paint_stroke(
        input, points.data(), points.size(), nullptr, 0);
    if (!valid_status(damage.status)) {
      return nullptr;
    }
    if (damage.status == BppPaintStatus_NoChange) {
      continue;
    }
    edit->rect = damage.rect;
    if (!edit->view.check_rect(edit->rect) || !claim_pixels(edit->rect, budget)) {
      return nullptr;
    }
    edit->pixels = edit->view.read(edit->rect);
    const BppPaintResult result = bpp_ffi_paint_stroke(
        input, points.data(), points.size(), edit->pixels.data(), edit->pixels.size() / 4);
    if (!valid_status(result.status) ||
        (result.status == BppPaintStatus_Ok && !append_edit(edits, std::move(edit))))
    {
      return nullptr;
    }
  }
  return commit_edits(edits, "Alloy Paint Stroke");
}

bool read_layer(PyObject *object,
                const TileEdit &target,
                const uint32_t number,
                const bool data,
                size_t &budget,
                std::vector<float> &pixels)
{
  ImageTileView view;
  if (!view.acquire(object, number, false) || !view.check_role(data)) {
    return false;
  }
  if (view.buffer->x != target.view.buffer->x || view.buffer->y != target.view.buffer->y) {
    PyErr_SetString(PyExc_ValueError, "Alloy layer and output UDIM dimensions must match");
    return false;
  }
  if (!claim_pixels(target.rect, budget)) {
    return false;
  }
  pixels = view.read(target.rect);
  return true;
}

PyObject *paint_compose(PyObject *, PyObject *targets)
{
  if (!bpy_alloy_check_main() || !batch_size(targets, 64, "composition targets")) {
    return nullptr;
  }
  Edits edits;
  size_t budget = max_transaction;
  for (Py_ssize_t i = 0; i < PyList_GET_SIZE(targets); i++) {
    PyObject *target = PyList_GET_ITEM(targets, i);
    uint32_t number, channel;
    auto edit = std::make_unique<TileEdit>();
    if (!tuple_size(target, 5) ||
        !parse_index(PyTuple_GET_ITEM(target, 1), IMA_UDIM_MAX, number) ||
        !parse_index(PyTuple_GET_ITEM(target, 2), 6, channel) ||
        !parse_rect(PyTuple_GET_ITEM(target, 3), edit->rect) ||
        !edit->view.acquire(PyTuple_GET_ITEM(target, 0), number, true) ||
        !edit->view.check_role(data_channel(channel)) || !edit->view.check_rect(edit->rect) ||
        !claim_pixels(edit->rect, budget))
    {
      return nullptr;
    }
    PyObject *list = PyTuple_GET_ITEM(target, 4);
    if (!batch_size(list, 32, "layers")) {
      return nullptr;
    }
    const size_t count = PyList_GET_SIZE(list);
    std::vector<BppPaintLayer> layers(count);
    std::vector<std::vector<float>> buffers(count * 2);
    for (size_t j = 0; j < count; j++) {
      PyObject *layer = PyList_GET_ITEM(list, j);
      BppPaintLayer &input = layers[j];
      if (!tuple_size(layer, 4) || !parse_float(PyTuple_GET_ITEM(layer, 2), input.opacity) ||
          !parse_index(PyTuple_GET_ITEM(layer, 3), 3, input.blend))
      {
        return nullptr;
      }
      PyObject *image = PyTuple_GET_ITEM(layer, 0);
      if (PyTuple_CheckExact(image)) {
        if (!parse_floats(image, input.fill, 4)) {
          return nullptr;
        }
      }
      else {
        if (!read_layer(image, *edit, number, data_channel(channel), budget, buffers[j * 2])) {
          return nullptr;
        }
        input.image = buffers[j * 2].data();
      }
      PyObject *mask = PyTuple_GET_ITEM(layer, 1);
      if (mask != Py_None) {
        if (!read_layer(mask, *edit, number, true, budget, buffers[j * 2 + 1])) {
          return nullptr;
        }
        input.mask = buffers[j * 2 + 1].data();
      }
    }
    const size_t length = size_t(edit->rect.width) * edit->rect.height;
    edit->pixels.resize(length * 4);
    if (!valid_status(bpp_ffi_paint_compose(
            channel, layers.data(), layers.size(), edit->pixels.data(), length)) ||
        !append_edit(edits, std::move(edit)))
    {
      return nullptr;
    }
  }
  return commit_edits(edits, "Alloy Compose Paint Layers");
}

PyObject *paint_pixels(PyObject *, PyObject *args)
{
  if (!bpy_alloy_check_main()) {
    return nullptr;
  }
  PyObject *image, *number_value, *rect_value;
  uint32_t number;
  BppPaintRect rect{};
  ImageTileView view;
  if (!PyArg_ParseTuple(args, "OOO:paint_pixels", &image, &number_value, &rect_value) ||
      !parse_index(number_value, IMA_UDIM_MAX, number) || !parse_rect(rect_value, rect) ||
      !view.acquire(image, number, false) || !view.check_rect(rect))
  {
    return nullptr;
  }
  const std::vector<float> pixels = view.read(rect);
  return PyBytes_FromStringAndSize(reinterpret_cast<const char *>(pixels.data()),
                                   Py_ssize_t(pixels.size() * sizeof(float)));
}

PyObject *paint_tile_info(PyObject *, PyObject *args)
{
  PyObject *image, *number_value;
  uint32_t number;
  ImageTileView view;
  if (!bpy_alloy_check_main() || !PyArg_ParseTuple(args, "OO:paint_tile_info", &image, &number_value) ||
      !parse_index(number_value, IMA_UDIM_MAX, number) || !view.acquire(image, number, false))
  {
    return nullptr;
  }
  return Py_BuildValue("(iiO)", view.buffer->x, view.buffer->y, view.data ? Py_True : Py_False);
}

PyObject *paint_stage_tile(PyObject *, PyObject *args)
{
  PyObject *image, *number_value;
  const char *pixels;
  Py_ssize_t bytes;
  uint32_t number;
  TileEdit edit;
  if (!bpy_alloy_check_main() ||
      !PyArg_ParseTuple(args, "OOy#:paint_stage_tile", &image, &number_value, &pixels, &bytes) ||
      !parse_index(number_value, IMA_UDIM_MAX, number) || !edit.view.acquire(image, number, true))
  {
    return nullptr;
  }
  if (ID_REAL_USERS(&edit.view.image->id) != 0 || edit.view.image->id.us != 0 ||
      !(edit.view.tile->gen_flag & IMA_GEN_TILE) || !edit.view.image->packedfiles.is_empty())
  {
    PyErr_SetString(PyExc_ValueError, "Cooked pixels can only stage an unused generated tile");
    return nullptr;
  }
  edit.rect = {0, 0, uint32_t(edit.view.buffer->x), uint32_t(edit.view.buffer->y)};
  if (!edit.view.check_rect(edit.rect)) {
    return nullptr;
  }
  const size_t count = size_t(edit.rect.width) * edit.rect.height * 4;
  if (size_t(bytes) != count * sizeof(float)) {
    PyErr_SetString(PyExc_ValueError, "Cooked material pixels do not match the UDIM dimensions");
    return nullptr;
  }
  edit.pixels.resize(count);
  std::memcpy(edit.pixels.data(), pixels, count * sizeof(float));
  for (size_t i = 0; i < count; i++) {
    const float value = edit.pixels[i];
    if (!std::isfinite(value) || std::abs(value) > 65504.0f ||
        (i % 4 == 3 && (value < 0.0f || value > 1.0f)))
    {
      PyErr_SetString(PyExc_ValueError, "Cooked material pixels are out of range");
      return nullptr;
    }
  }
  write_edit(edit);
  Py_RETURN_NONE;
}

PyObject *paint_add_tile(PyObject *, PyObject *args)
{
  if (!bpy_alloy_check_main()) {
    return nullptr;
  }
  PyObject *image_value, *number_value, *width_value, *height_value;
  uint32_t number, width, height;
  if (!PyArg_ParseTuple(args, "OOOO:paint_add_tile", &image_value, &number_value, &width_value, &height_value) ||
      !parse_index(number_value, IMA_UDIM_MAX, number) ||
      !parse_index(width_value, max_dimension, width) ||
      !parse_index(height_value, max_dimension, height))
  {
    return nullptr;
  }
  if (!width || !height || size_t(width) * height > 8 * max_region) {
    PyErr_SetString(PyExc_ValueError, "Alloy generated tile exceeds the allocation limit");
    return nullptr;
  }
  Image *image = original_image(image_value, true);
  if (!image) {
    return nullptr;
  }
  ImageTile *tile = BKE_image_add_tile(image, int(number), nullptr);
  if (!tile) {
    PyErr_SetString(PyExc_ValueError, "Invalid, duplicate, or unsupported UDIM tile");
    return nullptr;
  }
  tile->gen_x = int(width);
  tile->gen_y = int(height);
  tile->gen_depth = int(ImColorMode::RGBA);
  tile->gen_type = IMA_GENTYPE_BLANK;
  tile->gen_flag |= IMA_GEN_FLOAT;
  std::fill_n(tile->gen_color, 4, 0.0f);
  if (!BKE_image_fill_tile(image, tile)) {
    BKE_image_remove_tile(image, tile);
    PyErr_SetString(PyExc_RuntimeError, "Could not allocate the Alloy UDIM buffer");
    return nullptr;
  }
  DEG_id_tag_update(&image->id, ID_RECALC_EDITORS | ID_RECALC_SOURCE);
  WM_main_add_notifier(NC_IMAGE | ND_DISPLAY, image);
  Py_RETURN_NONE;
}

}  // namespace

PyMethodDef *bpy_alloy_paint_methods()
{
  static PyMethodDef methods[] = {
      {"paint_stroke", paint_stroke, METH_VARARGS, "Paint one UV stroke into a batch of UDIM layers."},
      {"paint_compose", paint_compose, METH_O, "Compose a batch of PBR texture rectangles."},
      {"paint_pixels", paint_pixels, METH_VARARGS, "Copy a UDIM rectangle as straight float RGBA."},
      {"paint_tile_info", paint_tile_info, METH_VARARGS, "Read a resident float UDIM's dimensions and color role."},
      {"paint_stage_tile", paint_stage_tile, METH_VARARGS, "Stage cooked pixels in a new unused UDIM."},
      {"paint_add_tile", paint_add_tile, METH_VARARGS, "Add a transparent float UDIM to an image."},
      {nullptr, nullptr, 0, nullptr},
  };
  return methods;
}

}  // namespace blender
