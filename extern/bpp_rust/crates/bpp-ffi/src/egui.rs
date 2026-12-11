//! Synchronous, main-thread UI boundary. Frame views expire on the next frame or close.

use std::fmt;
use std::ptr;
use std::slice;

use ::egui::{Event, ImeEvent, Key, Modifiers, MouseWheelUnit, PointerButton, TextureId};
use bpp_egui_host::finishing::{CurveModel, FinishingInspector, FinishingModel, VelocityCanvas};
use bpp_egui_host::fonts::{FontModel, FontPicker};
use bpp_egui_host::matgraph::{GraphEditor, GraphModel};
use bpp_egui_host::paint::{PaintInspector, PaintModel};
use bpp_egui_host::{BorrowedVulkan, EguiRegionHost, Frame, FrameGeometry, HostError, InputEvent};

pub const BPP_EGUI_ABI_VERSION: u32 = 1;
pub const BPP_EGUI_SHIFT: u32 = 1;
pub const BPP_EGUI_CTRL: u32 = 2;
pub const BPP_EGUI_ALT: u32 = 4;
pub const BPP_EGUI_MAC_CMD: u32 = 8;

#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum BppEguiStatus {
    Ready = 0,
    Invalid = 1,
    Unavailable = 2,
    Outside = 3,
    Limit = 4,
}

impl From<HostError> for BppEguiStatus {
    fn from(error: HostError) -> Self {
        match error {
            HostError::Invalid => Self::Invalid,
            HostError::Unavailable => Self::Unavailable,
            HostError::Outside => Self::Outside,
            HostError::Limit => Self::Limit,
        }
    }
}

#[repr(u32)]
#[derive(Clone, Copy, Debug)]
pub enum BppEguiRegion {
    PaintInspector = 1,
    MaterialCanvas = 2,
    VelocityCanvas = 3,
    FinishingInspector = 4,
    FontPicker = 5,
}

impl BppEguiRegion {
    fn decode(raw: u32) -> Option<Self> {
        Some(match raw {
            1 => Self::PaintInspector,
            2 => Self::MaterialCanvas,
            3 => Self::VelocityCanvas,
            4 => Self::FinishingInspector,
            5 => Self::FontPicker,
            _ => return None,
        })
    }

    fn title(self) -> &'static str {
        match self {
            Self::PaintInspector => "Texture Paint Studio",
            Self::MaterialCanvas => "Texture Graph",
            Self::VelocityCanvas => "Velocity Curves",
            Self::FinishingInspector => "Finishing Inspector",
            Self::FontPicker => "Font Specimens",
        }
    }
}

#[repr(u32)]
#[derive(Clone, Copy, Debug)]
pub enum BppEguiEventKind {
    Move = 1,
    Button = 2,
    WheelSteps = 3,
    WheelPixels = 4,
    Key = 5,
    Text = 6,
    ImePreedit = 7,
    ImeCommit = 8,
    Leave = 9,
    Copy = 10,
    Cut = 11,
    Paste = 12,
    Modifiers = 13,
}

#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct BppEguiDevice {
    pub physical_device: usize,
    pub device: usize,
    pub queue: usize,
    pub get_device_proc_addr: usize,
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppEguiGeometry {
    pub width: u32,
    pub height: u32,
    pub pixels_per_point: f32,
}

impl From<BppEguiGeometry> for FrameGeometry {
    fn from(geometry: BppEguiGeometry) -> Self {
        Self {
            pixels: [geometry.width, geometry.height],
            pixels_per_point: geometry.pixels_per_point,
        }
    }
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppEguiEvent {
    /// Raw `BppEguiEventKind` value. Unknown events are rejected.
    pub kind: u32,
    pub modifiers: u32,
    pub pressed: bool,
    pub button: u8,
    /// Region-relative physical pixels, top-left origin.
    pub x: f32,
    pub y: f32,
    pub delta_x: f32,
    pub delta_y: f32,
    /// Optional UTF-8 bytes. Used for key names, typed text, IME and clipboard text.
    pub text: *const u8,
    pub text_len: usize,
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppEguiVertex {
    pub position: [f32; 2],
    pub uv: [f32; 2],
    pub color: [u8; 4],
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppEguiDraw {
    pub texture: u64,
    pub scissor_min: [u32; 2],
    pub scissor_size: [u32; 2],
    pub index_start: u32,
    pub index_count: u32,
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppEguiFrame {
    pub status: BppEguiStatus,
    pub vertices: *const BppEguiVertex,
    pub indices: *const u32,
    pub draws: *const BppEguiDraw,
    pub vertex_count: usize,
    pub index_count: usize,
    pub draw_count: usize,
    pub texture_update_count: usize,
    pub texture_free_count: usize,
    pub draw_indexed_proc: usize,
    pub pixels_per_point: f32,
    pub wants_keyboard: bool,
    pub has_ime_cursor: bool,
    pub ime_cursor: [f32; 4],
    pub repaint_ms: u32,
    pub clipboard: *const u8,
    pub clipboard_len: usize,
}

impl BppEguiFrame {
    const fn empty(status: BppEguiStatus) -> Self {
        Self {
            status,
            vertices: ptr::null(),
            indices: ptr::null(),
            draws: ptr::null(),
            vertex_count: 0,
            index_count: 0,
            draw_count: 0,
            texture_update_count: 0,
            texture_free_count: 0,
            draw_indexed_proc: 0,
            pixels_per_point: 1.0,
            wants_keyboard: false,
            has_ime_cursor: false,
            ime_cursor: [0.0; 4],
            repaint_ms: u32::MAX,
            clipboard: ptr::null(),
            clipboard_len: 0,
        }
    }
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppEguiTexture {
    pub id: u64,
    pub size: [u32; 2],
    pub offset: [u32; 2],
    pub full: bool,
    pub linear: bool,
    /// Premultiplied RGBA8, rows ordered from top to bottom.
    pub rgba: *const u8,
}

pub struct BppEguiHost {
    device: BorrowedVulkan,
    region: BppEguiRegion,
    ui: EguiRegionHost,
    frame: Option<Frame>,
    vertices: Vec<BppEguiVertex>,
    indices: Vec<u32>,
    draws: Vec<BppEguiDraw>,
    updates: Vec<BppEguiTexture>,
    frees: Vec<u64>,
    sample: ::egui::TextureHandle,
    input_sample: String,
    paint: PaintInspector,
    paint_model: Option<PaintModel>,
    graph: GraphEditor,
    graph_model: Option<GraphModel>,
    velocity: VelocityCanvas,
    curve_model: Option<CurveModel>,
    finishing: FinishingInspector,
    finishing_model: Option<FinishingModel>,
    fonts: FontPicker,
    font_model: Option<FontModel>,
    command: Vec<u8>,
}

impl fmt::Debug for BppEguiHost {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("BppEguiHost")
            .field("region", &self.region)
            .finish_non_exhaustive()
    }
}

/// Open a host against the active GHOST Vulkan handles, without taking ownership.
///
/// # Safety
/// `out` is writable and the device fields refer to one live context. All host calls must occur
/// on Blender's main thread. The GPU device must outlive any queued packets using its entry point.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_egui_open(
    abi_version: u32,
    region: u32,
    device: BppEguiDevice,
    out: *mut *mut BppEguiHost,
) -> BppEguiStatus {
    // SAFETY: The caller provides an exclusive writable output for the handle.
    let Some(out) = (unsafe { out.as_mut() }) else {
        return BppEguiStatus::Invalid;
    };
    *out = ptr::null_mut();
    if abi_version != BPP_EGUI_ABI_VERSION {
        return BppEguiStatus::Invalid;
    }
    let Some(region) = BppEguiRegion::decode(region) else {
        return BppEguiStatus::Invalid;
    };
    // SAFETY: The compositor passes the device and loader it owns.
    let device = unsafe {
        BorrowedVulkan::from_raw(
            device.physical_device,
            device.device,
            device.queue,
            device.get_device_proc_addr,
        )
    };
    let device = match device {
        Ok(device) => device,
        Err(error) => return error.into(),
    };
    let ui = EguiRegionHost::default();
    let pixels = (0..16 * 16)
        .map(|i| {
            let [r, g, b] = if (i / 64 + i % 16 / 4) % 2 == 0 {
                [0x12, 0x69, 0xcc]
            } else {
                [0x30; 3]
            };
            ::egui::Color32::from_rgb(r, g, b)
        })
        .collect();
    let sample = ui.context().load_texture(
        "Alloy Studio preview",
        ::egui::ColorImage::new([16, 16], pixels),
        ::egui::TextureOptions::NEAREST,
    );
    *out = Box::into_raw(Box::new(BppEguiHost {
        device,
        region,
        ui,
        frame: None,
        vertices: Vec::new(),
        indices: Vec::new(),
        draws: Vec::new(),
        updates: Vec::new(),
        frees: Vec::new(),
        sample,
        input_sample: String::new(),
        paint: PaintInspector::default(),
        paint_model: None,
        graph: GraphEditor::default(),
        graph_model: None,
        velocity: VelocityCanvas::default(),
        curve_model: None,
        finishing: FinishingInspector::default(),
        finishing_model: None,
        fonts: FontPicker::default(),
        font_model: None,
        command: Vec::new(),
    }));
    BppEguiStatus::Ready
}

/// Replace the read-only model for a mounted region. The input is bounded UTF-8 JSON.
///
/// # Safety
/// `host` must be live and exclusive, and `data` must contain `length` readable bytes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_egui_set_model(
    host: *mut BppEguiHost,
    data: *const u8,
    length: usize,
) -> BppEguiStatus {
    // SAFETY: The caller owns the host.
    let Some(host) = (unsafe { host.as_mut() }) else {
        return BppEguiStatus::Invalid;
    };
    let limit = if matches!(host.region, BppEguiRegion::FontPicker) {
        2 * 1024 * 1024
    } else {
        256 * 1024
    };
    if data.is_null() || length == 0 || length > limit {
        return BppEguiStatus::Limit;
    }
    // SAFETY: The caller supplies length readable bytes.
    let data = unsafe { slice::from_raw_parts(data, length) };
    match host.region {
        BppEguiRegion::PaintInspector => match serde_json::from_slice::<PaintModel>(data) {
            Ok(model) if model.layers.len() <= 32 && model.sets.len() <= 16 => {
                host.paint_model = Some(model);
                BppEguiStatus::Ready
            }
            _ => BppEguiStatus::Invalid,
        },
        BppEguiRegion::MaterialCanvas => match serde_json::from_slice::<GraphModel>(data) {
            Ok(model) if model.valid() => {
                host.graph_model = Some(model);
                BppEguiStatus::Ready
            }
            _ => BppEguiStatus::Invalid,
        },
        BppEguiRegion::VelocityCanvas => match serde_json::from_slice::<CurveModel>(data) {
            Ok(model) if model.valid() => {
                host.curve_model = Some(model);
                BppEguiStatus::Ready
            }
            _ => BppEguiStatus::Invalid,
        },
        BppEguiRegion::FinishingInspector => match serde_json::from_slice::<FinishingModel>(data) {
            Ok(model) if model.valid() => {
                host.finishing_model = Some(model);
                BppEguiStatus::Ready
            }
            _ => BppEguiStatus::Invalid,
        },
        BppEguiRegion::FontPicker => match serde_json::from_slice::<FontModel>(data) {
            Ok(model) if model.valid() => {
                host.font_model = Some(model);
                BppEguiStatus::Ready
            }
            _ => BppEguiStatus::Invalid,
        },
    }
}

/// Borrow the pending command. The pointer is null if there is no pending command.
///
/// # Safety
/// `host` is live and `length` is writable. Bytes remain valid only until another host call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_egui_command(
    host: *const BppEguiHost,
    length: *mut usize,
) -> *const u8 {
    // SAFETY: The out parameter is writable and the caller keeps the host alive.
    let (Some(host), Some(length)) = (unsafe { host.as_ref() }, unsafe { length.as_mut() }) else {
        return ptr::null();
    };
    *length = host.command.len();
    if *length == 0 {
        ptr::null()
    } else {
        host.command.as_ptr()
    }
}

/// # Safety
/// `host` must be live and exclusive.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_egui_command_clear(host: *mut BppEguiHost) {
    // SAFETY: The caller owns the host.
    if let Some(host) = unsafe { host.as_mut() } {
        host.command.clear();
    }
}

/// Release a region host, or do nothing for a null pointer.
///
/// # Safety
/// A nonnull host must be live and exclusively owned, with no outstanding frame views.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_egui_close(host: *mut BppEguiHost) {
    if !host.is_null() {
        // SAFETY: Only this entry point consumes the handle created in `open`.
        drop(unsafe { Box::from_raw(host) });
    }
}

/// Send one region-local event, copying its text before returning.
///
/// # Safety
/// `host` must be live and exclusive. If nonempty, `text` must address `text_len` readable bytes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_egui_event(
    host: *mut BppEguiHost,
    geometry: BppEguiGeometry,
    event: BppEguiEvent,
) -> BppEguiStatus {
    // SAFETY: The main-thread adapter exclusively owns this host.
    let Some(host) = (unsafe { host.as_mut() }) else {
        return BppEguiStatus::Invalid;
    };
    use BppEguiEventKind as Kind;
    let xy = [event.x, event.y];
    if event.kind != Kind::Leave as u32
        && (!(0.0..geometry.width as f32).contains(&event.x)
            || !(0.0..geometry.height as f32).contains(&event.y))
    {
        return BppEguiStatus::Outside;
    }
    let modifiers = Modifiers {
        shift: event.modifiers & BPP_EGUI_SHIFT != 0,
        ctrl: event.modifiers & BPP_EGUI_CTRL != 0,
        alt: event.modifiers & BPP_EGUI_ALT != 0,
        mac_cmd: event.modifiers & BPP_EGUI_MAC_CMD != 0,
        command: if cfg!(target_os = "macos") {
            event.modifiers & BPP_EGUI_MAC_CMD != 0
        } else {
            event.modifiers & BPP_EGUI_CTRL != 0
        },
    };
    let text = if event.text_len == 0 {
        ""
    } else {
        if event.text.is_null() {
            return BppEguiStatus::Invalid;
        }
        if event.text_len > 64 * 1024 {
            return BppEguiStatus::Limit;
        }
        // SAFETY: The caller holds the specified byte view for the duration of this call.
        let bytes = unsafe { slice::from_raw_parts(event.text, event.text_len) };
        match std::str::from_utf8(bytes) {
            Ok(text) => text,
            Err(_) => return BppEguiStatus::Invalid,
        }
    };
    let event = match event.kind {
        kind if kind == Kind::Move as u32 => InputEvent::Move(xy),
        kind if kind == Kind::Button as u32 => {
            let button = match event.button {
                0 => PointerButton::Primary,
                1 => PointerButton::Secondary,
                2 => PointerButton::Middle,
                3 => PointerButton::Extra1,
                4 => PointerButton::Extra2,
                _ => return BppEguiStatus::Invalid,
            };
            InputEvent::Button(xy, button, event.pressed, modifiers)
        }
        kind if kind == Kind::WheelSteps as u32 || kind == Kind::WheelPixels as u32 => {
            let unit = if kind == Kind::WheelSteps as u32 {
                MouseWheelUnit::Line
            } else {
                MouseWheelUnit::Point
            };
            InputEvent::Scroll(xy, [event.delta_x, event.delta_y], unit, modifiers)
        }
        kind if kind == Kind::Key as u32 => {
            let Some(key) = Key::from_name(text) else {
                return BppEguiStatus::Invalid;
            };
            InputEvent::Key(key, event.pressed, modifiers)
        }
        kind if kind == Kind::Text as u32 => InputEvent::Text(text.to_owned()),
        kind if kind == Kind::ImePreedit as u32 => InputEvent::Ime(ImeEvent::Preedit {
            text: text.to_owned(),
            active_range_chars: None,
        }),
        kind if kind == Kind::ImeCommit as u32 => {
            InputEvent::Ime(ImeEvent::Commit(text.to_owned()))
        }
        kind if kind == Kind::Leave as u32 => InputEvent::Leave,
        kind if kind == Kind::Copy as u32 => InputEvent::Clipboard(Event::Copy),
        kind if kind == Kind::Cut as u32 => InputEvent::Clipboard(Event::Cut),
        kind if kind == Kind::Paste as u32 => InputEvent::Clipboard(Event::Paste(text.to_owned())),
        kind if kind == Kind::Modifiers as u32 => InputEvent::Modifiers(modifiers),
        _ => return BppEguiStatus::Invalid,
    };
    host.ui
        .event(geometry.into(), event)
        .map_or_else(BppEguiStatus::from, |()| BppEguiStatus::Ready)
}

/// Run the region UI and return borrowed draw packets. Upload changes before recording draws,
/// and retire textures only after the draw packets that reference them have been recorded.
///
/// # Safety
/// `host` must be live and exclusive. All views expire at the next `frame` or `close`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_egui_frame(
    host: *mut BppEguiHost,
    geometry: BppEguiGeometry,
    time_seconds: f64,
    texture_limit: u32,
) -> BppEguiFrame {
    // SAFETY: The Blender region exclusively owns this host.
    let Some(host) = (unsafe { host.as_mut() }) else {
        return BppEguiFrame::empty(BppEguiStatus::Invalid);
    };
    host.updates.clear();
    host.frees.clear();
    host.frame = None;
    let frame =
        host.ui
            .run_frame(geometry.into(), time_seconds, texture_limit, |ui| {
                let panel = ::egui::Frame::new()
                    .inner_margin(8)
                    .fill(ui.visuals().panel_fill)
                    .stroke(ui.visuals().window_stroke);
                ::egui::CentralPanel::default().frame(panel).show(ui, |ui| {
                    if let Some(model) = &host.paint_model {
                        if let Some(action) = host.paint.show(ui, model)
                            && host.command.is_empty()
                        {
                            host.command = serde_json::json!({
                                "material": model.material, "object": model.object,
                                "revision": model.revision, "action": action,
                            })
                            .to_string()
                            .into_bytes();
                        }
                        return;
                    }
                    if let Some(model) = &host.graph_model {
                        if let Some(action) = host.graph.show(ui, model)
                            && host.command.is_empty()
                        {
                            host.command = serde_json::json!({
                                "material": model.material, "object": model.object,
                                "revision": model.revision, "action": action,
                            })
                            .to_string()
                            .into_bytes();
                        }
                        return;
                    }
                    if let Some(model) = &host.curve_model {
                        if let Some(action) = host.velocity.show(ui, model)
                            && host.command.is_empty()
                        {
                            host.command = serde_json::json!({
                                "scene": model.scene, "owner": model.owner,
                                "revision": model.revision, "action": action,
                            })
                            .to_string()
                            .into_bytes();
                        }
                        return;
                    }
                    if let Some(model) = &host.finishing_model {
                        if let Some(action) = host.finishing.show(ui, model)
                            && host.command.is_empty()
                        {
                            host.command = serde_json::json!({
                                "scene": model.scene, "revision": model.revision, "action": action,
                            })
                            .to_string()
                            .into_bytes();
                        }
                        return;
                    }
                    if let Some(model) = &host.font_model {
                        if let Some(action) = host.fonts.show(ui, model)
                            && host.command.is_empty()
                        {
                            host.command = serde_json::json!({
                            "target": model.target, "revision": model.revision, "action": action,
                        }).to_string().into_bytes();
                        }
                        return;
                    }
                    ui.heading(host.region.title());
                    ui.separator();
                    ui.label("Shared Vulkan region");
                    ui.image((host.sample.id(), ::egui::vec2(32.0, 32.0)));
                    ui.add(
                        ::egui::TextEdit::singleline(&mut host.input_sample)
                            .hint_text("Keyboard and IME input")
                            .char_limit(512),
                    );
                });
            });
    let frame = match frame {
        Ok(frame) => frame,
        Err(error) => return BppEguiFrame::empty(error.into()),
    };
    host.vertices.clear();
    host.indices.clear();
    host.draws.clear();
    for packet in &frame.draws {
        let TextureId::Managed(texture) = packet.mesh.texture_id else {
            return BppEguiFrame::empty(BppEguiStatus::Unavailable);
        };
        let vertex_offset = host.vertices.len() as u32;
        host.draws.push(BppEguiDraw {
            texture,
            scissor_min: packet.scissor.min,
            scissor_size: packet.scissor.size,
            index_start: host.indices.len() as u32,
            index_count: packet.mesh.indices.len() as u32,
        });
        host.vertices
            .extend(packet.mesh.vertices.iter().map(|vertex| BppEguiVertex {
                position: [vertex.pos.x, vertex.pos.y],
                uv: [vertex.uv.x, vertex.uv.y],
                color: vertex.color.to_array(),
            }));
        host.indices.extend(
            packet
                .mesh
                .indices
                .iter()
                .map(|index| vertex_offset + index),
        );
    }
    for (texture, delta) in &frame.texture_updates {
        let TextureId::Managed(id) = *texture else {
            return BppEguiFrame::empty(BppEguiStatus::Unavailable);
        };
        let ::egui::ImageData::Color(image) = &delta.image;
        host.updates.push(BppEguiTexture {
            id,
            size: image.resolution().map(|coordinate| coordinate as u32),
            offset: delta
                .pos
                .unwrap_or_default()
                .map(|coordinate| coordinate as u32),
            full: delta.pos.is_none(),
            linear: delta.options.magnification == ::egui::TextureFilter::Linear,
            rgba: image.as_raw().as_ptr(),
        });
    }
    for texture in &frame.texture_frees {
        let TextureId::Managed(id) = *texture else {
            return BppEguiFrame::empty(BppEguiStatus::Unavailable);
        };
        host.frees.push(id);
    }
    let mut output = BppEguiFrame {
        status: BppEguiStatus::Ready,
        vertices: host.vertices.as_ptr(),
        indices: host.indices.as_ptr(),
        draws: host.draws.as_ptr(),
        vertex_count: host.vertices.len(),
        index_count: host.indices.len(),
        draw_count: host.draws.len(),
        texture_update_count: host.updates.len(),
        texture_free_count: host.frees.len(),
        draw_indexed_proc: host.device.draw_indexed_proc(),
        pixels_per_point: frame.pixels_per_point,
        wants_keyboard: host.ui.context().egui_wants_keyboard_input(),
        repaint_ms: frame.repaint_after.as_millis().min(u128::from(u32::MAX)) as u32,
        ..BppEguiFrame::empty(BppEguiStatus::Ready)
    };
    if let Some(ime) = frame.platform.ime.as_ref() {
        output.has_ime_cursor = true;
        let rect = ime.cursor_rect;
        output.ime_cursor = [rect.min.x, rect.min.y, rect.width(), rect.height()];
    }
    for command in &frame.platform.commands {
        if let ::egui::OutputCommand::CopyText(text) = command {
            output.clipboard = text.as_ptr();
            output.clipboard_len = text.len();
        }
    }
    host.frame = Some(frame);
    output
}

/// Borrow one atlas update from the current frame.
///
/// # Safety
/// `host` is live and `out` is writable. The returned bytes expire with the frame.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_egui_texture_update(
    host: *const BppEguiHost,
    index: usize,
    out: *mut BppEguiTexture,
) -> BppEguiStatus {
    // SAFETY: The caller provides shared access to a live host and a writable output.
    let (Some(host), Some(out)) = (unsafe { (host.as_ref(), out.as_mut()) }) else {
        return BppEguiStatus::Invalid;
    };
    let Some(update) = host.frame.as_ref().and(host.updates.get(index)) else {
        return BppEguiStatus::Invalid;
    };
    *out = *update;
    BppEguiStatus::Ready
}

/// Return an atlas ID to retire after drawing the current frame.
///
/// # Safety
/// `host` is live and `out` is writable.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_egui_texture_free_id(
    host: *const BppEguiHost,
    index: usize,
    out: *mut u64,
) -> BppEguiStatus {
    // SAFETY: The caller provides shared access to a live host and a writable output.
    let (Some(host), Some(out)) = (unsafe { (host.as_ref(), out.as_mut()) }) else {
        return BppEguiStatus::Invalid;
    };
    let Some(id) = host.frame.as_ref().and(host.frees.get(index)) else {
        return BppEguiStatus::Invalid;
    };
    *out = *id;
    BppEguiStatus::Ready
}

#[cfg(test)]
mod tests {
    use super::*;

    unsafe extern "system" fn mock_loader(
        _: usize,
        name: *const std::ffi::c_char,
    ) -> Option<unsafe extern "system" fn()> {
        // SAFETY: The host supplies a static NUL-terminated Vulkan command name.
        let name = unsafe { std::ffi::CStr::from_ptr(name) };
        assert_eq!(name, c"vkCmdDrawIndexed");
        Some(mock_draw)
    }

    unsafe extern "system" fn mock_draw() {}

    #[test]
    fn host_outputs_clipped_geometry_and_uploads_font_and_thumbnail_once() {
        let geometry = BppEguiGeometry {
            width: 360,
            height: 400,
            pixels_per_point: 1.5,
        };
        let mut host = ptr::null_mut();
        // SAFETY: A test loader is live for the duration of the test; no GPU command executes.
        unsafe {
            assert_eq!(
                bpp_ffi_egui_open(
                    BPP_EGUI_ABI_VERSION,
                    BppEguiRegion::PaintInspector as u32,
                    BppEguiDevice {
                        physical_device: 1,
                        device: 2,
                        queue: 3,
                        get_device_proc_addr: mock_loader as *const () as usize,
                    },
                    &mut host,
                ),
                BppEguiStatus::Ready
            );
            let first = bpp_ffi_egui_frame(host, geometry, 0.0, 2048);
            assert_eq!(first.status, BppEguiStatus::Ready);
            assert!(first.vertex_count > 0);
            assert_eq!(first.texture_update_count, 2);
            let context = (*host).ui.context();
            let heading = ::egui::FontId::proportional(16.0);
            assert!(
                context.fonts_mut(|fonts| fonts.has_glyphs(&heading, "Texture Sets")),
                "Studio labels must rasterize real glyphs, not missing-font boxes"
            );
            let mut update = std::mem::MaybeUninit::uninit();
            for i in 0..first.texture_update_count {
                assert_eq!(
                    bpp_ffi_egui_texture_update(host, i, update.as_mut_ptr()),
                    BppEguiStatus::Ready
                );
                let view = update.assume_init();
                assert!(
                    view.full && !view.rgba.is_null() && view.size.iter().all(|&side| side > 0)
                );
            }
            let draws = slice::from_raw_parts(first.draws, first.draw_count);
            assert!(draws.iter().all(|draw| {
                draw.scissor_min[0] + draw.scissor_size[0] <= geometry.width
                    && draw.scissor_min[1] + draw.scissor_size[1] <= geometry.height
                    && (draw.index_start + draw.index_count) as usize <= first.index_count
            }));
            assert!(
                slice::from_raw_parts(first.indices, first.index_count)
                    .iter()
                    .all(|&index| (index as usize) < first.vertex_count)
            );
            let second = bpp_ffi_egui_frame(host, geometry, 0.1, 2048);
            assert_eq!(second.status, BppEguiStatus::Ready);
            assert_eq!(second.texture_update_count, 0);
            bpp_ffi_egui_close(host);
        }
    }
}
