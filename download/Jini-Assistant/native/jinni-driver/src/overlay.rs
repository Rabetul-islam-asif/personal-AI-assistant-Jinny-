//! Click-through UpdateLayeredWindow HUD & live ActionFx visualizer (tiny-skia + cosmic-text + WDA_EXCLUDEFROMCAPTURE).
//!
//! Renders Jini's rounded black pointer icon synced 1:1 to the real OS cursor device (`input::cursor_pixels()`),
//! plus automatic click ripples, double-click rings, motion trails, drag paths, scroll chevron waves,
//! live typing HUD pills (secret-masked), hotkey keycap chips, and focus glow borders.

use std::collections::VecDeque;
use std::ffi::c_void;
use std::sync::mpsc::{self, Sender};
use std::time::{Duration, Instant};

use cosmic_text::{Attrs, Buffer, Color as CtColor, Family, FontSystem, Metrics, Shaping, SwashCache};
use serde::Deserialize;
use tiny_skia::{
    FillRule, LineCap, LineJoin, Paint, Path, PathBuilder, Pixmap, Stroke, Transform,
};
use windows::Win32::Foundation::{COLORREF, HWND, LPARAM, LRESULT, POINT, SIZE, WPARAM};
use windows::Win32::Graphics::Gdi::{
    AC_SRC_ALPHA, AC_SRC_OVER, BI_RGB, BITMAPINFO, BITMAPINFOHEADER, BLENDFUNCTION, CreateCompatibleDC,
    CreateDIBSection, DIB_RGB_COLORS, DeleteDC, DeleteObject, GetDC, ReleaseDC, SelectObject,
};
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::UI::WindowsAndMessaging::{
    CreateWindowExW, DefWindowProcW, DispatchMessageW, GetMessageW, HTTRANSPARENT, IDC_ARROW, LoadCursorW, MSG,
    PM_REMOVE, PeekMessageW, PostMessageW, RegisterClassW, SW_HIDE, SW_SHOWNOACTIVATE, SetWindowDisplayAffinity,
    ShowWindow, TranslateMessage, ULW_ALPHA, UpdateLayeredWindow, WDA_EXCLUDEFROMCAPTURE, WM_NCHITTEST, WM_USER,
    WNDCLASSW, WS_EX_LAYERED, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST, WS_EX_TRANSPARENT, WS_POPUP,
};
use windows::core::w;

use crate::input::{cursor_pixels, min_jerk_factor, virtual_bounds};
use crate::probe::DpiGuard;

const WM_APPLY_SHAPES: u32 = WM_USER + 41;
const WM_CLEAR_SHAPES: u32 = WM_USER + 42;
const WM_ACTION_FX: u32 = WM_USER + 43;

const CURSOR_IDLE_TTL: Duration = Duration::from_millis(800);
const CLICK_DURATION: Duration = Duration::from_millis(420);
const DOUBLE_CLICK_DURATION: Duration = Duration::from_millis(540);
const DRAG_FADE_DURATION: Duration = Duration::from_millis(520);
const SCROLL_DURATION: Duration = Duration::from_millis(480);
const TYPING_DURATION: Duration = Duration::from_millis(1450);
const KEYCAP_DURATION: Duration = Duration::from_millis(1050);
const FOCUS_DURATION: Duration = Duration::from_millis(560);
const FRAME_INTERVAL: Duration = Duration::from_millis(16);

#[derive(Debug, Clone, Deserialize)]
pub struct OverlayShape {
    pub kind: String, // "box" | "circle" | "arrow" | "label" | "step" | "cursor" | "ripple" | "scroll" | "typing" | "keycap" | "drag"
    #[serde(default, alias = "bounds")]
    pub rect: Option<[f64; 4]>, // [x, y, w, h]
    #[serde(default)]
    pub point: Option<[f64; 2]>,
    #[serde(default, alias = "end_point")]
    pub to_point: Option<[f64; 2]>,
    #[serde(default)]
    pub radius: Option<f32>,
    #[serde(default)]
    pub text: String,
    #[serde(default)]
    pub color: String,
    #[serde(default = "default_stroke")]
    pub stroke_width: f32,
}

fn default_stroke() -> f32 {
    3.0
}

#[derive(Debug, Clone)]
pub enum ActionFx {
    Move {
        from: (i32, i32),
        to: (i32, i32),
        duration_ms: u64,
        follow_os_cursor: bool,
    },
    Click {
        from: (i32, i32),
        to: (i32, i32),
        button: String, // "left" | "right" | "middle"
        count: u32,
        follow_os_cursor: bool,
    },
    Drag {
        from: (i32, i32),
        to: (i32, i32),
        duration_ms: u64,
        follow_os_cursor: bool,
    },
    Scroll {
        at: (i32, i32),
        dx: i32,
        dy: i32,
    },
    Typing {
        text: String,
        at: Option<(i32, i32)>,
        masked: bool,
    },
    Keycap {
        keys: Vec<String>,
    },
    Focus {
        bounds: [i32; 4],
        label: String,
    },
}

enum OverlayMsg {
    Draw(Vec<OverlayShape>),
    Clear,
    Fx(ActionFx),
}

pub struct OverlayManager {
    tx: Sender<OverlayMsg>,
    hwnd_val: isize,
}

struct RippleFx {
    x: f32,
    y: f32,
    color: (u8, u8, u8),
    count: u32,
    started: Instant,
    duration: Duration,
}

struct DragFx {
    from: (f32, f32),
    to: (f32, f32),
    started: Instant,
    move_dur: Duration,
    fade_dur: Duration,
}

struct ScrollFx {
    x: f32,
    y: f32,
    dx: i32,
    dy: i32,
    started: Instant,
}

struct FocusFx {
    bounds: [f32; 4],
    label: String,
    started: Instant,
}

struct FxState {
    cursor_active: bool,
    follow_os_cursor: bool,
    cursor_from: (f32, f32),
    cursor_to: (f32, f32),
    cursor_pos: (f32, f32),
    cursor_move_start: Instant,
    cursor_move_dur: Duration,
    cursor_last_event: Instant,
    cursor_press_start: Option<Instant>,
    trail: VecDeque<(f32, f32, Instant)>,
    ripples: Vec<RippleFx>,
    drags: Vec<DragFx>,
    scrolls: Vec<ScrollFx>,
    typing_text: String,
    typing_at: Option<(f32, f32)>,
    typing_updated: Option<Instant>,
    keycap_text: String,
    keycap_updated: Option<Instant>,
    focus: Option<FocusFx>,
}

impl FxState {
    fn new() -> Self {
        let now = Instant::now();
        Self {
            cursor_active: false,
            follow_os_cursor: false,
            cursor_from: (0.0, 0.0),
            cursor_to: (0.0, 0.0),
            cursor_pos: (0.0, 0.0),
            cursor_move_start: now,
            cursor_move_dur: Duration::ZERO,
            cursor_last_event: now,
            cursor_press_start: None,
            trail: VecDeque::with_capacity(24),
            ripples: Vec::new(),
            drags: Vec::new(),
            scrolls: Vec::new(),
            typing_text: String::new(),
            typing_at: None,
            typing_updated: None,
            keycap_text: String::new(),
            keycap_updated: None,
            focus: None,
        }
    }

    fn clear(&mut self) {
        self.cursor_active = false;
        self.follow_os_cursor = false;
        self.cursor_press_start = None;
        self.trail.clear();
        self.ripples.clear();
        self.drags.clear();
        self.scrolls.clear();
        self.typing_text.clear();
        self.typing_at = None;
        self.typing_updated = None;
        self.keycap_text.clear();
        self.keycap_updated = None;
        self.focus = None;
    }

    fn record_trail(&mut self, x: f32, y: f32, now: Instant) {
        let push = self
            .trail
            .back()
            .map(|(px, py, _)| (px - x).hypot(py - y) >= 3.0)
            .unwrap_or(true);
        if push {
            self.trail.push_back((x, y, now));
            while self.trail.len() > 20 {
                self.trail.pop_front();
            }
        }
    }

    fn apply(&mut self, fx: ActionFx, now: Instant) {
        match fx {
            ActionFx::Move {
                from,
                to,
                duration_ms,
                follow_os_cursor,
            } => {
                self.cursor_active = true;
                self.follow_os_cursor = follow_os_cursor;
                self.cursor_from = (from.0 as f32, from.1 as f32);
                self.cursor_to = (to.0 as f32, to.1 as f32);
                if follow_os_cursor {
                    self.cursor_pos = self.cursor_from;
                } else {
                    self.cursor_pos = self.cursor_from;
                }
                self.cursor_move_start = now;
                self.cursor_move_dur = Duration::from_millis(duration_ms.max(1));
                self.cursor_last_event = now;
                self.record_trail(self.cursor_pos.0, self.cursor_pos.1, now);
            }
            ActionFx::Click {
                from,
                to,
                button,
                count,
                follow_os_cursor,
            } => {
                self.cursor_active = true;
                self.follow_os_cursor = follow_os_cursor;
                let tx = to.0 as f32;
                let ty = to.1 as f32;
                self.cursor_from = (from.0 as f32, from.1 as f32);
                self.cursor_to = (tx, ty);
                self.cursor_pos = if follow_os_cursor { (tx, ty) } else { self.cursor_from };
                let dist = ((to.0 - from.0) as f32).hypot((to.1 - from.1) as f32);
                let move_ms = if follow_os_cursor || dist < 6.0 {
                    0
                } else {
                    (dist * 0.28).clamp(80.0, 220.0) as u64
                };
                self.cursor_move_start = now;
                self.cursor_move_dur = Duration::from_millis(move_ms);
                self.cursor_last_event = now;
                self.cursor_press_start = Some(now);
                if move_ms > 0 {
                    self.record_trail(from.0 as f32, from.1 as f32, now);
                }
                let color = match button.to_ascii_lowercase().as_str() {
                    "right" => (245, 158, 11),  // amber
                    "middle" => (168, 85, 247), // violet
                    _ => (34, 197, 94),         // emerald
                };
                self.ripples.push(RippleFx {
                    x: tx,
                    y: ty,
                    color,
                    count: count.max(1),
                    started: now,
                    duration: if count >= 2 { DOUBLE_CLICK_DURATION } else { CLICK_DURATION },
                });
            }
            ActionFx::Drag {
                from,
                to,
                duration_ms,
                follow_os_cursor,
            } => {
                self.cursor_active = true;
                self.follow_os_cursor = follow_os_cursor;
                self.cursor_from = (from.0 as f32, from.1 as f32);
                self.cursor_to = (to.0 as f32, to.1 as f32);
                self.cursor_pos = self.cursor_from;
                self.cursor_move_start = now;
                self.cursor_move_dur = Duration::from_millis(duration_ms.max(120));
                self.cursor_last_event = now;
                self.cursor_press_start = Some(now);
                self.drags.push(DragFx {
                    from: self.cursor_from,
                    to: self.cursor_to,
                    started: now,
                    move_dur: self.cursor_move_dur,
                    fade_dur: DRAG_FADE_DURATION,
                });
            }
            ActionFx::Scroll { at, dx, dy } => {
                self.cursor_active = true;
                self.follow_os_cursor = true;
                self.cursor_pos = (at.0 as f32, at.1 as f32);
                self.cursor_last_event = now;
                self.scrolls.push(ScrollFx {
                    x: at.0 as f32,
                    y: at.1 as f32,
                    dx,
                    dy,
                    started: now,
                });
            }
            ActionFx::Typing { text, at, masked } => {
                let display = sanitize_typing_preview(&text, masked);
                if self
                    .typing_updated
                    .map(|t| now.duration_since(t) < Duration::from_millis(900))
                    .unwrap_or(false)
                    && display.len() <= 2
                    && !masked
                {
                    self.typing_text.push_str(&display);
                    if self.typing_text.chars().count() > 56 {
                        let tail: String = self
                            .typing_text
                            .chars()
                            .rev()
                            .take(56)
                            .collect::<Vec<_>>()
                            .into_iter()
                            .rev()
                            .collect();
                        self.typing_text = tail;
                    }
                } else {
                    self.typing_text = display;
                }
                self.typing_at = at.map(|p| (p.0 as f32, p.1 as f32));
                self.typing_updated = Some(now);
            }
            ActionFx::Keycap { keys } => {
                self.keycap_text = format_keycap_label(&keys);
                self.keycap_updated = Some(now);
            }
            ActionFx::Focus { bounds, label } => {
                if bounds[2] > 0 && bounds[3] > 0 {
                    self.focus = Some(FocusFx {
                        bounds: [bounds[0] as f32, bounds[1] as f32, bounds[2] as f32, bounds[3] as f32],
                        label,
                        started: now,
                    });
                }
            }
        }
    }

    fn tick(&mut self, now: Instant, real_os_cursor: (i32, i32)) -> bool {
        self.trail.retain(|(_, _, t)| now.duration_since(*t) < Duration::from_millis(340));
        self.ripples.retain(|r| now.duration_since(r.started) < r.duration);
        self.drags
            .retain(|d| now.duration_since(d.started) < d.move_dur + d.fade_dur);
        self.scrolls.retain(|s| now.duration_since(s.started) < SCROLL_DURATION);

        if self.cursor_active {
            let idle_expired = now.duration_since(self.cursor_last_event) > CURSOR_IDLE_TTL
                && self.ripples.is_empty()
                && self.drags.is_empty()
                && self.scrolls.is_empty();
            if idle_expired {
                self.cursor_active = false;
                self.follow_os_cursor = false;
                self.cursor_press_start = None;
                self.trail.clear();
            } else if self.follow_os_cursor {
                let (rx, ry) = (real_os_cursor.0 as f32, real_os_cursor.1 as f32);
                self.cursor_pos = (rx, ry);
                self.record_trail(rx, ry, now);
            } else if self.cursor_move_dur.is_zero() {
                self.cursor_pos = self.cursor_to;
            } else {
                let t = (now.duration_since(self.cursor_move_start).as_secs_f64()
                    / self.cursor_move_dur.as_secs_f64())
                .clamp(0.0, 1.0);
                let f = min_jerk_factor(t) as f32;
                let nx = self.cursor_from.0 + (self.cursor_to.0 - self.cursor_from.0) * f;
                let ny = self.cursor_from.1 + (self.cursor_to.1 - self.cursor_from.1) * f;
                self.cursor_pos = (nx, ny);
                self.record_trail(nx, ny, now);
            }
            if self
                .cursor_press_start
                .map(|t| now.duration_since(t) > Duration::from_millis(140))
                .unwrap_or(false)
            {
                self.cursor_press_start = None;
            }
        }

        if self
            .typing_updated
            .map(|t| now.duration_since(t) >= TYPING_DURATION)
            .unwrap_or(false)
        {
            self.typing_updated = None;
            self.typing_text.clear();
            self.typing_at = None;
        }
        if self
            .keycap_updated
            .map(|t| now.duration_since(t) >= KEYCAP_DURATION)
            .unwrap_or(false)
        {
            self.keycap_updated = None;
            self.keycap_text.clear();
        }
        if self
            .focus
            .as_ref()
            .map(|f| now.duration_since(f.started) >= FOCUS_DURATION)
            .unwrap_or(false)
        {
            self.focus = None;
        }

        self.has_active()
    }

    fn has_active(&self) -> bool {
        self.cursor_active
            || !self.trail.is_empty()
            || !self.ripples.is_empty()
            || !self.drags.is_empty()
            || !self.scrolls.is_empty()
            || self.typing_updated.is_some()
            || self.keycap_updated.is_some()
            || self.focus.is_some()
    }
}

pub fn sanitize_typing_preview(text: &str, masked: bool) -> String {
    let cleaned: String = text
        .chars()
        .map(|c| if c == '\n' || c == '\r' || c == '\t' { ' ' } else { c })
        .filter(|c| !c.is_control())
        .collect();
    let trimmed = cleaned.trim();
    if trimmed.is_empty() {
        return String::new();
    }
    if masked || looks_secret(trimmed) {
        let n = trimmed.chars().count().clamp(4, 16);
        return "•".repeat(n);
    }
    let count = trimmed.chars().count();
    if count > 56 {
        let tail: String = trimmed
            .chars()
            .rev()
            .take(54)
            .collect::<Vec<_>>()
            .into_iter()
            .rev()
            .collect();
        format!("…{tail}")
    } else {
        trimmed.to_string()
    }
}

fn looks_secret(s: &str) -> bool {
    let low = s.to_ascii_lowercase();
    low.contains("sk-")
        || low.contains("ghp_")
        || low.contains("gho_")
        || low.contains("aiza")
        || low.contains("xoxb-")
        || low.contains("bearer ")
        || low.contains("password")
}

pub fn format_keycap_label(keys: &[String]) -> String {
    keys.iter()
        .map(|k| match k.trim().to_ascii_lowercase().as_str() {
            "ctrl" | "control" => "Ctrl".to_string(),
            "shift" => "Shift".to_string(),
            "alt" | "option" => "Alt".to_string(),
            "win" | "super" | "meta" | "cmd" => "Win".to_string(),
            "enter" | "return" => "Enter".to_string(),
            "esc" | "escape" => "Esc".to_string(),
            "backspace" => "Backspace".to_string(),
            "delete" | "del" => "Delete".to_string(),
            "tab" => "Tab".to_string(),
            "space" => "Space".to_string(),
            "up" => "↑".to_string(),
            "down" => "↓".to_string(),
            "left" => "←".to_string(),
            "right" => "→".to_string(),
            other => {
                let mut chs = other.chars();
                match chs.next() {
                    Some(c) => format!("{}{}", c.to_ascii_uppercase(), chs.as_str()),
                    None => String::new(),
                }
            }
        })
        .filter(|s| !s.is_empty())
        .collect::<Vec<_>>()
        .join(" + ")
}

/// Build the sleek rounded black pointer path matching the user's reference cursor icon.
/// Hotspot apex sits at `(0.0, 0.0)` inside a ~`32x34` unit box scaled by `scale`.
pub fn build_rounded_cursor_path(x: f32, y: f32, scale: f32) -> Option<Path> {
    let mut pb = PathBuilder::new();
    let p = |px: f32, py: f32| (x + px * scale, y + py * scale);

    // Top-left rounded apex (tip pointing slightly up-left, anchored at hotspot (x, y))
    let (sx, sy) = p(5.4, 2.2);
    pb.move_to(sx, sy);

    // Straight diagonal right slope to bottom-right rounded wing lobe
    let (lx1, ly1) = p(25.2, 16.2);
    pb.line_to(lx1, ly1);
    let (c1x, c1y) = p(29.8, 19.4);
    let (c2x, c2y) = p(28.0, 24.4);
    let (ex1, ey1) = p(22.4, 24.3);
    pb.cubic_to(c1x, c1y, c2x, c2y, ex1, ey1);

    // Smooth concave inner notch curving down-left into bottom-left rounded tail lobe
    let (nx1, ny1) = p(16.6, 24.2);
    let (nx2, ny2) = p(13.6, 25.0);
    let (ex2, ey2) = p(10.6, 28.8);
    pb.cubic_to(nx1, ny1, nx2, ny2, ex2, ey2);

    let (tx1, ty1) = p(7.4, 33.0);
    let (tx2, ty2) = p(2.4, 31.8);
    let (ex3, ey3) = p(2.0, 26.2);
    pb.cubic_to(tx1, ty1, tx2, ty2, ex3, ey3);

    // Almost-vertical gently tilted left edge back up to rounded top-left apex
    let (lx2, ly2) = p(0.5, 5.2);
    pb.line_to(lx2, ly2);
    let (ax1, ay1) = p(0.1, 0.4);
    let (ax2, ay2) = p(3.0, -0.3);
    pb.cubic_to(ax1, ay1, ax2, ay2, sx, sy);

    pb.close();
    pb.finish()
}

fn build_rounded_rect_path(x: f32, y: f32, w: f32, h: f32, radius: f32) -> Option<Path> {
    let r = radius.max(0.0).min(w * 0.5).min(h * 0.5);
    let k = r * 0.5522848;
    let mut pb = PathBuilder::new();
    pb.move_to(x + r, y);
    pb.line_to(x + w - r, y);
    pb.cubic_to(x + w - r + k, y, x + w, y + r - k, x + w, y + r);
    pb.line_to(x + w, y + h - r);
    pb.cubic_to(x + w, y + h - r + k, x + w - r + k, y + h, x + w - r, y + h);
    pb.line_to(x + r, y + h);
    pb.cubic_to(x + r - k, y + h, x, y + h - r + k, x, y + h - r);
    pb.line_to(x, y + r);
    pb.cubic_to(x, y + r - k, x + r - k, y, x + r, y);
    pb.close();
    pb.finish()
}

fn draw_rounded_cursor(pixmap: &mut Pixmap, cx: f32, cy: f32, pressed: bool) {
    let scale = if pressed { 0.94 } else { 1.08 };
    // Soft shadow for depth on light pages
    if let Some(shadow_path) = build_rounded_cursor_path(cx + 1.5, cy + 2.5, scale) {
        let mut sp = Paint::default();
        sp.set_color_rgba8(0, 0, 0, 72);
        sp.anti_alias = true;
        pixmap.fill_path(&shadow_path, &sp, FillRule::Winding, Transform::identity(), None);
    }
    if let Some(path) = build_rounded_cursor_path(cx, cy, scale) {
        // Crisp light outer halo so solid black cursor stays high-contrast on dark UI (VS Code, Calc, terminals)
        let mut halo = Paint::default();
        halo.set_color_rgba8(255, 255, 255, 232);
        halo.anti_alias = true;
        let halo_stroke = Stroke {
            width: 3.2,
            line_cap: LineCap::Round,
            line_join: LineJoin::Round,
            ..Default::default()
        };
        pixmap.stroke_path(&path, &halo, &halo_stroke, Transform::identity(), None);

        // Exact deep black fill matching uploaded cursor icon
        let mut fill = Paint::default();
        fill.set_color_rgba8(8, 8, 12, 255);
        fill.anti_alias = true;
        pixmap.fill_path(&path, &fill, FillRule::Winding, Transform::identity(), None);
    }
}

fn draw_pill_text(
    pixmap: &mut Pixmap,
    x: f32,
    y: f32,
    text: &str,
    accent: (u8, u8, u8),
    font_size: f32,
    font_sys: &mut FontSystem,
    swash: &mut SwashCache,
) {
    let trimmed = text.trim();
    if trimmed.is_empty() {
        return;
    }
    let w = pixmap.width();
    let h = pixmap.height();
    let mut buffer = Buffer::new(font_sys, Metrics::new(font_size, font_size * 1.3));
    let max_w = (w as f32 - 32.0).max(64.0);
    buffer.set_size(font_sys, Some(max_w), Some(font_size * 2.0));
    buffer.set_text(
        font_sys,
        trimmed,
        Attrs::new().family(Family::SansSerif),
        Shaping::Advanced,
    );
    buffer.shape_until_scroll(font_sys, false);

    let measured_w = buffer
        .layout_runs()
        .fold(0.0_f32, |acc, run| acc.max(run.line_w));
    let est_w = (measured_w + 24.0).clamp(44.0, (w as f32 - 16.0).max(44.0));
    let pill_h = (font_size + 14.0).max(28.0);
    let px = x.clamp(8.0, (w as f32 - est_w - 8.0).max(8.0));
    let py = y.clamp(8.0, (h as f32 - pill_h - 8.0).max(8.0));

    if let Some(rp) = build_rounded_rect_path(px, py, est_w, pill_h, 10.0) {
        let mut bg = Paint::default();
        bg.set_color_rgba8(14, 18, 28, 228);
        bg.anti_alias = true;
        pixmap.fill_path(&rp, &bg, FillRule::Winding, Transform::identity(), None);

        let mut border = Paint::default();
        border.set_color_rgba8(accent.0, accent.1, accent.2, 210);
        border.anti_alias = true;
        let stroke = Stroke {
            width: 1.6,
            ..Default::default()
        };
        pixmap.stroke_path(&rp, &border, &stroke, Transform::identity(), None);
    }

    let txt_col = CtColor::rgba(255, 255, 255, 255);
    buffer.draw(font_sys, swash, txt_col, |gx, gy, _gw, _gh, color| {
        let tx = px as i32 + gx + 12;
        let ty = py as i32 + gy + 5;
        if tx >= 0 && ty >= 0 && (tx as u32) < w && (ty as u32) < h && color.a() > 0 {
            let idx = (ty as usize * w as usize + tx as usize) * 4;
            let data = pixmap.data_mut();
            let ca = color.a() as f32 / 255.0;
            let inv = 1.0 - ca;
            data[idx] = ((color.r() as f32 * ca) + (data[idx] as f32 * inv)).min(255.0) as u8;
            data[idx + 1] = ((color.g() as f32 * ca) + (data[idx + 1] as f32 * inv)).min(255.0) as u8;
            data[idx + 2] = ((color.b() as f32 * ca) + (data[idx + 2] as f32 * inv)).min(255.0) as u8;
            data[idx + 3] = (color.a() as f32 + data[idx + 3] as f32 * inv).min(255.0) as u8;
        }
    });
}

fn draw_scroll_chevron(pixmap: &mut Pixmap, x: f32, y: f32, dx: i32, dy: i32, progress: f32) {
    let alpha = ((1.0 - progress) * 235.0).max(0.0) as u8;
    let dir_y = if dy > 0 { -1.0 } else if dy < 0 { 1.0 } else { 0.0 };
    let dir_x = if dx > 0 { -1.0 } else if dx < 0 { 1.0 } else { 0.0 };
    let mut paint = Paint::default();
    paint.set_color_rgba8(0, 240, 255, alpha);
    paint.anti_alias = true;
    let stroke = Stroke {
        width: 3.0,
        line_cap: LineCap::Round,
        line_join: LineJoin::Round,
        ..Default::default()
    };
    for k in 0..3 {
        let wave = (progress * 1.4 - k as f32 * 0.18).clamp(0.0, 1.0);
        let shift = wave * 28.0;
        let ox = x + 36.0 + dir_x * shift;
        let oy = y + 6.0 + dir_y * shift;
        let mut pb = PathBuilder::new();
        if dir_y != 0.0 {
            pb.move_to(ox - 8.0, oy - dir_y * 6.0);
            pb.line_to(ox, oy + dir_y * 4.0);
            pb.line_to(ox + 8.0, oy - dir_y * 6.0);
        } else {
            pb.move_to(ox - dir_x * 6.0, oy - 8.0);
            pb.line_to(ox + dir_x * 4.0, oy);
            pb.line_to(ox - dir_x * 6.0, oy + 8.0);
        }
        if let Some(path) = pb.finish() {
            pixmap.stroke_path(&path, &paint, &stroke, Transform::identity(), None);
        }
    }
}

unsafe extern "system" fn overlay_wndproc(hwnd: HWND, msg: u32, wp: WPARAM, lp: LPARAM) -> LRESULT {
    if msg == WM_NCHITTEST {
        return LRESULT(HTTRANSPARENT as isize);
    }
    unsafe { DefWindowProcW(hwnd, msg, wp, lp) }
}

fn parse_rgba(raw: &str) -> (u8, u8, u8, u8) {
    let s = raw.trim().trim_start_matches('#');
    if s.len() >= 6
        && let (Ok(r), Ok(g), Ok(b)) = (
            u8::from_str_radix(&s[0..2], 16),
            u8::from_str_radix(&s[2..4], 16),
            u8::from_str_radix(&s[4..6], 16),
        )
    {
        return (r, g, b, 235);
    }
    (0, 212, 255, 235)
}

fn render_static_shapes(
    pixmap: &mut Pixmap,
    vx: i32,
    vy: i32,
    shapes: &[OverlayShape],
    font_sys: &mut FontSystem,
    swash: &mut SwashCache,
) {
    for sh in shapes {
        let (r, g, b, a) = parse_rgba(&sh.color);
        let mut stroke_paint = Paint::default();
        stroke_paint.set_color_rgba8(r, g, b, a);
        stroke_paint.anti_alias = true;
        let stroke = Stroke {
            width: sh.stroke_width.max(1.5),
            line_cap: LineCap::Round,
            line_join: LineJoin::Round,
            ..Default::default()
        };

        let mut text_anchor: Option<(f32, f32)> = None;

        if sh.kind == "cursor"
            && let Some(pt) = sh.point
        {
            draw_rounded_cursor(pixmap, (pt[0] - vx as f64) as f32, (pt[1] - vy as f64) as f32, false);
            text_anchor = Some(((pt[0] - vx as f64) as f32 + 28.0, (pt[1] - vy as f64) as f32 + 8.0));
        } else if sh.kind == "ripple"
            && let Some(pt) = sh.point
        {
            let cx = (pt[0] - vx as f64) as f32;
            let cy = (pt[1] - vy as f64) as f32;
            let rad = sh.radius.unwrap_or(28.0).max(8.0);
            if let Some(p) = PathBuilder::from_circle(cx, cy, rad) {
                let mut fill = Paint::default();
                fill.set_color_rgba8(r, g, b, 48);
                pixmap.fill_path(&p, &fill, FillRule::Winding, Transform::identity(), None);
                pixmap.stroke_path(&p, &stroke_paint, &stroke, Transform::identity(), None);
            }
            text_anchor = Some((cx + rad + 8.0, cy - 12.0));
        } else if sh.kind == "scroll"
            && let Some(pt) = sh.point
        {
            draw_scroll_chevron(pixmap, (pt[0] - vx as f64) as f32, (pt[1] - vy as f64) as f32, 0, -3, 0.25);
        } else if (sh.kind == "typing" || sh.kind == "keycap")
            && !sh.text.trim().is_empty()
        {
            let (tx, ty) = sh
                .point
                .map(|pt| ((pt[0] - vx as f64) as f32, (pt[1] - vy as f64) as f32))
                .unwrap_or((pixmap.width() as f32 * 0.5 - 120.0, pixmap.height() as f32 - 96.0));
            draw_pill_text(pixmap, tx, ty, sh.text.trim(), (r, g, b), 16.0, font_sys, swash);
            continue;
        } else if sh.kind == "box"
            && let Some(rc) = sh.rect
            && let Some(rect) = tiny_skia::Rect::from_xywh(
                (rc[0] - vx as f64) as f32,
                (rc[1] - vy as f64) as f32,
                rc[2].max(4.0) as f32,
                rc[3].max(4.0) as f32,
            )
        {
            let mut fill_paint = Paint::default();
            fill_paint.set_color_rgba8(r, g, b, 34);
            pixmap.fill_rect(rect, &fill_paint, Transform::identity(), None);
            let mut pb = PathBuilder::new();
            pb.push_rect(rect);
            if let Some(path) = pb.finish() {
                pixmap.stroke_path(&path, &stroke_paint, &stroke, Transform::identity(), None);
            }
            text_anchor = Some((rect.x(), (rect.y() - 32.0).max(4.0)));
        } else if (sh.kind == "circle" || sh.kind == "step")
            && let Some(pt) = sh.point
        {
            let cx = (pt[0] - vx as f64) as f32;
            let cy = (pt[1] - vy as f64) as f32;
            let rad = sh.radius.unwrap_or_else(|| sh.rect.map(|rc| rc[2] as f32 / 2.0).unwrap_or(20.0)).max(6.0);
            if let Some(path) = PathBuilder::from_circle(cx, cy, rad) {
                if sh.kind == "step" {
                    let mut bg = Paint::default();
                    bg.set_color_rgba8(14, 18, 28, 230);
                    pixmap.fill_path(&path, &bg, FillRule::Winding, Transform::identity(), None);
                }
                pixmap.stroke_path(&path, &stroke_paint, &stroke, Transform::identity(), None);
            }
            text_anchor = Some((cx + rad + 6.0, cy - 12.0));
        } else if (sh.kind == "arrow" || sh.kind == "drag")
            && let (Some(p1), Some(p2)) = (sh.point, sh.to_point)
        {
            let mut pb = PathBuilder::new();
            pb.move_to((p1[0] - vx as f64) as f32, (p1[1] - vy as f64) as f32);
            pb.line_to((p2[0] - vx as f64) as f32, (p2[1] - vy as f64) as f32);
            if let Some(path) = pb.finish() {
                pixmap.stroke_path(&path, &stroke_paint, &stroke, Transform::identity(), None);
            }
            text_anchor = Some(((p1[0] - vx as f64) as f32, (p1[1] - vy as f64) as f32 - 30.0));
        } else if let Some(pt) = sh.point {
            text_anchor = Some(((pt[0] - vx as f64) as f32, (pt[1] - vy as f64) as f32));
        }

        if !sh.text.trim().is_empty()
            && let Some((tx, ty)) = text_anchor
        {
            draw_pill_text(pixmap, tx, ty, sh.text.trim(), (r, g, b), 15.0, font_sys, swash);
        }
    }
}

fn render_fx_layer(
    pixmap: &mut Pixmap,
    vx: i32,
    vy: i32,
    fx: &FxState,
    now: Instant,
    font_sys: &mut FontSystem,
    swash: &mut SwashCache,
) {
    let w = pixmap.width() as f32;
    let h = pixmap.height() as f32;

    // 1. Focus glow box
    if let Some(f) = &fx.focus {
        let p = (now.duration_since(f.started).as_secs_f32() / FOCUS_DURATION.as_secs_f32()).clamp(0.0, 1.0);
        let alpha = ((1.0 - p) * 210.0) as u8;
        if let Some(rp) = build_rounded_rect_path(
            f.bounds[0] - vx as f32,
            f.bounds[1] - vy as f32,
            f.bounds[2].max(8.0),
            f.bounds[3].max(8.0),
            8.0,
        ) {
            let mut fill = Paint::default();
            fill.set_color_rgba8(0, 240, 255, alpha / 8);
            pixmap.fill_path(&rp, &fill, FillRule::Winding, Transform::identity(), None);
            let mut stroke_p = Paint::default();
            stroke_p.set_color_rgba8(0, 240, 255, alpha);
            stroke_p.anti_alias = true;
            pixmap.stroke_path(
                &rp,
                &stroke_p,
                &Stroke { width: 2.5, ..Default::default() },
                Transform::identity(),
                None,
            );
        }
        if !f.label.is_empty() && p < 0.8 {
            draw_pill_text(
                pixmap,
                f.bounds[0] - vx as f32,
                (f.bounds[1] - vy as f32 - 34.0).max(8.0),
                &f.label,
                (0, 240, 255),
                14.0,
                font_sys,
                swash,
            );
        }
    }

    // 2. Drag paths
    for d in &fx.drags {
        let total = (d.move_dur + d.fade_dur).as_secs_f32().max(0.1);
        let elapsed = now.duration_since(d.started).as_secs_f32();
        let alpha = if elapsed <= d.move_dur.as_secs_f32() {
            230u8
        } else {
            let fp = ((elapsed - d.move_dur.as_secs_f32()) / d.fade_dur.as_secs_f32()).clamp(0.0, 1.0);
            ((1.0 - fp) * 230.0) as u8
        };
        let mut pb = PathBuilder::new();
        pb.move_to(d.from.0 - vx as f32, d.from.1 - vy as f32);
        pb.line_to(d.to.0 - vx as f32, d.to.1 - vy as f32);
        if let Some(path) = pb.finish() {
            let mut p = Paint::default();
            p.set_color_rgba8(0, 240, 255, alpha);
            p.anti_alias = true;
            pixmap.stroke_path(
                &path,
                &p,
                &Stroke {
                    width: 3.5,
                    line_cap: LineCap::Round,
                    ..Default::default()
                },
                Transform::identity(),
                None,
            );
        }
        if let Some(dot) = PathBuilder::from_circle(d.from.0 - vx as f32, d.from.1 - vy as f32, 6.0) {
            let mut p = Paint::default();
            p.set_color_rgba8(0, 240, 255, alpha);
            pixmap.fill_path(&dot, &p, FillRule::Winding, Transform::identity(), None);
        }
        let _ = total;
    }

    // 3. Motion trail polyline
    if fx.trail.len() >= 2 {
        let mut prev: Option<(f32, f32)> = None;
        for (tx, ty, ts) in &fx.trail {
            let age = now.duration_since(*ts).as_secs_f32() / 0.34;
            let alpha = ((1.0 - age.clamp(0.0, 1.0)) * 120.0) as u8;
            let cur = (*tx - vx as f32, *ty - vy as f32);
            if let Some(p0) = prev
                && alpha > 4
            {
                let mut pb = PathBuilder::new();
                pb.move_to(p0.0, p0.1);
                pb.line_to(cur.0, cur.1);
                if let Some(path) = pb.finish() {
                    let mut p = Paint::default();
                    p.set_color_rgba8(0, 240, 255, alpha);
                    p.anti_alias = true;
                    pixmap.stroke_path(
                        &path,
                        &p,
                        &Stroke {
                            width: 2.5,
                            line_cap: LineCap::Round,
                            ..Default::default()
                        },
                        Transform::identity(),
                        None,
                    );
                }
            }
            prev = Some(cur);
        }
    }

    // 4. Click / double-click ripples
    for r in &fx.ripples {
        let p = (now.duration_since(r.started).as_secs_f32() / r.duration.as_secs_f32()).clamp(0.0, 1.0);
        let cx = r.x - vx as f32;
        let cy = r.y - vy as f32;
        for ring in 0..r.count.min(2) {
            let delay = ring as f32 * 0.22;
            let rp = ((p - delay) / (1.0 - delay).max(0.1)).clamp(0.0, 1.0);
            if rp <= 0.0 || rp >= 1.0 {
                continue;
            }
            let rad = 10.0 + rp * 34.0;
            let alpha = ((1.0 - rp) * 235.0) as u8;
            if let Some(circle) = PathBuilder::from_circle(cx, cy, rad) {
                let mut fill = Paint::default();
                fill.set_color_rgba8(r.color.0, r.color.1, r.color.2, (alpha as f32 * 0.22) as u8);
                pixmap.fill_path(&circle, &fill, FillRule::Winding, Transform::identity(), None);
                let mut sp = Paint::default();
                sp.set_color_rgba8(r.color.0, r.color.1, r.color.2, alpha);
                sp.anti_alias = true;
                pixmap.stroke_path(
                    &circle,
                    &sp,
                    &Stroke { width: 3.0 * (1.0 - rp * 0.4), ..Default::default() },
                    Transform::identity(),
                    None,
                );
            }
        }
        if r.count >= 2 && p < 0.85 {
            draw_pill_text(pixmap, cx + 24.0, cy - 28.0, "×2", r.color, 13.0, font_sys, swash);
        }
    }

    // 5. Scroll chevron waves
    for s in &fx.scrolls {
        let p = (now.duration_since(s.started).as_secs_f32() / SCROLL_DURATION.as_secs_f32()).clamp(0.0, 1.0);
        draw_scroll_chevron(pixmap, s.x - vx as f32, s.y - vy as f32, s.dx, s.dy, p);
    }

    // 6. Live rounded black cursor pointer (synced 1:1 with real OS cursor device!)
    if fx.cursor_active {
        draw_rounded_cursor(
            pixmap,
            fx.cursor_pos.0 - vx as f32,
            fx.cursor_pos.1 - vy as f32,
            fx.cursor_press_start.is_some(),
        );
    }

    // 7. Live typing HUD pill (with blinking caret)
    if let Some(ts) = fx.typing_updated
        && !fx.typing_text.is_empty()
    {
        let blink = if (now.duration_since(ts).as_millis() / 380) % 2 == 0 { "│" } else { " " };
        let label = format!("Typing: {}{}", fx.typing_text, blink);
        let (tx, ty) = fx
            .typing_at
            .map(|(ax, ay)| (ax - vx as f32, (ay - vy as f32 + 34.0).min(h - 90.0)))
            .unwrap_or((w * 0.5 - 150.0, h - 108.0));
        draw_pill_text(pixmap, tx, ty, &label, (56, 189, 248), 16.0, font_sys, swash);
    }

    // 8. Keycap / hotkey chip pill
    if fx.keycap_updated.is_some() && !fx.keycap_text.is_empty() {
        draw_pill_text(
            pixmap,
            w * 0.5 - 70.0,
            h - 154.0,
            &fx.keycap_text,
            (251, 191, 36),
            16.0,
            font_sys,
            swash,
        );
    }
}

fn render_overlay_pixmap(
    vx: i32,
    vy: i32,
    w: u32,
    h: u32,
    shapes: &[OverlayShape],
    fx: Option<&FxState>,
    now: Instant,
    font_sys: &mut FontSystem,
    swash: &mut SwashCache,
) -> Option<Pixmap> {
    let mut pixmap = Pixmap::new(w.max(1), h.max(1))?;
    render_static_shapes(&mut pixmap, vx, vy, shapes, font_sys, swash);
    if let Some(state) = fx {
        render_fx_layer(&mut pixmap, vx, vy, state, now, font_sys, swash);
    }
    Some(pixmap)
}

unsafe fn push_pixmap_to_hwnd(hwnd: HWND, vx: i32, vy: i32, pixmap: &Pixmap) {
    let w = pixmap.width() as i32;
    let h = pixmap.height() as i32;
    unsafe {
        let hdc_screen = GetDC(None);
        let hdc_mem = CreateCompatibleDC(Some(hdc_screen));
        let bi = BITMAPINFO {
            bmiHeader: BITMAPINFOHEADER {
                biSize: size_of::<BITMAPINFOHEADER>() as u32,
                biWidth: w,
                biHeight: -h,
                biPlanes: 1,
                biBitCount: 32,
                biCompression: BI_RGB.0,
                ..Default::default()
            },
            ..Default::default()
        };
        let mut bits: *mut c_void = std::ptr::null_mut();
        if let Ok(hbmp) = CreateDIBSection(Some(hdc_mem), &bi, DIB_RGB_COLORS, &mut bits, None, 0)
            && !bits.is_null()
        {
            let old = SelectObject(hdc_mem, hbmp.into());
            let src = pixmap.data();
            let dst = std::slice::from_raw_parts_mut(bits as *mut u8, (w as usize) * (h as usize) * 4);
            // tiny-skia is premultiplied RGBA; GDI UpdateLayeredWindow expects premultiplied BGRA!
            for (d, s) in dst.chunks_exact_mut(4).zip(src.chunks_exact(4)) {
                d[0] = s[2];
                d[1] = s[1];
                d[2] = s[0];
                d[3] = s[3];
            }
            let pt_dst = POINT { x: vx, y: vy };
            let sz = SIZE { cx: w, cy: h };
            let pt_src = POINT { x: 0, y: 0 };
            let blend = BLENDFUNCTION {
                BlendOp: AC_SRC_OVER as u8,
                BlendFlags: 0,
                SourceConstantAlpha: 255,
                AlphaFormat: AC_SRC_ALPHA as u8,
            };
            let _ = UpdateLayeredWindow(
                hwnd,
                Some(hdc_screen),
                Some(&pt_dst),
                Some(&sz),
                Some(hdc_mem),
                Some(&pt_src),
                COLORREF(0),
                Some(&blend),
                ULW_ALPHA,
            );
            SelectObject(hdc_mem, old);
            let _ = DeleteObject(hbmp.into());
        }
        let _ = DeleteDC(hdc_mem);
        ReleaseDC(None, hdc_screen);
    }
}

impl OverlayManager {
    pub fn start() -> Self {
        let (tx, rx) = mpsc::channel::<OverlayMsg>();
        let (hwnd_tx, hwnd_rx) = mpsc::channel::<isize>();

        let _ = std::thread::Builder::new()
            .name("jinni-guide-overlay".into())
            .spawn(move || unsafe {
                let _dpi = DpiGuard::per_monitor_v2();
                let inst = GetModuleHandleW(None).ok();
                let cls = w!("JinniGuideOverlayLayer");
                let wc = WNDCLASSW {
                    lpfnWndProc: Some(overlay_wndproc),
                    hInstance: inst.map(Into::into).unwrap_or_default(),
                    lpszClassName: cls,
                    hCursor: LoadCursorW(None, IDC_ARROW).unwrap_or_default(),
                    ..Default::default()
                };
                RegisterClassW(&wc);
                let hwnd = CreateWindowExW(
                    WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,
                    cls,
                    w!("Jinni Guide"),
                    WS_POPUP,
                    0,
                    0,
                    1,
                    1,
                    None,
                    None,
                    inst.map(Into::into),
                    None,
                )
                .unwrap_or(HWND(std::ptr::null_mut()));

                if !hwnd.0.is_null() {
                    let _ = SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE);
                    let _ = ShowWindow(hwnd, SW_HIDE);
                }
                let _ = hwnd_tx.send(hwnd.0 as isize);
                if hwnd.0.is_null() {
                    return;
                }

                let mut font_sys = FontSystem::new();
                let mut swash = SwashCache::new();
                let mut static_shapes: Vec<OverlayShape> = Vec::new();
                let mut fx_state = FxState::new();
                let mut visible = false;
                let mut msg = MSG::default();

                loop {
                    // Block at 0% CPU when completely idle; tick at ~60 fps while animations are active.
                    if !fx_state.has_active() {
                        if GetMessageW(&mut msg, None, 0, 0).0 <= 0 {
                            break;
                        }
                        if msg.message != WM_APPLY_SHAPES && msg.message != WM_CLEAR_SHAPES && msg.message != WM_ACTION_FX {
                            let _ = TranslateMessage(&msg);
                            DispatchMessageW(&msg);
                        }
                    } else {
                        while PeekMessageW(&mut msg, None, 0, 0, PM_REMOVE).as_bool() {
                            if msg.message != WM_APPLY_SHAPES && msg.message != WM_CLEAR_SHAPES && msg.message != WM_ACTION_FX {
                                let _ = TranslateMessage(&msg);
                                DispatchMessageW(&msg);
                            }
                        }
                    }

                    let mut dirty = false;
                    let now = Instant::now();
                    while let Ok(cmd) = rx.try_recv() {
                        match cmd {
                            OverlayMsg::Clear => {
                                static_shapes.clear();
                                fx_state.clear();
                                dirty = true;
                            }
                            OverlayMsg::Draw(shapes) => {
                                static_shapes = shapes;
                                dirty = true;
                            }
                            OverlayMsg::Fx(fx) => {
                                fx_state.apply(fx, now);
                                dirty = true;
                            }
                        }
                    }

                    let active_fx = if fx_state.has_active() {
                        dirty = true;
                        fx_state.tick(now, cursor_pixels())
                    } else {
                        false
                    };

                    if !static_shapes.is_empty() || active_fx {
                        if dirty {
                            let [vx, vy, vw, vh] = virtual_bounds();
                            let cw = (vw as u32).clamp(1, 3840);
                            let ch = (vh as u32).clamp(1, 2160);
                            if let Some(pix) = render_overlay_pixmap(
                                vx,
                                vy,
                                cw,
                                ch,
                                &static_shapes,
                                if active_fx { Some(&fx_state) } else { None },
                                now,
                                &mut font_sys,
                                &mut swash,
                            ) {
                                let _ = SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE);
                                push_pixmap_to_hwnd(hwnd, vx, vy, &pix);
                                if !visible {
                                    let _ = ShowWindow(hwnd, SW_SHOWNOACTIVATE);
                                    visible = true;
                                }
                            }
                        }
                        if active_fx {
                            std::thread::sleep(FRAME_INTERVAL);
                        }
                    } else if visible {
                        let _ = ShowWindow(hwnd, SW_HIDE);
                        visible = false;
                    }
                }
            });

        let hwnd_val = hwnd_rx.recv_timeout(Duration::from_secs(2)).unwrap_or(0);
        Self { tx, hwnd_val }
    }

    pub fn draw(&self, shapes: Vec<OverlayShape>) {
        let _ = self.tx.send(OverlayMsg::Draw(shapes));
        if self.hwnd_val != 0 {
            unsafe {
                let _ = PostMessageW(Some(HWND(self.hwnd_val as *mut c_void)), WM_APPLY_SHAPES, WPARAM(0), LPARAM(0));
            }
        }
    }

    pub fn clear(&self) {
        let _ = self.tx.send(OverlayMsg::Clear);
        if self.hwnd_val != 0 {
            unsafe {
                let _ = PostMessageW(Some(HWND(self.hwnd_val as *mut c_void)), WM_CLEAR_SHAPES, WPARAM(0), LPARAM(0));
            }
        }
    }

    pub fn emit_fx(&self, fx: ActionFx) {
        if std::env::var_os("JINNI_DISABLE_VIZ").is_some() {
            return;
        }
        let _ = self.tx.send(OverlayMsg::Fx(fx));
        if self.hwnd_val != 0 {
            unsafe {
                let _ = PostMessageW(Some(HWND(self.hwnd_val as *mut c_void)), WM_ACTION_FX, WPARAM(0), LPARAM(0));
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rounded_cursor_draws_opaque_black_center_and_white_halo() {
        let mut pix = Pixmap::new(120, 120).unwrap();
        draw_rounded_cursor(&mut pix, 20.0, 20.0, false);
        // Interior body around offset (10, 14) must be solid deep black (alpha=255, rgb<30)
        let p = pix.pixel(30, 34).unwrap();
        assert_eq!(p.alpha(), 255);
        assert!(p.red() < 25 && p.green() < 25 && p.blue() < 25);
        // Far corner remains fully transparent
        assert_eq!(pix.pixel(110, 110).unwrap().alpha(), 0);
    }

    #[test]
    fn typing_preview_masks_secrets_and_formats_keycaps() {
        assert!(sanitize_typing_preview("sk-abc123456789", false).starts_with('•'));
        assert!(sanitize_typing_preview("hello", true).starts_with('•'));
        assert_eq!(sanitize_typing_preview("2 + 3", false), "2 + 3");
        assert_eq!(
            format_keycap_label(&["ctrl".into(), "shift".into(), "p".into()]),
            "Ctrl + Shift + P"
        );
    }

    #[test]
    fn fx_state_expires_cleanly_to_idle() {
        let t0 = Instant::now();
        let mut st = FxState::new();
        st.apply(
            ActionFx::Click {
                from: (0, 0),
                to: (100, 100),
                button: "left".into(),
                count: 1,
                follow_os_cursor: false,
            },
            t0,
        );
        assert!(st.tick(t0 + Duration::from_millis(50), (0, 0)));
        assert!(!st.tick(t0 + Duration::from_secs(2), (0, 0)));
    }

    #[test]
    fn preview_visuals_to_png_if_requested() {
        let Ok(out_path) = std::env::var("JINNI_VIZ_PREVIEW_PATH") else {
            return;
        };
        let mut pix = Pixmap::new(900, 420).unwrap();
        // Left half light (Chrome/Google), right half dark (VS Code/Calculator)
        let mut light = Paint::default();
        light.set_color_rgba8(245, 246, 248, 255);
        pix.fill_rect(tiny_skia::Rect::from_xywh(0.0, 0.0, 450.0, 420.0).unwrap(), &light, Transform::identity(), None);
        let mut dark = Paint::default();
        dark.set_color_rgba8(24, 24, 28, 255);
        pix.fill_rect(tiny_skia::Rect::from_xywh(450.0, 0.0, 450.0, 420.0).unwrap(), &dark, Transform::identity(), None);

        let mut font_sys = FontSystem::new();
        let mut swash = SwashCache::new();
        let now = Instant::now();
        let mut st = FxState::new();
        st.apply(
            ActionFx::Drag { from: (90, 260), to: (260, 120), duration_ms: 240, follow_os_cursor: false },
            now - Duration::from_millis(180),
        );
        st.apply(
            ActionFx::Click { from: (180, 150), to: (260, 120), button: "left".into(), count: 2, follow_os_cursor: false },
            now - Duration::from_millis(120),
        );
        st.apply(
            ActionFx::Scroll { at: (640, 140), dx: 0, dy: -3 },
            now - Duration::from_millis(120),
        );
        st.apply(
            ActionFx::Focus { bounds: [560, 70, 240, 140], label: "Calculator".into() },
            now - Duration::from_millis(100),
        );
        st.apply(
            ActionFx::Typing { text: "life is beautiful".into(), at: Some((540, 250)), masked: false },
            now - Duration::from_millis(80),
        );
        st.apply(
            ActionFx::Keycap { keys: vec!["ctrl".into(), "shift".into(), "p".into()] },
            now - Duration::from_millis(80),
        );
        let _ = st.tick(now, (640, 140));
        render_fx_layer(&mut pix, 0, 0, &st, now, &mut font_sys, &mut swash);
        // Draw two standalone rounded black cursors cleanly on top (light vs dark background)
        draw_rounded_cursor(&mut pix, 110.0, 70.0, false);
        draw_rounded_cursor(&mut pix, 590.0, 110.0, false);
        pix.save_png(out_path).unwrap();
    }
}
