/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup pythonintern
 */

#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <array>
#include <cstdint>
#include <limits>
#include <optional>
#include <string>

#include "BKE_appdir.hh"
#include "BKE_callbacks.hh"
#include "BKE_context.hh"
#include "BKE_global.hh"
#include "BKE_lib_id.hh"
#include "BLI_fileops.h"
#include "BLI_path_utils.hh"
#include "BLI_threads.h"
#include "DNA_ID.h"
#include "ED_alloy_studio.hh"
#include "MEM_guardedalloc.h"
#include "RNA_access.hh"
#include "RNA_prototypes.hh"

#include "bpp_rust.h"
#include "bpy_alloy.hh"
#include "bpy_capi_utils.hh"
#include "bpy_rna.hh"

namespace blender {

enum class AlloyHandleKind : uint32_t {
  Scene = 1,
  Object = 2,
  Material = 3,
  Image = 4,
  Speaker = 6,
  Action = 7,
  Curve = 8,
};

static short handle_id_type(const uint32_t kind)
{
  switch (AlloyHandleKind(kind)) {
    case AlloyHandleKind::Scene:
      return ID_SCE;
    case AlloyHandleKind::Object:
      return ID_OB;
    case AlloyHandleKind::Material:
      return ID_MA;
    case AlloyHandleKind::Image:
      return ID_IM;
    case AlloyHandleKind::Speaker:
      return ID_SPK;
    case AlloyHandleKind::Action:
      return ID_AC;
    case AlloyHandleKind::Curve:
      return ID_CU_LEGACY;
  }
  return 0;
}

static constexpr std::array invalidation_events = {
    BKE_CB_EVT_LOAD_PRE,
    BKE_CB_EVT_UNDO_PRE,
    BKE_CB_EVT_REDO_PRE,
    BKE_CB_EVT_DEPSGRAPH_UPDATE_POST,
};
static std::array<bCallbackFuncStore, invalidation_events.size()> invalidators{};
static uint64_t generation = 1;
static uint64_t file_generation = 1;

static void invalidate(Main * /*bmain*/, PointerRNA ** /*pointers*/, int /*count*/, void * /*arg*/)
{
  if (BLI_thread_is_main() && generation <= std::numeric_limits<uint32_t>::max()) {
    generation++;
  }
}

static void invalidate_file(Main *, PointerRNA **, int, void *)
{
  if (BLI_thread_is_main()) {
    file_generation++;
  }
}

bool bpy_alloy_check_main()
{
  if (!BLI_thread_is_main() || !G_MAIN) {
    PyErr_SetString(PyExc_RuntimeError, "Alloy datablock operations require Blender's main thread");
    return false;
  }
  return true;
}

static PyObject *snapshot(PyObject * /*self*/, PyObject *value)
{
  if (!bpy_alloy_check_main()) {
    return nullptr;
  }
  const PointerRNA *ptr = pyrna_struct_as_ptr(value, RNA_ID);
  if (!ptr) {
    return nullptr;
  }
  const ID *id = static_cast<const ID *>(ptr->data);
  const short type = GS(id->name);
  uint32_t kind = 0;
  for (const AlloyHandleKind candidate : {AlloyHandleKind::Scene,
                                         AlloyHandleKind::Object,
                                         AlloyHandleKind::Material,
                                         AlloyHandleKind::Image,
                                         AlloyHandleKind::Speaker,
                                         AlloyHandleKind::Action,
                                         AlloyHandleKind::Curve})
  {
    if (handle_id_type(uint32_t(candidate)) == type) {
      kind = uint32_t(candidate);
      break;
    }
  }
  if (kind == 0 || BKE_libblock_find_session_uid(G_MAIN, type, id->session_uid) != id) {
    PyErr_SetString(PyExc_ValueError, "Expected a supported original Blender datablock");
    return nullptr;
  }
  if (generation > std::numeric_limits<uint32_t>::max()) {
    PyErr_SetString(PyExc_OverflowError, "Alloy snapshot generation exhausted");
    return nullptr;
  }
  return Py_BuildValue("(III)", id->session_uid, kind, uint32_t(generation));
}

static bool as_uint32(PyObject *obj, uint32_t &result)
{
  const unsigned long number = PyLong_AsUnsignedLong(obj);
  if (PyErr_Occurred()) {
    return false;
  }
  if (number > std::numeric_limits<uint32_t>::max()) {
    PyErr_SetString(PyExc_OverflowError, "Integer out of range for Alloy ABI");
    return false;
  }
  result = uint32_t(number);
  return true;
}

static PyObject *validate_snapshot(PyObject * /*self*/, PyObject *args)
{
  if (!bpy_alloy_check_main()) {
    return nullptr;
  }
  BppHandle handle{};
  PyObject *id_value, *kind_value, *generation_value;
  int for_edit = 0;
  if (!PyArg_ParseTuple(
          args, "(OOO)|p:validate_snapshot", &id_value, &kind_value, &generation_value, &for_edit) ||
      !as_uint32(id_value, handle.id) || !as_uint32(kind_value, handle.kind) ||
      !as_uint32(generation_value, handle.generation))
  {
    return nullptr;
  }
  const short type = handle_id_type(handle.kind);
  if (!type || !bpp_ffi_handle_is_valid(handle) || handle.generation != generation) {
    PyErr_SetString(PyExc_ReferenceError, "Invalid or stale Alloy datablock snapshot");
    return nullptr;
  }
  const ID *id = BKE_libblock_find_session_uid(G_MAIN, type, handle.id);
  if (!id) {
    PyErr_SetString(PyExc_ReferenceError, "The Alloy snapshot datablock no longer exists");
    return nullptr;
  }
  if (for_edit && (ID_IS_LINKED(id) || ID_IS_OVERRIDE_LIBRARY(id))) {
    PyErr_SetString(PyExc_PermissionError, "Alloy requires an editable local datablock");
    return nullptr;
  }
  Py_RETURN_NONE;
}

static PyObject *place_stem(PyObject * /*self*/, PyObject *args)
{
  PyObject *reference_value, *origin_value, *start_value, *rate_value, *num_value, *den_value;
  if (!PyArg_ParseTuple(args,
                        "OOOOOO:place_stem",
                        &reference_value,
                        &origin_value,
                        &start_value,
                        &rate_value,
                        &num_value,
                        &den_value))
  {
    return nullptr;
  }
  const auto time_reference = PyLong_AsUnsignedLongLong(reference_value);
  if (PyErr_Occurred()) {
    return nullptr;
  }
  const auto origin_samples = PyLong_AsUnsignedLongLong(origin_value);
  if (PyErr_Occurred()) {
    return nullptr;
  }
  const auto start_frame = PyLong_AsLongLong(start_value);
  uint32_t sample_rate, fps_num, fps_den;
  if (PyErr_Occurred() || !as_uint32(rate_value, sample_rate) || !as_uint32(num_value, fps_num) ||
      !as_uint32(den_value, fps_den))
  {
    return nullptr;
  }
  const BppStemPlacement result = bpp_ffi_place_stem(
      time_reference, origin_samples, start_frame, sample_rate, fps_num, fps_den);
  if (result.status) {
    PyErr_SetString(PyExc_ValueError, "Invalid stem rate or resulting frame");
    return nullptr;
  }
  return Py_BuildValue("(Ld)", static_cast<long long>(result.frame), result.delay_seconds);
}

struct SyncHandle {
  BppSyncClient *client;
  uint64_t file;

  ~SyncHandle()
  {
    bpp_ffi_sync_close(client);
  }
};

static constexpr const char *sync_capsule = "_alloy.sync_client";

static void sync_free(PyObject *capsule)
{
  MEM_delete(static_cast<SyncHandle *>(PyCapsule_GetPointer(capsule, sync_capsule)));
}

static SyncHandle *sync_handle(PyObject *capsule)
{
  if (!bpy_alloy_check_main()) {
    return nullptr;
  }
  return static_cast<SyncHandle *>(PyCapsule_GetPointer(capsule, sync_capsule));
}

static bool sync_is_current(SyncHandle &handle)
{
  if (handle.file != file_generation && handle.client) {
    bpp_ffi_sync_close(handle.client);
    handle.client = nullptr;
  }
  if (!handle.client) {
    PyErr_SetString(PyExc_ReferenceError, "Alloy Sync connection has closed");
    return false;
  }
  return true;
}

static BppBytes byte_view(const char *bytes, const Py_ssize_t size)
{
  return {reinterpret_cast<const uint8_t *>(bytes), size_t(size)};
}

static PyObject *sync_error(BppSyncStatus status)
{
  switch (status) {
    case BppSyncStatus_Unsupported:
      PyErr_SetString(PyExc_NotImplementedError, "Local Alloy Sync requires Linux");
      break;
    case BppSyncStatus_NotWriter:
      PyErr_SetString(PyExc_PermissionError, "The Alloy Sync peer owns transport");
      break;
    case BppSyncStatus_NotReady:
    case BppSyncStatus_QueueFull:
      PyErr_SetString(PyExc_BlockingIOError,
                      status == BppSyncStatus_NotReady ? "Alloy Sync handshake is incomplete" :
                                                        "Alloy Sync command queue is full");
      break;
    case BppSyncStatus_Disconnected:
      PyErr_SetString(PyExc_ConnectionError, "The Alloy Sync connection is unavailable");
      break;
    default:
      PyErr_SetString(PyExc_ValueError, "Invalid Alloy Sync message or configuration");
      break;
  }
  return nullptr;
}

static PyObject *sync_open(PyObject * /*self*/, PyObject *args)
{
  if (!bpy_alloy_check_main()) {
    return nullptr;
  }
  const char *project, *session, *path = "";
  Py_ssize_t project_len, session_len, path_len = 0;
  PyObject *num, *den, *rate, *buffer;
  int hour, minute, second, frame, drop = 0, writer = 0;
  if (!PyArg_ParseTuple(args,
                        "s#s#OOOO(iiii)|pps#:sync_open",
                        &project,
                        &project_len,
                        &session,
                        &session_len,
                        &num,
                        &den,
                        &rate,
                        &buffer,
                        &hour,
                        &minute,
                        &second,
                        &frame,
                        &drop,
                        &writer,
                        &path,
                        &path_len))
  {
    return nullptr;
  }
  BppSyncSettings settings{};
  if (!as_uint32(num, settings.fps_num) || !as_uint32(den, settings.fps_den) ||
      !as_uint32(rate, settings.sample_rate) || !as_uint32(buffer, settings.buffer_size))
  {
    return nullptr;
  }
  if (hour < 0 || hour >= 24 || minute < 0 || minute >= 60 || second < 0 || second >= 60 ||
      frame < 0 || frame >= 30)
  {
    PyErr_SetString(PyExc_ValueError, "Invalid Alloy Sync timecode origin");
    return nullptr;
  }
  settings.timecode_origin[0] = uint8_t(hour);
  settings.timecode_origin[1] = uint8_t(minute);
  settings.timecode_origin[2] = uint8_t(second);
  settings.timecode_origin[3] = uint8_t(frame);
  settings.drop_frame = drop;
  settings.can_write = writer;
  const BppSyncOpen result = bpp_ffi_sync_open(byte_view(project, project_len),
                                              byte_view(session, session_len),
                                              byte_view(path, path_len),
                                              settings);
  if (!result.client) {
    return sync_error(result.status);
  }
  SyncHandle *handle = MEM_new<SyncHandle>(__func__, result.client, file_generation);
  PyObject *capsule = PyCapsule_New(handle, sync_capsule, sync_free);
  if (!capsule) {
    MEM_delete(handle);
  }
  return capsule;
}

static PyObject *sync_close(PyObject * /*self*/, PyObject *capsule)
{
  SyncHandle *handle = sync_handle(capsule);
  if (!handle) {
    return nullptr;
  }
  bpp_ffi_sync_close(handle->client);
  handle->client = nullptr;
  Py_RETURN_NONE;
}

static PyObject *sync_poll(PyObject * /*self*/, PyObject *capsule)
{
  SyncHandle *handle = sync_handle(capsule);
  if (!handle || !sync_is_current(*handle)) {
    return nullptr;
  }
  const BppSyncEvent event = bpp_ffi_sync_poll(handle->client);
  const char *kind;
  switch (event.status) {
    case BppSyncStatus_Idle:
      Py_RETURN_NONE;
    case BppSyncStatus_ReadyReader:
      kind = "reader";
      break;
    case BppSyncStatus_ReadyWriter:
      kind = "writer";
      break;
    case BppSyncStatus_Message:
      kind = "message";
      break;
    case BppSyncStatus_Disconnected:
      kind = "disconnected";
      break;
    default:
      return sync_error(event.status);
  }
  PyObject *result = Py_BuildValue(
      "(sy#)", kind, reinterpret_cast<const char *>(event.bytes.data), Py_ssize_t(event.bytes.len));
  if (event.status == BppSyncStatus_Disconnected) {
    bpp_ffi_sync_close(handle->client);
    handle->client = nullptr;
  }
  return result;
}

static PyObject *sync_send(PyObject * /*self*/, PyObject *args)
{
  PyObject *capsule;
  const char *message;
  Py_ssize_t size;
  if (!PyArg_ParseTuple(args, "Oy#:sync_send", &capsule, &message, &size)) {
    return nullptr;
  }
  SyncHandle *handle = sync_handle(capsule);
  if (!handle || !sync_is_current(*handle)) {
    return nullptr;
  }
  const BppSyncStatus status = bpp_ffi_sync_send(handle->client, byte_view(message, size));
  if (status != BppSyncStatus_Idle) {
    return sync_error(status);
  }
  Py_RETURN_NONE;
}

struct DeformHandle {
  BppDeformSession *session;
  uint64_t file;

  ~DeformHandle()
  {
    bpp_ffi_deform_close(session);
  }
};

static constexpr const char *deform_capsule = "_alloy.deform_session";

static void deform_free(PyObject *capsule)
{
  MEM_delete(static_cast<DeformHandle *>(PyCapsule_GetPointer(capsule, deform_capsule)));
}

static DeformHandle *deform_handle(PyObject *capsule, const bool for_close = false)
{
  if (!bpy_alloy_check_main()) {
    return nullptr;
  }
  auto *handle = static_cast<DeformHandle *>(PyCapsule_GetPointer(capsule, deform_capsule));
  if (handle && !for_close && (!handle->session || handle->file != file_generation)) {
    PyErr_SetString(PyExc_ReferenceError, "Alloy deformation session is closed or stale");
    return nullptr;
  }
  return handle;
}

static PyObject *deform_error(const BppDeformStatus status, const BppBytes detail = {})
{
  PyObject *type = PyExc_RuntimeError;
  const char *message = "Alloy deformation worker failed";
  switch (status) {
    case BppDeformStatus_Invalid:
    case BppDeformStatus_Checkpoint:
      type = PyExc_ValueError;
      message = "Invalid Alloy deformation input";
      break;
    case BppDeformStatus_Limit:
      type = PyExc_ValueError;
      message = "Alloy deformation input exceeds the byte limit";
      break;
    case BppDeformStatus_Closed:
      type = PyExc_ReferenceError;
      message = "Alloy deformation worker is closed";
      break;
    case BppDeformStatus_Pending:
      type = PyExc_BlockingIOError;
      message = "An Alloy deformation operation is still pending";
      break;
    case BppDeformStatus_Numerical:
    case BppDeformStatus_Cancelled:
    case BppDeformStatus_Internal:
    case BppDeformStatus_Idle:
    case BppDeformStatus_Ready:
    case BppDeformStatus_Frame:
      break;
  }
  if (detail.len != 0) {
    PyObject *text = PyUnicode_FromStringAndSize(reinterpret_cast<const char *>(detail.data),
                                                 Py_ssize_t(detail.len));
    if (text) {
      PyErr_SetObject(type, text);
      Py_DECREF(text);
    }
  }
  else {
    PyErr_SetString(type, message);
  }
  return nullptr;
}

static PyObject *deform_open_result(BppDeformSession *session, const uint8_t *error)
{
  if (!session) {
    PyErr_SetString(PyExc_RuntimeError, reinterpret_cast<const char *>(error));
    return nullptr;
  }
  auto *handle = MEM_new<DeformHandle>(__func__, session, file_generation);
  PyObject *capsule = PyCapsule_New(handle, deform_capsule, deform_free);
  if (!capsule) {
    MEM_delete(handle);
  }
  return capsule;
}

static PyObject *deform_open(PyObject * /*self*/, PyObject *args)
{
  if (!bpy_alloy_check_main()) {
    return nullptr;
  }
  const char *spec, *checkpoint = "", *sha256 = "";
  Py_ssize_t spec_size, checkpoint_size = 0, sha256_size = 0;
  if (!PyArg_ParseTuple(args,
                        "y#|y#s#:deform_open",
                        &spec,
                        &spec_size,
                        &checkpoint,
                        &checkpoint_size,
                        &sha256,
                        &sha256_size))
  {
    return nullptr;
  }
  uint8_t error[BPP_DEFORM_ERROR_BYTES] = {};
  BppDeformSession *session = bpp_ffi_deform_open(byte_view(spec, spec_size),
                                                 byte_view(checkpoint, checkpoint_size),
                                                 byte_view(sha256, sha256_size),
                                                 error);
  return deform_open_result(session, error);
}

static PyObject *deform_open_bundled(PyObject * /*self*/, PyObject *value)
{
  if (!bpy_alloy_check_main()) {
    return nullptr;
  }
  char *spec;
  Py_ssize_t spec_size;
  if (PyBytes_AsStringAndSize(value, &spec, &spec_size) < 0) {
    return nullptr;
  }
  const std::optional<std::string> models = BKE_appdir_folder_id(BLENDER_DATAFILES, "models");
  if (!models) {
    PyErr_SetString(PyExc_FileNotFoundError, "Alloy Deform model datafiles are not installed");
    return nullptr;
  }

  constexpr const char *model = SEP_STR "deform" SEP_STR "learned_optimizer.npz";
  std::string path = *models + model;
  if (!BLI_exists(path.c_str())) {
    /* An unrelated user models directory should not hide the packaged model. */
    if (const auto system = BKE_appdir_folder_id(BLENDER_SYSTEM_DATAFILES, "models")) {
      path = *system + model;
    }
  }
  uint8_t error[BPP_DEFORM_ERROR_BYTES] = {};
  BppDeformSession *session = bpp_ffi_deform_open_bundled(
      byte_view(spec, spec_size), byte_view(path.data(), Py_ssize_t(path.size())), error);
  return deform_open_result(session, error);
}

static PyObject *deform_step(PyObject * /*self*/, PyObject *args)
{
  PyObject *capsule;
  const char *frame;
  Py_ssize_t size;
  if (!PyArg_ParseTuple(args, "Oy#:deform_step", &capsule, &frame, &size)) {
    return nullptr;
  }
  const DeformHandle *handle = deform_handle(capsule);
  if (!handle) {
    return nullptr;
  }
  const BppDeformStatus status = bpp_ffi_deform_step(handle->session, byte_view(frame, size));
  if (status != BppDeformStatus_Ready) {
    return deform_error(status);
  }
  Py_RETURN_NONE;
}

static PyObject *deform_reset(PyObject * /*self*/, PyObject *capsule)
{
  const DeformHandle *handle = deform_handle(capsule);
  if (!handle) {
    return nullptr;
  }
  const BppDeformStatus status = bpp_ffi_deform_reset(handle->session);
  if (status != BppDeformStatus_Ready) {
    return deform_error(status);
  }
  Py_RETURN_NONE;
}

static PyObject *deform_poll(PyObject * /*self*/, PyObject *capsule)
{
  const DeformHandle *handle = deform_handle(capsule);
  if (!handle) {
    return nullptr;
  }
  const BppDeformEvent event = bpp_ffi_deform_poll(handle->session);
  switch (event.status) {
    case BppDeformStatus_Idle:
    case BppDeformStatus_Pending:
      Py_RETURN_NONE;
    case BppDeformStatus_Ready:
      Py_RETURN_TRUE;
    case BppDeformStatus_Frame:
      return PyBytes_FromStringAndSize(reinterpret_cast<const char *>(event.bytes.data),
                                       Py_ssize_t(event.bytes.len));
    default:
      return deform_error(event.status, event.bytes);
  }
}

static PyObject *deform_close(PyObject * /*self*/, PyObject *capsule)
{
  DeformHandle *handle = deform_handle(capsule, true);
  if (!handle) {
    return nullptr;
  }
  BppDeformSession *session = handle->session;
  handle->session = nullptr;
  BppDeformStatus status;
  Py_BEGIN_ALLOW_THREADS
  status = bpp_ffi_deform_close(session);
  Py_END_ALLOW_THREADS
  if (status != BppDeformStatus_Ready) {
    return deform_error(status);
  }
  Py_RETURN_NONE;
}

static PyObject *deform_pc2_header(PyObject * /*self*/, PyObject *args)
{
  PyObject *points_value, *samples_value;
  uint32_t points, samples;
  float start, rate;
  if (!PyArg_ParseTuple(args, "OffO:deform_pc2_header", &points_value, &start, &rate, &samples_value) ||
      !as_uint32(points_value, points) || !as_uint32(samples_value, samples))
  {
    return nullptr;
  }
  const BppDeformPc2Header header = bpp_ffi_deform_pc2_header(points, start, rate, samples);
  if (header.status != BppDeformStatus_Ready) {
    return deform_error(header.status);
  }
  return PyBytes_FromStringAndSize(reinterpret_cast<const char *>(header.bytes), sizeof(header.bytes));
}

static PyObject *studio_region_state(PyObject * /*self*/, PyObject *args)
{
  int font_picker = 0;
  if (!bpy_alloy_check_main() || !PyArg_ParseTuple(args, "|p:studio_region_state", &font_picker)) {
    return nullptr;
  }
  switch (ED_alloy_studio_region_state(BPY_context_get(), font_picker)) {
    case AlloyStudioState::Hidden:
      Py_RETURN_FALSE;
    case AlloyStudioState::Visible:
      Py_RETURN_TRUE;
    case AlloyStudioState::Unavailable:
      Py_RETURN_NONE;
  }
  BLI_assert_unreachable();
  Py_RETURN_NONE;
}

static PyObject *studio_region_set(PyObject * /*self*/, PyObject *args)
{
  PyObject *show;
  int font_picker = 0;
  if (!bpy_alloy_check_main() ||
      !PyArg_ParseTuple(args, "O|p:studio_region_set", &show, &font_picker))
  {
    return nullptr;
  }
  if (!PyBool_Check(show)) {
    PyErr_SetString(PyExc_TypeError, "Expected a boolean studio visibility");
    return nullptr;
  }
  if (!ED_alloy_studio_region_set(BPY_context_get(), show == Py_True, font_picker)) {
    PyErr_SetString(PyExc_RuntimeError, "The Alloy studio requires an active Vulkan editor");
    return nullptr;
  }
  Py_RETURN_NONE;
}

static PyObject *studio_model_set(PyObject * /*self*/, PyObject *args)
{
  const char *data;
  Py_ssize_t length;
  int font_picker = 0;
  if (!bpy_alloy_check_main() ||
      !PyArg_ParseTuple(args, "y#|p:studio_model_set", &data, &length, &font_picker))
  {
    return nullptr;
  }
  switch (ED_alloy_studio_model_set(BPY_context_get(), StringRef(data, length), font_picker)) {
    case AlloyStudioModelResult::Updated:
      Py_RETURN_TRUE;
    case AlloyStudioModelResult::Waiting:
      Py_RETURN_FALSE;
    case AlloyStudioModelResult::Rejected:
      PyErr_SetString(PyExc_ValueError, "The hosted studio rejected its model");
      return nullptr;
  }
  BLI_assert_unreachable();
  return nullptr;
}

static PyObject *studio_command_take(PyObject * /*self*/, PyObject *args)
{
  int font_picker = 0;
  if (!bpy_alloy_check_main() || !PyArg_ParseTuple(args, "|p:studio_command_take", &font_picker)) {
    return nullptr;
  }
  const std::string command = ED_alloy_studio_command_take(BPY_context_get(), font_picker);
  if (command.empty()) {
    Py_RETURN_NONE;
  }
  return PyBytes_FromStringAndSize(command.data(), Py_ssize_t(command.size()));
}

static PyMethodDef alloy_methods[] = {
    {"snapshot", snapshot, METH_O, "Capture a generation-checked original datablock."},
    {"validate_snapshot", validate_snapshot, METH_VARARGS, "Reject stale or noneditable snapshots."},
    {"studio_region_state",
     studio_region_state,
     METH_VARARGS,
     "Return the current editor's studio visibility, or None when unavailable."},
    {"studio_region_set", studio_region_set, METH_VARARGS, "Set studio visibility in the current editor."},
    {"studio_model_set", studio_model_set, METH_VARARGS, "Publish a read-only model to the current studio."},
    {"studio_command_take", studio_command_take, METH_VARARGS, "Take the current region's pending command."},
    {"place_stem", place_stem, METH_VARARGS, "Resolve a BWF timestamp into a scene frame and delay."},
    {"sync_open", sync_open, METH_VARARGS, "Start a local Alloy Sync worker for the current file."},
    {"sync_close", sync_close, METH_O, "Close an Alloy Sync connection."},
    {"sync_poll", sync_poll, METH_O, "Read a single validated Alloy Sync event without waiting."},
    {"sync_send", sync_send, METH_VARARGS, "Queue a JSON Alloy Sync message without waiting."},
    {"deform_open", deform_open, METH_VARARGS, "Start a deformation worker with optional weights."},
    {"deform_open_bundled",
     deform_open_bundled,
     METH_O,
     "Start a deformation worker with the verified installed weights."},
    {"deform_step", deform_step, METH_VARARGS, "Queue one deformation frame."},
    {"deform_reset", deform_reset, METH_O, "Queue a reset to the initial deformation state."},
    {"deform_poll", deform_poll, METH_O, "Return readiness or frame bytes without waiting."},
    {"deform_close", deform_close, METH_O, "Cancel and release a deformation worker."},
    {"deform_pc2_header", deform_pc2_header, METH_VARARGS, "Encode a native point-cache header."},
    {nullptr, nullptr, 0, nullptr},
};

PyObject *BPyInit__alloy()
{
  const BppStats stats = bpp_ffi_stats();
  if (stats.abi_version != BPP_ABI_VERSION || stats.handle_size != sizeof(BppHandle)) {
    PyErr_SetString(PyExc_ImportError, "Incompatible Alloy studio ABI");
    return nullptr;
  }
  static bool callbacks_registered = false;
  if (!callbacks_registered && bpy_alloy_check_main()) {
    static bCallbackFuncStore file_invalidator{};
    file_invalidator.func = invalidate_file;
    BKE_callback_add(&file_invalidator, BKE_CB_EVT_LOAD_PRE);
    for (size_t i = 0; i < invalidation_events.size(); i++) {
      invalidators[i].func = invalidate;
      BKE_callback_add(&invalidators[i], invalidation_events[i]);
    }
    callbacks_registered = true;
  }
  if (!callbacks_registered) {
    return nullptr;
  }
  static PyModuleDef module = {
      PyModuleDef_HEAD_INIT, "_alloy", "Internal Alloy studio ABI.", -1, alloy_methods,
  };
  PyObject *result = PyModule_Create(&module);
  if (result && (PyModule_AddFunctions(result, bpy_alloy_font_methods()) < 0 ||
                 PyModule_AddFunctions(result, bpy_alloy_paint_methods()) < 0 ||
                 PyModule_AddFunctions(result, bpy_alloy_material_methods()) < 0 ||
                 PyModule_AddFunctions(result, bpy_alloy_vse_methods()) < 0))
  {
    Py_CLEAR(result);
  }
  return result;
}

}  // namespace blender
