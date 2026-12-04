//! Shared tokens for the new studio-tool regions and a Blender XML theme preset; Blender's
//! native interface is styled, not replaced. Theme/widget patterns were audited in the
//! `ui-egui` crates from FilmCraft, TextureCraft, and MaterialCraft. This crate contains no
//! ArtCraft assets or ported brand material; preserve upstream notices if future code is adapted.

use egui::{Color32, Context, Stroke, Visuals};

/// Design tokens shared by Rust-hosted editor regions.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct ThemeTokens {
    pub window: [u8; 3],
    pub panel: [u8; 3],
    pub canvas: [u8; 3],
    pub text: [u8; 3],
    pub accent: [u8; 3],
}

impl Default for ThemeTokens {
    fn default() -> Self {
        Self {
            window: [28, 28, 30],
            panel: [38, 38, 42],
            canvas: [20, 21, 24],
            text: [230, 230, 235],
            accent: [58, 123, 213],
        }
    }
}

impl ThemeTokens {
    pub fn apply(self, context: &Context) {
        let mut visuals = Visuals::dark();
        visuals.window_fill = color(self.window);
        visuals.panel_fill = color(self.panel);
        visuals.extreme_bg_color = color(self.canvas);
        visuals.override_text_color = Some(color(self.text));
        visuals.selection.bg_fill = color(self.accent);
        visuals.window_stroke = Stroke::new(1.0, color(self.accent));
        context.set_visuals(visuals);
    }

    /// Create a Blender theme XML preset with escaped values and deterministic field order.
    pub fn to_blender_xml(self) -> String {
        let [panel_red, panel_green, panel_blue] = self.panel;
        let [canvas_red, canvas_green, canvas_blue] = self.canvas;
        let [text_red, text_green, text_blue] = self.text;
        let [accent_red, accent_green, accent_blue] = self.accent;
        format!(
            "<bpy>\n  <Theme>\n    <user_interface>\n      \
             <ThemeUserInterface\n        panel_back=\"#{panel_red:02x}{panel_green:02x}{panel_blue:02x}ff\"\n        \
             panel_text=\"#{text_red:02x}{text_green:02x}{text_blue:02x}ff\"\n        \
             editor_outline=\"#{canvas_red:02x}{canvas_green:02x}{canvas_blue:02x}ff\"\n        \
             editor_outline_active=\"#{accent_red:02x}{accent_green:02x}{accent_blue:02x}ff\"\n        \
             widget_text_cursor=\"#{accent_red:02x}{accent_green:02x}{accent_blue:02x}\" />\n    \
    </user_interface>\n  </Theme>\n  <ThemeStyle>\n  </ThemeStyle>\n</bpy>\n"
        )
    }
}

fn color([red, green, blue]: [u8; 3]) -> Color32 {
    Color32::from_rgb(red, green, blue)
}

/// Section label helper for consistent custom editor panels.
pub fn section_header(ui: &mut egui::Ui, title: &str) {
    ui.heading(title);
    ui.separator();
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn default_theme_generates_stable_blender_xml() {
        let xml = ThemeTokens::default().to_blender_xml();
        assert!(xml.starts_with("<bpy>\n  <Theme>"));
        assert!(xml.contains("editor_outline_active=\"#3a7bd5ff\""));
        assert!(xml.ends_with("</bpy>\n"));
    }
}
