use bpp_vse::velocity::{Cubic, Point};
use egui::{Color32, DragValue, Id, Pos2, Rect, Sense, Stroke, Ui, pos2, vec2};
use serde::{Deserialize, Serialize};

#[derive(Debug, Deserialize)]
pub struct CurveModel {
    pub scene: [u32; 3],
    pub owner: [u32; 3],
    pub revision: String,
    pub identity: String,
    pub label: String,
    pub message: String,
    pub fps: f32,
    pub keys: Vec<Keyframe>,
}

#[derive(Clone, Copy, Debug, Deserialize)]
pub struct Keyframe {
    pub point: Point,
    pub left: Point,
    pub right: Point,
    pub kind: Interpolation,
}

#[derive(Clone, Copy, Debug, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Interpolation {
    Bezier,
    Linear,
    Constant,
    Other,
}

impl CurveModel {
    pub fn valid(&self) -> bool {
        self.keys.len() <= 256
            && self.fps.is_finite()
            && self.fps > 0.0
            && self
                .keys
                .windows(2)
                .all(|pair| pair[0].point[0] < pair[1].point[0])
            && self
                .keys
                .iter()
                .flat_map(|key| [key.point, key.left, key.right])
                .flatten()
                .all(|value| value.is_finite() && value.abs() <= 1.0e12)
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Side {
    Left,
    Right,
}

impl Side {
    fn key(self, index: usize, keys: &[Keyframe]) -> Option<Keyframe> {
        let index = match self {
            Self::Left => index.checked_sub(1)?,
            Self::Right => index.checked_add(1)?,
        };
        keys.get(index).copied()
    }

    fn handle(self, key: Keyframe) -> Point {
        match self {
            Self::Left => key.left,
            Self::Right => key.right,
        }
    }

    fn editable(self, index: usize, keys: &[Keyframe]) -> Option<Keyframe> {
        let neighbor = self.key(index, keys)?;
        let segment_start = match self {
            Self::Left => neighbor,
            Self::Right => *keys.get(index)?,
        };
        matches!(segment_start.kind, Interpolation::Bezier).then_some(neighbor)
    }
}

#[derive(Debug, Serialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum CurveAction {
    Handle {
        index: usize,
        side: Side,
        point: Point,
    },
}

#[derive(Clone, Copy, Debug)]
struct Plot {
    rect: Rect,
    min: Point,
    max: Point,
}

impl Plot {
    fn pos(self, [x, y]: Point) -> Pos2 {
        let fx = (x - self.min[0]) / (self.max[0] - self.min[0]);
        let fy = (y - self.min[1]) / (self.max[1] - self.min[1]);
        pos2(
            self.rect.left() + self.rect.width() * fx,
            self.rect.bottom() - self.rect.height() * fy,
        )
    }

    fn point(self, pos: Pos2) -> Point {
        let fx = (pos.x - self.rect.left()) / self.rect.width();
        let fy = (self.rect.bottom() - pos.y) / self.rect.height();
        [
            egui::lerp(self.min[0]..=self.max[0], fx),
            egui::lerp(self.min[1]..=self.max[1], fy),
        ]
    }
}

#[derive(Clone, Debug)]
struct Drag {
    revision: String,
    index: usize,
    side: Side,
    point: Point,
}

#[derive(Debug, Default)]
pub struct VelocityCanvas {
    identity: String,
    selection: Option<(usize, Side)>,
    drag: Option<Drag>,
}

fn constrain(key: Point, neighbor: Point, point: Point) -> Point {
    let dx = neighbor[0] - key[0];
    [
        key[0] + dx * ((point[0] - key[0]) / dx).clamp(0.001, 1.0),
        point[1].clamp(-1.0e12, 1.0e12),
    ]
}

impl VelocityCanvas {
    pub fn show(&mut self, ui: &mut Ui, model: &CurveModel) -> Option<CurveAction> {
        if self.identity != model.identity {
            self.identity.clone_from(&model.identity);
            self.selection = None;
            self.drag = None;
        }
        if self
            .drag
            .as_ref()
            .is_some_and(|drag| drag.revision != model.revision)
        {
            self.drag = None;
        }
        ui.heading("Velocity Curves");
        if !model.message.is_empty() {
            ui.label(&model.message);
        }
        if model.keys.len() < 2 {
            ui.label("Select a keyframed F-Curve in the native Graph Editor.");
            return None;
        }
        let accent = ui.visuals().selection.stroke.color;
        let border = ui.visuals().window_stroke.color;
        ui.label(&model.label);
        let mut action = None;
        if let Some((index, side)) = self.selection
            && let Some(neighbor) = side.editable(index, &model.keys)
            && let Some(&key) = model.keys.get(index)
        {
            let handle = self
                .drag
                .as_ref()
                .filter(|drag| drag.index == index && drag.side == side)
                .map_or(side.handle(key), |drag| drag.point);
            let delta = handle[0] - key.point[0];
            let span = neighbor.point[0] - key.point[0];
            let mut speed = if delta != 0.0 {
                (handle[1] - key.point[1]) / delta * model.fps
            } else {
                0.0
            };
            let mut influence = (100.0 * delta / span).clamp(0.1, 100.0);
            ui.horizontal_wrapped(|ui| {
                ui.label(format!(
                    "Frame {} {}",
                    key.point[0],
                    if side == Side::Left { "In" } else { "Out" }
                ));
                let slope = ui.add(
                    DragValue::new(&mut speed)
                        .range(-1.0e9..=1.0e9)
                        .speed(0.1)
                        .prefix("Slope ")
                        .suffix(" / s"),
                );
                let influence_edit = ui.add(
                    DragValue::new(&mut influence)
                        .range(0.1..=100.0)
                        .speed(0.2)
                        .prefix("Influence ")
                        .suffix("%"),
                );
                if slope.changed() || influence_edit.changed() {
                    let dx = span * influence / 100.0;
                    let point = constrain(
                        key.point,
                        neighbor.point,
                        [key.point[0] + dx, key.point[1] + speed * dx / model.fps],
                    );
                    self.drag = Some(Drag {
                        revision: model.revision.clone(),
                        index,
                        side,
                        point,
                    });
                }
                if (slope.drag_stopped()
                    || influence_edit.drag_stopped()
                    || (slope.changed() && !slope.dragged())
                    || (influence_edit.changed() && !influence_edit.dragged()))
                    && let Some(drag) = self.drag.take()
                {
                    action = Some(CurveAction::Handle {
                        index,
                        side,
                        point: drag.point,
                    });
                }
            });
        } else {
            ui.label("Drag a Bezier handle to edit its slope and influence.");
        }
        ui.separator();
        if ui.available_height() < 100.0 || ui.available_width() < 64.0 {
            ui.label("Enlarge the Graph Editor to show its curves.");
            return action;
        }
        let (_, rect) = ui.allocate_space(ui.available_size().max(vec2(64.0, 100.0)));
        let top = Rect::from_min_max(
            rect.min + vec2(12.0, 7.0),
            pos2(rect.right() - 12.0, rect.top() + rect.height() * 0.64),
        );
        let bottom = Rect::from_min_max(
            pos2(top.left(), top.bottom() + 24.0),
            rect.max - vec2(12.0, 12.0),
        );
        let painter = ui.painter_at(rect);
        let start = model.keys[0].point[0];
        let end = model.keys[model.keys.len() - 1].point[0];
        let xpad = (end - start) * 0.04;
        let [mut ymin, mut ymax] = [f32::INFINITY, f32::NEG_INFINITY];
        for (i, key) in model.keys.iter().enumerate() {
            let mut adjust = |y: f32| {
                ymin = ymin.min(y);
                ymax = ymax.max(y);
            };
            adjust(key.point[1]);
            for side in [Side::Left, Side::Right] {
                if side.editable(i, &model.keys).is_some() {
                    adjust(side.handle(*key)[1]);
                }
            }
        }
        let ypad = ((ymax - ymin) * 0.15).max(ymin.abs().max(1.0) * 0.001);
        let plot = Plot {
            rect: top,
            min: [start - xpad, ymin - ypad],
            max: [end + xpad, ymax + ypad],
        };

        for target in [top, bottom] {
            painter.rect_filled(target, 0, ui.visuals().extreme_bg_color);
            for index in 0..=10 {
                let x = egui::lerp(target.x_range(), index as f32 / 10.0);
                painter.line_segment(
                    [pos2(x, target.top()), pos2(x, target.bottom())],
                    Stroke::new(1.0, border),
                );
            }
        }
        for (i, &key) in model.keys.iter().enumerate() {
            let origin = plot.pos(key.point);
            painter.circle_filled(origin, 3.0, Color32::WHITE);
            for side in [Side::Left, Side::Right] {
                let Some(neighbor) = side.editable(i, &model.keys) else {
                    continue;
                };
                let handle = self
                    .drag
                    .as_ref()
                    .filter(|drag| drag.index == i && drag.side == side)
                    .map_or(side.handle(key), |drag| drag.point);
                let mut hp = plot.pos(handle);
                if hp.distance(origin) < 7.0 {
                    hp.x += if side == Side::Left { -7.0 } else { 7.0 };
                }
                hp = hp.clamp(top.min, top.max);
                let hit = ui.interact(
                    Rect::from_center_size(hp, vec2(13.0, 13.0)),
                    Id::unique(("velocity_handle", i, side == Side::Left)),
                    Sense::click_and_drag(),
                );
                if hit.drag_started() || hit.clicked() {
                    self.selection = Some((i, side));
                }
                if hit.dragged()
                    && let Some(pointer) = hit.interact_pointer_pos()
                {
                    self.drag = Some(Drag {
                        revision: model.revision.clone(),
                        index: i,
                        side,
                        point: constrain(
                            key.point,
                            neighbor.point,
                            plot.point(pointer.clamp(top.min, top.max)),
                        ),
                    });
                }
                if hit.drag_stopped()
                    && let Some(drag) = self.drag.take()
                {
                    action = Some(CurveAction::Handle {
                        index: i,
                        side,
                        point: drag.point,
                    });
                }
                let color = if hit.hovered() || self.selection == Some((i, side)) {
                    accent
                } else {
                    Color32::GRAY
                };
                painter.line_segment([origin, hp], Stroke::new(1.0, color));
                painter.circle_filled(hp, 4.0, color);
            }
        }
        let handle = |i: usize, side: Side| {
            self.drag
                .as_ref()
                .filter(|drag| drag.index == i && drag.side == side)
                .map_or(side.handle(model.keys[i]), |drag| drag.point)
        };
        let mut velocities = Vec::new();
        let mut peak = 0.001f32;
        for (i, pair) in model.keys.windows(2).enumerate() {
            let (a, b) = (pair[0].point, pair[1].point);
            let draw =
                |points: Vec<_>| painter.add(egui::Shape::line(points, Stroke::new(2.0, accent)));
            match pair[0].kind {
                Interpolation::Bezier => {
                    if let Some(curve) =
                        Cubic::new(a, handle(i, Side::Right), handle(i + 1, Side::Left), b)
                    {
                        let samples: Vec<_> =
                            (0..=32).map(|j| curve.sample(j as f32 / 32.0)).collect();
                        draw(samples.iter().map(|(p, _)| plot.pos(*p)).collect());
                        let rates: Vec<_> = samples
                            .into_iter()
                            .filter_map(|(p, slope)| {
                                let rate = (slope? * model.fps).clamp(-1.0e9, 1.0e9);
                                peak = peak.max(rate.abs());
                                Some([p[0], rate])
                            })
                            .collect();
                        velocities.push(rates);
                    }
                }
                Interpolation::Linear => {
                    draw(vec![plot.pos(a), plot.pos(b)]);
                    let slope = ((b[1] - a[1]) / (b[0] - a[0]) * model.fps).clamp(-1.0e9, 1.0e9);
                    velocities.push(vec![[a[0], slope], [b[0], slope]]);
                    peak = peak.max(slope.abs());
                }
                Interpolation::Constant => {
                    draw(vec![plot.pos(a), plot.pos([b[0], a[1]]), plot.pos(b)]);
                    velocities.push(vec![[a[0], 0.0], [b[0], 0.0]]);
                }
                Interpolation::Other => {}
            }
        }
        let velocity = Plot {
            rect: bottom,
            min: [plot.min[0], -peak],
            max: [plot.max[0], peak],
        };
        painter.line_segment(
            [
                pos2(bottom.left(), bottom.center().y),
                pos2(bottom.right(), bottom.center().y),
            ],
            Stroke::new(1.0, border),
        );
        for line in velocities {
            if line.len() >= 2 {
                painter.add(egui::Shape::line(
                    line.into_iter().map(|point| velocity.pos(point)).collect(),
                    Stroke::new(2.0, accent),
                ));
            }
        }
        painter.text(
            bottom.left_top() + vec2(5.0, 3.0),
            egui::Align2::LEFT_TOP,
            "Velocity / s",
            egui::FontId::monospace(12.0),
            Color32::WHITE,
        );
        action
    }
}

#[derive(Debug, Deserialize)]
pub struct Cue {
    pub name: String,
    pub text: String,
    pub start: i32,
    pub end: i32,
    pub reason: String,
}

#[derive(Debug, Deserialize)]
pub struct RoleMeter {
    pub role: String,
    pub lufs: Option<f32>,
    pub dbtp: Option<f32>,
}

#[derive(Debug, Deserialize)]
pub struct FinishingModel {
    pub scene: [u32; 3],
    pub revision: String,
    pub message: String,
    pub bridge: String,
    pub cues: Vec<Cue>,
    pub cue_page: usize,
    pub cue_pages: usize,
    pub frame: i32,
    pub new_duration: i32,
    pub caption_editable: bool,
    pub meters: Vec<RoleMeter>,
    pub meter_status: String,
    pub progress: Option<f32>,
}

impl FinishingModel {
    pub fn valid(&self) -> bool {
        self.cues.len() <= 32
            && self.meters.len() <= 5
            && self.new_duration > 0
            && self.progress.is_none_or(|x| (0.0..=1.0).contains(&x))
    }
}

#[derive(Debug, Serialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum FinishingAction {
    CuePage {
        page: usize,
    },
    Save {
        name: Option<String>,
        text: String,
        start: i32,
        end: i32,
    },
    Measure,
    CancelMeasure,
    ImportFcpxml,
    ExportFcpxml,
    ExportSrt,
    ExportVtt,
    Bridge,
}

#[derive(Debug)]
struct Draft {
    revision: String,
    name: Option<String>,
    text: String,
    start: i32,
    end: i32,
}

#[derive(Debug, Default)]
pub struct FinishingInspector {
    draft: Option<Draft>,
    scene: u32,
}

impl FinishingInspector {
    pub fn show(&mut self, ui: &mut Ui, model: &FinishingModel) -> Option<FinishingAction> {
        if self.scene != model.scene[0] {
            self.scene = model.scene[0];
            self.draft = None;
        }
        ui.heading("Finishing");
        if !model.message.is_empty() {
            ui.label(&model.message);
        }
        let mut action = None;
        egui::ScrollArea::vertical().show(ui, |ui| {
            ui.collapsing("Interchange", |ui| {
                ui.horizontal_wrapped(|ui| {
                    if ui.button("Import FCPXML").clicked() {
                        action = Some(FinishingAction::ImportFcpxml);
                    }
                    if ui.button("Export FCPXML").clicked() {
                        action = Some(FinishingAction::ExportFcpxml);
                    }
                });
                ui.label(&model.bridge);
                if ui.button("Dori Bridge Controls").clicked() {
                    action = Some(FinishingAction::Bridge);
                }
            });
            egui::CollapsingHeader::new("BS.1770 Role Meters")
                .default_open(true)
                .show(ui, |ui| {
                    if !model.meter_status.is_empty() {
                        ui.label(&model.meter_status);
                    }
                    for meter in &model.meters {
                        let lufs = meter.lufs.map_or("--".into(), |x| format!("{x:.1}"));
                        let peak = meter.dbtp.map_or("--".into(), |x| format!("{x:.1}"));
                        ui.label(format!("{}  {lufs} LUFS  {peak} dBTP", meter.role));
                        ui.add(
                            egui::ProgressBar::new(
                                meter
                                    .lufs
                                    .map_or(0.0, |x| ((x + 70.0) / 70.0).clamp(0.0, 1.0)),
                            )
                            .desired_height(5.0)
                            .corner_radius(0),
                        );
                    }
                    if let Some(progress) = model.progress {
                        ui.add(
                            egui::ProgressBar::new(progress)
                                .show_percentage()
                                .corner_radius(0),
                        );
                        if ui.button("Cancel").clicked() {
                            action = Some(FinishingAction::CancelMeasure);
                        }
                    } else if ui.button("Measure Scene Range").clicked() {
                        action = Some(FinishingAction::Measure);
                    }
                });
            egui::CollapsingHeader::new("Caption Cues")
                .default_open(true)
                .show(ui, |ui| {
                    ui.horizontal_wrapped(|ui| {
                        if ui
                            .add_enabled(model.caption_editable, egui::Button::new("New Cue"))
                            .clicked()
                        {
                            self.draft = Some(Draft {
                                revision: model.revision.clone(),
                                name: None,
                                text: String::new(),
                                start: model.frame,
                                end: model.frame.saturating_add(model.new_duration),
                            });
                        }
                        if ui.button("Export SRT").clicked() {
                            action = Some(FinishingAction::ExportSrt);
                        }
                        if ui.button("Export VTT").clicked() {
                            action = Some(FinishingAction::ExportVtt);
                        }
                    });
                    if !model.caption_editable {
                        ui.label("Leave the meta strip to edit top-level captions.");
                    }
                    for cue in &model.cues {
                        let label = format!("{}  {}-{}", cue.name, cue.start, cue.end);
                        let response = ui.add_enabled(
                            cue.reason.is_empty() && model.caption_editable,
                            egui::Button::new(label),
                        );
                        if !cue.reason.is_empty() {
                            response.clone().on_disabled_hover_text(&cue.reason);
                        }
                        if response.clicked() {
                            self.draft = Some(Draft {
                                revision: model.revision.clone(),
                                name: Some(cue.name.clone()),
                                text: cue.text.clone(),
                                start: cue.start,
                                end: cue.end,
                            });
                        }
                    }
                    if model.cue_pages > 1 {
                        ui.horizontal_wrapped(|ui| {
                            if ui
                                .add_enabled(model.cue_page > 0, egui::Button::new("Previous"))
                                .clicked()
                            {
                                action = Some(FinishingAction::CuePage {
                                    page: model.cue_page - 1,
                                });
                            }
                            ui.label(format!("{} / {}", model.cue_page + 1, model.cue_pages));
                            if ui
                                .add_enabled(
                                    model.cue_page + 1 < model.cue_pages,
                                    egui::Button::new("Next"),
                                )
                                .clicked()
                            {
                                action = Some(FinishingAction::CuePage {
                                    page: model.cue_page + 1,
                                });
                            }
                        });
                    }
                    if let Some(draft) = self.draft.as_mut() {
                        ui.separator();
                        ui.label(draft.name.as_deref().unwrap_or("New Cue"));
                        ui.add(
                            egui::TextEdit::multiline(&mut draft.text)
                                .desired_rows(3)
                                .char_limit(4096),
                        );
                        ui.add(DragValue::new(&mut draft.start).prefix("Start "));
                        ui.add(DragValue::new(&mut draft.end).prefix("End (exclusive) "));
                        let current = draft.revision == model.revision && model.caption_editable;
                        if !current {
                            ui.label("Timeline changed. Select the cue again before editing.");
                        }
                        let discard = ui
                            .horizontal_wrapped(|ui| {
                                if ui
                                    .add_enabled(
                                        current
                                            && draft.end > draft.start
                                            && !draft.text.trim().is_empty(),
                                        egui::Button::new("Apply Cue"),
                                    )
                                    .clicked()
                                {
                                    action = Some(FinishingAction::Save {
                                        name: draft.name.clone(),
                                        text: draft.text.clone(),
                                        start: draft.start,
                                        end: draft.end,
                                    });
                                }
                                ui.button("Discard").clicked()
                            })
                            .inner;
                        if discard {
                            self.draft = None;
                        }
                    }
                });
        });
        action
    }
}
