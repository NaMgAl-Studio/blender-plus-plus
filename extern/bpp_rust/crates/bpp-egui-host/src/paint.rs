use egui::{CollapsingHeader, ComboBox, ScrollArea, Slider, Ui};
use serde::{Deserialize, Serialize};

const CHANNELS: [&str; 5] = ["Base Color", "Metallic", "Roughness", "Normal", "Height"];
const BLENDS: [&str; 5] = ["Normal", "Multiply", "Screen", "Add", "Pass"];
const GENERATORS: [&str; 6] = [
    "Curvature",
    "Ambient Occlusion",
    "Edge Wear",
    "Dirt",
    "Invert",
    "Fill",
];
const BAKE_MAPS: [&str; 7] = [
    "Normal",
    "World Space Normal",
    "ID",
    "Ambient Occlusion",
    "Curvature",
    "Position",
    "Thickness",
];

#[derive(Deserialize)]
pub struct PaintModel {
    pub material: Option<[u32; 3]>,
    pub object: Option<[u32; 3]>,
    pub revision: u32,
    pub sets: Vec<(u32, String)>,
    pub active: Option<u32>,
    pub channel: usize,
    pub layer: Option<u32>,
    pub layers: Vec<LayerRow>,
    pub message: String,
    pub selection: bool,
}

#[derive(Deserialize)]
pub struct LayerRow {
    id: u32,
    parent: Option<u32>,
    name: String,
    kind: LayerKind,
    opacity: f32,
    blend: usize,
    effects: Vec<(usize, f32)>,
}

#[derive(Clone, Copy, Deserialize, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum LayerKind {
    Paint,
    Fill,
    Folder,
}

#[derive(Serialize)]
#[serde(tag = "op", rename_all = "snake_case")]
pub enum PaintAction {
    ClearSelection,
    Create {
        name: String,
        size: u32,
    },
    SelectSet {
        id: u32,
    },
    SelectChannel {
        channel: usize,
    },
    SelectLayer {
        id: u32,
    },
    AddLayer {
        kind: LayerKind,
    },
    SetOpacity {
        id: u32,
        opacity: f32,
    },
    SetBlend {
        id: u32,
        blend: usize,
    },
    Reorder {
        source: u32,
        target: u32,
        into: bool,
    },
    MoveOut {
        id: u32,
    },
    RemoveLayer {
        id: u32,
    },
    AddEffect {
        id: u32,
        generator: usize,
    },
    SetEffect {
        id: u32,
        index: usize,
        amount: f32,
    },
    RemoveEffect {
        id: u32,
        index: usize,
    },
    Bake {
        map: usize,
    },
}

pub struct PaintInspector {
    name: String,
    size: u32,
    generator: usize,
    bake_map: usize,
    opacity_drag: Option<(u32, f32)>,
    mask_drag: Option<((u32, usize), f32)>,
}

impl Default for PaintInspector {
    fn default() -> Self {
        Self {
            name: "Texture Set".to_owned(),
            size: 256,
            generator: 5,
            bake_map: 3,
            opacity_drag: None,
            mask_drag: None,
        }
    }
}

impl PaintInspector {
    pub fn show(&mut self, ui: &mut Ui, model: &PaintModel) -> Option<PaintAction> {
        let mut command = None;
        if !model.message.is_empty() {
            ui.label(&model.message);
        }
        if model.material.is_none() || model.object.is_none() {
            return command;
        }
        ScrollArea::vertical().show(ui, |ui| {
            ui.heading("Texture Sets");
            ComboBox::from_id_salt("set")
                .selected_text(
                    model
                        .sets
                        .iter()
                        .find(|s| Some(s.0) == model.active)
                        .map_or("Select a texture set", |s| s.1.as_str()),
                )
                .show_ui(ui, |ui| {
                    for (id, name) in &model.sets {
                        if ui
                            .selectable_label(Some(*id) == model.active, name)
                            .clicked()
                        {
                            command = Some(PaintAction::SelectSet { id: *id });
                        }
                    }
                });
            CollapsingHeader::new("New Texture Set")
                .default_open(model.sets.is_empty())
                .show(ui, |ui| {
                    ui.add(
                        egui::TextEdit::singleline(&mut self.name)
                            .char_limit(64)
                            .hint_text("Name"),
                    );
                    ComboBox::from_id_salt("resolution")
                        .selected_text(format!("{} px", self.size))
                        .show_ui(ui, |ui| {
                            for size in [64, 128, 256, 512, 1024] {
                                ui.selectable_value(&mut self.size, size, format!("{size} px"));
                            }
                        });
                    if ui.button("Create and Bind").clicked() {
                        command = Some(PaintAction::Create {
                            name: self.name.clone(),
                            size: self.size,
                        });
                    }
                });
            if model.active.is_none() {
                return;
            }
            let mut channel = model.channel;
            choose(ui, "Channel", &CHANNELS, &mut channel);
            if channel != model.channel {
                command = Some(PaintAction::SelectChannel { channel });
            }
            if model.selection && ui.button("Clear Selection").clicked() {
                command = Some(PaintAction::ClearSelection);
            }
            ui.separator();
            ui.heading("Layers");
            ui.horizontal_wrapped(|ui| {
                for (label, kind) in [
                    ("Paint", LayerKind::Paint),
                    ("Fill", LayerKind::Fill),
                    ("Folder", LayerKind::Folder),
                ] {
                    if ui
                        .small_button(label)
                        .on_hover_text("Add a layer")
                        .clicked()
                    {
                        command = Some(PaintAction::AddLayer { kind });
                    }
                }
            });
            self.layer_rows(ui, model, None, 0, &mut command);
            if let Some(layer) = model.layers.iter().find(|row| Some(row.id) == model.layer) {
                if layer.kind != LayerKind::Folder {
                    ui.separator();
                }
                self.layer_properties(ui, layer, &mut command);
            }
            ui.separator();
            CollapsingHeader::new("Mesh Maps").show(ui, |ui| {
                choose(ui, "Bake Pass", &BAKE_MAPS, &mut self.bake_map);
                if ui.button("Bake UDIMs").clicked() {
                    command = Some(PaintAction::Bake { map: self.bake_map });
                }
            });
        });
        command
    }

    fn layer_rows(
        &mut self,
        ui: &mut Ui,
        model: &PaintModel,
        parent: Option<u32>,
        depth: usize,
        command: &mut Option<PaintAction>,
    ) {
        if depth > 8 {
            return;
        }
        for layer in model.layers.iter().filter(|row| row.parent == parent) {
            ui.push_id(layer.id, |ui| {
                let title = match layer.kind {
                    LayerKind::Paint => format!("{} (Paint)", layer.name),
                    LayerKind::Fill => format!("{} (Fill)", layer.name),
                    LayerKind::Folder => layer.name.clone(),
                };
                let row = if layer.kind == LayerKind::Folder {
                    ui.horizontal(|ui| {
                        let row = ui.add(
                            egui::Button::selectable(Some(layer.id) == model.layer, title)
                                .sense(egui::Sense::click_and_drag()),
                        );
                        if ui
                            .small_button("Into")
                            .on_hover_text("Drop a layer into this folder")
                            .dnd_release_payload::<u32>()
                            .is_some_and(|source| {
                                if *source != layer.id {
                                    *command = Some(PaintAction::Reorder {
                                        source: *source,
                                        target: layer.id,
                                        into: true,
                                    });
                                    true
                                } else {
                                    false
                                }
                            })
                        {
                            ui.ctx().request_repaint();
                        }
                        row
                    })
                    .inner
                } else {
                    ui.add(
                        egui::Button::selectable(Some(layer.id) == model.layer, title)
                            .sense(egui::Sense::click_and_drag()),
                    )
                };
                row.dnd_set_drag_payload(layer.id);
                if row.clicked() {
                    *command = Some(PaintAction::SelectLayer { id: layer.id });
                }
                if let Some(source) = row.dnd_release_payload::<u32>()
                    && *source != layer.id
                {
                    *command = Some(PaintAction::Reorder {
                        source: *source,
                        target: layer.id,
                        into: false,
                    });
                }
                if layer.kind == LayerKind::Folder {
                    ui.indent("folder", |ui| {
                        CollapsingHeader::new("Contents")
                            .default_open(true)
                            .show(ui, |ui| {
                                self.layer_rows(ui, model, Some(layer.id), depth + 1, command);
                            });
                    });
                }
            });
        }
    }

    fn layer_properties(
        &mut self,
        ui: &mut Ui,
        layer: &LayerRow,
        command: &mut Option<PaintAction>,
    ) {
        ui.push_id(layer.id, |ui| {
            let mut blend = layer.blend;
            let blends = if layer.kind == LayerKind::Folder {
                &BLENDS[..]
            } else {
                &BLENDS[..4]
            };
            choose(ui, "Blend", blends, &mut blend);
            if blend != layer.blend {
                *command = Some(PaintAction::SetBlend {
                    id: layer.id,
                    blend,
                });
            }
            let mut opacity = self
                .opacity_drag
                .filter(|(id, _)| *id == layer.id)
                .map_or(layer.opacity, |(_, value)| value);
            let response = ui.add(Slider::new(&mut opacity, 0.0..=1.0).text("Opacity"));
            if response.dragged() {
                self.opacity_drag = Some((layer.id, opacity));
            } else if response.drag_stopped() || response.changed() {
                self.opacity_drag = None;
                *command = Some(PaintAction::SetOpacity {
                    id: layer.id,
                    opacity,
                });
            }
            CollapsingHeader::new("Mask Effects").show(ui, |ui| {
                for (index, &(generator, previous)) in layer.effects.iter().enumerate() {
                    ui.push_id(index, |ui| {
                        let key = (layer.id, index);
                        let mut amount = self
                            .mask_drag
                            .filter(|(id, _)| *id == key)
                            .map_or(previous, |(_, value)| value);
                        let response = ui.add(
                            Slider::new(&mut amount, 0.0..=1.0).text(
                                GENERATORS
                                    .get(generator)
                                    .copied()
                                    .unwrap_or("Unknown effect"),
                            ),
                        );
                        if response.dragged() {
                            self.mask_drag = Some((key, amount));
                        } else if response.drag_stopped() || response.changed() {
                            self.mask_drag = None;
                            *command = Some(PaintAction::SetEffect {
                                id: layer.id,
                                index,
                                amount,
                            });
                        }
                        if ui.small_button("Remove Effect").clicked() {
                            *command = Some(PaintAction::RemoveEffect {
                                id: layer.id,
                                index,
                            });
                        }
                    });
                }
                choose(ui, "Effect", &GENERATORS, &mut self.generator);
                if ui.button("Add Effect").clicked() {
                    *command = Some(PaintAction::AddEffect {
                        id: layer.id,
                        generator: self.generator,
                    });
                }
            });
            ui.horizontal_wrapped(|ui| {
                if layer.parent.is_some() && ui.small_button("Move Out of Folder").clicked() {
                    *command = Some(PaintAction::MoveOut { id: layer.id });
                }
                if ui.small_button("Remove Layer").clicked() {
                    *command = Some(PaintAction::RemoveLayer { id: layer.id });
                }
            });
        });
    }
}

fn choose(ui: &mut Ui, label: &str, values: &[&str], selected: &mut usize) {
    ComboBox::from_label(label)
        .selected_text(values.get(*selected).copied().unwrap_or("Unknown"))
        .show_ui(ui, |ui| {
            for (i, &name) in values.iter().enumerate() {
                ui.selectable_value(selected, i, name);
            }
        });
}
