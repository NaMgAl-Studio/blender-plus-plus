//! Alloy Start Screen (Project Chooser), modeled after Dori's startup chooser.
//! Uses Dori's strictly monochrome dark palette and renders Blender's native SVG
//! icons and splash artwork with crisp 1px borders.

use egui::text::LayoutJob;
use egui::{
    Align, Align2, Color32, ColorImage, CornerRadius, CursorIcon, FontId, Key, Rect, Sense, Stroke,
    StrokeKind, TextureHandle, TextureOptions, Vec2, pos2, vec2,
};
use std::ffi::OsString;
use std::path::{Path, PathBuf};
use std::process::Command;

pub const BLENDER_VERSION_LABEL: &str = "5.2.2";
pub const BLENDER_VERSION_DIR: &str = "5.2";
pub const WHATS_NEW_URL: &str = "https://www.blender.org/download/releases/5-2/";
pub const DONATE_URL: &str = "https://fund.blender.org/";

// Dori monochrome dark palette
const BG: Color32 = Color32::from_rgb(0x1e, 0x1e, 0x21);
const SIDEBAR: Color32 = Color32::from_rgb(0x18, 0x18, 0x1a);
const TEXT: Color32 = Color32::from_rgb(0xea, 0xee, 0xf4);
const DIM: Color32 = Color32::from_rgb(0x9a, 0x9a, 0xa2);
const ACCENT: Color32 = Color32::from_rgb(0x38, 0x39, 0x3e);
const TILE: Color32 = Color32::from_rgb(0x26, 0x26, 0x2a);
const TILE_HOVER: Color32 = Color32::from_rgb(0x30, 0x30, 0x35);
const ICON_WELL: Color32 = Color32::from_rgb(0x1a, 0x1a, 0x1d);
const BORDER: Color32 = Color32::from_rgb(0x34, 0x34, 0x39);
const OUTER_BORDER: Color32 = Color32::from_rgb(0x38, 0x38, 0x3c);
fn selected_tile_border() -> Color32 {
    Color32::from_rgba_unmultiplied(255, 255, 255, 89)
}

// Embedded native Blender assets from `release/`
const ALLOY_ICON_PNG: &[u8] = include_bytes!("../../../../../icon.png");
const SPLASH_PNG: &[u8] = include_bytes!("../../../../../release/datafiles/splash.png");
const SVG_FILE_NEW: &[u8] =
    include_bytes!("../../../../../release/datafiles/icons_svg/file_new.svg");
const SVG_2D_ANIMATION: &[u8] =
    include_bytes!("../../../../../release/datafiles/icons_svg/greasepencil_layer_group.svg");
const SVG_SCULPTING: &[u8] =
    include_bytes!("../../../../../release/datafiles/icons_svg/sculptmode_hlt.svg");
const SVG_STORYBOARDING: &[u8] =
    include_bytes!("../../../../../release/datafiles/icons_svg/greasepencil.svg");
const SVG_VFX: &[u8] = include_bytes!("../../../../../release/datafiles/icons_svg/tracker.svg");
const SVG_VIDEO_EDITING: &[u8] =
    include_bytes!("../../../../../release/datafiles/icons_svg/sequence.svg");
const SVG_FILE_FOLDER: &[u8] =
    include_bytes!("../../../../../release/datafiles/icons_svg/file_folder.svg");
const SVG_RECOVER_LAST: &[u8] =
    include_bytes!("../../../../../release/datafiles/icons_svg/recover_last.svg");
const SVG_FILE_BLEND: &[u8] =
    include_bytes!("../../../../../release/datafiles/icons_svg/file_blend.svg");

/// Applies Dori's monochrome dark visuals to the `egui::Context` (eliminating blue/cyan accents).
pub fn apply_monochrome_visuals(ctx: &egui::Context) {
    let mut visuals = egui::Visuals::dark();
    visuals.window_fill = BG;
    visuals.panel_fill = BG;
    visuals.extreme_bg_color = SIDEBAR;
    visuals.faint_bg_color = TILE;
    visuals.override_text_color = Some(TEXT);
    visuals.window_stroke = Stroke::new(1.0, OUTER_BORDER);
    visuals.selection.bg_fill = ACCENT;
    visuals.selection.stroke = Stroke::new(1.0, Color32::from_rgb(0x60, 0x62, 0x6a));
    visuals.widgets.noninteractive.bg_fill = TILE;
    visuals.widgets.noninteractive.weak_bg_fill = TILE;
    visuals.widgets.noninteractive.bg_stroke = Stroke::new(1.0, BORDER);
    visuals.widgets.noninteractive.fg_stroke = Stroke::new(1.0, DIM);
    visuals.widgets.inactive.bg_fill = TILE;
    visuals.widgets.inactive.weak_bg_fill = TILE;
    visuals.widgets.inactive.bg_stroke = Stroke::new(1.0, BORDER);
    visuals.widgets.inactive.fg_stroke = Stroke::new(1.0, TEXT);
    visuals.widgets.hovered.bg_fill = TILE_HOVER;
    visuals.widgets.hovered.weak_bg_fill = TILE_HOVER;
    visuals.widgets.hovered.bg_stroke = Stroke::new(1.0, Color32::from_rgb(0x55, 0x56, 0x5e));
    visuals.widgets.hovered.fg_stroke = Stroke::new(1.0, Color32::WHITE);
    visuals.widgets.active.bg_fill = ACCENT;
    visuals.widgets.active.weak_bg_fill = ACCENT;
    visuals.widgets.active.bg_stroke = Stroke::new(1.0, selected_tile_border());
    visuals.widgets.active.fg_stroke = Stroke::new(1.0, Color32::WHITE);
    ctx.set_visuals(visuals);
}

/// Sidebar sections of the Alloy Start Screen.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Section {
    NewProject,
    Recent,
    DemoProjects,
    MyTemplates,
}

impl Section {
    pub const ALL: [Section; 4] = [
        Section::NewProject,
        Section::Recent,
        Section::DemoProjects,
        Section::MyTemplates,
    ];

    pub fn label(self) -> &'static str {
        match self {
            Section::NewProject => "New Project",
            Section::Recent => "Recent",
            Section::DemoProjects => "Demo Projects",
            Section::MyTemplates => "My Templates",
        }
    }
}

/// Supported scene frame rates in the Details section.
#[derive(Clone, Copy, PartialEq, Eq, Debug, Default)]
pub enum FrameRate {
    Fps23_976,
    #[default]
    Fps24,
    Fps25,
    Fps29_97,
    Fps30,
    Fps50,
    Fps60,
    Fps120,
}

impl FrameRate {
    pub const ALL: [FrameRate; 8] = [
        FrameRate::Fps23_976,
        FrameRate::Fps24,
        FrameRate::Fps25,
        FrameRate::Fps29_97,
        FrameRate::Fps30,
        FrameRate::Fps50,
        FrameRate::Fps60,
        FrameRate::Fps120,
    ];

    pub fn label(self) -> &'static str {
        match self {
            FrameRate::Fps23_976 => "23.976 fps",
            FrameRate::Fps24 => "24 fps",
            FrameRate::Fps25 => "25 fps",
            FrameRate::Fps29_97 => "29.97 fps",
            FrameRate::Fps30 => "30 fps",
            FrameRate::Fps50 => "50 fps",
            FrameRate::Fps60 => "60 fps",
            FrameRate::Fps120 => "120 fps",
        }
    }

    /// Returns `(scene.render.fps, scene.render.fps_base)` matching Blender's NTSC/integer convention.
    pub fn blender_fps_params(self) -> (u32, f64) {
        match self {
            FrameRate::Fps23_976 => (24, 1.001),
            FrameRate::Fps24 => (24, 1.0),
            FrameRate::Fps25 => (25, 1.0),
            FrameRate::Fps29_97 => (30, 1.001),
            FrameRate::Fps30 => (30, 1.0),
            FrameRate::Fps50 => (50, 1.0),
            FrameRate::Fps60 => (60, 1.0),
            FrameRate::Fps120 => (120, 1.0),
        }
    }
}

/// Supported render engines in the Details section.
#[derive(Clone, Copy, PartialEq, Eq, Debug, Default)]
pub enum RenderEngine {
    #[default]
    Eevee,
    Cycles,
    Workbench,
}

impl RenderEngine {
    pub const ALL: [RenderEngine; 3] = [
        RenderEngine::Eevee,
        RenderEngine::Cycles,
        RenderEngine::Workbench,
    ];

    pub fn label(self) -> &'static str {
        match self {
            RenderEngine::Eevee => "EEVEE",
            RenderEngine::Cycles => "Cycles",
            RenderEngine::Workbench => "Workbench",
        }
    }
}

/// Project configuration options shown in the collapsible `Details` section.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub struct LaunchOptions {
    pub frame_rate: FrameRate,
    pub render_engine: RenderEngine,
    pub start_with_default_objects: bool,
}

impl Default for LaunchOptions {
    fn default() -> Self {
        Self {
            frame_rate: FrameRate::Fps24,
            render_engine: RenderEngine::Eevee,
            start_with_default_objects: true,
        }
    }
}

/// Factory application template metadata matching `scripts/startup/bl_app_templates_system/`.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub struct FactoryTemplate {
    pub id: &'static str,
    pub name: &'static str,
    pub subtitle: &'static str,
}

pub const FACTORY_TEMPLATES: [FactoryTemplate; 5] = [
    FactoryTemplate {
        id: "2D_Animation",
        name: "2D Animation",
        subtitle: "2D drawing and animation.",
    },
    FactoryTemplate {
        id: "Sculpting",
        name: "Sculpting",
        subtitle: "Digital clay sculpting.",
    },
    FactoryTemplate {
        id: "Storyboarding",
        name: "Storyboarding",
        subtitle: "Grease Pencil storyboards.",
    },
    FactoryTemplate {
        id: "VFX",
        name: "VFX",
        subtitle: "Motion tracking and VFX.",
    },
    FactoryTemplate {
        id: "Video_Editing",
        name: "Video Editing",
        subtitle: "Non-linear video editing.",
    },
];

/// What the user chose to launch.
#[derive(Clone, PartialEq, Eq, Debug)]
pub enum LaunchTarget {
    General,
    AppTemplate(String),
    BlendFile(PathBuf),
    RecoverLastSession,
}

/// High-level action emitted by `StartScreen::show`.
#[derive(Clone, PartialEq, Eq, Debug)]
pub enum StartScreenAction {
    None,
    Launch {
        target: LaunchTarget,
        options: LaunchOptions,
    },
    BrowseFile,
    OpenUrl(&'static str),
    Cancel,
}

/// Cached GPU textures rasterized from Blender's native SVG and PNG assets.
pub struct StartScreenAssets {
    pub alloy_icon: Option<TextureHandle>,
    pub splash: Option<TextureHandle>,
    pub splash_size: [usize; 2],
    pub file_new: Option<TextureHandle>,
    pub templates: [Option<TextureHandle>; 5],
    pub file_folder: Option<TextureHandle>,
    pub recover_last: Option<TextureHandle>,
    pub file_blend: Option<TextureHandle>,
}

impl StartScreenAssets {
    pub fn load(ctx: &egui::Context) -> Self {
        let alloy_icon = decode_png_rgba_resized(ALLOY_ICON_PNG, 256, 256)
            .map(|img| ctx.load_texture("alloy_icon", img, TextureOptions::LINEAR));
        let (splash, splash_size) = match decode_png_rgba(SPLASH_PNG) {
            Some(img) => {
                let sz = img.resolution();
                let tex = ctx.load_texture("blender_splash", img, TextureOptions::LINEAR);
                (Some(tex), sz)
            }
            None => (None, [1, 1]),
        };

        let icon_px = 48;
        let load_svg = |name: &str, bytes: &[u8]| -> Option<TextureHandle> {
            rasterize_svg(bytes, icon_px, icon_px)
                .map(|img| ctx.load_texture(name, img, TextureOptions::LINEAR))
        };

        Self {
            alloy_icon,
            splash,
            splash_size,
            file_new: load_svg("icon_file_new", SVG_FILE_NEW),
            templates: [
                load_svg("icon_2d_animation", SVG_2D_ANIMATION),
                load_svg("icon_sculpting", SVG_SCULPTING),
                load_svg("icon_storyboarding", SVG_STORYBOARDING),
                load_svg("icon_vfx", SVG_VFX),
                load_svg("icon_video_editing", SVG_VIDEO_EDITING),
            ],
            file_folder: load_svg("icon_file_folder", SVG_FILE_FOLDER),
            recover_last: load_svg("icon_recover_last", SVG_RECOVER_LAST),
            file_blend: load_svg("icon_file_blend", SVG_FILE_BLEND),
        }
    }
}

/// Decodes PNG bytes into an `egui::ColorImage`.
pub fn decode_png_rgba(bytes: &[u8]) -> Option<ColorImage> {
    let img = image::load_from_memory(bytes).ok()?.to_rgba8();
    let size = [img.width() as usize, img.height() as usize];
    Some(ColorImage::from_rgba_unmultiplied(size, img.as_raw()))
}

/// Decodes PNG bytes and resizes with Lanczos3 filtering into an `egui::ColorImage`.
pub fn decode_png_rgba_resized(bytes: &[u8], width: u32, height: u32) -> Option<ColorImage> {
    let img = image::load_from_memory(bytes).ok()?.to_rgba8();
    let resized =
        image::imageops::resize(&img, width, height, image::imageops::FilterType::Lanczos3);
    Some(ColorImage::from_rgba_unmultiplied(
        [width as usize, height as usize],
        resized.as_raw(),
    ))
}

/// Rasterizes an SVG from Blender's `release/datafiles/icons_svg/` into an `egui::ColorImage`.
pub fn rasterize_svg(bytes: &[u8], width: u32, height: u32) -> Option<ColorImage> {
    let opt = resvg::usvg::Options::default();
    let tree = resvg::usvg::Tree::from_data(bytes, &opt).ok()?;
    let mut pixmap = resvg::tiny_skia::Pixmap::new(width, height)?;
    let tree_size = tree.size();
    let sx = width as f32 / tree_size.width().max(1.0);
    let sy = height as f32 / tree_size.height().max(1.0);
    let scale = sx.min(sy);
    let tx = (width as f32 - tree_size.width() * scale) * 0.5;
    let ty = (height as f32 - tree_size.height() * scale) * 0.5;
    let transform = resvg::tiny_skia::Transform::from_scale(scale, scale).post_translate(tx, ty);
    resvg::render(&tree, transform, &mut pixmap.as_mut());
    Some(ColorImage::from_rgba_premultiplied(
        [width as usize, height as usize],
        pixmap.data(),
    ))
}

/// Parses Blender's `recent-files.txt` content (one path per line, skipping blanks/comments).
pub fn parse_recent_files(contents: &str) -> Vec<PathBuf> {
    let mut out = Vec::new();
    for line in contents.lines() {
        let trimmed = line.trim();
        if trimmed.is_empty() || trimmed.starts_with('#') {
            continue;
        }
        let path = PathBuf::from(trimmed);
        if !out.contains(&path) {
            out.push(path);
        }
    }
    out
}

/// Discovers Blender's `recent-files.txt` from portable `config/` or `~/.config/blender/<ver>/config/`.
pub fn discover_recent_files() -> Vec<PathBuf> {
    let mut candidates = Vec::new();
    if let Ok(exe) = std::env::current_exe()
        && let Some(dir) = exe.parent()
    {
        candidates.push(dir.join("config").join("recent-files.txt"));
        candidates.push(
            dir.join(BLENDER_VERSION_DIR)
                .join("config")
                .join("recent-files.txt"),
        );
    }
    if let Some(cfg_dir) = blender_config_root() {
        candidates.push(
            cfg_dir
                .join(BLENDER_VERSION_DIR)
                .join("config")
                .join("recent-files.txt"),
        );
        if let Ok(entries) = std::fs::read_dir(&cfg_dir) {
            let mut version_dirs: Vec<PathBuf> = entries
                .filter_map(Result::ok)
                .map(|e| e.path())
                .filter(|p| p.is_dir())
                .collect();
            version_dirs.sort();
            version_dirs.reverse();
            for vdir in version_dirs {
                candidates.push(vdir.join("config").join("recent-files.txt"));
            }
        }
    }

    for path in candidates {
        if let Ok(text) = std::fs::read_to_string(&path) {
            let parsed = parse_recent_files(&text);
            if !parsed.is_empty() {
                return parsed;
            }
        }
    }
    Vec::new()
}

/// Discovers `.blend` files in demo project directories.
pub fn discover_demo_projects() -> Vec<PathBuf> {
    let mut dirs = Vec::new();
    if let Ok(exe) = std::env::current_exe()
        && let Some(dir) = exe.parent()
    {
        dirs.push(dir.join("demo"));
        dirs.push(dir.join("demos"));
    }
    if let Some(cfg_dir) = blender_config_root() {
        dirs.push(cfg_dir.join(BLENDER_VERSION_DIR).join("demos"));
    }
    collect_blend_files(&dirs)
}

/// Discovers user `.blend` templates in `~/.config/blender/<ver>/config/` and user app templates.
pub fn discover_my_templates() -> Vec<PathBuf> {
    let mut dirs = Vec::new();
    if let Ok(exe) = std::env::current_exe()
        && let Some(dir) = exe.parent()
    {
        dirs.push(dir.join("config"));
        dirs.push(
            dir.join(BLENDER_VERSION_DIR)
                .join("scripts")
                .join("startup")
                .join("bl_app_templates_user"),
        );
    }
    if let Some(cfg_dir) = blender_config_root() {
        dirs.push(cfg_dir.join(BLENDER_VERSION_DIR).join("config"));
        dirs.push(
            cfg_dir
                .join(BLENDER_VERSION_DIR)
                .join("scripts")
                .join("startup")
                .join("bl_app_templates_user"),
        );
    }
    collect_blend_files(&dirs)
}

fn blender_config_root() -> Option<PathBuf> {
    #[cfg(target_os = "windows")]
    {
        std::env::var_os("APPDATA")
            .map(PathBuf::from)
            .map(|p| p.join("Blender Foundation").join("Blender"))
    }
    #[cfg(target_os = "macos")]
    {
        std::env::var_os("HOME")
            .map(PathBuf::from)
            .map(|p| p.join("Library/Application Support/Blender"))
    }
    #[cfg(not(any(target_os = "windows", target_os = "macos")))]
    {
        std::env::var_os("XDG_CONFIG_HOME")
            .map(PathBuf::from)
            .or_else(|| {
                std::env::var_os("HOME")
                    .map(PathBuf::from)
                    .map(|p| p.join(".config"))
            })
            .map(|p| p.join("blender"))
    }
}

fn collect_blend_files(dirs: &[PathBuf]) -> Vec<PathBuf> {
    let mut out = Vec::new();
    for dir in dirs {
        let Ok(entries) = std::fs::read_dir(dir) else {
            continue;
        };
        for entry in entries.filter_map(Result::ok) {
            let path = entry.path();
            if path.is_file()
                && path.extension().and_then(|e| e.to_str()) == Some("blend")
                && !out.contains(&path)
            {
                out.push(path);
            } else if path.is_dir() {
                let startup = path.join("startup.blend");
                if startup.is_file() && !out.contains(&startup) {
                    out.push(startup);
                }
            }
        }
    }
    out.sort();
    out
}

/// Compact window dimensions tightly fitted to the start screen content (with top chrome row).
pub fn chooser_viewport_size(mon: Option<Vec2>) -> Vec2 {
    let m = mon.unwrap_or(vec2(1600.0, 960.0));
    let w = (m.x * 0.60).clamp(780.0, 960.0);
    let h = 448.0f32.min(m.y * 0.72).max(410.0);
    vec2(w, h)
}

/// Builds Blender CLI arguments for the selected target and launch options.
pub fn build_blender_args(target: &LaunchTarget, options: LaunchOptions) -> Vec<String> {
    let mut args = Vec::new();
    match target {
        LaunchTarget::General => {
            if let Some(expr) = startup_python_expr(options) {
                args.push("--python-expr".to_string());
                args.push(expr);
            }
        }
        LaunchTarget::AppTemplate(template_id) => {
            args.push("--app-template".to_string());
            args.push(template_id.clone());
            if let Some(expr) = startup_python_expr(options) {
                args.push("--python-expr".to_string());
                args.push(expr);
            }
        }
        LaunchTarget::BlendFile(path) => {
            args.push(path.to_string_lossy().into_owned());
        }
        LaunchTarget::RecoverLastSession => {
            args.push("--recover-last-session".to_string());
        }
    }
    args
}

/// Builds the single-line `--python-expr` startup snippet for FPS, render engine, and default objects.
pub fn startup_python_expr(options: LaunchOptions) -> Option<String> {
    if options == LaunchOptions::default() {
        return None;
    }

    let mut stmts = vec![
        "import bpy".to_string(),
        "s = bpy.context.scene".to_string(),
    ];

    if options.frame_rate != FrameRate::Fps24 {
        let (fps, fps_base) = options.frame_rate.blender_fps_params();
        stmts.push(format!("s.render.fps = {fps}"));
        stmts.push(format!("s.render.fps_base = {fps_base}"));
    }

    match options.render_engine {
        RenderEngine::Eevee => {
            stmts.push(
                "s.render.engine = 'BLENDER_EEVEE_NEXT' if 'BLENDER_EEVEE_NEXT' in s.render.bl_rna.properties['engine'].enum_items else 'BLENDER_EEVEE'"
                    .to_string(),
            );
        }
        RenderEngine::Cycles => {
            stmts.push("s.render.engine = 'CYCLES'".to_string());
        }
        RenderEngine::Workbench => {
            stmts.push("s.render.engine = 'BLENDER_WORKBENCH'".to_string());
        }
    }

    if !options.start_with_default_objects {
        stmts.push("bpy.ops.object.select_all(action='SELECT')".to_string());
        stmts.push("bpy.ops.object.delete()".to_string());
    }

    Some(stmts.join("; "))
}

/// Resolves the `blender` executable path locked to the built Blender instance:
/// 1. Sibling `blender` executable in the same directory as `alloy-launcher`
/// 2. Compile-time `ALLOY_BLENDER_BIN` baked in by CMake during the Blender build
/// 3. Explicit `BLENDER_BIN` environment variable override
///
/// Only falls back to `blender` on `PATH` when `ALLOY_BLENDER_BIN` was not baked in.
pub fn resolve_blender_binary() -> PathBuf {
    let sibling = std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(Path::to_path_buf))
        .map(|dir| dir.join(blender_exe_name()));
    let baked = option_env!("ALLOY_BLENDER_BIN");
    let env_override = std::env::var("BLENDER_BIN").ok();
    resolve_blender_binary_with(sibling.as_deref(), baked, env_override.as_deref())
}

/// Pure testable core of `resolve_blender_binary()`.
pub fn resolve_blender_binary_with(
    sibling_candidate: Option<&Path>,
    compile_time_bin: Option<&str>,
    env_override: Option<&str>,
) -> PathBuf {
    if let Some(sibling) = sibling_candidate
        && sibling.is_file()
    {
        return sibling.to_path_buf();
    }
    if let Some(baked) = compile_time_bin.map(str::trim).filter(|s| !s.is_empty()) {
        return PathBuf::from(baked);
    }
    if let Some(env_bin) = env_override.map(str::trim).filter(|s| !s.is_empty()) {
        return PathBuf::from(env_bin);
    }
    PathBuf::from(blender_exe_name())
}

fn blender_exe_name() -> &'static str {
    if cfg!(windows) {
        "blender.exe"
    } else {
        "blender"
    }
}

/// Prepares a `Command` for launching `blender` with bundled `lib/` support on Linux.
pub fn prepare_blender_command(bin: &Path, args: &[OsString]) -> Command {
    let mut cmd = Command::new(bin);
    cmd.args(args);
    #[cfg(target_os = "linux")]
    if let Some(bin_dir) = bin.parent() {
        let lib_dir = bin_dir.join("lib");
        if lib_dir.is_dir() {
            let mut ld = lib_dir.into_os_string();
            if let Some(existing) = std::env::var_os("LD_LIBRARY_PATH")
                && !existing.is_empty()
            {
                ld.push(":");
                ld.push(existing);
            }
            cmd.env("LD_LIBRARY_PATH", ld);
        }
    }
    cmd
}

/// Spawns Blender with the resolved binary, launch target args, and any extra CLI args.
pub fn spawn_blender(
    target: &LaunchTarget,
    options: LaunchOptions,
    extra_args: &[OsString],
) -> std::io::Result<()> {
    let bin = resolve_blender_binary();
    let mut args: Vec<OsString> = build_blender_args(target, options)
        .into_iter()
        .map(OsString::from)
        .collect();
    args.extend(extra_args.iter().cloned());
    prepare_blender_command(&bin, &args).spawn()?;
    Ok(())
}

/// Opens an external URL in the system browser.
pub fn open_url_in_browser(url: &str) {
    #[cfg(target_os = "linux")]
    let _ = Command::new("xdg-open").arg(url).spawn();
    #[cfg(target_os = "macos")]
    let _ = Command::new("open").arg(url).spawn();
    #[cfg(target_os = "windows")]
    let _ = Command::new("cmd").args(["/C", "start", "", url]).spawn();
}

/// Interactive state for the Alloy Start Screen.
#[derive(Clone, Debug)]
pub struct StartScreen {
    pub section: Section,
    pub selected: usize,
    pub show_details: bool,
    pub options: LaunchOptions,
    pub recent_files: Vec<PathBuf>,
    pub demo_projects: Vec<PathBuf>,
    pub my_templates: Vec<PathBuf>,
    pub status_error: Option<String>,
}

impl Default for StartScreen {
    fn default() -> Self {
        Self {
            section: Section::NewProject,
            selected: 0,
            show_details: true,
            options: LaunchOptions::default(),
            recent_files: discover_recent_files(),
            demo_projects: discover_demo_projects(),
            my_templates: discover_my_templates(),
            status_error: None,
        }
    }
}

impl StartScreen {
    /// Switches the active sidebar tab and resets selection to the first item.
    pub fn set_section(&mut self, section: Section) {
        if self.section != section {
            self.section = section;
            self.selected = 0;
        }
    }

    /// Resolves the currently highlighted item into a `LaunchTarget`, if any.
    pub fn current_target(&self) -> Option<LaunchTarget> {
        match self.section {
            Section::NewProject => {
                if self.selected == 0 {
                    Some(LaunchTarget::General)
                } else {
                    FACTORY_TEMPLATES
                        .get(self.selected - 1)
                        .map(|t| LaunchTarget::AppTemplate(t.id.to_string()))
                }
            }
            Section::Recent => self
                .recent_files
                .get(self.selected)
                .cloned()
                .map(LaunchTarget::BlendFile),
            Section::DemoProjects => self
                .demo_projects
                .get(self.selected)
                .cloned()
                .map(LaunchTarget::BlendFile),
            Section::MyTemplates => self
                .my_templates
                .get(self.selected)
                .cloned()
                .map(LaunchTarget::BlendFile),
        }
    }

    /// Draws the start screen and returns any triggered action.
    pub fn show(&mut self, ui: &mut egui::Ui, assets: &StartScreenAssets) -> StartScreenAction {
        let area = ui.available_rect_before_wrap();
        ui.allocate_rect(area, Sense::hover());
        let g = ui.painter().clone();

        let cr = 10.0;
        g.rect_filled(area, cr, BG);

        // Left sidebar (170px)
        let side_w = 170.0;
        let side = Rect::from_min_size(area.min, vec2(side_w, area.height()));
        let side_cr = CornerRadius {
            nw: 10,
            ne: 0,
            sw: 10,
            se: 0,
        };
        g.rect_filled(side, side_cr, SIDEBAR);
        g.line_segment(
            [side.right_top(), side.right_bottom()],
            Stroke::new(1.0, BORDER),
        );

        // Sidebar extends cleanly from top edge (y = 0) to bottom edge
        let top_chrome_h = 30.0;
        let side_drag = ui.interact(
            Rect::from_min_size(side.left_top(), vec2(side.width(), 96.0)),
            egui::Id::unique("alloy_side_drag"),
            Sense::drag(),
        );
        if side_drag.drag_started() {
            ui.ctx().send_viewport_cmd(egui::ViewportCommand::StartDrag);
        }

        // Large high-res Alloy icon left-aligned at top-left of sidebar (no wordmark text)
        if let Some(tex) = &assets.alloy_icon {
            let icon_rect = Rect::from_min_size(
                pos2(side.left() + 18.0, side.top() + 14.0),
                vec2(72.0, 72.0),
            );
            draw_texture(&g, icon_rect, tex, Color32::WHITE);
        }

        // Sidebar tabs (spaced cleanly below the large logo)
        let tabs_top = side.top() + 98.0;
        for (idx, sec) in Section::ALL.into_iter().enumerate() {
            let r = Rect::from_min_size(
                pos2(side.left() + 8.0, tabs_top + idx as f32 * 32.0),
                vec2(side.width() - 16.0, 28.0),
            );
            let resp = ui.interact(r, egui::Id::unique(("alloy_sec", idx)), Sense::click());
            if self.section == sec {
                g.rect_filled(r, 6.0, ACCENT);
            } else if resp.hovered() {
                g.rect_filled(r, 6.0, Color32::from_white_alpha(10));
            }
            g.text(
                r.left_center() + vec2(10.0, 0.0),
                Align2::LEFT_CENTER,
                sec.label(),
                FontId::proportional(12.5),
                if self.section == sec {
                    Color32::WHITE
                } else {
                    TEXT
                },
            );
            if resp.clicked() {
                self.set_section(sec);
            }
        }

        let mut action = StartScreenAction::None;

        // Sidebar bottom borderless text links: What's New + Donate to Blender
        let link_specs = [
            ("What's New", WHATS_NEW_URL, 62.0f32),
            ("Donate to Blender", DONATE_URL, 36.0f32),
        ];
        for (idx, (label, url, bottom_offset)) in link_specs.into_iter().enumerate() {
            let galley = g.layout_no_wrap(label.to_string(), FontId::proportional(11.5), DIM);
            let r = Rect::from_min_size(
                pos2(side.left() + 18.0, side.bottom() - bottom_offset),
                vec2(galley.size().x + 4.0, 20.0),
            );
            let resp = ui.interact(
                r,
                egui::Id::unique(("alloy_side_link", idx)),
                Sense::click(),
            );
            if resp.hovered() {
                ui.ctx().set_cursor_icon(CursorIcon::PointingHand);
            }
            g.text(
                r.left_center(),
                Align2::LEFT_CENTER,
                label,
                FontId::proportional(11.5),
                if resp.hovered() { Color32::WHITE } else { DIM },
            );
            if resp.clicked() {
                action = StartScreenAction::OpenUrl(url);
            }
        }

        // Right pane: top window chrome row (drag + — / □ / ×) above body & splash
        let right_pane = Rect::from_min_max(pos2(side.right(), area.top()), area.max);
        let top_drag_rect = Rect::from_min_size(
            right_pane.min,
            vec2((right_pane.width() - 104.0).max(40.0), top_chrome_h),
        );
        let top_drag = ui.interact(
            top_drag_rect,
            egui::Id::unique("alloy_top_drag"),
            Sense::drag(),
        );
        if top_drag.drag_started() {
            ui.ctx().send_viewport_cmd(egui::ViewportCommand::StartDrag);
        }
        if draw_window_controls(ui, area, top_chrome_h) {
            action = StartScreenAction::Cancel;
        }

        let main = Rect::from_min_max(pos2(side.right(), area.top() + top_chrome_h), area.max);
        let footer_h = 50.0;
        let body = Rect::from_min_max(
            main.min + vec2(20.0, 2.0),
            pos2(main.right() - 20.0, main.bottom() - footer_h),
        );

        match self.section {
            Section::NewProject => {
                if let Some(launched) = self.draw_new_project(ui, &g, body, assets) {
                    action = launched;
                }
            }
            Section::Recent => {
                let paths = self.recent_files.clone();
                if let Some(launched) =
                    self.draw_file_list(ui, body, assets, &paths, "No recent projects.", true)
                {
                    action = launched;
                }
            }
            Section::DemoProjects => {
                let paths = self.demo_projects.clone();
                if let Some(launched) =
                    self.draw_file_list(ui, body, assets, &paths, "No demo projects found.", false)
                {
                    action = launched;
                }
            }
            Section::MyTemplates => {
                let paths = self.my_templates.clone();
                if let Some(launched) =
                    self.draw_file_list(ui, body, assets, &paths, "No user templates found.", false)
                {
                    action = launched;
                }
            }
        }

        // Footer bar
        let footer = Rect::from_min_max(pos2(side.right(), area.bottom() - footer_h), area.max);
        let footer_cr = CornerRadius {
            nw: 0,
            ne: 0,
            sw: 0,
            se: 10,
        };
        g.rect_filled(footer, footer_cr, SIDEBAR);
        g.line_segment(
            [footer.left_top(), footer.right_top()],
            Stroke::new(1.0, BORDER),
        );

        let footer_ui = footer.shrink2(vec2(20.0, 10.0));
        ui.scope_builder(egui::UiBuilder::new().max_rect(footer_ui), |ui| {
            ui.horizontal_centered(|ui| {
                if footer_icon_button(ui, "Open...", assets.file_folder.as_ref()).clicked() {
                    action = StartScreenAction::BrowseFile;
                }
                if footer_icon_button(ui, "Recover Last Session", assets.recover_last.as_ref())
                    .clicked()
                {
                    action = StartScreenAction::Launch {
                        target: LaunchTarget::RecoverLastSession,
                        options: self.options,
                    };
                }

                if let Some(err) = &self.status_error {
                    ui.label(
                        egui::RichText::new(err)
                            .color(Color32::from_rgb(0xff, 0x6b, 0x6b))
                            .size(11.0),
                    );
                }

                ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
                    let target = self.current_target();
                    let can_choose = target.is_some();
                    let choose_btn = egui::Button::new(
                        egui::RichText::new("Choose")
                            .color(if can_choose {
                                Color32::from_rgb(0x11, 0x12, 0x15)
                            } else {
                                Color32::from_rgb(0x80, 0x82, 0x8a)
                            })
                            .strong(),
                    )
                    .fill(if can_choose {
                        Color32::from_rgb(0xf2, 0xf3, 0xf5)
                    } else {
                        Color32::from_rgb(0x32, 0x33, 0x38)
                    })
                    .stroke(Stroke::new(
                        1.0,
                        if can_choose {
                            Color32::from_rgb(0xe0, 0xe2, 0xe8)
                        } else {
                            Color32::from_rgb(0x40, 0x41, 0x46)
                        },
                    ))
                    .corner_radius(6.0)
                    .min_size(vec2(80.0, 26.0));
                    if ui.add_enabled(can_choose, choose_btn).clicked()
                        && let Some(t) = target
                    {
                        action = StartScreenAction::Launch {
                            target: t,
                            options: self.options,
                        };
                    }

                    let cancel_btn = egui::Button::new(egui::RichText::new("Cancel").color(TEXT))
                        .fill(TILE)
                        .stroke(Stroke::new(1.0, BORDER))
                        .corner_radius(6.0)
                        .min_size(vec2(80.0, 26.0));
                    if ui.add(cancel_btn).clicked() {
                        action = StartScreenAction::Cancel;
                    }
                });
            });
        });

        // Keyboard shortcuts: Enter chooses, Escape cancels
        if !ui.ctx().egui_wants_keyboard_input() {
            if ui.input(|i| i.key_pressed(Key::Enter))
                && let Some(t) = self.current_target()
            {
                action = StartScreenAction::Launch {
                    target: t,
                    options: self.options,
                };
            }
            if ui.input(|i| i.key_pressed(Key::Escape)) {
                action = StartScreenAction::Cancel;
            }
        }

        // Crisp 1px monochrome outer border
        g.rect_stroke(area, cr, Stroke::new(1.0, OUTER_BORDER), StrokeKind::Inside);

        action
    }

    fn draw_new_project(
        &mut self,
        ui: &mut egui::Ui,
        g: &egui::Painter,
        body: Rect,
        assets: &StartScreenAssets,
    ) -> Option<StartScreenAction> {
        let mut launched = None;
        let tgap = 12.0;
        let cols = 5usize;
        let tw = ((body.width() - (cols as f32 - 1.0) * tgap) / cols as f32).max(118.0);
        let th = 114.0;

        // Top row: General card on left + Splash banner spanning remaining width
        let general_rect = Rect::from_min_size(body.left_top(), vec2(tw, th));
        let (clicked_gen, dbl_gen) = draw_template_card(
            ui,
            g,
            general_rect,
            "General",
            "Default 3D scene.",
            assets.file_new.as_ref(),
            self.selected == 0,
            "alloy_general_card",
        );
        if clicked_gen {
            self.selected = 0;
        }
        if dbl_gen {
            launched = Some(StartScreenAction::Launch {
                target: LaunchTarget::General,
                options: self.options,
            });
        }

        let banner_rect = Rect::from_min_max(
            pos2(general_rect.right() + tgap, body.top()),
            pos2(body.right(), body.top() + th),
        );
        draw_splash_banner(g, banner_rect, assets);

        // Factory Templates section
        let f_top = body.top() + th + 12.0;
        g.text(
            pos2(body.left(), f_top + 2.0),
            Align2::LEFT_TOP,
            "Factory Templates",
            FontId::proportional(12.0),
            DIM,
        );

        let t_y = f_top + 22.0;
        for (idx, tmpl) in FACTORY_TEMPLATES.iter().enumerate() {
            let r = Rect::from_min_size(
                pos2(body.left() + idx as f32 * (tw + tgap), t_y),
                vec2(tw, th),
            );
            let (clicked, dbl) = draw_template_card(
                ui,
                g,
                r,
                tmpl.name,
                tmpl.subtitle,
                assets.templates[idx].as_ref(),
                self.selected == idx + 1,
                ("alloy_factory_card", idx),
            );
            if clicked {
                self.selected = idx + 1;
            }
            if dbl {
                launched = Some(StartScreenAction::Launch {
                    target: LaunchTarget::AppTemplate(tmpl.id.to_string()),
                    options: self.options,
                });
            }
        }

        // Compact collapsible Details section
        let d_top = t_y + th + 12.0;
        let d_rect =
            Rect::from_min_max(pos2(body.left(), d_top), pos2(body.right(), body.bottom()));
        let d_resp = ui.interact(
            Rect::from_min_size(pos2(d_rect.left(), d_rect.top()), vec2(100.0, 20.0)),
            egui::Id::unique("alloy_details_toggle"),
            Sense::click(),
        );
        if d_resp.clicked() {
            self.show_details = !self.show_details;
        }
        let glyph = if self.show_details { "▼" } else { "▶" };
        g.text(
            pos2(d_rect.left(), d_rect.top() + 10.0),
            Align2::LEFT_CENTER,
            format!("{glyph} Details"),
            FontId::proportional(12.5),
            TEXT,
        );

        if self.show_details {
            let inner = Rect::from_min_max(
                pos2(d_rect.left(), d_rect.top() + 24.0),
                pos2(d_rect.right(), body.bottom()),
            );
            ui.scope_builder(egui::UiBuilder::new().max_rect(inner), |ui| {
                ui.horizontal_wrapped(|ui| {
                    ui.spacing_mut().item_spacing = vec2(10.0, 6.0);

                    ui.label(egui::RichText::new("Frame Rate:").color(DIM));
                    egui::ComboBox::from_id_salt("alloy_frame_rate")
                        .selected_text(self.options.frame_rate.label())
                        .show_ui(ui, |ui| {
                            for rate in FrameRate::ALL {
                                ui.selectable_value(
                                    &mut self.options.frame_rate,
                                    rate,
                                    rate.label(),
                                );
                            }
                        });

                    ui.add_space(6.0);
                    ui.label(egui::RichText::new("Render Engine:").color(DIM));
                    egui::ComboBox::from_id_salt("alloy_render_engine")
                        .selected_text(self.options.render_engine.label())
                        .show_ui(ui, |ui| {
                            for engine in RenderEngine::ALL {
                                ui.selectable_value(
                                    &mut self.options.render_engine,
                                    engine,
                                    engine.label(),
                                );
                            }
                        });

                    ui.add_space(6.0);
                    ui.checkbox(
                        &mut self.options.start_with_default_objects,
                        "Start with default objects",
                    );
                });
            });
        }

        launched
    }

    fn draw_file_list(
        &mut self,
        ui: &mut egui::Ui,
        body: Rect,
        assets: &StartScreenAssets,
        paths: &[PathBuf],
        empty_label: &str,
        show_more_button: bool,
    ) -> Option<StartScreenAction> {
        let g = ui.painter().clone();
        let mut action = None;

        if paths.is_empty() {
            g.text(
                pos2(body.left(), body.top() + 16.0),
                Align2::LEFT_TOP,
                empty_label,
                FontId::proportional(13.0),
                DIM,
            );
        } else {
            let list_h = if show_more_button {
                (body.height() - 36.0).max(60.0)
            } else {
                body.height()
            };
            let list_rect = Rect::from_min_size(body.min, vec2(body.width(), list_h));
            let g = &g;
            ui.scope_builder(egui::UiBuilder::new().max_rect(list_rect), |ui| {
                egui::ScrollArea::vertical()
                    .auto_shrink([false, false])
                    .show(ui, |ui| {
                        for (idx, path) in paths.iter().enumerate() {
                            let (r, resp) = ui.allocate_exact_size(
                                vec2(ui.available_width(), 38.0),
                                Sense::click(),
                            );
                            let selected = self.selected == idx;
                            if selected {
                                g.rect_filled(r, 6.0, ACCENT);
                            } else if resp.hovered() {
                                g.rect_filled(r, 6.0, Color32::from_white_alpha(10));
                            }

                            let icon_rect = Rect::from_center_size(
                                pos2(r.left() + 20.0, r.center().y),
                                vec2(20.0, 20.0),
                            );
                            if let Some(tex) = &assets.file_blend {
                                draw_texture(g, icon_rect, tex, Color32::WHITE);
                            }

                            let name = path
                                .file_name()
                                .and_then(|n| n.to_str())
                                .unwrap_or("Untitled.blend");
                            let folder = path.parent().map(display_path).unwrap_or_default();
                            g.text(
                                r.left_center() + vec2(38.0, -7.0),
                                Align2::LEFT_CENTER,
                                name,
                                FontId::proportional(13.0),
                                TEXT,
                            );
                            g.text(
                                r.left_center() + vec2(38.0, 8.0),
                                Align2::LEFT_CENTER,
                                folder,
                                FontId::proportional(11.0),
                                if selected { TEXT } else { DIM },
                            );

                            if resp.clicked() {
                                self.selected = idx;
                            }
                            if resp.double_clicked() {
                                action = Some(StartScreenAction::Launch {
                                    target: LaunchTarget::BlendFile(path.clone()),
                                    options: self.options,
                                });
                            }
                        }
                    });
            });
        }

        if show_more_button {
            let more_rect =
                Rect::from_min_size(pos2(body.left(), body.bottom() - 28.0), vec2(96.0, 24.0));
            ui.scope_builder(egui::UiBuilder::new().max_rect(more_rect), |ui| {
                let btn = egui::Button::new(egui::RichText::new("More...").color(TEXT))
                    .fill(TILE)
                    .stroke(Stroke::new(1.0, BORDER))
                    .corner_radius(6.0)
                    .min_size(vec2(90.0, 24.0));
                if ui.add(btn).clicked() {
                    action = Some(StartScreenAction::BrowseFile);
                }
            });
        }

        action
    }
}

#[allow(clippy::too_many_arguments)]
fn draw_template_card(
    ui: &mut egui::Ui,
    g: &egui::Painter,
    r: Rect,
    title: &str,
    subtitle: &str,
    icon: Option<&TextureHandle>,
    selected: bool,
    id_salt: impl std::hash::Hash + std::fmt::Debug,
) -> (bool, bool) {
    let resp = ui.interact(r, egui::Id::unique(id_salt), Sense::click());
    let fill = if resp.hovered() { TILE_HOVER } else { TILE };
    g.rect_filled(r, 6.0, fill);
    g.rect_stroke(
        r,
        6.0,
        Stroke::new(
            if selected { 1.5 } else { 1.0 },
            if selected {
                selected_tile_border()
            } else {
                BORDER
            },
        ),
        StrokeKind::Inside,
    );

    // Dead-center icon container, title, and centered multi-line description
    let icon_box = Rect::from_center_size(pos2(r.center().x, r.top() + 28.0), vec2(36.0, 36.0));
    g.rect_filled(icon_box, 6.0, ICON_WELL);
    g.rect_stroke(icon_box, 6.0, Stroke::new(1.0, BORDER), StrokeKind::Inside);
    if let Some(tex) = icon {
        draw_texture(g, icon_box.shrink(7.0), tex, Color32::WHITE);
    }

    g.text(
        pos2(r.center().x, r.top() + 58.0),
        Align2::CENTER_CENTER,
        title,
        FontId::proportional(12.5),
        if selected { Color32::WHITE } else { TEXT },
    );

    let mut job = LayoutJob::simple(
        subtitle.to_string(),
        FontId::proportional(10.5),
        DIM,
        r.width() - 16.0,
    );
    job.halign = Align::Center;
    let about = g.layout_job(job);
    let at = pos2(r.center().x, r.top() + 72.0);
    g.galley(at, about, DIM);
    (resp.clicked(), resp.double_clicked())
}

fn draw_splash_banner(g: &egui::Painter, r: Rect, assets: &StartScreenAssets) {
    let card_rounding = CornerRadius::same(6);
    g.rect_filled(r, card_rounding, ICON_WELL);
    if let Some(tex) = &assets.splash {
        let uv = cover_uv(assets.splash_size, r.size());
        g.add(
            egui::epaint::RectShape::filled(r, card_rounding, Color32::WHITE)
                .with_texture(tex.id(), uv),
        );
    }

    // Monochrome version badge (top-right)
    let badge_rect = Rect::from_min_size(pos2(r.right() - 56.0, r.top() + 8.0), vec2(48.0, 20.0));
    g.rect_filled(
        badge_rect,
        4.0,
        Color32::from_rgba_unmultiplied(0x18, 0x18, 0x1a, 220),
    );
    g.rect_stroke(
        badge_rect,
        4.0,
        Stroke::new(1.0, Color32::from_rgb(0x40, 0x41, 0x46)),
        StrokeKind::Inside,
    );
    g.text(
        badge_rect.center(),
        Align2::CENTER_CENTER,
        BLENDER_VERSION_LABEL,
        FontId::proportional(11.0),
        TEXT,
    );

    // studio.blender.org caption (bottom-left)
    let cap_rect = Rect::from_min_size(pos2(r.left() + 8.0, r.bottom() - 26.0), vec2(118.0, 18.0));
    g.rect_filled(
        cap_rect,
        4.0,
        Color32::from_rgba_unmultiplied(0x18, 0x18, 0x1a, 210),
    );
    g.text(
        cap_rect.left_center() + vec2(6.0, 0.0),
        Align2::LEFT_CENTER,
        "studio.blender.org",
        FontId::proportional(10.5),
        TEXT,
    );

    // Crisp 1px monochrome border drawn last so zero pixels bleed past rounded corners
    g.rect_stroke(
        r,
        card_rounding,
        Stroke::new(1.0, BORDER),
        StrokeKind::Inside,
    );
}

/// Computes aspect-preserving `cover` UVs for an image inside `target_size`.
pub fn cover_uv(img_size: [usize; 2], target_size: Vec2) -> Rect {
    let iw = img_size[0].max(1) as f32;
    let ih = img_size[1].max(1) as f32;
    let tw = target_size.x.max(1.0);
    let th = target_size.y.max(1.0);
    let img_aspect = iw / ih;
    let target_aspect = tw / th;
    if img_aspect > target_aspect {
        let u_span = target_aspect / img_aspect;
        let u_pad = (1.0 - u_span) * 0.5;
        Rect::from_min_max(pos2(u_pad, 0.0), pos2(1.0 - u_pad, 1.0))
    } else {
        let v_span = img_aspect / target_aspect;
        let v_pad = (1.0 - v_span) * 0.5;
        Rect::from_min_max(pos2(0.0, v_pad), pos2(1.0, 1.0 - v_pad))
    }
}

fn draw_texture(g: &egui::Painter, rect: Rect, tex: &TextureHandle, tint: Color32) {
    g.image(
        tex.id(),
        rect,
        Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)),
        tint,
    );
}

fn footer_icon_button(
    ui: &mut egui::Ui,
    label: &str,
    icon: Option<&TextureHandle>,
) -> egui::Response {
    let text_galley =
        ui.painter()
            .layout_no_wrap(label.to_string(), FontId::proportional(12.0), TEXT);
    let icon_w = if icon.is_some() { 18.0 } else { 0.0 };
    let desired = vec2(18.0 + icon_w + text_galley.size().x, 26.0);
    let (r, resp) = ui.allocate_exact_size(desired, Sense::click());
    let g = ui.painter();
    g.rect_filled(r, 6.0, if resp.hovered() { TILE_HOVER } else { TILE });
    g.rect_stroke(r, 6.0, Stroke::new(1.0, BORDER), StrokeKind::Inside);
    let mut x = r.left() + 8.0;
    if let Some(tex) = icon {
        let ir = Rect::from_center_size(pos2(x + 7.0, r.center().y), vec2(14.0, 14.0));
        draw_texture(g, ir, tex, Color32::WHITE);
        x += 18.0;
    }
    g.galley(
        pos2(x, r.center().y - text_galley.size().y * 0.5),
        text_galley,
        TEXT,
    );
    resp
}

fn draw_window_controls(ui: &mut egui::Ui, area: Rect, top_chrome_h: f32) -> bool {
    let mut close_clicked = false;
    let is_max = ui.ctx().input(|i| i.viewport().maximized.unwrap_or(false));
    let btn_w = 26.0;
    let btn_h = 20.0;
    let gap = 4.0;
    let controls_w = 3.0 * btn_w + 2.0 * gap;
    let start_x = area.right() - controls_w - 10.0;
    let y = area.top() + (top_chrome_h - btn_h) * 0.5;

    // Minimize
    let min_r = Rect::from_min_size(pos2(start_x, y), vec2(btn_w, btn_h));
    let min_resp = ui.interact(min_r, egui::Id::unique("alloy_win_min"), Sense::click());
    if min_resp.hovered() {
        ui.painter()
            .rect_filled(min_r, 4.0, Color32::from_white_alpha(18));
    }
    ui.painter().line_segment(
        [
            pos2(min_r.center().x - 5.0, min_r.center().y),
            pos2(min_r.center().x + 5.0, min_r.center().y),
        ],
        Stroke::new(1.3, DIM),
    );
    if min_resp.clicked() {
        ui.ctx()
            .send_viewport_cmd(egui::ViewportCommand::Minimized(true));
    }

    // Maximize
    let max_r = Rect::from_min_size(pos2(start_x + btn_w + gap, y), vec2(btn_w, btn_h));
    let max_resp = ui.interact(max_r, egui::Id::unique("alloy_win_max"), Sense::click());
    if max_resp.hovered() {
        ui.painter()
            .rect_filled(max_r, 4.0, Color32::from_white_alpha(18));
    }
    ui.painter().rect_stroke(
        Rect::from_center_size(max_r.center(), vec2(9.0, 9.0)),
        1.0,
        Stroke::new(1.2, DIM),
        StrokeKind::Inside,
    );
    if max_resp.clicked() {
        ui.ctx()
            .send_viewport_cmd(egui::ViewportCommand::Maximized(!is_max));
    }

    // Close
    let close_r = Rect::from_min_size(pos2(start_x + 2.0 * (btn_w + gap), y), vec2(btn_w, btn_h));
    let close_resp = ui.interact(close_r, egui::Id::unique("alloy_win_close"), Sense::click());
    if close_resp.hovered() {
        ui.painter()
            .rect_filled(close_r, 4.0, Color32::from_rgb(0xc8, 0x3a, 0x3a));
    }
    let c = close_r.center();
    let s = 4.2;
    let col = if close_resp.hovered() {
        Color32::WHITE
    } else {
        DIM
    };
    ui.painter().line_segment(
        [pos2(c.x - s, c.y - s), pos2(c.x + s, c.y + s)],
        Stroke::new(1.3, col),
    );
    ui.painter().line_segment(
        [pos2(c.x + s, c.y - s), pos2(c.x - s, c.y + s)],
        Stroke::new(1.3, col),
    );
    if close_resp.clicked() {
        close_clicked = true;
    }

    close_clicked
}

fn display_path(p: &Path) -> String {
    p.to_string_lossy().into_owned()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_recent_files_skipping_blanks_comments_and_duplicates() {
        let raw = "\n# Blender recent files\n/projects/hero.blend\n  \n/projects/test.blend\n/projects/hero.blend\n";
        let parsed = parse_recent_files(raw);
        assert_eq!(
            parsed,
            vec![
                PathBuf::from("/projects/hero.blend"),
                PathBuf::from("/projects/test.blend"),
            ]
        );
    }

    #[test]
    fn frame_rate_params_match_blender_conventions() {
        assert_eq!(FrameRate::Fps23_976.blender_fps_params(), (24, 1.001));
        assert_eq!(FrameRate::Fps24.blender_fps_params(), (24, 1.0));
        assert_eq!(FrameRate::Fps29_97.blender_fps_params(), (30, 1.001));
        assert_eq!(FrameRate::Fps60.blender_fps_params(), (60, 1.0));
    }

    #[test]
    fn builds_cli_args_with_render_engine_and_default_objects_toggle() {
        // Default options (24fps, EEVEE, start_with_default_objects = true) need no --python-expr
        assert!(build_blender_args(&LaunchTarget::General, LaunchOptions::default()).is_empty());

        // Cycles + 60fps
        let cycles_opts = LaunchOptions {
            frame_rate: FrameRate::Fps60,
            render_engine: RenderEngine::Cycles,
            start_with_default_objects: true,
        };
        let args_cycles = build_blender_args(&LaunchTarget::General, cycles_opts);
        assert_eq!(args_cycles[0], "--python-expr");
        assert!(args_cycles[1].contains("fps = 60"));
        assert!(args_cycles[1].contains("s.render.engine = 'CYCLES'"));
        assert!(!args_cycles[1].contains("bpy.ops.object.delete()"));

        // EEVEE + empty scene (start_with_default_objects = false)
        let empty_eevee_opts = LaunchOptions {
            frame_rate: FrameRate::Fps24,
            render_engine: RenderEngine::Eevee,
            start_with_default_objects: false,
        };
        let args_empty = build_blender_args(&LaunchTarget::General, empty_eevee_opts);
        assert_eq!(args_empty[0], "--python-expr");
        assert!(args_empty[1].contains("BLENDER_EEVEE_NEXT"));
        assert!(args_empty[1].contains("BLENDER_EEVEE"));
        assert!(args_empty[1].contains("bpy.ops.object.select_all(action='SELECT')"));
        assert!(args_empty[1].contains("bpy.ops.object.delete()"));

        // AppTemplate + 23.976fps + Workbench
        let wb_opts = LaunchOptions {
            frame_rate: FrameRate::Fps23_976,
            render_engine: RenderEngine::Workbench,
            start_with_default_objects: true,
        };
        let args_tpl = build_blender_args(
            &LaunchTarget::AppTemplate("2D_Animation".to_string()),
            wb_opts,
        );
        assert_eq!(args_tpl[0], "--app-template");
        assert_eq!(args_tpl[1], "2D_Animation");
        assert_eq!(args_tpl[2], "--python-expr");
        assert!(args_tpl[3].contains("fps = 24"));
        assert!(args_tpl[3].contains("fps_base = 1.001"));
        assert!(args_tpl[3].contains("BLENDER_WORKBENCH"));

        assert_eq!(
            build_blender_args(
                &LaunchTarget::BlendFile(PathBuf::from("/tmp/scene.blend")),
                LaunchOptions::default(),
            ),
            vec!["/tmp/scene.blend"]
        );

        assert_eq!(
            build_blender_args(&LaunchTarget::RecoverLastSession, LaunchOptions::default()),
            vec!["--recover-last-session"]
        );
    }

    #[test]
    fn resolves_locked_blender_binary_precedence() {
        let exe_path = std::env::current_exe().unwrap();
        // Existing sibling takes priority over baked compile-time path and env override
        let resolved_existing = resolve_blender_binary_with(
            Some(&exe_path),
            Some("/built/bin/blender"),
            Some("/env/bin/blender"),
        );
        assert_eq!(resolved_existing, exe_path);

        // Non-existent sibling falls back to baked compile-time ALLOY_BLENDER_BIN
        let missing = PathBuf::from("/nonexistent/dir/blender");
        let resolved_baked = resolve_blender_binary_with(
            Some(&missing),
            Some("/built/bin/blender"),
            Some("/env/bin/blender"),
        );
        assert_eq!(resolved_baked, PathBuf::from("/built/bin/blender"));

        // Empty baked path falls back to BLENDER_BIN env override
        let resolved_env =
            resolve_blender_binary_with(Some(&missing), Some("  "), Some("/env/bin/blender"));
        assert_eq!(resolved_env, PathBuf::from("/env/bin/blender"));

        // Neither sibling, baked, nor env falls back to default exe name
        let resolved_default = resolve_blender_binary_with(Some(&missing), None, None);
        assert_eq!(resolved_default, PathBuf::from(blender_exe_name()));
    }

    #[test]
    fn template_selection_and_tab_switching_update_target() {
        let mut s = StartScreen {
            recent_files: vec![PathBuf::from("/tmp/a.blend")],
            demo_projects: vec![PathBuf::from("/tmp/demo.blend")],
            my_templates: vec![PathBuf::from("/tmp/tpl.blend")],
            ..StartScreen::default()
        };
        assert_eq!(s.section, Section::NewProject);
        assert_eq!(s.current_target(), Some(LaunchTarget::General));

        s.selected = 3; // Storyboarding
        assert_eq!(
            s.current_target(),
            Some(LaunchTarget::AppTemplate("Storyboarding".to_string()))
        );

        s.set_section(Section::Recent);
        assert_eq!(s.selected, 0);
        assert_eq!(
            s.current_target(),
            Some(LaunchTarget::BlendFile(PathBuf::from("/tmp/a.blend")))
        );

        s.set_section(Section::DemoProjects);
        assert_eq!(
            s.current_target(),
            Some(LaunchTarget::BlendFile(PathBuf::from("/tmp/demo.blend")))
        );

        s.set_section(Section::MyTemplates);
        assert_eq!(
            s.current_target(),
            Some(LaunchTarget::BlendFile(PathBuf::from("/tmp/tpl.blend")))
        );
    }

    #[test]
    fn embedded_blender_assets_decode_and_rasterize() {
        assert!(decode_png_rgba(ALLOY_ICON_PNG).is_some());
        assert!(decode_png_rgba(SPLASH_PNG).is_some());
        for svg in [
            SVG_FILE_NEW,
            SVG_2D_ANIMATION,
            SVG_SCULPTING,
            SVG_STORYBOARDING,
            SVG_VFX,
            SVG_VIDEO_EDITING,
            SVG_FILE_FOLDER,
            SVG_RECOVER_LAST,
            SVG_FILE_BLEND,
        ] {
            let img = rasterize_svg(svg, 48, 48).expect("Blender SVG must rasterize");
            assert_eq!(img.resolution(), [48, 48]);
        }
    }
}
