//! Read-only Texture Graph canvas; durable edits are emitted as host commands.

use egui::{
    Align2, Color32, ColorImage, ComboBox, FontId, Id, PointerButton, Pos2, Rect, Sense, Stroke,
    StrokeKind, TextureHandle, TextureOptions, Ui, UiBuilder, Vec2, pos2, vec2,
};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

const THUMB: usize = 16;
const WIDTH: f32 = 180.0;
const HEADER: f32 = 24.0;

#[derive(Debug, Default, Deserialize)]
pub struct GraphModel {
    pub material: Option<[u32; 3]>,
    pub object: Option<[u32; 3]>,
    pub revision: u32,
    pub nodes: Vec<Card>,
    pub frames: Vec<GraphFrame>,
    pub palette: Vec<(String, String)>,
    pub channels: Vec<String>,
    pub outputs: BTreeMap<String, u64>,
    pub previews: BTreeMap<u64, String>,
    pub message: String,
    pub progress: Option<f32>,
    pub size: u32,
    pub use_ao: bool,
    pub use_displacement: bool,
}

impl GraphModel {
    pub fn valid(&self) -> bool {
        self.nodes.len() <= 64
            && self.frames.len() <= 32
            && self.palette.len() <= 32
            && self.channels.len() <= 48
            && self.previews.len() <= 64
            && self.nodes.iter().all(|card| {
                card.inputs.len() <= 3
                    && card.sliders.len() <= 10
                    && card.colors.len() <= 2
                    && card.sliders.iter().all(|s| s.min < s.max)
            })
            && self.previews.values().all(|text| {
                text.len() == 6 * THUMB * THUMB && text.bytes().all(|b| b.is_ascii_hexdigit())
            })
    }
}

#[derive(Debug, Deserialize)]
pub struct Card {
    id: u64,
    label: String,
    at: [f32; 2],
    inputs: Vec<(String, u64)>,
    sliders: Vec<Parameter>,
    colors: Vec<(String, [f32; 4])>,
    reroute: bool,
}

#[derive(Debug, Deserialize)]
struct Parameter {
    key: String,
    label: String,
    value: f32,
    min: f32,
    max: f32,
    integer: bool,
}

#[derive(Debug, Deserialize)]
pub struct GraphFrame {
    id: u64,
    name: String,
    at: [f32; 2],
    size: [f32; 2],
}

#[derive(Debug, Serialize)]
#[serde(tag = "op", rename_all = "snake_case")]
pub enum GraphAction {
    Initialize,
    Add {
        kind: String,
        at: [f32; 2],
        source: Option<u64>,
    },
    Move {
        id: u64,
        at: [f32; 2],
        frame: bool,
    },
    Remove {
        id: u64,
        frame: bool,
    },
    Connect {
        source: u64,
        target: u64,
        input: String,
    },
    Parameter {
        id: u64,
        key: String,
        value: f32,
    },
    Color {
        id: u64,
        key: String,
        value: [f32; 4],
    },
    Output {
        name: String,
        node: Option<u64>,
    },
    Frame {
        at: [f32; 2],
        node: Option<u64>,
    },
    Cook {
        size: u32,
        use_ao: bool,
        use_displacement: bool,
    },
    Cancel,
}

pub struct GraphEditor {
    pan: Vec2,
    zoom: f32,
    viewport: Rect,
    selected: Option<u64>,
    wire: Option<u64>,
    output: String,
    settings: Option<(u32, bool, bool)>,
    drag: Option<(u64, bool, Vec2)>,
    material: Option<u32>,
    textures: BTreeMap<u64, (String, TextureHandle)>,
}

impl Default for GraphEditor {
    fn default() -> Self {
        Self {
            pan: vec2(28.0, 34.0),
            zoom: 1.0,
            viewport: Rect::NOTHING,
            selected: None,
            wire: None,
            output: "base_color".into(),
            settings: None,
            drag: None,
            material: None,
            textures: BTreeMap::new(),
        }
    }
}

impl GraphEditor {
    pub fn show(&mut self, ui: &mut Ui, model: &GraphModel) -> Option<GraphAction> {
        let material = model.material.map(|handle| handle[0]);
        if self.material != material {
            *self = Self::default();
            self.material = material;
        }
        if self
            .selected
            .is_some_and(|id| !model.nodes.iter().any(|node| node.id == id))
        {
            self.selected = None;
        }
        let mut action = None;
        if model.material.is_none() {
            ui.heading("Texture Graph");
            ui.label(&model.message);
            return action;
        }
        if model.nodes.is_empty() {
            ui.heading("Texture Graph");
            ui.label(&model.message);
            return ui
                .button("Create Texture Graph")
                .clicked()
                .then_some(GraphAction::Initialize);
        }
        self.load_thumbnails(ui, &model.previews);
        self.toolbar(ui, model, &mut action);
        ui.separator();
        let (viewport, _) = ui.allocate_exact_size(ui.available_size(), Sense::hover());
        self.viewport = viewport;
        let mut canvas = ui.new_child(UiBuilder::new().max_rect(viewport));
        canvas.set_clip_rect(viewport.intersect(ui.clip_rect()));
        self.navigate(&canvas);
        self.draw_grid(&canvas);

        for frame in &model.frames {
            let p = self.position(frame.at, frame.id, true);
            let rect = Rect::from_min_size(p, Vec2::from(frame.size) * self.zoom);
            let title = Rect::from_min_size(p, vec2(rect.width(), HEADER * self.zoom));
            canvas.painter().rect(
                rect,
                0,
                Color32::from_rgba_unmultiplied(20, 20, 20, 140),
                canvas.visuals().window_stroke,
                StrokeKind::Inside,
            );
            canvas.painter().text(
                title.left_center() + vec2(7.0, 0.0),
                Align2::LEFT_CENTER,
                &frame.name,
                self.font(12.0),
                canvas.visuals().text_color(),
            );
            let response =
                self.title_response(&canvas, title, frame.id, true, frame.at, &mut action);
            response.context_menu(|menu| {
                if menu.button("Remove Frame").clicked() {
                    action = Some(GraphAction::Remove {
                        id: frame.id,
                        frame: true,
                    });
                    menu.close();
                }
            });
        }
        let positions: BTreeMap<_, _> = model
            .nodes
            .iter()
            .map(|card| (card.id, self.position(card.at, card.id, false)))
            .collect();
        let accent = canvas.visuals().widgets.active.fg_stroke.color;
        for card in &model.nodes {
            let origin = positions[&card.id];
            for (index, (_, source)) in card.inputs.iter().enumerate() {
                if let Some(pos) = positions.get(source) {
                    self.draw_wire(
                        &canvas,
                        self.outlet(*pos),
                        self.inlet(origin, index),
                        accent,
                    );
                }
            }
        }
        if let Some(pos) = self.wire.and_then(|id| positions.get(&id))
            && let Some(pointer) = canvas.input(|i| i.pointer.hover_pos())
        {
            self.draw_wire(&canvas, self.outlet(*pos), pointer, accent);
        }
        for card in &model.nodes {
            self.card(&mut canvas, card, positions[&card.id], &mut action);
        }
        if canvas.input(|i| i.key_pressed(egui::Key::Escape)) {
            self.wire = None;
        }
        action
    }

    fn toolbar(&mut self, ui: &mut Ui, model: &GraphModel, action: &mut Option<GraphAction>) {
        ui.horizontal_wrapped(|ui| {
            ui.heading("Texture Graph");
            let center = if self.viewport.is_finite() {
                ((self.viewport.center() - self.viewport.min - self.pan) / self.zoom).into()
            } else {
                [240.0, 0.0]
            };
            ComboBox::from_id_salt("texture_palette")
                .selected_text("Add Texture Node")
                .show_ui(ui, |ui| {
                    for (kind, label) in &model.palette {
                        if ui.button(label).clicked() {
                            *action = Some(GraphAction::Add {
                                kind: kind.clone(),
                                at: center,
                                source: self.selected,
                            });
                            ui.close();
                        }
                    }
                });
            if ui.button("Add Frame").clicked() {
                *action = Some(GraphAction::Frame {
                    at: center,
                    node: self.selected,
                });
            }
            ComboBox::from_id_salt("texture_outputs")
                .selected_text(self.output.replace('_', " "))
                .show_ui(ui, |ui| {
                    for name in &model.channels {
                        ui.selectable_value(&mut self.output, name.clone(), name.replace('_', " "));
                    }
                });
            if ui
                .add_enabled(self.selected.is_some(), egui::Button::new("Set Output"))
                .clicked()
            {
                *action = Some(GraphAction::Output {
                    name: self.output.clone(),
                    node: self.selected,
                });
            }
            if let Some(id) = model.outputs.get(&self.output) {
                ui.label(format!("Node {id}"));
                if ui.button("Clear Output").clicked() {
                    *action = Some(GraphAction::Output {
                        name: self.output.clone(),
                        node: None,
                    });
                }
            }
            if ui.button("Reset View").clicked() {
                self.pan = vec2(28.0, 34.0);
                self.zoom = 1.0;
            }
        });
        ui.horizontal_wrapped(|ui| {
            if let Some(progress) = model.progress {
                ui.add(
                    egui::ProgressBar::new(progress)
                        .desired_width(110.0)
                        .show_percentage(),
                );
                if ui.button("Cancel Cook").clicked() {
                    *action = Some(GraphAction::Cancel);
                }
            } else {
                let (size, use_ao, use_displacement) =
                    self.settings
                        .get_or_insert((model.size, model.use_ao, model.use_displacement));
                ComboBox::from_id_salt("cook_size")
                    .selected_text(format!("{size} px"))
                    .show_ui(ui, |ui| {
                        for pixels in [64, 128, 256, 512, 1024] {
                            ui.selectable_value(size, pixels, format!("{pixels} px"));
                        }
                    });
                ui.checkbox(use_ao, "Apply AO");
                ui.checkbox(use_displacement, "Displace");
                if ui.button("Cook and Bind").clicked() {
                    *action = Some(GraphAction::Cook {
                        size: *size,
                        use_ao: *use_ao,
                        use_displacement: *use_displacement,
                    });
                }
            }
            ui.label(&model.message);
        });
    }

    fn navigate(&mut self, ui: &Ui) {
        ui.input(|input| {
            let Some(pointer) = input
                .pointer
                .hover_pos()
                .filter(|p| self.viewport.contains(*p))
            else {
                return;
            };
            let wheel = input.smooth_scroll_delta.y;
            if wheel != 0.0 {
                let next = (self.zoom * (wheel / 280.0).exp()).clamp(0.22, 2.5);
                let anchor = pointer - self.viewport.min;
                self.pan = anchor - (anchor - self.pan) * (next / self.zoom);
                self.zoom = next;
            }
            if input.pointer.button_down(PointerButton::Middle) {
                self.pan += input.pointer.delta();
            }
        });
    }

    fn draw_grid(&self, ui: &Ui) {
        let step = 42.0 * self.zoom;
        let color = ui.visuals().window_stroke.color;
        let rect = self.viewport;
        for x in 0..=(rect.width() / step) as usize {
            let x = rect.left() + x as f32 * step + self.pan.x.rem_euclid(step);
            ui.painter()
                .vline(x, rect.y_range(), Stroke::new(1.0, color));
        }
        for y in 0..=(rect.height() / step) as usize {
            let y = rect.top() + y as f32 * step + self.pan.y.rem_euclid(step);
            ui.painter()
                .hline(rect.x_range(), y, Stroke::new(1.0, color));
        }
    }

    fn font(&self, size: f32) -> FontId {
        FontId::proportional((size * self.zoom).clamp(8.0, 22.0))
    }

    fn position(&self, at: [f32; 2], id: u64, frame: bool) -> Pos2 {
        let delta = self
            .drag
            .filter(|(key, is_frame, _)| *key == id && *is_frame == frame)
            .map_or(Vec2::ZERO, |(_, _, delta)| delta);
        self.viewport.min + self.pan + (Vec2::from(at) + delta) * self.zoom
    }

    fn inlet(&self, origin: Pos2, index: usize) -> Pos2 {
        origin + vec2(0.0, (32.0 + index as f32 * 17.0) * self.zoom)
    }

    fn outlet(&self, origin: Pos2) -> Pos2 {
        origin + vec2(WIDTH, 12.0) * self.zoom
    }

    fn draw_wire(&self, ui: &Ui, a: Pos2, b: Pos2, color: Color32) {
        let bend = (((b.x - a.x).abs() + (b.y - a.y).abs()) * 0.36).max(18.0);
        ui.painter()
            .add(egui::epaint::CubicBezierShape::from_points_stroke(
                [a, a + vec2(bend, 0.0), b - vec2(bend, 0.0), b],
                false,
                Color32::TRANSPARENT,
                Stroke::new(1.5, color),
            ));
    }

    fn title_response(
        &mut self,
        ui: &Ui,
        rect: Rect,
        id: u64,
        frame: bool,
        at: [f32; 2],
        action: &mut Option<GraphAction>,
    ) -> egui::Response {
        let response = ui.interact(
            rect,
            Id::unique(("graph_title", frame, id)),
            Sense::click_and_drag(),
        );
        if !frame && (response.clicked() || response.drag_started()) {
            self.selected = Some(id);
        }
        if response.drag_started_by(PointerButton::Primary) {
            self.drag = Some((id, frame, Vec2::ZERO));
        }
        if let Some((key, is_frame, delta)) = &mut self.drag
            && *key == id
            && *is_frame == frame
        {
            if response.dragged_by(PointerButton::Primary) {
                *delta += response.drag_delta() / self.zoom;
            }
            if response.drag_stopped() {
                *action = Some(GraphAction::Move {
                    id,
                    at: (Vec2::from(at) + *delta).into(),
                    frame,
                });
                self.drag = None;
            }
        }
        response
    }

    fn card(&mut self, ui: &mut Ui, card: &Card, origin: Pos2, action: &mut Option<GraphAction>) {
        let height = if card.reroute {
            48.0
        } else {
            96.0 + 24.0 * (card.sliders.len() + card.colors.len()) as f32
        };
        let rect = Rect::from_min_size(origin, vec2(WIDTH, height) * self.zoom);
        if !ui.clip_rect().intersects(rect.expand(8.0)) {
            return;
        }
        let title = Rect::from_min_size(origin, vec2(WIDTH, HEADER) * self.zoom);
        let stroke = ui.visuals().window_stroke;
        let ink = ui.visuals().text_color();
        let selection = ui.visuals().selection.bg_fill;
        let accent = ui.visuals().widgets.active.fg_stroke.color;
        ui.painter().rect(
            rect,
            0,
            ui.visuals().faint_bg_color,
            stroke,
            StrokeKind::Inside,
        );
        ui.painter().rect(
            title,
            0,
            if self.selected == Some(card.id) {
                selection
            } else {
                ui.visuals().panel_fill
            },
            stroke,
            StrokeKind::Inside,
        );
        ui.painter().text(
            title.left_center() + vec2(8.0, 0.0),
            Align2::LEFT_CENTER,
            &card.label,
            self.font(13.0),
            ink,
        );
        let response = self.title_response(ui, title, card.id, false, card.at, action);
        response.context_menu(|menu| {
            if menu.button("Remove Node").clicked() {
                *action = Some(GraphAction::Remove {
                    id: card.id,
                    frame: false,
                });
                menu.close();
            }
        });
        let radius = (4.0 * self.zoom).max(3.0);
        let hit = vec2(14.0, 14.0) * self.zoom.max(0.6);
        let port = |p, id, text: &str, highlighted| {
            ui.painter()
                .circle_filled(p, radius, if highlighted { selection } else { accent });
            ui.interact(Rect::from_center_size(p, hit), id, Sense::click())
                .on_hover_text(text)
        };
        if port(
            self.outlet(origin),
            Id::unique(("out", card.id)),
            "Connect output",
            self.wire == Some(card.id),
        )
        .clicked()
        {
            self.wire = Some(card.id);
        }
        for (i, (name, _)) in card.inputs.iter().enumerate() {
            let p = self.inlet(origin, i);
            if port(p, Id::unique(("in", card.id, i)), name, false).clicked()
                && let Some(source) = self.wire.take()
            {
                *action = Some(GraphAction::Connect {
                    source,
                    target: card.id,
                    input: name.clone(),
                });
            }
            ui.painter().text(
                p + vec2(8.0, 0.0) * self.zoom,
                Align2::LEFT_CENTER,
                name,
                self.font(11.0),
                ink,
            );
        }
        if let Some((_, handle)) = self.textures.get(&card.id).filter(|_| !card.reroute) {
            let thumbnail = Rect::from_min_size(
                origin + vec2(WIDTH - 64.0, 30.0) * self.zoom,
                Vec2::splat(56.0 * self.zoom),
            );
            ui.painter().image(
                handle.id(),
                thumbnail,
                Rect::from_min_max(Pos2::ZERO, pos2(1.0, 1.0)),
                Color32::WHITE,
            );
        }
        if self.zoom >= 0.78 && !card.reroute {
            let bounds = Rect::from_min_max(
                origin + vec2(8.0, 91.0) * self.zoom,
                rect.max - vec2(8.0, 2.0),
            );
            let mut settings = ui.new_child(UiBuilder::new().id_salt(card.id).max_rect(bounds));
            settings.set_clip_rect(bounds.intersect(ui.clip_rect()));
            settings.spacing_mut().slider_width = (66.0 * self.zoom).min(100.0);
            for parameter in &card.sliders {
                self.slider(&mut settings, card.id, parameter, action);
            }
            for (key, color) in &card.colors {
                settings.horizontal(|ui| {
                    let mut color = *color;
                    if ui.color_edit_button_rgba_unmultiplied(&mut color).changed() {
                        *action = Some(GraphAction::Color {
                            id: card.id,
                            key: key.clone(),
                            value: color,
                        });
                    }
                    ui.label(key);
                });
            }
        }
    }

    fn slider(
        &self,
        ui: &mut Ui,
        id: u64,
        parameter: &Parameter,
        action: &mut Option<GraphAction>,
    ) {
        let cache = Id::unique(("parameter_drag", id, &parameter.key));
        let mut value = ui.data(|d| d.get_temp(cache)).unwrap_or(parameter.value);
        let slider =
            egui::Slider::new(&mut value, parameter.min..=parameter.max).text(&parameter.label);
        let response = ui.add(if parameter.integer {
            slider.integer()
        } else {
            slider
        });
        if response.dragged() {
            ui.data_mut(|data| data.insert_temp(cache, value));
        } else if response.drag_stopped() || response.changed() {
            ui.data_mut(|data| data.remove::<f32>(cache));
            if value != parameter.value {
                *action = Some(GraphAction::Parameter {
                    id,
                    key: parameter.key.clone(),
                    value,
                });
            }
        }
    }

    fn load_thumbnails(&mut self, ui: &Ui, previews: &BTreeMap<u64, String>) {
        self.textures.retain(|id, _| previews.contains_key(id));
        for (id, text) in previews {
            if self
                .textures
                .get(id)
                .is_some_and(|(previous, _)| previous == text)
            {
                continue;
            }
            let channel = |byte: u8| {
                if byte.is_ascii_digit() {
                    byte - b'0'
                } else {
                    byte.to_ascii_lowercase() - b'a' + 10
                }
            };
            let pixels = text
                .as_bytes()
                .as_chunks::<6>()
                .0
                .iter()
                .map(|rgb| {
                    let color = |i: usize| (channel(rgb[i]) << 4) | channel(rgb[i + 1]);
                    Color32::from_rgb(color(0), color(2), color(4))
                })
                .collect();
            let image = ColorImage::new([THUMB; 2], pixels);
            if let Some((previous, handle)) = self.textures.get_mut(id) {
                previous.clone_from(text);
                handle.set(image, TextureOptions::LINEAR);
            } else {
                self.textures.insert(
                    *id,
                    (
                        text.clone(),
                        ui.ctx().load_texture(
                            format!("Texture node {id}"),
                            image,
                            TextureOptions::LINEAR,
                        ),
                    ),
                );
            }
        }
    }
}
