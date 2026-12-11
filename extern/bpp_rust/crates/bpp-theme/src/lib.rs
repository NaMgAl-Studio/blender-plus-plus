//! Shared studio palette for hosted egui regions and the Blender theme XML prototype.

use egui::{Color32, Context, CornerRadius, Shadow, Stroke, Visuals};

/// Design tokens shared by Rust-hosted editor regions.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct ThemeTokens {
    pub window: [u8; 3],
    pub panel: [u8; 3],
    pub canvas: [u8; 3],
    pub text: [u8; 3],
    pub accent: [u8; 3],
    pub border: [u8; 3],
    pub selection: [u8; 3],
}

impl Default for ThemeTokens {
    fn default() -> Self {
        Self {
            window: [0x14; 3],
            panel: [0x14; 3],
            canvas: [0x14; 3],
            text: [0xff; 3],
            accent: [0x51, 0xee, 0xfc],
            border: [0x30; 3],
            selection: [0x12, 0x69, 0xcc],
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
        visuals.selection.bg_fill = color(self.selection);
        visuals.selection.stroke = Stroke::new(1.0, color(self.accent));
        visuals.hyperlink_color = color(self.accent);
        visuals.window_stroke = Stroke::new(1.0, color(self.border));
        visuals.window_corner_radius = CornerRadius::ZERO;
        visuals.menu_corner_radius = CornerRadius::ZERO;
        visuals.window_shadow = Shadow::NONE;
        visuals.popup_shadow = Shadow::NONE;
        for widget in [
            &mut visuals.widgets.noninteractive,
            &mut visuals.widgets.inactive,
            &mut visuals.widgets.hovered,
            &mut visuals.widgets.active,
            &mut visuals.widgets.open,
        ] {
            widget.bg_fill = color(self.panel);
            widget.weak_bg_fill = color(self.panel);
            widget.fg_stroke.color = color(self.text);
            widget.bg_stroke = Stroke::new(1.0, color(self.border));
            widget.corner_radius = CornerRadius::ZERO;
            widget.expansion = 0.0;
        }
        visuals.widgets.active.bg_stroke.color = color(self.accent);
        visuals.widgets.hovered.bg_stroke.color = color(self.accent);
        context.set_visuals(visuals);
    }

    /// Create a Blender theme XML preset with escaped values and deterministic field order.
    pub fn to_blender_xml(self) -> String {
        let [panel_red, panel_green, panel_blue] = self.panel;
        let [border_red, border_green, border_blue] = self.border;
        let [text_red, text_green, text_blue] = self.text;
        let [accent_red, accent_green, accent_blue] = self.accent;
        format!(
            "<bpy>\n  <Theme>\n    <user_interface>\n      \
             <ThemeUserInterface\n        panel_back=\"#{panel_red:02x}{panel_green:02x}{panel_blue:02x}ff\"\n        \
             panel_text=\"#{text_red:02x}{text_green:02x}{text_blue:02x}ff\"\n        \
             editor_outline=\"#{border_red:02x}{border_green:02x}{border_blue:02x}ff\"\n        \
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
        assert!(xml.contains("editor_outline_active=\"#51eefcff\""));
        assert!(xml.ends_with("</bpy>\n"));
    }
}
