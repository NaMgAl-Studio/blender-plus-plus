/* SPDX-FileCopyrightText: 2026 NaMgAl Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#pragma once

namespace blender {

struct ARegion;
struct bContext;
struct wmWindow;

enum class AlloyStudioState { Unavailable, Hidden, Visible };

AlloyStudioState ED_alloy_studio_region_state(const bContext *C);
bool ED_alloy_studio_region_set(bContext *C, bool show);
bool ED_alloy_studio_region_draw(bContext *C, ARegion *region);
bool ED_alloy_studio_region_owns_hit_rect(const ARegion *region);
void ED_alloy_studio_region_leave(wmWindow *win, ARegion *region);

}  // namespace blender
