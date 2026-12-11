/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#pragma once

namespace blender {

PyObject *BPyInit__alloy();
bool bpy_alloy_check_main();
PyMethodDef *bpy_alloy_font_methods();
PyMethodDef *bpy_alloy_material_methods();
PyMethodDef *bpy_alloy_paint_methods();
PyMethodDef *bpy_alloy_vse_methods();
PyObject *bpy_alloy_meter_start(PyObject *, PyObject *);
PyObject *bpy_alloy_meter_poll(PyObject *, PyObject *);
PyObject *bpy_alloy_meter_cancel(PyObject *, PyObject *);

}  // namespace blender
