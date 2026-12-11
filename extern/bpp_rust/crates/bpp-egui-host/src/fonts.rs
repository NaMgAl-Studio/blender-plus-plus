use bpp_fonts::{
    Axis, Features, FontCatalog, MAX_MANIFEST_BYTES, SPECIMEN_SIZE, Specimen, render_specimen,
};
use egui::{Color32, ColorImage, TextureHandle, TextureOptions, Ui, vec2};
use serde::{Deserialize, Serialize};
use std::{
    collections::{BTreeMap, BTreeSet},
    path::{Path, PathBuf},
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
        mpsc::{self, Receiver, TryRecvError},
    },
    time::{Duration, Instant},
};

#[derive(Debug, Deserialize)]
pub struct CatalogModel {
    pub label: String,
    pub serial: String,
    pub root: PathBuf,
    pub manifest: String,
}

#[derive(Debug, Deserialize)]
pub struct FontModel {
    pub target: [u32; 3],
    pub revision: String,
    pub label: String,
    pub message: String,
    pub catalog: Option<CatalogModel>,
}

impl FontModel {
    pub fn valid(&self) -> bool {
        self.catalog.as_ref().is_none_or(|catalog| {
            catalog.manifest.len() <= MAX_MANIFEST_BYTES && catalog.root.is_absolute()
        })
    }
}

#[derive(Debug, Serialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum FontAction {
    Assign {
        family: String,
        style: String,
        sha256: String,
    },
    OpenCatalog,
    Close,
}

#[derive(Clone, Debug, PartialEq)]
struct Request {
    catalog: String,
    faces: Vec<usize>,
    sample: String,
    features: Features,
    variations: BTreeMap<usize, Vec<(String, f32)>>,
}

type Previews = Vec<(usize, Result<Specimen, String>)>;

struct Worker {
    request: Request,
    receiver: Receiver<Previews>,
    cancel: Arc<AtomicBool>,
}

impl Drop for Worker {
    fn drop(&mut self) {
        self.cancel.store(true, Ordering::Relaxed);
    }
}

struct Card {
    texture: TextureHandle,
    axes: Vec<Axis>,
    missing_glyphs: bool,
}

#[derive(Default)]
pub struct FontPicker {
    serial: String,
    catalog: Option<Arc<FontCatalog>>,
    scripts: BTreeSet<String>,
    filters: BTreeSet<String>,
    search: String,
    sample: String,
    features: Features,
    page: usize,
    selected: Option<usize>,
    values: BTreeMap<usize, Vec<(String, f32)>>,
    cards: BTreeMap<usize, Result<Card, String>>,
    shown: Option<Request>,
    queued: Option<(Request, Instant)>,
    worker: Option<Worker>,
    problem: String,
}

impl FontPicker {
    fn catalog_changed(&mut self, next: Option<&CatalogModel>) {
        let serial = next.map_or("", |item| item.serial.as_str());
        if self.serial == serial {
            return;
        }
        self.serial = serial.into();
        self.catalog = None;
        self.scripts.clear();
        self.filters.clear();
        self.cards.clear();
        self.values.clear();
        self.queued = None;
        self.shown = None;
        self.page = 0;
        self.selected = None;
        self.problem.clear();
        if let Some(model) = next {
            match FontCatalog::parse(&model.manifest) {
                Ok(catalog) => {
                    self.scripts.extend(
                        catalog
                            .faces()
                            .iter()
                            .flat_map(|f| f.scripts.iter().cloned()),
                    );
                    self.catalog = Some(Arc::new(catalog));
                }
                Err(error) => self.problem = error.to_string(),
            }
        }
    }

    fn refresh(&mut self, ui: &Ui, root: &Path, request: Request) {
        if let Some(worker) = &self.worker {
            match worker.receiver.try_recv() {
                Ok(results) => {
                    if worker.request == request {
                        self.cards = results
                            .into_iter()
                            .map(|(id, result)| {
                                let card = result.map(|specimen| {
                                    let pixels = specimen
                                        .alpha
                                        .into_iter()
                                        .map(Color32::from_white_alpha)
                                        .collect();
                                    Card {
                                        texture: ui.ctx().load_texture(
                                            format!("Specimen {id}"),
                                            ColorImage::new(SPECIMEN_SIZE, pixels),
                                            TextureOptions::LINEAR,
                                        ),
                                        axes: specimen.axes,
                                        missing_glyphs: specimen.missing_glyphs,
                                    }
                                });
                                (id, card)
                            })
                            .collect();
                        self.shown = Some(request.clone());
                    }
                    self.worker = None;
                }
                Err(TryRecvError::Empty) => {
                    if self.serial != worker.request.catalog {
                        worker.cancel.store(true, Ordering::Relaxed);
                    }
                    ui.ctx().request_repaint_after(Duration::from_millis(117));
                }
                Err(TryRecvError::Disconnected) => {
                    self.problem = "Font specimen worker stopped without a result".into();
                    self.shown = Some(worker.request.clone());
                    self.worker = None;
                }
            }
        }
        if self.shown.as_ref() == Some(&request) || request.faces.is_empty() {
            self.queued = None;
            return;
        }
        if self
            .queued
            .as_ref()
            .is_none_or(|(previous, _)| previous != &request)
        {
            self.problem.clear();
            self.queued = Some((request.clone(), Instant::now()));
        }
        let delay = Duration::from_millis(140);
        ui.ctx().request_repaint_after(delay);
        if self.worker.is_some()
            || self
                .queued
                .as_ref()
                .is_some_and(|(_, since)| since.elapsed() < delay)
        {
            return;
        }
        let Some(catalog) = self.catalog.clone() else {
            return;
        };
        let root = root.to_owned();
        let args = request.clone();
        let (send, receiver) = mpsc::channel();
        let cancel = Arc::new(AtomicBool::new(false));
        let stop = cancel.clone();
        let thread = std::thread::Builder::new()
            .name("alloy-font-specimens".into())
            .spawn(move || {
                let mut results = Vec::with_capacity(args.faces.len());
                for id in args.faces {
                    if stop.load(Ordering::Relaxed) {
                        return;
                    }
                    let face = &catalog.faces()[id];
                    let variations = args.variations.get(&id).map_or(&[][..], Vec::as_slice);
                    let result = catalog
                        .resolve(&root, &face.family, &face.style, "")
                        .and_then(|font| {
                            render_specimen(font, &args.sample, args.features, variations)
                        })
                        .map_err(|error| error.to_string());
                    results.push((id, result));
                }
                // Closing a region discards any in-flight preview results.
                let _ = send.send(results);
            });
        match thread {
            Ok(_) => {
                self.worker = Some(Worker {
                    request,
                    receiver,
                    cancel,
                })
            }
            Err(error) => {
                self.problem = format!("Could not start font specimen worker: {error}");
                self.shown = Some(request);
            }
        }
    }

    pub fn show(&mut self, ui: &mut Ui, model: &FontModel) -> Option<FontAction> {
        self.catalog_changed(model.catalog.as_ref());
        let mut action = None;
        ui.horizontal_wrapped(|ui| {
            ui.heading("Font Specimens");
            if ui.button("Open Catalog").clicked() {
                action = Some(FontAction::OpenCatalog);
            }
            if ui.button("Close").clicked() {
                action = Some(FontAction::Close);
            }
        });
        if !model.message.is_empty() {
            ui.label(&model.message);
        }
        if !model.label.is_empty() {
            ui.label(&model.label);
        }
        let (Some(model_catalog), Some(catalog)) = (&model.catalog, self.catalog.clone()) else {
            ui.label(if self.problem.is_empty() {
                "Open a licensed local font catalog to browse and assign faces."
            } else {
                &self.problem
            });
            return action;
        };
        ui.label(&model_catalog.label);
        ui.add(
            egui::TextEdit::singleline(&mut self.search)
                .hint_text("Search families and styles")
                .char_limit(100),
        );
        ui.add(
            egui::TextEdit::singleline(&mut self.sample)
                .hint_text("Sample text (optional)")
                .char_limit(96),
        );
        ui.horizontal_wrapped(|ui| {
            ui.label("OpenType preview:");
            ui.checkbox(&mut self.features.liga, "liga");
            ui.checkbox(&mut self.features.kern, "kern");
            ui.checkbox(&mut self.features.smcp, "smcp");
            ui.checkbox(&mut self.features.tnum, "tnum");
        });
        ui.collapsing("Scripts (match all)", |ui| {
            ui.horizontal_wrapped(|ui| {
                if ui.button("Clear").clicked() {
                    self.filters.clear();
                }
                for script in &self.scripts {
                    if ui
                        .selectable_label(self.filters.contains(script), script)
                        .clicked()
                        && !self.filters.remove(script)
                    {
                        self.filters.insert(script.clone());
                    }
                }
            });
        });
        let query = self.search.trim().to_lowercase();
        let faces: Vec<_> = catalog
            .faces()
            .iter()
            .enumerate()
            .filter(|(_, f)| {
                self.filters.iter().all(|tag| f.scripts.contains(tag))
                    && format!("{} {}", f.family, f.style)
                        .to_lowercase()
                        .contains(&query)
            })
            .map(|(i, _)| i)
            .collect();
        let cols = if ui.available_width() >= 410.0 { 2 } else { 1 };
        let page_size = 4 * cols;
        let pages = faces.len().div_ceil(page_size).max(1);
        self.page = self.page.min(pages - 1);
        ui.horizontal(|ui| {
            if ui
                .add_enabled(self.page > 0, egui::Button::new("Previous"))
                .clicked()
            {
                self.page -= 1;
            }
            ui.label(format!(
                "{} faces  |  {} / {pages}",
                faces.len(),
                self.page + 1
            ));
            if ui
                .add_enabled(self.page + 1 < pages, egui::Button::new("Next"))
                .clicked()
            {
                self.page += 1;
            }
        });
        let visible: Vec<_> = faces
            .into_iter()
            .skip(self.page * page_size)
            .take(page_size)
            .collect();
        let request = Request {
            catalog: self.serial.clone(),
            sample: self.sample.clone(),
            features: self.features,
            variations: visible
                .iter()
                .filter_map(|id| self.values.get(id).map(|v| (*id, v.clone())))
                .collect(),
            faces: visible,
        };
        if self.selected.is_some_and(|id| !request.faces.contains(&id)) {
            self.selected = None;
        }
        self.refresh(ui, &model_catalog.root, request.clone());
        let current = self.shown.as_ref() == Some(&request);
        if !self.problem.is_empty() {
            ui.label(&self.problem);
        }
        if !current && !request.faces.is_empty() {
            ui.label("Preparing specimens...");
        }
        egui::ScrollArea::vertical()
            .auto_shrink([false; 2])
            .show(ui, |ui| {
                if let Some(id) = self.selected
                    && let Some(Ok(card)) = self.cards.get(&id)
                {
                    let face = &catalog.faces()[id];
                    ui.horizontal_wrapped(|ui| {
                        ui.label(format!("{} {} ({})", face.family, face.style, face.license));
                        if ui
                            .add_enabled(
                                current && model.target[0] != 0,
                                egui::Button::new("Assign Face"),
                            )
                            .clicked()
                        {
                            action = Some(FontAction::Assign {
                                family: face.family.clone(),
                                style: face.style.clone(),
                                sha256: face.sha256.clone(),
                            });
                        }
                    });
                    if !card.axes.is_empty() {
                        ui.collapsing("Variable Axes (preview)", |ui| {
                            let axes = self.values.entry(id).or_default();
                            for axis in &card.axes {
                                let mut value = axes
                                    .iter()
                                    .find(|(tag, _)| tag == &axis.tag)
                                    .map_or(axis.value, |(_, value)| *value);
                                if ui
                                    .add(
                                        egui::Slider::new(&mut value, axis.min..=axis.max)
                                            .text(&axis.tag),
                                    )
                                    .changed()
                                {
                                    axes.retain(|(tag, _)| tag != &axis.tag);
                                    axes.push((axis.tag.clone(), value));
                                }
                            }
                            if ui.button("Reset Axes").clicked() {
                                *axes = card
                                    .axes
                                    .iter()
                                    .map(|axis| (axis.tag.clone(), axis.default))
                                    .collect();
                            }
                        });
                    }
                }
                let width =
                    (ui.available_width() - 12.0 * cols.saturating_sub(1) as f32) / cols as f32;
                for row in request.faces.chunks(cols) {
                    ui.horizontal_top(|ui| {
                        for &id in row {
                            let face = &catalog.faces()[id];
                            ui.allocate_ui_with_layout(
                                vec2(width.max(50.0), 78.0),
                                egui::Layout::top_down(egui::Align::Min),
                                |ui| {
                                    egui::Frame::new()
                                        .stroke(ui.visuals().window_stroke)
                                        .inner_margin(4)
                                        .show(ui, |ui| {
                                            ui.set_width((width - 10.0).max(40.0));
                                            if ui
                                                .selectable_label(
                                                    self.selected == Some(id),
                                                    format!("{} {}", face.family, face.style),
                                                )
                                                .clicked()
                                            {
                                                self.selected = Some(id);
                                            }
                                            match self.cards.get(&id) {
                                                Some(Ok(card)) => {
                                                    let w = ui
                                                        .available_width()
                                                        .min(SPECIMEN_SIZE[0] as f32);
                                                    ui.image((
                                                        card.texture.id(),
                                                        vec2(
                                                            w,
                                                            w / SPECIMEN_SIZE[0] as f32
                                                                * SPECIMEN_SIZE[1] as f32,
                                                        ),
                                                    ));
                                                    if card.missing_glyphs {
                                                        ui.label("Sample has missing glyphs");
                                                    }
                                                }
                                                Some(Err(error)) => {
                                                    ui.label(error);
                                                }
                                                None => {
                                                    ui.label(face.scripts.join(", "));
                                                }
                                            }
                                        });
                                },
                            );
                        }
                    });
                }
                if request.faces.is_empty() {
                    ui.label("No faces match the search and scripts.");
                }
            });
        action
    }
}
