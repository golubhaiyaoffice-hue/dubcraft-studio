use super::{FilmcraftApp, Ui, Wire, choose_speaker, description, drop_wire, icons, paint_card, remove_voice, speakers, val};
use crate::icons::Icon;
use egui::{Rect, Sense, Vec2, vec2};

const GUTTER: f32 = 8.;
const MAX_POSITION: f32 = 12_000.;

#[derive(Clone)]
struct Gesture {
    node: String,
    grab: Vec2,
}

#[derive(Clone, Default)]
struct Layout {
    wanted: Vec<Vec2>,
    priority: Option<usize>,
    size: Vec2,
    target: Vec<Vec2>,
    drawn: Vec<Vec2>,
}

fn clamp(point: Vec2, zoom: f32) -> Vec2 {
    if !point.x.is_finite() || !point.y.is_finite() {
        return Vec2::ZERO;
    }
    point.clamp(Vec2::ZERO, Vec2::splat(MAX_POSITION * zoom))
}

fn overlaps(a: Vec2, b: Vec2, clearance: Vec2) -> bool {
    (a.x - b.x).abs() < clearance.x - 0.01 && (a.y - b.y).abs() < clearance.y - 0.01
}

fn settle(wanted: &[Vec2], size: Vec2, priority: Option<usize>) -> Vec<Vec2> {
    let clearance = size + Vec2::splat(GUTTER);
    let mut result = wanted.to_vec();
    let mut occupied = Vec::with_capacity(wanted.len());
    let mut blocked = Vec::new();
    if let Some(i) = priority {
        occupied.push(wanted[i]);
    }
    // Reserve available positions before searching for room for displaced nodes.
    // This prevents a neighboring node from pushing an unrelated one out of place.
    for (i, &point) in wanted.iter().enumerate() {
        if Some(i) == priority {
            continue;
        }
        if occupied.iter().any(|p| overlaps(point, *p, clearance)) {
            blocked.push(i);
        } else {
            occupied.push(point);
        }
    }
    for i in blocked {
        let point = wanted[i];
        let free = |p: Vec2| !occupied.iter().any(|q| overlaps(p, *q, clearance));
        let mut best = vec2(point.x, occupied.iter().map(|p| p.y + clearance.y).fold(0., f32::max));
        let mut distance = (best - point).length_sq();
        let mut consider = |candidate: Vec2| {
            if candidate.x >= 0. && candidate.y >= 0. {
                let d = (candidate - point).length_sq();
                if d < distance && free(candidate) {
                    best = candidate;
                    distance = d;
                }
            }
        };
        // Try the nearest obstacle edges along either axis.
        for other in &occupied {
            for x in [other.x - clearance.x, other.x + clearance.x] {
                consider(vec2(x, point.y));
            }
            for y in [other.y - clearance.y, other.y + clearance.y] {
                consider(vec2(point.x, y));
            }
        }
        result[i] = best;
        occupied.push(best);
    }
    result
}

impl Layout {
    fn update(&mut self, wanted: Vec<Vec2>, size: Vec2, priority: Option<usize>, dt: f32) -> bool {
        if self.wanted != wanted || self.priority != priority || self.size != size {
            self.target = settle(&wanted, size, priority);
            if self.drawn.len() != wanted.len() {
                self.drawn = self.target.clone();
            } else if self.size != size {
                // Let nodes scale with their anchors. Only collision displacement animates.
                for ((drawn, previous), next) in self.drawn.iter_mut().zip(&self.wanted).zip(&wanted) {
                    *drawn += *next - *previous;
                }
            }
            self.wanted = wanted;
            self.size = size;
            self.priority = priority;
        }
        let mut moving = false;
        for (i, (drawn, &target)) in self.drawn.iter_mut().zip(&self.target).enumerate() {
            let distance = target - *drawn;
            if Some(i) == priority || distance.length_sq() < 0.25 {
                *drawn = target;
            } else {
                *drawn += distance * (1. - (-dt.clamp(0.008, 0.05) * 34.).exp());
                moving = true;
            }
        }
        moving
    }
}

pub(in super::super) fn show(app: &mut FilmcraftApp, ui: &mut Ui) {
    let cards = speakers(&app.studio);
    if cards.is_empty() {
        ui.weak("Create a speaker to map dialogue.");
        return;
    }
    let scale = egui::Id::unique(("speaker-canvas-zoom", &app.studio.slug));
    let zoom = ui.ctx().data_mut(|d| d.get_persisted::<f32>(scale)).unwrap_or(1.).clamp(0.2, 1.75);
    let small = zoom < 0.48;
    let size = if small { Vec2::splat((112. * zoom).max(44.)) } else { vec2((146. * zoom).max(100.), (55. * zoom).max(48.)) };
    let stride = size + Vec2::splat(GUTTER);
    let columns = (ui.available_width() / stride.x).floor().max(1.) as usize;
    let space = vec2(ui.available_width().max(stride.x), cards.len().div_ceil(columns) as f32 * stride.y);
    egui::ScrollArea::both().id_salt("mapping-canvas").show(ui, |ui| {
        let origin = ui.cursor().min;
        let layout_id = ui.scope_id().with((&app.studio.slug, app.session.document_epoch, &app.studio.mapping_mode));
        let drag_id = layout_id.with("node-drag");
        let mut drag = ui.ctx().data(|d| d.get_temp::<Gesture>(drag_id));
        let mut layout = ui.ctx().data(|d| d.get_temp::<Layout>(layout_id)).unwrap_or_default();
        let (pointer, down, escape, dt) = ui.input(|i| (i.pointer.latest_pos(), i.pointer.primary_down(), i.key_pressed(egui::Key::Escape), i.stable_dt));
        if escape {
            drag = None;
        }
        let priority = drag.as_ref().and_then(|g| cards.iter().position(|c| val(c, "id") == g.node));
        let authored = &app.session.project.casting_positions;
        let wanted = cards
            .iter()
            .enumerate()
            .map(|(index, card)| {
                let id = val(card, "id");
                if let Some((grab, pointer)) = drag.as_ref().filter(|g| g.node == id).map(|g| g.grab).zip(pointer) {
                    return clamp(pointer - origin - grab, zoom);
                }
                let legacy = ui.scope_id().with((&app.studio.slug, id));
                let saved = authored.get(id).map(|p| vec2(p[0], p[1])).or_else(|| ui.ctx().data_mut(|d| d.get_persisted::<Vec2>(legacy)));
                saved.map_or_else(
                    || vec2((index % columns) as f32 * stride.x + 4., (index / columns) as f32 * stride.y + 4.),
                    |offset| clamp(offset * zoom, zoom),
                )
            })
            .collect();
        if layout.update(wanted, size, priority, dt) {
            ui.ctx().request_repaint();
        }
        if priority.is_some() && !down {
            let mut positions = app.session.project.casting_positions.clone();
            for (card, point) in cards.iter().zip(&layout.target) {
                positions.insert(val(card, "id").to_owned(), [point.x / zoom, point.y / zoom]);
            }
            if positions != app.session.project.casting_positions
                && let Err(error) = app.session.edit("Arrange speaker nodes", |project, _| {
                    project.casting_positions = positions;
                    Ok(())
                })
            {
                app.studio.message = error.to_string();
            }
            drag = None;
        }

        let mut extent = space;
        for (index, (card, &position)) in cards.iter().zip(&layout.drawn).enumerate() {
            let id = val(card, "id");
            let key = layout_id.with(id);
            let rect = Rect::from_min_size(origin + position, size);
            extent = extent.max(layout.target[index] + stride);
            if !ui.is_rect_visible(rect) {
                continue;
            }
            let outer = ui.interact(rect, key.with("drop"), Sense::hover());
            let port_rect = if small {
                Rect::from_min_size(rect.right_bottom() - vec2(17., 17.), vec2(17., 17.))
            } else {
                Rect::from_center_size(rect.right_center() - vec2(13., 0.), vec2(22., 24.))
            };
            let mut grab_rect = rect;
            if !small {
                grab_rect.max.x = port_rect.left();
            }
            let full = rect.intersect(ui.clip_rect());
            let handle = ui.interact(grab_rect, key.with("move"), Sense::click_and_drag()).on_hover_text(description(app, card));
            let port = ui.interact(port_rect, key.with("voice"), Sense::drag()).on_hover_text("Connect to a library voice");
            app.auto.add(&format!("studio.node.{id}"), full, id);
            app.auto.add_response(&format!("studio.node.{id}.voice"), &port, "Voice connection");
            paint_card(app, ui, rect, card, outer.contains_pointer(), true, small);
            handle.context_menu(|ui| remove_voice(app, ui, id));
            if handle.clicked() {
                choose_speaker(app, id);
            }
            if handle.drag_started()
                && !escape
                && let Some(pointer) = ui.input(|i| i.pointer.press_origin())
            {
                drag = Some(Gesture { node: id.to_owned(), grab: pointer - rect.min });
                ui.ctx().request_repaint();
            }
            if outer.contains_pointer() || port.dragged() {
                icons::paint(ui.painter(), port_rect.shrink(3.), Icon::Link, app.tokens.text);
            }
            if port.drag_started() {
                app.studio.tab = 1;
            }
            super::production::start_wire(ui.ctx(), &port, Wire::SpeakerVoice(id.to_owned()), port_rect.center());
            if let Some(wire) = outer.dnd_release_payload::<Wire>() {
                drop_wire(app, ui.ctx(), id, &wire);
            }
        }
        ui.allocate_space(extent);
        ui.ctx().data_mut(|d| {
            d.insert_temp(layout_id, layout);
            if let Some(drag) = drag {
                d.insert_temp(drag_id, drag);
            } else {
                d.remove::<Gesture>(drag_id);
            }
        });
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn settled_casting_nodes_do_not_overlap_and_keep_unrelated_positions() {
        for n in [2, 9, 20, 40] {
            for size in [Vec2::splat(44.), vec2(146., 55.), vec2(255.5, 96.25)] {
                let mut wanted: Vec<_> = (0..n).map(|i| vec2((i % 7) as f32 * (size.x + GUTTER + 5.), (i / 7) as f32 * (size.y + GUTTER + 5.))).collect();
                wanted[0] = wanted[1] + vec2(2., 3.);
                let result = settle(&wanted, size, Some(0));
                assert_eq!(result[0], wanted[0]);
                assert_eq!(result[2..], wanted[2..]);
                for (i, a) in result.iter().enumerate() {
                    assert!(result[..i].iter().all(|b| !overlaps(*a, *b, size)));
                }
                let packed = settle(&vec![Vec2::ZERO; n], size, None);
                for (i, a) in packed.iter().enumerate() {
                    assert!(packed[..i].iter().all(|b| !overlaps(*a, *b, size)));
                }
            }
        }
    }
}
