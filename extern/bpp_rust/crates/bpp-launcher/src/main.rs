//! Standalone Alloy Start Screen launcher (`alloy-launcher`).
//! Opens the compact native start-screen window first, then hands off to `blender`.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use bpp_egui_host::start_screen::{
    LaunchTarget, StartScreen, StartScreenAction, StartScreenAssets, apply_monochrome_visuals,
    chooser_viewport_size, open_url_in_browser, prepare_blender_command, resolve_blender_binary,
    spawn_blender,
};
use eframe::egui;
use std::ffi::OsString;

const ALLOY_ICON_PNG: &[u8] = include_bytes!("../../../../../icon.png");

fn load_window_icon() -> Option<egui::IconData> {
    let img = image::load_from_memory(ALLOY_ICON_PNG).ok()?.to_rgba8();
    let resized = image::imageops::resize(&img, 128, 128, image::imageops::FilterType::Lanczos3);
    Some(egui::IconData {
        rgba: resized.into_raw(),
        width: 128,
        height: 128,
    })
}

struct AlloyLauncherApp {
    screen: StartScreen,
    assets: StartScreenAssets,
    extra_args: Vec<OsString>,
}

impl AlloyLauncherApp {
    fn new(cc: &eframe::CreationContext<'_>, extra_args: Vec<OsString>) -> Self {
        apply_monochrome_visuals(&cc.egui_ctx);
        let assets = StartScreenAssets::load(&cc.egui_ctx);
        Self {
            screen: StartScreen::default(),
            assets,
            extra_args,
        }
    }

    fn launch_and_close(&mut self, ctx: &egui::Context, target: LaunchTarget) {
        match spawn_blender(&target, self.screen.options, &self.extra_args) {
            Ok(()) => ctx.send_viewport_cmd(egui::ViewportCommand::Close),
            Err(err) => {
                self.screen.status_error = Some(format!("Failed to launch blender: {err}"));
            }
        }
    }
}

impl eframe::App for AlloyLauncherApp {
    fn clear_color(&self, _visuals: &egui::Visuals) -> [f32; 4] {
        [0.0, 0.0, 0.0, 0.0]
    }

    fn ui(&mut self, ui: &mut egui::Ui, _frame: &mut eframe::Frame) {
        let action = egui::CentralPanel::default()
            .frame(egui::Frame::NONE)
            .show(ui, |ui| self.screen.show(ui, &self.assets))
            .inner;

        let ctx = ui.ctx().clone();
        match action {
            StartScreenAction::None => {}
            StartScreenAction::Launch { target, .. } => {
                self.launch_and_close(&ctx, target);
            }
            StartScreenAction::BrowseFile => {
                if let Some(path) = rfd::FileDialog::new()
                    .add_filter("Blender Project", &["blend"])
                    .pick_file()
                {
                    self.launch_and_close(&ctx, LaunchTarget::BlendFile(path));
                }
            }
            StartScreenAction::OpenUrl(url) => {
                open_url_in_browser(url);
            }
            StartScreenAction::Cancel => {
                ctx.send_viewport_cmd(egui::ViewportCommand::Close);
            }
        }
    }
}

fn is_background_invocation(args: &[OsString]) -> bool {
    args.iter().any(|a| a == "-b" || a == "--background")
}

fn main() -> eframe::Result<()> {
    let extra_args: Vec<OsString> = std::env::args_os().skip(1).collect();

    // Replicate default blender-launcher: `-b` / `--background` forwards directly to `blender`.
    if is_background_invocation(&extra_args) {
        let bin = resolve_blender_binary();
        let status = prepare_blender_command(&bin, &extra_args).status();
        let code = status.ok().and_then(|s| s.code()).unwrap_or(1);
        std::process::exit(code);
    }

    let init_size = chooser_viewport_size(None);
    let mut viewport = egui::ViewportBuilder::default()
        .with_inner_size(init_size)
        .with_min_inner_size(egui::vec2(760.0, 410.0))
        .with_resizable(true)
        .with_title("Alloy")
        .with_app_id("org.blender.Alloy")
        .with_decorations(cfg!(target_os = "macos"))
        .with_transparent(true)
        .with_visible(true);

    if let Some(icon) = load_window_icon() {
        viewport = viewport.with_icon(std::sync::Arc::new(icon));
    }

    let options = eframe::NativeOptions {
        viewport,
        ..Default::default()
    };

    eframe::run_native(
        "Alloy",
        options,
        Box::new(move |cc| Ok(Box::new(AlloyLauncherApp::new(cc, extra_args)))),
    )
}
