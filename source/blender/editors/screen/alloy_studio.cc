/* SPDX-FileCopyrightText: 2026 NaMgAl Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#include <algorithm>
#include <iterator>
#include <string>

#include "BKE_context.hh"
#include "BKE_screen.hh"

#include "BLI_map.hh"
#include "BLI_string_ref.hh"
#include "BLI_time.h"

#include "CLG_log.h"
#include "DNA_node_types.h"
#include "DNA_space_types.h"
#include "DNA_userdef_types.h"
#include "ED_alloy_studio.hh"
#include "ED_screen.hh"
#include "ED_screen_types.hh"

#include "GPU_alloy_studio.hh"
#include "GPU_batch.hh"
#include "GPU_capabilities.hh"
#include "GPU_context.hh"
#include "GPU_framebuffer.hh"
#include "GPU_index_buffer.hh"
#include "GPU_init_exit.hh"
#include "GPU_matrix.hh"
#include "GPU_shader.hh"
#include "GPU_state.hh"
#include "GPU_texture.hh"
#include "GPU_vertex_buffer.hh"
#include "GPU_viewport.hh"

#include "MEM_guardedalloc.h"
#include "UI_resources.hh"
#include "WM_api.hh"
#include "WM_types.hh"
#include "wm_event_types.hh"
#include "wm_window.hh"

#include "bpp_rust.h"
#include "screen_intern.hh"

namespace blender {
namespace {

CLG_LogRef LOG = {"studio.host"};

struct StudioRegion {
  ARegion *region;
  wmWindow *window;
  bool opened_sidebar;
  bool font_picker;
  GPUAlloyVulkanContext device = {};
  BppEguiHost *host = nullptr;
  std::string model;
  gpu::Shader *shader = nullptr;
  Map<uint64_t, gpu::Texture *> textures;
  wmTimer *timer = nullptr;
  bool drawing = false;
  bool hovered = false;
  bool keyboard = false;
  bool ime_active = false;
  bool failed = false;

  void reset_renderer()
  {
    for (gpu::Texture *texture : textures.values()) {
      GPU_texture_free(texture);
    }
    textures.clear();
    if (shader) {
      GPU_shader_free(shader);
      shader = nullptr;
    }
    bpp_ffi_egui_close(host);
    host = nullptr;
    model.clear();
    drawing = false;
    hovered = false;
    keyboard = false;
  }
};

/* The region's WM handler owns the state and removes it on region/area exit or hide. */
Map<const ARegion *, StudioRegion *> mounted_regions;

ARegion *region_for_context(const bContext *C, BppEguiRegion &r_kind, const bool font_picker = false)
{
  const ScrArea *area = CTX_wm_area(C);
  if (!area || !area->type || (area->flag & AREA_FLAG_OFFSCREEN)) {
    return nullptr;
  }
  if (font_picker) {
    if (!ELEM(area->spacetype, SPACE_PROPERTIES, SPACE_SEQ)) {
      return nullptr;
    }
    r_kind = BppEguiRegion_FontPicker;
    ARegion *region = BKE_area_find_region_type(area, RGN_TYPE_WINDOW);
    if (area->spacetype == SPACE_SEQ && (!region || !region->runtime->visible)) {
      region = BKE_area_find_region_type(area, RGN_TYPE_PREVIEW);
    }
    return region;
  }
  int region_type = RGN_TYPE_UI;
  switch (area->spacetype) {
    case SPACE_IMAGE: {
      const SpaceImage *sima = CTX_wm_space_image(C);
      if (!sima || sima->mode != SI_MODE_PAINT) {
        return nullptr;
      }
      r_kind = BppEguiRegion_PaintInspector;
      break;
    }
    case SPACE_VIEW3D:
      if (CTX_data_mode_enum(C) != CTX_MODE_PAINT_TEXTURE) {
        return nullptr;
      }
      r_kind = BppEguiRegion_PaintInspector;
      break;
    case SPACE_NODE: {
      const SpaceNode *snode = CTX_wm_space_node(C);
      if (!snode || !ELEM(StringRef(snode->tree_idname), "ShaderNodeTree", "AlloyTextureGraphTree")) {
        return nullptr;
      }
      r_kind = BppEguiRegion_MaterialCanvas;
      region_type = RGN_TYPE_WINDOW;
      break;
    }
    case SPACE_GRAPH:
      r_kind = BppEguiRegion_VelocityCanvas;
      region_type = RGN_TYPE_WINDOW;
      break;
    case SPACE_SEQ:
      r_kind = BppEguiRegion_FinishingInspector;
      break;
    default:
      return nullptr;
  }
  return BKE_area_find_region_type(area, region_type);
}

struct StudioCanvas {
  int x;
  int y;
  BppEguiGeometry geometry;
};

StudioCanvas canvas_for(const StudioRegion &studio)
{
  const int width = std::max(0, int(studio.region->winx));
  const int height = std::max(0, int(studio.region->winy));
  const float scale = std::clamp(float(UI_SCALE_FAC), 0.25f, 8.0f);
  if (!studio.font_picker) {
    return {0, 0, {uint32_t(width), uint32_t(height), scale}};
  }
  const int margin = int(8 * scale);
  const int w = std::clamp(width - 2 * margin, 0, int(560 * scale));
  const int h = std::clamp(height - 2 * margin, 0, int(600 * scale));
  return {std::max(0, width - w - margin), margin, {uint32_t(w), uint32_t(h), scale}};
}

void stop_ime(StudioRegion &studio)
{
#ifdef WITH_INPUT_IME
  if (studio.ime_active) {
    wm_window_IME_end(studio.window);
    studio.ime_active = false;
  }
#else
  UNUSED_VARS(studio);
#endif
}

void leave_region(StudioRegion &studio)
{
  stop_ime(studio);
  if (!studio.hovered || !studio.host) {
    return;
  }
  studio.hovered = studio.keyboard = false;
  BppEguiEvent leave{};
  leave.kind = BppEguiEventKind_Leave;
  bpp_ffi_egui_event(studio.host, canvas_for(studio).geometry, leave);
  ED_region_tag_redraw(studio.region);
}

void remove_region(bContext *C, void *data)
{
  StudioRegion *studio = static_cast<StudioRegion *>(data);
  stop_ime(*studio);
  if (studio->timer) {
    WM_event_timer_remove(CTX_wm_manager(C), studio->window, studio->timer);
  }
  mounted_regions.remove(studio->region);
  studio->reset_renderer();
  MEM_delete(studio);
}

StringRef key_name(const wmEvent &event)
{
  const int type = event.type;
  switch (type) {
    case EVT_LEFTARROWKEY:
      return "ArrowLeft";
    case EVT_RIGHTARROWKEY:
      return "ArrowRight";
    case EVT_UPARROWKEY:
      return "ArrowUp";
    case EVT_DOWNARROWKEY:
      return "ArrowDown";
    case EVT_HOMEKEY:
      return "Home";
    case EVT_ENDKEY:
      return "End";
    case EVT_PAGEUPKEY:
      return "PageUp";
    case EVT_PAGEDOWNKEY:
      return "PageDown";
    case EVT_INSERTKEY:
      return "Insert";
    case EVT_ESCKEY:
      return "Escape";
    case EVT_RETKEY:
    case EVT_PADENTER:
      return "Enter";
    case EVT_TABKEY:
      return "Tab";
    case EVT_BACKSPACEKEY:
      return "Backspace";
    case EVT_DELKEY:
      return "Delete";
    case EVT_SPACEKEY:
      return "Space";
  }
  if (type >= EVT_AKEY && type <= EVT_ZKEY) {
    return StringRef("ABCDEFGHIJKLMNOPQRSTUVWXYZ" + (type - EVT_AKEY), 1);
  }
  if (type >= EVT_ZEROKEY && type <= EVT_NINEKEY) {
    return StringRef("0123456789" + (type - EVT_ZEROKEY), 1);
  }
  if (type >= EVT_PAD0 && type <= EVT_PAD9) {
    return StringRef("0123456789" + (type - EVT_PAD0), 1);
  }
  return {};
}

int handle_event(bContext *C, const wmEvent *event, void *data)
{
  StudioRegion &studio = *static_cast<StudioRegion *>(data);
  ARegion *region = studio.region;
  if (studio.timer && event->type == TIMER && event->customdata == studio.timer) {
    WM_event_timer_remove(CTX_wm_manager(C), studio.window, studio.timer);
    studio.timer = nullptr;
    if (region->runtime->visible) {
      ED_region_tag_redraw(region);
    }
    return WM_UI_HANDLER_CONTINUE;
  }
  if (event->type == WINDEACTIVATE) {
    leave_region(studio);
    return WM_UI_HANDLER_CONTINUE;
  }
  if (ISTIMER(event->type) || !studio.drawing) {
    return WM_UI_HANDLER_CONTINUE;
  }
  BppEguiRegion kind{};
  ScrArea *area = CTX_wm_area(C);
  if (region_for_context(C, kind, studio.font_picker) != region ||
      !ED_region_contains_xy(region, event->xy))
  {
    leave_region(studio);
    return WM_UI_HANDLER_CONTINUE;
  }
  if (ED_area_actionzone_find_xy(area, event->xy)) {
    leave_region(studio);
    return WM_UI_HANDLER_CONTINUE;
  }
  const StudioCanvas canvas = canvas_for(studio);
  const BppEguiGeometry geometry = canvas.geometry;
  const int x = event->xy[0] - region->winrct.xmin - canvas.x;
  const int y = event->xy[1] - region->winrct.ymin - canvas.y;
  if (x < 0 || y < 0 || x >= int(geometry.width) || y >= int(geometry.height)) {
    leave_region(studio);
    return WM_UI_HANDLER_CONTINUE;
  }
  BppEguiEvent input{};
  input.x = float(x);
  input.y = float(int(geometry.height) - 1 - y);
  input.modifiers = ((event->modifier & KM_SHIFT) ? BPP_EGUI_SHIFT : 0) |
                    ((event->modifier & KM_CTRL) ? BPP_EGUI_CTRL : 0) |
                    ((event->modifier & KM_ALT) ? BPP_EGUI_ALT : 0) |
                    ((event->modifier & KM_OSKEY) ? BPP_EGUI_MAC_CMD : 0);
  input.pressed = ELEM(event->val, KM_PRESS, KM_DBL_CLICK);
  auto send = [&](BppEguiEventKind type, StringRef text = {}) {
    input.kind = type;
    input.text = reinterpret_cast<const uint8_t *>(text.data());
    input.text_len = text.size();
    const BppEguiStatus status = bpp_ffi_egui_event(studio.host, geometry, input);
    if (status == BppEguiStatus_Ready) {
      ED_region_tag_redraw(region);
      return true;
    }
    if (status != BppEguiStatus_Outside) {
      CLOG_WARN(&LOG, "Studio input rejected (status %d)", int(status));
    }
    return false;
  };
  if (!studio.hovered || ISMOUSE_MOTION(event->type)) {
    studio.hovered = send(BppEguiEventKind_Move);
    send(BppEguiEventKind_Modifiers);
  }
  if (!studio.hovered) {
    return WM_UI_HANDLER_CONTINUE;
  }
  switch (event->type) {
    case MOUSEMOVE:
    case INBETWEEN_MOUSEMOVE:
      return WM_UI_HANDLER_CONTINUE;
    case LEFTMOUSE:
    case RIGHTMOUSE:
    case MIDDLEMOUSE:
    case BUTTON4MOUSE:
    case BUTTON5MOUSE:
      if (input.pressed || event->val == KM_RELEASE) {
        input.button = event->type == LEFTMOUSE    ? 0 :
                       event->type == RIGHTMOUSE   ? 1 :
                       event->type == MIDDLEMOUSE  ? 2 :
                       event->type == BUTTON4MOUSE ? 3 :
                                                     4;
        send(BppEguiEventKind_Button);
      }
      return WM_UI_HANDLER_BREAK;
    case WHEELUPMOUSE:
    case WHEELDOWNMOUSE:
    case WHEELLEFTMOUSE:
    case WHEELRIGHTMOUSE:
      input.delta_x = float(int(event->type == WHEELLEFTMOUSE) -
                            int(event->type == WHEELRIGHTMOUSE));
      input.delta_y = float(int(event->type == WHEELUPMOUSE) -
                            int(event->type == WHEELDOWNMOUSE));
      send(BppEguiEventKind_WheelSteps);
      return WM_UI_HANDLER_BREAK;
    case MOUSEPAN:
      input.delta_x = float(WM_event_absolute_delta_x(event));
      input.delta_y = float(WM_event_absolute_delta_y(event));
      send(BppEguiEventKind_WheelPixels);
      return WM_UI_HANDLER_BREAK;
#ifdef WITH_INPUT_IME
    case WM_IME_COMPOSITE_START:
    case WM_IME_COMPOSITE_EVENT:
    case WM_IME_COMPOSITE_END: {
      if (!studio.ime_active) {
        return WM_UI_HANDLER_CONTINUE;
      }
      const wmIMEData *ime = studio.window->runtime->ime_data;
      if (event->type == WM_IME_COMPOSITE_EVENT && ime && !ime->result.empty()) {
        send(BppEguiEventKind_ImeCommit, ime->result);
      }
      if (event->type == WM_IME_COMPOSITE_EVENT && ime) {
        send(BppEguiEventKind_ImePreedit, ime->composite);
      }
      else {
        send(BppEguiEventKind_ImePreedit);
      }
      return WM_UI_HANDLER_BREAK;
    }
#endif
    default:
      break;
  }
  if (ISKEYMODIFIER(event->type)) {
    send(BppEguiEventKind_Modifiers);
    return WM_UI_HANDLER_CONTINUE;
  }
  if (!ISKEYBOARD(event->type) || !ELEM(event->val, KM_PRESS, KM_RELEASE)) {
    return WM_UI_HANDLER_CONTINUE;
  }
  if (!studio.keyboard && (studio.font_picker || region->regiontype != RGN_TYPE_WINDOW)) {
    return WM_UI_HANDLER_CONTINUE;
  }
#ifdef __APPLE__
  const bool command = (input.modifiers & BPP_EGUI_MAC_CMD) != 0;
#else
  const bool command = (input.modifiers & BPP_EGUI_CTRL) != 0;
#endif
  if (command && input.pressed && studio.keyboard) {
    if (event->type == EVT_CKEY || event->type == EVT_XKEY) {
      send(event->type == EVT_CKEY ? BppEguiEventKind_Copy : BppEguiEventKind_Cut);
      return WM_UI_HANDLER_BREAK;
    }
    if (event->type == EVT_VKEY) {
      int length = 0;
      char *text = WM_clipboard_text_get(false, true, &length);
      if (text) {
        send(BppEguiEventKind_Paste, StringRef(text, length));
        MEM_delete(text);
      }
      return WM_UI_HANDLER_BREAK;
    }
  }
  const StringRef key = key_name(*event);
  if (!key.is_empty()) {
    send(BppEguiEventKind_Key, key);
  }
  if (input.pressed && !command && !studio.window->runtime->ime_data_is_composing &&
      static_cast<unsigned char>(event->utf8_buf[0]) >= ' ')
  {
    const char *end = std::find(std::begin(event->utf8_buf), std::end(event->utf8_buf), '\0');
    send(BppEguiEventKind_Text, StringRef(event->utf8_buf, end - event->utf8_buf));
  }
  return WM_UI_HANDLER_BREAK;
}

bool upload_atlases(StudioRegion &studio, const BppEguiFrame &frame)
{
  for (size_t i = 0; i < frame.texture_update_count; i++) {
    BppEguiTexture update;
    if (bpp_ffi_egui_texture_update(studio.host, i, &update) != BppEguiStatus_Ready) {
      return false;
    }
    const int width = int(update.size[0]);
    const int height = int(update.size[1]);
    gpu::Texture *texture = studio.textures.lookup_default(update.id, nullptr);
    if (update.full && (!texture || GPU_texture_width(texture) != width ||
                        GPU_texture_height(texture) != height))
    {
      gpu::Texture *replacement = GPU_texture_create_2d("Alloy studio atlas",
                                                        width,
                                                        height,
                                                        1,
                                                        gpu::TextureFormat::UNORM_8_8_8_8,
                                                        GPU_TEXTURE_USAGE_SHADER_READ,
                                                        nullptr);
      if (!replacement) {
        return false;
      }
      if (texture) {
        GPU_texture_free(texture);
      }
      studio.textures.add_overwrite(update.id, replacement);
      texture = replacement;
    }
    if (!texture || update.offset[0] + update.size[0] > uint32_t(GPU_texture_width(texture)) ||
        update.offset[1] + update.size[1] > uint32_t(GPU_texture_height(texture)))
    {
      return false;
    }
    GPU_texture_filter_mode(texture, update.linear);
    GPU_texture_update_sub(texture,
                           GPU_DATA_UBYTE,
                           update.rgba,
                           int(update.offset[0]),
                           int(update.offset[1]),
                           0,
                           width,
                           height,
                           1);
  }
  return true;
}

bool draw_packets(StudioRegion &studio, const BppEguiFrame &frame, const StudioCanvas canvas)
{
  const BppEguiGeometry geometry = canvas.geometry;
  if (frame.vertex_count == 0 || frame.index_count == 0 || frame.index_count % 3 != 0 ||
      frame.draw_count == 0)
  {
    return false;
  }
  for (size_t i = 0; i < frame.draw_count; i++) {
    if (!studio.textures.contains(frame.draws[i].texture)) {
      return false;
    }
  }
  GPUVertFormat format{};
  GPU_vertformat_attr_add(&format, "position", gpu::VertAttrType::SFLOAT_32_32);
  GPU_vertformat_attr_add(&format, "uv", gpu::VertAttrType::SFLOAT_32_32);
  GPU_vertformat_attr_add(&format, "color", gpu::VertAttrType::UNORM_8_8_8_8);
  gpu::VertBuf *verts = GPU_vertbuf_create_with_format_ex(format, GPU_USAGE_STREAM);
  GPU_vertbuf_data_alloc(*verts, uint(frame.vertex_count));
  BLI_assert(GPU_vertbuf_get_format(verts)->stride == sizeof(BppEguiVertex));
  for (uint i = 0; i < uint(frame.vertex_count); i++) {
    GPU_vertbuf_vert_set(verts, i, &frame.vertices[i]);
  }
  gpu::IndexBuf *indices = GPU_indexbuf_build_from_memory(GPU_PRIM_TRIS,
                                                         frame.indices,
                                                         int(frame.index_count / 3),
                                                         0,
                                                         int(frame.vertex_count) - 1,
                                                         false);
  gpu::Batch *batch = GPU_batch_create_ex(GPU_PRIM_TRIS,
                                         verts,
                                         indices,
                                         GPU_BATCH_OWNS_VBO | GPU_BATCH_OWNS_INDEX);

  int scissor[4];
  GPU_scissor_get(scissor);
  const GPUBlend blend = GPU_blend_get();
  const GPUDepthTest depth = GPU_depth_test_get();
  const GPUFaceCullTest culling = GPU_face_culling_get();
  const GPUWriteMask mask = GPU_write_mask_get();
  GPU_matrix_push();
  GPU_matrix_push_projection();
  GPU_matrix_identity_set();
  const float scale = frame.pixels_per_point;
  const int top = canvas.y + int(geometry.height);
  GPU_matrix_ortho_set(-float(canvas.x) / scale,
                      float(studio.region->winx - canvas.x) / scale,
                      float(top) / scale,
                      float(top - studio.region->winy) / scale,
                      -1.0f,
                      1.0f);
  GPU_blend(GPU_BLEND_ALPHA_PREMULT);
  GPU_depth_test(GPU_DEPTH_NONE);
  GPU_face_culling(GPU_CULL_NONE);
  GPU_write_mask(GPU_WRITE_COLOR);
  GPU_batch_set_shader(batch, studio.shader);
  gpu::Texture *bound = nullptr;
  for (size_t i = 0; i < frame.draw_count; i++) {
    const BppEguiDraw &packet = frame.draws[i];
    const int x = canvas.x + int(packet.scissor_min[0]);
    const int y = canvas.y + int(geometry.height - packet.scissor_min[1] - packet.scissor_size[1]);
    const int x0 = std::max(scissor[0], x);
    const int y0 = std::max(scissor[1], y);
    const int x1 = std::min(scissor[0] + scissor[2], x + int(packet.scissor_size[0]));
    const int y1 = std::min(scissor[1] + scissor[3], y + int(packet.scissor_size[1]));
    if (x1 <= x0 || y1 <= y0) {
      continue;
    }
    GPU_scissor(x0, y0, x1 - x0, y1 - y0);
    bound = studio.textures.lookup(packet.texture);
    GPU_texture_bind(bound, 0);
    GPU_alloy_studio_draw(batch, packet.index_start, packet.index_count, frame.draw_indexed_proc);
  }
  if (bound) {
    GPU_texture_unbind(bound);
  }
  GPU_shader_unbind();
  GPU_scissor(scissor[0], scissor[1], scissor[2], scissor[3]);
  GPU_write_mask(mask);
  GPU_face_culling(culling);
  GPU_depth_test(depth);
  GPU_blend(blend);
  GPU_matrix_pop_projection();
  GPU_matrix_pop();
  GPU_batch_discard(batch);
  return true;
}

bool draw_frame(bContext *C, StudioRegion &studio, const StudioCanvas canvas)
{
  const BppEguiFrame frame = bpp_ffi_egui_frame(
      studio.host, canvas.geometry, BLI_time_now_seconds(), uint32_t(GPU_max_texture_size()));
  if (frame.status != BppEguiStatus_Ready || !upload_atlases(studio, frame)) {
    return false;
  }
  if (GPUViewport *viewport = WM_draw_region_get_bound_viewport(studio.region)) {
    /* A viewport is allocated by WM, but its color target is bound by the editor draw callback. */
    int scissor[4];
    GPU_scissor_get(scissor);
    GPU_framebuffer_bind_no_srgb(GPU_viewport_framebuffer_overlay_get(viewport));
    GPU_scissor_test(true);
    GPU_scissor(scissor[0], scissor[1], scissor[2], scissor[3]);
  }
  if (!draw_packets(studio, frame, canvas)) {
    return false;
  }
  for (size_t i = 0; i < frame.texture_free_count; i++) {
    uint64_t id;
    if (bpp_ffi_egui_texture_free_id(studio.host, i, &id) != BppEguiStatus_Ready) {
      return false;
    }
    if (gpu::Texture **texture = studio.textures.lookup_ptr(id)) {
      GPU_texture_free(*texture);
      studio.textures.remove(id);
    }
  }
  studio.keyboard = frame.wants_keyboard;
#ifdef WITH_INPUT_IME
  if (studio.hovered && frame.has_ime_cursor && (WM_capabilities_flag() & WM_CAPABILITY_INPUT_IME))
  {
    const rcti &rct = studio.region->winrct;
    const float scale = frame.pixels_per_point;
    wm_window_IME_begin(studio.window,
                        rct.xmin + canvas.x + int(frame.ime_cursor[0] * scale),
                        rct.ymin + canvas.y + int(canvas.geometry.height) - 1 -
                            int((frame.ime_cursor[1] + frame.ime_cursor[3]) * scale),
                        0,
                        0,
                        false);
    studio.ime_active = true;
  }
  else {
    stop_ime(studio);
  }
#endif
  if (frame.clipboard) {
    const std::string text(reinterpret_cast<const char *>(frame.clipboard), frame.clipboard_len);
    WM_clipboard_text_set(text.c_str(), false);
  }
  if (!studio.timer && frame.repaint_ms != UINT32_MAX) {
    studio.timer = WM_event_timer_add(
        CTX_wm_manager(C), studio.window, TIMER, std::max(0.016, 0.001 * frame.repaint_ms));
  }
  return true;
}

}  // namespace

AlloyStudioState ED_alloy_studio_region_state(const bContext *C, const bool font_picker)
{
  const wmWindow *win = C ? CTX_wm_window(C) : nullptr;
  if (!win || !win->runtime->ghostwin) {
    return AlloyStudioState::Unavailable;
  }
  BppEguiRegion kind{};
  ARegion *region = region_for_context(C, kind, font_picker);
  if (!region || !GPU_is_init() || GPU_backend_get_type() != GPU_BACKEND_VULKAN) {
    return AlloyStudioState::Unavailable;
  }
  return mounted_regions.contains(region) ? AlloyStudioState::Visible : AlloyStudioState::Hidden;
}

bool ED_alloy_studio_region_set(bContext *C, const bool show, const bool font_picker)
{
  if (ED_alloy_studio_region_state(C, font_picker) == AlloyStudioState::Unavailable) {
    return false;
  }
  BppEguiRegion kind{};
  ScrArea *area = CTX_wm_area(C);
  ARegion *region = region_for_context(C, kind, font_picker);
  const ARegion *active = CTX_wm_region(C);
  if (active && (active->runtime->do_draw & RGN_DRAWING)) {
    return false;
  }
  StudioRegion *studio = mounted_regions.lookup_default(region, nullptr);
  if (show && !studio) {
    const bool hidden = (region->flag & RGN_FLAG_HIDDEN) != 0;
    if (hidden) {
      region->flag &= ~RGN_FLAG_HIDDEN;
      ED_region_visibility_change_update(C, area, region);
    }
    studio = MEM_new<StudioRegion>(__func__, region, CTX_wm_window(C), hidden, font_picker);
    mounted_regions.add_new(region, studio);
    WM_event_add_ui_handler(nullptr,
                            &region->runtime->handlers,
                            handle_event,
                            remove_region,
                            studio,
                            eWM_EventHandlerFlag(0));
  }
  else if (!show && studio) {
    const bool opened_sidebar = studio->opened_sidebar;
    WM_event_free_ui_handler_all(C, &region->runtime->handlers, handle_event, remove_region);
    if (opened_sidebar) {
      region->flag |= RGN_FLAG_HIDDEN;
      ED_region_visibility_change_update(C, area, region);
    }
  }
  ED_area_tag_redraw(area);
  return true;
}

AlloyStudioModelResult ED_alloy_studio_model_set(const bContext *C,
                                               const StringRef model,
                                               const bool font_picker)
{
  BppEguiRegion kind{};
  ARegion *region = region_for_context(C, kind, font_picker);
  StudioRegion *studio = region ? mounted_regions.lookup_default(region, nullptr) : nullptr;
  if (!studio || !studio->host) {
    return AlloyStudioModelResult::Waiting;
  }
  if (StringRef(studio->model) == model) {
    return AlloyStudioModelResult::Updated;
  }
  const BppEguiStatus status = bpp_ffi_egui_set_model(
      studio->host, reinterpret_cast<const uint8_t *>(model.data()), model.size());
  if (status != BppEguiStatus_Ready) {
    return AlloyStudioModelResult::Rejected;
  }
  studio->model.assign(model.data(), model.size());
  ED_region_tag_redraw(region);
  return AlloyStudioModelResult::Updated;
}

std::string ED_alloy_studio_command_take(const bContext *C, const bool font_picker)
{
  BppEguiRegion kind{};
  ARegion *region = region_for_context(C, kind, font_picker);
  StudioRegion *studio = region ? mounted_regions.lookup_default(region, nullptr) : nullptr;
  if (!studio || !studio->host) {
    return {};
  }
  size_t length = 0;
  const uint8_t *data = bpp_ffi_egui_command(studio->host, &length);
  if (!data) {
    return {};
  }
  std::string command(reinterpret_cast<const char *>(data), length);
  bpp_ffi_egui_command_clear(studio->host);
  return command;
}

bool ED_alloy_studio_region_draw(bContext *C, ARegion *region, const bool overlay)
{
  StudioRegion *studio = mounted_regions.lookup_default(region, nullptr);
  if (!studio || studio->font_picker != overlay) {
    return false;
  }
  BppEguiRegion kind{};
  GPUAlloyVulkanContext device;
  const StudioCanvas canvas = canvas_for(*studio);
  if (region_for_context(C, kind, studio->font_picker) != region || canvas.geometry.width < 2 ||
      canvas.geometry.height < 2 ||
      !GPU_alloy_studio_context_get(device))
  {
    leave_region(*studio);
    studio->drawing = false;
    return false;
  }
  if (device != studio->device) {
    stop_ime(*studio);
    studio->reset_renderer();
    studio->device = device;
    studio->failed = false;
  }
  if (!studio->host && !studio->failed) {
    const BppEguiDevice raw = {
        device.physical_device, device.device, device.queue, device.get_device_proc_addr};
    if (bpp_ffi_egui_open(BPP_EGUI_ABI_VERSION, uint32_t(kind), raw, &studio->host) ==
        BppEguiStatus_Ready)
    {
      studio->shader = GPU_shader_create_from_info_name("gpu_shader_alloy_studio");
    }
  }
  if (studio->failed) {
    return false;
  }
  if (studio->shader && draw_frame(C, *studio, canvas)) {
    studio->drawing = true;
    return true;
  }
  CLOG_WARN(&LOG, "Studio region could not draw using the active Vulkan context");
  stop_ime(*studio);
  studio->reset_renderer();
  studio->failed = true;
  return false;
}

void ED_alloy_studio_region_leave(wmWindow *win, ARegion *region)
{
  StudioRegion *studio = mounted_regions.lookup_default(region, nullptr);
  if (studio && studio->window == win) {
    leave_region(*studio);
  }
}

bool ED_alloy_studio_region_owns_hit_rect(const ARegion *region)
{
  const StudioRegion *studio = mounted_regions.lookup_default(region, nullptr);
  return studio && !studio->font_picker && studio->drawing && region->runtime->visible;
}

}  // namespace blender
