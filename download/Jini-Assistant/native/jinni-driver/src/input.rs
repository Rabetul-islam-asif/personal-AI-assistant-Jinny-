//! Unified SendInput (Drive Mode) and HWND-checked PostMessageW (Background Mode) dispatch.

use std::collections::HashSet;
use std::time::{Duration, Instant};

use serde_json::Value;
use windows::Win32::Foundation::{HWND, LPARAM, POINT, WPARAM};
use windows::Win32::Graphics::Gdi::ScreenToClient;
use windows::Win32::UI::Input::KeyboardAndMouse::{
    GetAsyncKeyState, GetKeyboardLayout, INPUT, INPUT_0, INPUT_KEYBOARD, INPUT_MOUSE, KEYBD_EVENT_FLAGS, KEYBDINPUT,
    KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, MAPVK_VK_TO_VSC, MOUSE_EVENT_FLAGS,
    MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_HWHEEL, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, MOUSEEVENTF_MIDDLEDOWN,
    MOUSEEVENTF_MIDDLEUP, MOUSEEVENTF_MOVE, MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP, MOUSEEVENTF_VIRTUALDESK,
    MOUSEEVENTF_WHEEL, MOUSEINPUT, MapVirtualKeyW, SendInput, VIRTUAL_KEY, VkKeyScanExW,
};
use windows::Win32::UI::WindowsAndMessaging::{
    GetCursorPos, GetPhysicalCursorPos, GetSystemMetrics, PostMessageW, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN,
    SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, WM_CHAR, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_MBUTTONDOWN, WM_MBUTTONUP,
    WM_MOUSEHWHEEL, WM_MOUSEMOVE, WM_MOUSEWHEEL, WM_RBUTTONDOWN, WM_RBUTTONUP, WindowFromPoint,
};

use crate::{hooks, probe};
use crate::winlist::TargetBinding;

/// Marker placed in dwExtraInfo so our WH_KEYBOARD_LL / WH_MOUSE_LL hooks ignore Jinni's own synthetic input.
pub const EVENT_TAG: usize = 0x4A49_4E49;
/// Inter-character gap preventing Win11 Notepad / UWP apps from dropping VK_PACKET keystrokes.
pub const TEXT_CHAR_GAP: Duration = Duration::from_millis(15);
/// In-Rust trajectory frame step (~125 Hz) and hover settle before mouse press.
pub const MOTION_TICK: Duration = Duration::from_millis(8);
pub const DEFAULT_HOVER_SETTLE_MS: u64 = 12;

#[derive(Default)]
pub struct WinInput {
    held_vks: HashSet<u16>,
    held_buttons: HashSet<u8>, // 1=left, 2=right, 3=middle
    drag_origin: Option<(i32, i32)>,
}

impl Drop for WinInput {
    fn drop(&mut self) {
        self.release_all();
    }
}

pub fn virtual_bounds() -> [i32; 4] {
    let _dpi = probe::DpiGuard::per_monitor_v2();
    unsafe {
        let vx = GetSystemMetrics(SM_XVIRTUALSCREEN);
        let vy = GetSystemMetrics(SM_YVIRTUALSCREEN);
        let vw = GetSystemMetrics(SM_CXVIRTUALSCREEN).max(1);
        let vh = GetSystemMetrics(SM_CYVIRTUALSCREEN).max(1);
        [vx, vy, vw, vh]
    }
}

/// Pixel-center quantization onto Windows virtual desktop [0..=65535].
pub fn pixel_to_abs(px: f64, origin: i32, extent: i32) -> i32 {
    let ext = extent.max(1) as f64;
    let rel = px - (origin as f64);
    let norm = ((2.0 * rel + 1.0) * 65535.0) / (2.0 * ext);
    (norm.round() as i32).clamp(0, 65535)
}

pub fn norm_to_pixel(nx: f64, ny: f64) -> (i32, i32) {
    let [vx, vy, vw, vh] = virtual_bounds();
    let x = vx + (nx.clamp(0.0, 1.0) * ((vw - 1).max(0) as f64)).round() as i32;
    let y = vy + (ny.clamp(0.0, 1.0) * ((vh - 1).max(0) as f64)).round() as i32;
    (x, y)
}

/// Read the physical hardware cursor position in virtual desktop pixel coordinates.
pub fn cursor_pixels() -> (i32, i32) {
    let _dpi = probe::DpiGuard::per_monitor_v2();
    let mut pt = POINT::default();
    let ok = unsafe { GetPhysicalCursorPos(&mut pt).is_ok() || GetCursorPos(&mut pt).is_ok() };
    if ok {
        (pt.x, pt.y)
    } else {
        let [vx, vy, vw, vh] = virtual_bounds();
        (vx + vw / 2, vy + vh / 2)
    }
}

/// Clamp virtual desktop pixels inside active multi-monitor bounds.
pub fn clamp_pixel_to_bounds(px: i32, py: i32, bounds: [i32; 4]) -> (i32, i32) {
    let [vx, vy, vw, vh] = bounds;
    let max_x = vx + vw.saturating_sub(1);
    let max_y = vy + vh.saturating_sub(1);
    (px.clamp(vx, max_x), py.clamp(vy, max_y))
}

/// Return current pointer coordinates as both pixels and normalized virtual-screen [0..1].
pub fn cursor_pos_info() -> (i32, i32, f64, f64) {
    let bounds = virtual_bounds();
    let [vx, vy, vw, vh] = bounds;
    let (px, py) = cursor_pixels();
    let nx = ((px - vx) as f64 / ((vw - 1).max(1) as f64)).clamp(0.0, 1.0);
    let ny = ((py - vy) as f64 / ((vh - 1).max(1) as f64)).clamp(0.0, 1.0);
    (px, py, nx, ny)
}

fn send_inputs(inputs: &[INPUT]) -> Result<(), String> {
    if inputs.is_empty() {
        return Ok(());
    }
    let sent = unsafe { SendInput(inputs, size_of::<INPUT>() as i32) };
    if sent != inputs.len() as u32 {
        return Err("input: SendInput blocked or incomplete (possible UIPI)".into());
    }
    Ok(())
}

fn mouse_input(dx: i32, dy: i32, mouse_data: u32, flags: MOUSE_EVENT_FLAGS) -> INPUT {
    INPUT {
        r#type: INPUT_MOUSE,
        Anonymous: INPUT_0 {
            mi: MOUSEINPUT {
                dx,
                dy,
                mouseData: mouse_data,
                dwFlags: flags,
                time: 0,
                dwExtraInfo: EVENT_TAG,
            },
        },
    }
}

fn key_input(vk: u16, scan: u16, flags: KEYBD_EVENT_FLAGS) -> INPUT {
    INPUT {
        r#type: INPUT_KEYBOARD,
        Anonymous: INPUT_0 {
            ki: KEYBDINPUT {
                wVk: VIRTUAL_KEY(vk),
                wScan: scan,
                dwFlags: flags,
                time: 0,
                dwExtraInfo: EVENT_TAG,
            },
        },
    }
}

pub fn vk_for_name(raw: &str) -> Option<(u16, bool)> {
    let k = raw.trim().to_ascii_lowercase();
    let pair = match k.as_str() {
        "enter" | "return" => (0x0D, false),
        "esc" | "escape" => (0x1B, false),
        "tab" => (0x09, false),
        "backspace" | "bksp" => (0x08, false),
        "space" => (0x20, false),
        "delete" | "del" | "forwarddelete" => (0x2E, true),
        "insert" | "ins" => (0x2D, true),
        "home" => (0x24, true),
        "end" => (0x23, true),
        "pageup" | "pgup" => (0x21, true),
        "pagedown" | "pgdn" => (0x22, true),
        "left" => (0x25, true),
        "up" => (0x26, true),
        "right" => (0x27, true),
        "down" => (0x28, true),
        "ctrl" | "control" => (0x11, false),
        "lctrl" => (0xA2, false),
        "rctrl" | "rightcontrol" => (0xA3, true),
        "shift" => (0x10, false),
        "lshift" => (0xA0, false),
        "rshift" => (0xA1, false),
        "alt" | "option" => (0x12, false),
        "lalt" => (0xA4, false),
        "ralt" | "rightoption" => (0xA5, true),
        "win" | "super" | "meta" | "cmd" | "lwin" => (0x5B, true),
        "rwin" | "rightcmd" => (0x5C, true),
        "apps" | "menu" => (0x5D, true),
        "capslock" => (0x14, false),
        "f1" => (0x70, false),
        "f2" => (0x71, false),
        "f3" => (0x72, false),
        "f4" => (0x73, false),
        "f5" => (0x74, false),
        "f6" => (0x75, false),
        "f7" => (0x76, false),
        "f8" => (0x77, false),
        "f9" => (0x78, false),
        "f10" => (0x79, false),
        "f11" => (0x7A, false),
        "f12" => (0x7B, false),
        s if s.len() == 1 => {
            let ch = s.chars().next().unwrap();
            if ch.is_ascii_alphanumeric() {
                (ch.to_ascii_uppercase() as u16, false)
            } else {
                let layout = unsafe { GetKeyboardLayout(0) };
                let packed = unsafe { VkKeyScanExW(ch as u16, layout) };
                if packed == -1 {
                    return None;
                }
                ((packed & 0xFF) as u16, false)
            }
        }
        _ => return None,
    };
    Some(pair)
}

fn owned_by(h: HWND, target: TargetBinding) -> bool {
    !h.0.is_null()
        && probe::pid_of(h) == target.pid
        && probe::start_time(target.pid) == Some(target.start_time)
}

pub fn min_jerk_factor(t: f64) -> f64 {
    let c = t.clamp(0.0, 1.0);
    c * c * c * (10.0 + c * (-15.0 + 6.0 * c))
}

/// Fitts's-Law duration heuristic (0 ms for <=3 px jitter, 24..40 ms nudges, 40..150 ms sweeps).
pub fn auto_ease_ms(dist_px: f64) -> u64 {
    if dist_px <= 3.0 {
        0
    } else if dist_px <= 40.0 {
        24 + ((dist_px / 40.0) * 16.0).round() as u64
    } else {
        let clamped = (dist_px - 40.0).min(1600.0) / 1600.0;
        (40.0 + clamped * 110.0).round() as u64
    }
}

pub fn pack_point_lparam(x: i32, y: i32) -> LPARAM {
    let lo = (x as i16 as u16) as u32;
    let hi = ((y as i16 as u16) as u32) << 16;
    LPARAM((hi | lo) as usize as isize)
}

pub fn background_button_msgs(button: &str) -> (u32, u32, usize) {
    match button {
        "right" => (WM_RBUTTONDOWN, WM_RBUTTONUP, 0x0002),
        "middle" => (WM_MBUTTONDOWN, WM_MBUTTONUP, 0x0010),
        _ => (WM_LBUTTONDOWN, WM_LBUTTONUP, 0x0001),
    }
}

impl WinInput {
    pub fn release_all(&mut self) -> usize {
        let mut released = 0usize;
        let drag_back = self.drag_origin.take();
        let vks: Vec<u16> = self.held_vks.drain().collect();
        for vk in vks {
            let scan = unsafe { MapVirtualKeyW(vk as u32, MAPVK_VK_TO_VSC) } as u16;
            let _ = send_inputs(&[key_input(vk, scan, KEYEVENTF_KEYUP)]);
            released += 1;
        }
        if let Some((ox, oy)) = drag_back
            && self.held_buttons.contains(&1)
        {
            let _ = self.drive_move_pixel(ox, oy);
        }
        let btns: Vec<u8> = self.held_buttons.drain().collect();
        for b in btns {
            let flag = match b {
                2 => MOUSEEVENTF_RIGHTUP,
                3 => MOUSEEVENTF_MIDDLEUP,
                _ => MOUSEEVENTF_LEFTUP,
            };
            let _ = send_inputs(&[mouse_input(0, 0, 0, flag)]);
            released += 1;
        }
        released
    }

    pub fn user_holds_modifier(&self) -> bool {
        const MOD_VKS: [u16; 6] = [0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA5];
        MOD_VKS.iter().any(|&vk| {
            !self.held_vks.contains(&vk) && unsafe { GetAsyncKeyState(vk as i32) } < 0
        })
    }

    pub fn drive_move_pixel(&self, px: i32, py: i32) -> Result<(), String> {
        let [vx, vy, vw, vh] = virtual_bounds();
        let (cx, cy) = clamp_pixel_to_bounds(px, py, [vx, vy, vw, vh]);
        let dx = pixel_to_abs(cx as f64, vx, vw);
        let dy = pixel_to_abs(cy as f64, vy, vh);
        send_inputs(&[mouse_input(
            dx,
            dy,
            0,
            MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
        )])
    }

    pub fn drive_move(&self, nx: f64, ny: f64) -> Result<(), String> {
        let (px, py) = norm_to_pixel(nx, ny);
        self.drive_move_pixel(px, py)
    }

    pub fn resolve_target_pixel(&self, target: Option<&Value>) -> Option<(i32, i32, bool)> {
        if extract_at_pointer(target) {
            let (px, py) = cursor_pixels();
            return Some((px, py, true));
        }
        if let Some((dx, dy)) = extract_rel(target) {
            let (cx, cy) = cursor_pixels();
            let (px, py) = clamp_pixel_to_bounds(cx.saturating_add(dx), cy.saturating_add(dy), virtual_bounds());
            return Some((px, py, false));
        }
        let (nx, ny) = extract_norm(target)?;
        let (px, py) = norm_to_pixel(nx, ny);
        Some((px, py, false))
    }

    /// Execute a timed minimum-jerk step sequence honoring monotonic hook cancellation.
    fn run_eased_loop<F>(
        sx: i32,
        sy: i32,
        tx: i32,
        ty: i32,
        dur: Duration,
        seq0: u64,
        seq_fn: &dyn Fn() -> u64,
        holds_mod: &dyn Fn() -> bool,
        mut emit: F,
    ) -> Result<(), String>
    where
        F: FnMut(i32, i32) -> Result<(), String>,
    {
        let dx = (tx - sx) as f64;
        let dy = (ty - sy) as f64;
        let t_start = Instant::now();
        loop {
            if seq_fn() != seq0 || holds_mod() {
                return Err("input: pointer motion interrupted by user input".into());
            }
            let elapsed = t_start.elapsed();
            if elapsed >= dur {
                break;
            }
            let frac = min_jerk_factor(elapsed.as_secs_f64() / dur.as_secs_f64());
            let cx = sx + (dx * frac).round() as i32;
            let cy = sy + (dy * frac).round() as i32;
            emit(cx, cy)?;
            std::thread::sleep(MOTION_TICK.min(dur.saturating_sub(elapsed)));
        }
        emit(tx, ty)
    }

    /// Smooth in-Rust 125 Hz minimum-jerk trajectory with live hook interruption check.
    /// Returns `Ok(true)` if the pointer moved more than 4 px.
    pub fn drive_move_pixel_eased(&self, px: i32, py: i32, ease_ms: Option<u64>) -> Result<bool, String> {
        if self.user_holds_modifier() {
            return Err("input: paused because user is holding a modifier key".into());
        }
        let seq0 = hooks::user_input_seq();
        let (sx, sy) = cursor_pixels();
        let (tx, ty) = clamp_pixel_to_bounds(px, py, virtual_bounds());
        let dx = (tx - sx) as f64;
        let dy = (ty - sy) as f64;
        let dist = (dx * dx + dy * dy).sqrt();
        let dur_ms = ease_ms.unwrap_or_else(|| auto_ease_ms(dist)).min(600);
        if dur_ms == 0 || dist <= 3.0 {
            self.drive_move_pixel(tx, ty)?;
            return Ok(dist > 4.0);
        }
        Self::run_eased_loop(
            sx,
            sy,
            tx,
            ty,
            Duration::from_millis(dur_ms),
            seq0,
            &hooks::user_input_seq,
            &|| self.user_holds_modifier(),
            |cx, cy| self.drive_move_pixel(cx, cy),
        )?;
        Ok(dist > 4.0)
    }

    pub fn drive_click_configured(
        &mut self,
        px: i32,
        py: i32,
        button: &str,
        count: u32,
        in_place: bool,
        ease_ms: Option<u64>,
        hover_settle_ms: Option<u64>,
    ) -> Result<(), String> {
        if self.user_holds_modifier() {
            return Err("input: paused because user is holding a modifier key".into());
        }
        let seq0 = hooks::user_input_seq();
        if !in_place {
            let moved_far = self.drive_move_pixel_eased(px, py, ease_ms)?;
            let settle = hover_settle_ms.unwrap_or(if moved_far { DEFAULT_HOVER_SETTLE_MS } else { 0 });
            if settle > 0 {
                std::thread::sleep(Duration::from_millis(settle.min(100)));
                if hooks::user_input_seq() != seq0 || self.user_holds_modifier() {
                    return Err("input: click aborted by user input before press".into());
                }
            }
        }
        let (down_f, up_f) = match button {
            "right" => (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
            "middle" => (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
            _ => (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
        };
        let (abs, dx, dy) = if in_place {
            (MOUSE_EVENT_FLAGS(0), 0, 0)
        } else {
            let [vx, vy, vw, vh] = virtual_bounds();
            let (cx, cy) = clamp_pixel_to_bounds(px, py, [vx, vy, vw, vh]);
            (
                MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
                pixel_to_abs(cx as f64, vx, vw),
                pixel_to_abs(cy as f64, vy, vh),
            )
        };
        for i in 0..count.clamp(1, 5) {
            if i > 0 {
                std::thread::sleep(Duration::from_millis(35));
            }
            send_inputs(&[
                mouse_input(dx, dy, 0, abs | down_f),
                mouse_input(dx, dy, 0, abs | up_f),
            ])?;
        }
        Ok(())
    }

    pub fn drive_click_pixel(
        &mut self,
        px: i32,
        py: i32,
        button: &str,
        count: u32,
        in_place: bool,
    ) -> Result<(), String> {
        self.drive_click_configured(px, py, button, count, in_place, Some(0), Some(0))
    }

    #[allow(dead_code)]
    pub fn drive_click(&mut self, nx: f64, ny: f64, button: &str, count: u32) -> Result<(), String> {
        let (px, py) = norm_to_pixel(nx, ny);
        self.drive_click_pixel(px, py, button, count, false)
    }

    pub fn drive_drag_pixels(
        &mut self,
        sx: i32,
        sy: i32,
        ex: i32,
        ey: i32,
        ease_ms: Option<u64>,
    ) -> Result<(), String> {
        if self.user_holds_modifier() {
            return Err("input: paused because user is holding a modifier key".into());
        }
        let seq0 = hooks::user_input_seq();
        let (start_x, start_y) = clamp_pixel_to_bounds(sx, sy, virtual_bounds());
        let (end_x, end_y) = clamp_pixel_to_bounds(ex, ey, virtual_bounds());
        self.drive_move_pixel_eased(start_x, start_y, Some(ease_ms.unwrap_or(60).min(200)))?;
        self.drag_origin = Some((start_x, start_y));
        self.held_buttons.insert(1);
        if let Err(e) = send_inputs(&[mouse_input(0, 0, 0, MOUSEEVENTF_LEFTDOWN)]) {
            self.release_all();
            return Err(e);
        }
        std::thread::sleep(Duration::from_millis(20));
        let dx = (end_x - start_x) as f64;
        let dy = (end_y - start_y) as f64;
        let dist = (dx * dx + dy * dy).sqrt();
        let dur_ms = ease_ms.unwrap_or_else(|| auto_ease_ms(dist).max(80)).min(600);
        let dur = Duration::from_millis(dur_ms.max(24));
        let t_start = Instant::now();
        loop {
            if hooks::user_input_seq() != seq0 || self.user_holds_modifier() {
                self.release_all();
                return Err("input: drag interrupted and safely rolled back".into());
            }
            let elapsed = t_start.elapsed();
            if elapsed >= dur {
                break;
            }
            let frac = min_jerk_factor(elapsed.as_secs_f64() / dur.as_secs_f64());
            let cx = start_x + (dx * frac).round() as i32;
            let cy = start_y + (dy * frac).round() as i32;
            if let Err(e) = self.drive_move_pixel(cx, cy) {
                self.release_all();
                return Err(e);
            }
            std::thread::sleep(MOTION_TICK.min(dur.saturating_sub(elapsed)));
        }
        if let Err(e) = self.drive_move_pixel(end_x, end_y) {
            self.release_all();
            return Err(e);
        }
        self.drag_origin = None;
        self.held_buttons.remove(&1);
        send_inputs(&[mouse_input(0, 0, 0, MOUSEEVENTF_LEFTUP)])
    }

    #[allow(dead_code)]
    pub fn drive_drag(&mut self, sx: f64, sy: f64, ex: f64, ey: f64) -> Result<(), String> {
        let (px0, py0) = norm_to_pixel(sx, sy);
        let (px1, py1) = norm_to_pixel(ex, ey);
        self.drive_drag_pixels(px0, py0, px1, py1, None)
    }

    #[allow(dead_code)]
    pub fn drive_scroll(&self, delta_ticks: i32, nx: Option<f64>, ny: Option<f64>) -> Result<(), String> {
        if let (Some(x), Some(y)) = (nx, ny) {
            self.drive_move(x, y)?;
        }
        let wheel_delta = (delta_ticks.clamp(-20, 20) * 120) as u32;
        send_inputs(&[mouse_input(0, 0, wheel_delta, MOUSEEVENTF_WHEEL)])
    }

    pub fn drive_scroll_target_ex(&self, dx: i32, dy: i32, target: Option<&Value>) -> Result<(), String> {
        if let Some((px, py, in_place)) = self.resolve_target_pixel(target)
            && !in_place
        {
            self.drive_move_pixel(px, py)?;
        }
        let mut seq = Vec::with_capacity(2);
        if dy != 0 {
            let v_delta = (dy.clamp(-20, 20) * 120) as i32 as u32;
            seq.push(mouse_input(0, 0, v_delta, MOUSEEVENTF_WHEEL));
        }
        if dx != 0 {
            let h_delta = (-dx.clamp(-20, 20) * 120) as i32 as u32;
            seq.push(mouse_input(0, 0, h_delta, MOUSEEVENTF_HWHEEL));
        }
        send_inputs(&seq)
    }

    pub fn drive_type(&self, text: &str) -> Result<(), String> {
        if self.user_holds_modifier() {
            return Err("input: paused because user is holding a modifier key".into());
        }
        let units: Vec<u16> = text.encode_utf16().collect();
        for unit in units {
            let down = key_input(0, unit, KEYEVENTF_UNICODE);
            let up = key_input(0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP);
            send_inputs(&[down, up])?;
            std::thread::sleep(TEXT_CHAR_GAP);
        }
        Ok(())
    }

    pub fn drive_hold(&mut self, key: &str) -> Result<(), String> {
        let k = key.trim().to_ascii_lowercase();
        match k.as_str() {
            "left" | "mouse" => {
                self.held_buttons.insert(1);
                send_inputs(&[mouse_input(0, 0, 0, MOUSEEVENTF_LEFTDOWN)])
            }
            "right" => {
                self.held_buttons.insert(2);
                send_inputs(&[mouse_input(0, 0, 0, MOUSEEVENTF_RIGHTDOWN)])
            }
            "middle" => {
                self.held_buttons.insert(3);
                send_inputs(&[mouse_input(0, 0, 0, MOUSEEVENTF_MIDDLEDOWN)])
            }
            _ => {
                let (vk, ext) = vk_for_name(&k).ok_or_else(|| format!("bad_command: unknown hold key {key}"))?;
                let scan = unsafe { MapVirtualKeyW(vk as u32, MAPVK_VK_TO_VSC) } as u16;
                let mut flags = KEYBD_EVENT_FLAGS(0);
                if ext {
                    flags |= KEYEVENTF_EXTENDEDKEY;
                }
                self.held_vks.insert(vk);
                send_inputs(&[key_input(vk, scan, flags)])
            }
        }
    }

    pub fn drive_release(&mut self, key: &str) -> Result<(), String> {
        let k = key.trim().to_ascii_lowercase();
        if k == "all" {
            self.release_all();
            return Ok(());
        }
        match k.as_str() {
            "left" | "mouse" => {
                self.held_buttons.remove(&1);
                send_inputs(&[mouse_input(0, 0, 0, MOUSEEVENTF_LEFTUP)])
            }
            "right" => {
                self.held_buttons.remove(&2);
                send_inputs(&[mouse_input(0, 0, 0, MOUSEEVENTF_RIGHTUP)])
            }
            "middle" => {
                self.held_buttons.remove(&3);
                send_inputs(&[mouse_input(0, 0, 0, MOUSEEVENTF_MIDDLEUP)])
            }
            _ => {
                let (vk, ext) = vk_for_name(&k).ok_or_else(|| format!("bad_command: unknown release key {key}"))?;
                let scan = unsafe { MapVirtualKeyW(vk as u32, MAPVK_VK_TO_VSC) } as u16;
                let mut flags = KEYEVENTF_KEYUP;
                if ext {
                    flags |= KEYEVENTF_EXTENDEDKEY;
                }
                self.held_vks.remove(&vk);
                send_inputs(&[key_input(vk, scan, flags)])
            }
        }
    }

    pub fn drive_press(&mut self, keys: &[String]) -> Result<(), String> {
        let mut pairs = Vec::new();
        for name in keys {
            let p = vk_for_name(name).ok_or_else(|| format!("bad_command: unknown key {name}"))?;
            pairs.push(p);
        }
        for &(vk, ext) in &pairs {
            let scan = unsafe { MapVirtualKeyW(vk as u32, MAPVK_VK_TO_VSC) } as u16;
            let mut flags = KEYBD_EVENT_FLAGS(0);
            if ext {
                flags |= KEYEVENTF_EXTENDEDKEY;
            }
            self.held_vks.insert(vk);
            send_inputs(&[key_input(vk, scan, flags)])?;
            std::thread::sleep(Duration::from_millis(8));
        }
        for &(vk, ext) in pairs.iter().rev() {
            let scan = unsafe { MapVirtualKeyW(vk as u32, MAPVK_VK_TO_VSC) } as u16;
            let mut flags = KEYEVENTF_KEYUP;
            if ext {
                flags |= KEYEVENTF_EXTENDEDKEY;
            }
            self.held_vks.remove(&vk);
            send_inputs(&[key_input(vk, scan, flags)])?;
        }
        Ok(())
    }

    fn target_hwnd_at(&self, target: TargetBinding, px: i32, py: i32) -> Result<HWND, &'static str> {
        let screen = POINT { x: px, y: py };
        let h = unsafe { WindowFromPoint(screen) };
        if !owned_by(h, target) {
            return Err("off_target_window");
        }
        Ok(h)
    }

    pub fn background_post_move(&self, target: TargetBinding, px: i32, py: i32) -> Result<&'static str, &'static str> {
        let h = self.target_hwnd_at(target, px, py)?;
        let mut client = POINT { x: px, y: py };
        unsafe {
            let _ = ScreenToClient(h, &mut client);
            PostMessageW(Some(h), WM_MOUSEMOVE, WPARAM(0), pack_point_lparam(client.x, client.y))
                .map_err(|_| "off_target_window")?;
        }
        Ok("bg-mousemove")
    }

    /// Background PostMessageW click supporting left/right/middle buttons and multi-click without moving the cursor.
    pub fn background_post_click_ex(
        &self,
        target: TargetBinding,
        px: i32,
        py: i32,
        button: &str,
        count: u32,
    ) -> Result<&'static str, &'static str> {
        let h = self.target_hwnd_at(target, px, py)?;
        let mut client = POINT { x: px, y: py };
        unsafe {
            let _ = ScreenToClient(h, &mut client);
        }
        let lp = pack_point_lparam(client.x, client.y);
        let (down_msg, up_msg, mk_flag) = background_button_msgs(button);
        unsafe {
            let _ = PostMessageW(Some(h), WM_MOUSEMOVE, WPARAM(0), lp);
            for i in 0..count.clamp(1, 5) {
                if i > 0 {
                    std::thread::sleep(Duration::from_millis(15));
                }
                PostMessageW(Some(h), down_msg, WPARAM(mk_flag), lp).map_err(|_| "off_target_window")?;
                PostMessageW(Some(h), up_msg, WPARAM(0), lp).map_err(|_| "off_target_window")?;
            }
        }
        Ok("bg-postmessage")
    }

    #[allow(dead_code)]
    pub fn background_post_click(&self, target: TargetBinding, px: i32, py: i32) -> Result<&'static str, &'static str> {
        self.background_post_click_ex(target, px, py, "left", 1)
    }

    /// Background WM_MOUSEWHEEL / WM_MOUSEHWHEEL using screen coordinates checked against `owned_by`.
    pub fn background_post_scroll(
        &self,
        target: TargetBinding,
        px: i32,
        py: i32,
        dx: i32,
        dy: i32,
    ) -> Result<&'static str, &'static str> {
        let h = self.target_hwnd_at(target, px, py)?;
        let lp = pack_point_lparam(px, py);
        unsafe {
            if dy != 0 {
                let delta = (dy.clamp(-20, 20) * 120) as i16 as u16 as usize;
                PostMessageW(Some(h), WM_MOUSEWHEEL, WPARAM(delta << 16), lp).map_err(|_| "off_target_window")?;
            }
            if dx != 0 {
                let delta = (-dx.clamp(-20, 20) * 120) as i16 as u16 as usize;
                PostMessageW(Some(h), WM_MOUSEHWHEEL, WPARAM(delta << 16), lp).map_err(|_| "off_target_window")?;
            }
        }
        Ok("bg-mousewheel")
    }

    pub fn background_post_text(&self, hwnd_raw: isize, target: TargetBinding, text: &str) -> Result<&'static str, &'static str> {
        let h = probe::hwnd_from(hwnd_raw);
        if !owned_by(h, target) {
            return Err("off_target_window");
        }
        for unit in text.encode_utf16() {
            unsafe {
                PostMessageW(Some(h), WM_CHAR, WPARAM(unit as usize), LPARAM(0))
                    .map_err(|_| "off_target_window")?;
            }
        }
        Ok("bg-wm_char")
    }
}

pub fn extract_norm(target: Option<&Value>) -> Option<(f64, f64)> {
    let t = target?;
    let arr = t.get("norm")?.as_array()?;
    if arr.len() != 2 {
        return None;
    }
    Some((arr[0].as_f64()?, arr[1].as_f64()?))
}

pub fn extract_rel(target: Option<&Value>) -> Option<(i32, i32)> {
    let t = target?;
    let arr = t.get("rel")?.as_array()?;
    if arr.len() != 2 {
        return None;
    }
    let dx = arr[0].as_f64().map(|v| v.round() as i32)?;
    let dy = arr[1].as_f64().map(|v| v.round() as i32)?;
    Some((dx, dy))
}

pub fn extract_at_pointer(target: Option<&Value>) -> bool {
    target
        .and_then(|t| t.get("at_pointer"))
        .and_then(|v| v.as_bool())
        .unwrap_or(false)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn pixel_center_math_is_monotonic_and_bounded() {
        let a = pixel_to_abs(0.0, 0, 1920);
        let b = pixel_to_abs(960.0, 0, 1920);
        let c = pixel_to_abs(1919.0, 0, 1920);
        assert!(a >= 0 && a < b && b < c && c <= 65535);

        // Negative secondary monitor origin [-1920, 0, 1920, 1080]
        let left_edge = pixel_to_abs(-1920.0, -1920, 3840);
        let right_edge = pixel_to_abs(1919.0, -1920, 3840);
        assert!(left_edge < 32 && right_edge > 65500);
    }

    #[test]
    fn target_extractors_and_clamping_handle_at_pointer_and_rel() {
        let at_ptr = json!({"at_pointer": true});
        assert!(extract_at_pointer(Some(&at_ptr)));
        assert_eq!(extract_rel(Some(&at_ptr)), None);

        let rel = json!({"rel": [120, -45]});
        assert!(!extract_at_pointer(Some(&rel)));
        assert_eq!(extract_rel(Some(&rel)), Some((120, -45)));

        let clamped = clamp_pixel_to_bounds(-2500, 5000, [-1920, 0, 3840, 1080]);
        assert_eq!(clamped, (-1920, 1079));
    }

    #[test]
    fn phase2_kinematics_background_msgs_and_interrupt_abort() {
        assert_eq!(min_jerk_factor(0.0), 0.0);
        assert_eq!(min_jerk_factor(1.0), 1.0);
        let mid = min_jerk_factor(0.5);
        assert!((mid - 0.5).abs() < 1e-9);
        assert!(min_jerk_factor(0.25) < min_jerk_factor(0.75));

        assert_eq!(auto_ease_ms(2.0), 0);
        assert!((24..=40).contains(&auto_ease_ms(25.0)));
        assert!((40..=150).contains(&auto_ease_ms(900.0)));

        assert_eq!(background_button_msgs("left"), (WM_LBUTTONDOWN, WM_LBUTTONUP, 0x0001));
        assert_eq!(background_button_msgs("right"), (WM_RBUTTONDOWN, WM_RBUTTONUP, 0x0002));
        assert_eq!(background_button_msgs("middle"), (WM_MBUTTONDOWN, WM_MBUTTONUP, 0x0010));

        // Negative secondary monitor packing round-trips signed 16-bit low/high words
        let lp = pack_point_lparam(-320, -40).0 as u32;
        assert_eq!((lp & 0xFFFF) as u16 as i16, -320);
        assert_eq!(((lp >> 16) & 0xFFFF) as u16 as i16, -40);

        let before = hooks::user_input_seq();
        let after = hooks::bump_user_input_seq();
        assert_eq!(after, before + 1);
    }

    #[test]
    fn phase6_eased_loop_monotonic_and_early_seq_abort() {
        let mut pts = Vec::new();
        let seq_fn = || 7u64;
        let no_mod = || false;
        WinInput::run_eased_loop(
            -1920,
            -40,
            -1120,
            560,
            Duration::from_millis(40),
            7,
            &seq_fn,
            &no_mod,
            |cx, cy| {
                pts.push((cx, cy));
                Ok(())
            },
        )
        .expect("clean uninterrupted trajectory");
        assert!(pts.len() >= 2, "expected multiple waypoints, got {}", pts.len());
        assert_eq!(*pts.last().unwrap(), (-1120, 560));
        assert!(pts.windows(2).all(|w| w[0].0 <= w[1].0 && w[0].1 <= w[1].1));

        // Simulate user physical input mid-flight -> must abort BEFORE emitting endpoint
        let mut aborted_pts = Vec::new();
        let calls = std::cell::Cell::new(0u64);
        let bumped_seq = || {
            let n = calls.get() + 1;
            calls.set(n);
            if n >= 2 { 99 } else { 7 }
        };
        let err = WinInput::run_eased_loop(
            0,
            0,
            800,
            600,
            Duration::from_millis(60),
            7,
            &bumped_seq,
            &no_mod,
            |cx, cy| {
                aborted_pts.push((cx, cy));
                Ok(())
            },
        );
        assert!(err.is_err());
        assert!(!aborted_pts.contains(&(800, 600)));
    }
}
