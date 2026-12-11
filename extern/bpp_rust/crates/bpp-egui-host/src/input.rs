use egui::{Event, ImeEvent, Key, Modifiers, PointerButton, Pos2, RawInput, Rect, pos2, vec2};

use crate::HostError;

#[derive(Clone, Copy, Debug)]
pub struct FrameGeometry {
    pub pixels: [u32; 2],
    pub pixels_per_point: f32,
}

impl FrameGeometry {
    fn validate(self) -> Result<(), HostError> {
        if self.pixels.iter().any(|&side| !(1..=32768).contains(&side))
            || !(0.25..=8.0).contains(&self.pixels_per_point)
        {
            return Err(HostError::Invalid);
        }
        Ok(())
    }

    fn pointer(self, xy: [f32; 2]) -> Result<Pos2, HostError> {
        if xy
            .into_iter()
            .zip(self.pixels)
            .any(|(point, end)| !(0.0..end as f32).contains(&point))
        {
            return Err(HostError::Outside);
        }
        Ok(pos2(
            xy[0] / self.pixels_per_point,
            xy[1] / self.pixels_per_point,
        ))
    }
}

#[derive(Debug)]
pub enum InputEvent {
    Move([f32; 2]),
    Button([f32; 2], PointerButton, bool, Modifiers),
    Scroll([f32; 2], [f32; 2], egui::MouseWheelUnit, Modifiers),
    Key(Key, bool, Modifiers),
    Modifiers(Modifiers),
    Text(String),
    Ime(ImeEvent),
    Clipboard(Event),
    Leave,
}

#[derive(Clone, Debug, Default)]
pub(crate) struct RegionInput {
    events: Vec<Event>,
    pointer: Option<Pos2>,
    pressed: [bool; 5],
}

impl RegionInput {
    pub(crate) fn push(&mut self, rect: FrameGeometry, event: InputEvent) -> Result<(), HostError> {
        const BUTTONS: [PointerButton; 5] = [
            PointerButton::Primary,
            PointerButton::Secondary,
            PointerButton::Middle,
            PointerButton::Extra1,
            PointerButton::Extra2,
        ];
        const LIMIT: usize = 2048;
        rect.validate()?;
        if matches!(event, InputEvent::Leave) {
            if self.pointer.take().is_some() {
                for (button, pressed) in BUTTONS.into_iter().zip(self.pressed) {
                    if pressed {
                        self.events.push(Event::PointerButton {
                            pos: pos2(-1.0, -1.0),
                            button,
                            pressed: false,
                            modifiers: Modifiers::NONE,
                        });
                    }
                }
                self.pressed.fill(false);
                self.events.push(Event::ModifiersChanged(Modifiers::NONE));
                self.events.push(Event::PointerGone);
                self.events.push(Event::WindowFocused(false));
                self.events.push(Event::Ime(ImeEvent::Preedit {
                    text: String::new(),
                    active_range_chars: None,
                }));
            }
            return Ok(());
        }
        if self.events.len() >= LIMIT {
            return Err(HostError::Limit);
        }
        let mut update_pointer = |pos| {
            if self.pointer.is_none() {
                self.events.push(Event::WindowFocused(true));
            }
            self.pointer = Some(pos);
        };
        let event = match event {
            InputEvent::Move(xy) => {
                let pos = rect.pointer(xy)?;
                update_pointer(pos);
                if let Some(last @ Event::PointerMoved(_)) = self.events.last_mut() {
                    *last = Event::PointerMoved(pos);
                    return Ok(());
                }
                Event::PointerMoved(pos)
            }
            InputEvent::Button(xy, button, pressed, modifiers) => {
                let pos = rect.pointer(xy)?;
                update_pointer(pos);
                self.pressed[button as usize] = pressed;
                Event::PointerButton {
                    pos,
                    button,
                    pressed,
                    modifiers,
                }
            }
            InputEvent::Scroll(xy, delta, unit, modifiers) => {
                if delta.iter().any(|value| !value.is_finite()) {
                    return Err(HostError::Invalid);
                }
                update_pointer(rect.pointer(xy)?);
                let scale = if unit == egui::MouseWheelUnit::Point {
                    rect.pixels_per_point
                } else {
                    1.0
                };
                Event::MouseWheel {
                    unit,
                    delta: vec2(delta[0] / scale, delta[1] / scale),
                    phase: egui::TouchPhase::Move,
                    source: egui::MouseWheelSource::Unknown,
                    modifiers,
                }
            }
            _ if self.pointer.is_none() => return Err(HostError::Outside),
            InputEvent::Key(key, pressed, modifiers) => Event::Key {
                key,
                physical_key: None,
                repeat: false,
                pressed,
                modifiers,
            },
            InputEvent::Modifiers(modifiers) => Event::ModifiersChanged(modifiers),
            InputEvent::Text(text) => Event::Text(text),
            InputEvent::Ime(ime) => Event::Ime(ime),
            InputEvent::Clipboard(event @ (Event::Copy | Event::Cut | Event::Paste(_))) => event,
            _ => return Err(HostError::Invalid),
        };
        self.events.push(event);
        Ok(())
    }

    pub(crate) fn take(
        &mut self,
        rect: FrameGeometry,
        time: f64,
        texture_limit: u32,
    ) -> Result<RawInput, HostError> {
        rect.validate()?;
        if !time.is_finite() || texture_limit < 256 {
            return Err(HostError::Invalid);
        }
        let [width, height] = rect.pixels;
        let mut input = RawInput {
            screen_rect: Some(Rect::from_min_size(
                Pos2::ZERO,
                vec2(width as f32, height as f32) / rect.pixels_per_point,
            )),
            time: Some(time),
            max_texture_side: Some(texture_limit as usize),
            events: std::mem::take(&mut self.events),
            focused: self.pointer.is_some(),
            ..RawInput::default()
        };
        if let Some(root) = input.viewports.get_mut(&input.viewport_id) {
            root.native_pixels_per_point = Some(rect.pixels_per_point);
        }
        Ok(input)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn input_is_dpi_scaled_and_keyboard_stops_at_the_region_edge() {
        let mut input = RegionInput::default();
        let rect = FrameGeometry {
            pixels: [300, 240],
            pixels_per_point: 2.0,
        };
        let key = || InputEvent::Key(Key::A, true, Modifiers::NONE);
        assert_eq!(input.push(rect, key()), Err(HostError::Outside));
        input.push(rect, InputEvent::Move([80.0, 40.0])).unwrap();
        input.push(rect, key()).unwrap();
        assert_eq!(
            input.push(rect, InputEvent::Move([300.0, 40.0])),
            Err(HostError::Outside)
        );
        input.push(rect, InputEvent::Leave).unwrap();
        assert_eq!(input.push(rect, key()), Err(HostError::Outside));
        let events = input.take(rect, 0.0, 2048).unwrap().events;
        assert!(events.contains(&Event::PointerMoved(pos2(40.0, 20.0))));
        assert!(events.contains(&Event::PointerGone));
        assert_eq!(
            events
                .iter()
                .filter(|e| matches!(e, Event::Key { .. }))
                .count(),
            1
        );
    }
}
