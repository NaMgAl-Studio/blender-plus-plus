/* SPDX-FileCopyrightText: 2026 NaMgAl Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#pragma once

#include <string>

#include "BLI_string_ref.hh"

namespace blender {

struct ARegion;
struct bContext;
struct PointerRNA;
struct wmWindow;

enum class AlloyStudioState { Unavailable, Hidden, Visible };
enum class AlloyStudioModelResult { Updated, Waiting, Rejected };

AlloyStudioState ED_alloy_studio_region_state(const bContext *C, bool font_picker = false);
bool ED_alloy_studio_region_set(bContext *C, bool show, bool font_picker = false);
AlloyStudioModelResult ED_alloy_studio_model_set(const bContext *C,
                                               StringRef model,
                                               bool font_picker = false);
std::string ED_alloy_studio_command_take(const bContext *C, bool font_picker = false);
bool ED_alloy_studio_region_draw(bContext *C, ARegion *region, bool overlay = false);
PointerRNA ED_alloy_studio_active_curve(const bContext *C);
bool ED_alloy_studio_region_owns_hit_rect(const ARegion *region);
void ED_alloy_studio_region_leave(wmWindow *win, ARegion *region);

}  // namespace blender
