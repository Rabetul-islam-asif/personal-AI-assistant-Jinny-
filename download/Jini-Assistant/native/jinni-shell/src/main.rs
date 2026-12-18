#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex, mpsc};
use std::time::Duration;

use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, TrayIconBuilder, TrayIconEvent};
use tauri::{Emitter, LogicalSize, Manager, PhysicalPosition, PhysicalSize, Runtime, State, WebviewWindow};

#[cfg(windows)]
mod win_native {
    use std::ffi::c_void;
    use windows_sys::Win32::Foundation::{HWND, POINT, RECT};
    use windows_sys::Win32::Graphics::Dwm::DwmFlush;
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        GetCursorPos, GetWindowDisplayAffinity, GetWindowRect, PostMessageW, SetWindowDisplayAffinity,
        WDA_EXCLUDEFROMCAPTURE, WM_NCLBUTTONDOWN,
    };

    pub fn exclude_from_capture(hwnd_raw: isize) -> bool {
        if hwnd_raw == 0 {
            return false;
        }
        let hwnd = hwnd_raw as *mut c_void as HWND;
        unsafe {
            if SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE) == 0 {
                return false;
            }
            let mut actual: u32 = 0;
            if GetWindowDisplayAffinity(hwnd, &mut actual) == 0 {
                return false;
            }
            let _ = DwmFlush();
            actual == WDA_EXCLUDEFROMCAPTURE
        }
    }

    pub fn cursor_normalized(hwnd_raw: isize) -> (f64, f64, bool) {
        if hwnd_raw == 0 {
            return (0.0, 0.0, false);
        }
        let hwnd = hwnd_raw as *mut c_void as HWND;
        let mut pt = POINT { x: 0, y: 0 };
        let mut rc = RECT {
            left: 0,
            top: 0,
            right: 0,
            bottom: 0,
        };
        unsafe {
            if GetCursorPos(&mut pt) == 0 || GetWindowRect(hwnd, &mut rc) == 0 {
                return (0.0, 0.0, false);
            }
        }
        let w = (rc.right - rc.left).max(1) as f64;
        let h = (rc.bottom - rc.top).max(1) as f64;
        let cx = rc.left as f64 + w * 0.5;
        let cy = rc.top as f64 + h * 0.5;
        let nx = ((pt.x as f64 - cx) / (w * 0.5)).clamp(-1.0, 1.0);
        let ny = ((pt.y as f64 - cy) / (h * 0.5)).clamp(-1.0, 1.0);
        let inside = pt.x >= rc.left && pt.x <= rc.right && pt.y >= rc.top && pt.y <= rc.bottom;
        (nx, ny, inside)
    }

    pub fn begin_resize(hwnd_raw: isize, ht_code: usize) {
        if hwnd_raw == 0 {
            return;
        }
        let hwnd = hwnd_raw as *mut c_void as HWND;
        unsafe {
            let _ = PostMessageW(hwnd, WM_NCLBUTTONDOWN, ht_code, 0);
        }
    }
}

#[cfg(not(windows))]
mod win_native {
    pub fn exclude_from_capture(_hwnd_raw: isize) -> bool {
        false
    }
    pub fn cursor_normalized(_hwnd_raw: isize) -> (f64, f64, bool) {
        (0.0, 0.0, false)
    }
    pub fn begin_resize(_hwnd_raw: isize, _ht_code: usize) {}
}

#[derive(Debug, Clone)]
struct CliOpts {
    no_sidecar: bool,
    python_exe: Option<PathBuf>,
    entry_script: Option<PathBuf>,
}

impl CliOpts {
    fn from_args() -> Self {
        let mut opts = Self {
            no_sidecar: false,
            python_exe: None,
            entry_script: None,
        };
        let mut it = std::env::args().skip(1);
        while let Some(arg) = it.next() {
            match arg.as_str() {
                "--no-sidecar" => opts.no_sidecar = true,
                "--python-exe" => {
                    if let Some(p) = it.next() {
                        opts.python_exe = Some(PathBuf::from(p));
                    }
                }
                "--entry-script" => {
                    if let Some(p) = it.next() {
                        opts.entry_script = Some(PathBuf::from(p));
                    }
                }
                _ => {}
            }
        }
        opts
    }
}

fn find_repo_root() -> Option<PathBuf> {
    if let Ok(exe) = std::env::current_exe() {
        for anc in exe.ancestors() {
            if anc.join("jini_assistant.py").is_file() {
                return Some(anc.to_path_buf());
            }
        }
    }
    if let Ok(cwd) = std::env::current_dir() {
        for anc in cwd.ancestors() {
            if anc.join("jini_assistant.py").is_file() {
                return Some(anc.to_path_buf());
            }
        }
    }
    None
}

fn resolve_python_and_entry(opts: &CliOpts) -> Option<(PathBuf, PathBuf)> {
    let repo_root = opts
        .entry_script
        .as_ref()
        .and_then(|p| p.parent().map(Path::to_path_buf))
        .or_else(find_repo_root)?;
    let entry = opts
        .entry_script
        .clone()
        .unwrap_or_else(|| repo_root.join("jini_assistant.py"));
    if !entry.is_file() {
        return None;
    }
    let py = opts.python_exe.clone().unwrap_or_else(|| {
        let venv_py = repo_root.join(".venv").join("Scripts").join("python.exe");
        if venv_py.is_file() {
            venv_py
        } else {
            PathBuf::from("python")
        }
    });
    Some((py, entry))
}

#[derive(Debug, Clone, Serialize, Deserialize)]
struct SidecarRequest {
    id: String,
    method: String,
    args: Vec<Value>,
}

struct SidecarBridge {
    child: Mutex<Option<Child>>,
    stdin: Mutex<Option<ChildStdin>>,
    pending: Arc<Mutex<HashMap<String, mpsc::Sender<Value>>>>,
    next_id: AtomicU64,
    active: AtomicBool,
}

impl SidecarBridge {
    fn inactive() -> Self {
        Self {
            child: Mutex::new(None),
            stdin: Mutex::new(None),
            pending: Arc::new(Mutex::new(HashMap::new())),
            next_id: AtomicU64::new(1),
            active: AtomicBool::new(false),
        }
    }

    fn spawn(py: &Path, entry: &Path, app: tauri::AppHandle) -> Result<Self, String> {
        let mut cmd = Command::new(py);
        cmd.arg(entry)
            .arg("shell-rpc")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }
        let mut child = cmd.spawn().map_err(|e| format!("spawn shell-rpc failed: {e}"))?;
        let stdin = child.stdin.take().ok_or("missing shell-rpc stdin")?;
        let stdout = child.stdout.take().ok_or("missing shell-rpc stdout")?;

        let pending = Arc::new(Mutex::new(HashMap::<String, mpsc::Sender<Value>>::new()));
        let pending_reader = Arc::clone(&pending);

        std::thread::Builder::new()
            .name("jinni-sidecar-reader".into())
            .spawn(move || {
                let reader = BufReader::new(stdout);
                for line_res in reader.lines() {
                    let Ok(line) = line_res else { break };
                    let trimmed = line.trim();
                    if trimmed.is_empty() {
                        continue;
                    }
                    let Ok(val) = serde_json::from_str::<Value>(trimmed) else {
                        continue;
                    };
                    if val.get("event").and_then(|v| v.as_str()) == Some("jinni://push") {
                        let _ = app.emit("jinni://push", &val);
                        if let Some(win) = app.get_webview_window("main") {
                            let js = format!("window.__jinniOnPush && window.__jinniOnPush({});", trimmed);
                            let _ = win.eval(&js);
                        }
                        continue;
                    }
                    if let Some(id) = val.get("id").and_then(|v| v.as_str()) {
                        let tx_opt = pending_reader.lock().ok().and_then(|mut map| map.remove(id));
                        if let Some(tx) = tx_opt {
                            let _ = tx.send(val);
                        }
                    }
                }
            })
            .map_err(|e| format!("spawn sidecar reader failed: {e}"))?;

        Ok(Self {
            child: Mutex::new(Some(child)),
            stdin: Mutex::new(Some(stdin)),
            pending,
            next_id: AtomicU64::new(1),
            active: AtomicBool::new(true),
        })
    }

    fn is_active(&self) -> bool {
        self.active.load(Ordering::SeqCst)
    }

    fn call(&self, method: &str, args: Vec<Value>) -> Result<Value, String> {
        if !self.is_active() {
            return Err("sidecar inactive".into());
        }
        let id = format!("rpc_{}", self.next_id.fetch_add(1, Ordering::Relaxed));
        let (tx, rx) = mpsc::channel();
        {
            let mut map = self.pending.lock().map_err(|_| "pending lock poisoned")?;
            map.insert(id.clone(), tx);
        }
        let req = SidecarRequest {
            id: id.clone(),
            method: method.to_string(),
            args,
        };
        let line = serde_json::to_string(&req).map_err(|e| e.to_string())?;
        {
            let mut guard = self.stdin.lock().map_err(|_| "stdin lock poisoned")?;
            let Some(stdin) = guard.as_mut() else {
                self.pending.lock().ok().map(|mut m| m.remove(&id));
                return Err("sidecar stdin closed".into());
            };
            writeln!(stdin, "{line}").and_then(|_| stdin.flush()).map_err(|e| {
                self.active.store(false, Ordering::SeqCst);
                format!("sidecar write failed: {e}")
            })?;
        }
        let resp = rx.recv_timeout(Duration::from_secs(10)).map_err(|_| {
            if let Ok(mut map) = self.pending.lock() {
                map.remove(&id);
            }
            "sidecar RPC timeout".to_string()
        })?;
        if resp.get("ok").and_then(|v| v.as_bool()) == Some(true) {
            Ok(resp.get("result").cloned().unwrap_or(Value::Null))
        } else {
            let err = resp.get("error").and_then(|v| v.as_str()).unwrap_or("sidecar error");
            Err(err.to_string())
        }
    }

    fn shutdown(&self) {
        self.active.store(false, Ordering::SeqCst);
        if let Ok(mut guard) = self.stdin.lock() {
            *guard = None;
        }
        if let Ok(mut guard) = self.child.lock()
            && let Some(mut c) = guard.take()
        {
            let _ = c.kill();
            let _ = c.wait();
        }
    }
}

struct ShellState {
    sidecar: SidecarBridge,
    wda_excluded: AtomicBool,
    mode: Mutex<String>,
}

fn mode_dimensions(mode: &str) -> (f64, f64) {
    match mode {
        "compact" | "orb" => (144.0, 144.0),
        "robot" => (240.0, 290.0),
        _ => (540.0, 760.0),
    }
}

fn parse_resize_dir(dir: &str) -> usize {
    match dir.trim().to_ascii_lowercase().as_str() {
        "w" | "west" => 10,        // HTLEFT
        "e" | "east" => 11,        // HTRIGHT
        "n" | "north" => 12,       // HTTOP
        "nw" | "northwest" => 13,  // HTTOPLEFT
        "ne" | "northeast" => 14,  // HTTOPRIGHT
        "s" | "south" => 15,       // HTBOTTOM
        "sw" | "southwest" => 16,  // HTBOTTOMLEFT
        _ => 17,                   // HTBOTTOMRIGHT
    }
}

fn switch_window_mode<R: Runtime>(win: &WebviewWindow<R>, state: &ShellState, target_mode: &str) -> Result<Value, String> {
    let (w, h) = mode_dimensions(target_mode);
    let _ = win.show();
    let _ = win.set_size(LogicalSize::new(w, h));
    if let Ok(mut m) = state.mode.lock() {
        *m = target_mode.to_string();
    }
    let _ = win.eval(&format!("window.jini && window.jini.onModeChanged({});", json!(target_mode)));
    if target_mode == "expanded" {
        let _ = win.set_focus();
    }
    Ok(json!({"ok": true, "mode": target_mode, "width": w, "height": h}))
}

fn window_hwnd<R: Runtime>(win: &WebviewWindow<R>) -> isize {
    #[cfg(windows)]
    {
        if let Ok(hwnd) = win.hwnd() {
            return hwnd.0 as isize;
        }
    }
    0
}

#[tauri::command]
fn jinni_rpc(
    window: WebviewWindow,
    state: State<'_, Arc<ShellState>>,
    method: String,
    args: Option<Vec<Value>>,
) -> Result<Value, String> {
    let arg_list = args.unwrap_or_default();
    match method.as_str() {
        "start_drag" => {
            let _ = window.start_dragging();
            Ok(json!({"ok": true}))
        }
        "drag_step" | "end_drag" | "resize_step" | "end_resize" => Ok(json!({"ok": true})),
        "start_resize" => {
            let dir_str = arg_list.first().and_then(|v| v.as_str()).unwrap_or("se");
            win_native::begin_resize(window_hwnd(&window), parse_resize_dir(dir_str));
            Ok(json!({"ok": true}))
        }
        "move_window" => {
            let x = arg_list.first().and_then(|v| v.as_i64()).unwrap_or(0) as i32;
            let y = arg_list.get(1).and_then(|v| v.as_i64()).unwrap_or(0) as i32;
            let _ = window.set_position(PhysicalPosition::new(x, y));
            Ok(json!({"ok": true}))
        }
        "resize_window" => {
            let w = arg_list.first().and_then(|v| v.as_u64()).unwrap_or(540) as u32;
            let h = arg_list.get(1).and_then(|v| v.as_u64()).unwrap_or(760) as u32;
            let _ = window.set_size(PhysicalSize::new(w.max(100), h.max(100)));
            Ok(json!({"ok": true}))
        }
        "get_window_bounds" => {
            let pos = window.outer_position().unwrap_or(PhysicalPosition::new(0, 0));
            let size = window.outer_size().unwrap_or(PhysicalSize::new(540, 760));
            Ok(json!({"x": pos.x, "y": pos.y, "w": size.width, "h": size.height}))
        }
        "bring_to_front" => {
            let _ = window.show();
            let _ = window.set_focus();
            Ok(json!({"ok": true}))
        }
        "get_cursor_pos_normalized" => {
            let (nx, ny, inside) = win_native::cursor_normalized(window_hwnd(&window));
            Ok(json!({"nx": nx, "ny": ny, "inside": inside}))
        }
        "expand" | "to_genie_mode" => switch_window_mode(&window, &state, "expanded"),
        "minimize" | "to_compact_orb" => switch_window_mode(&window, &state, "compact"),
        "to_robot_mode" => switch_window_mode(&window, &state, "robot"),
        "toggle_size" => {
            let cur = state.mode.lock().map(|m| m.clone()).unwrap_or_else(|_| "expanded".into());
            let next = if cur == "compact" { "expanded" } else { "compact" };
            switch_window_mode(&window, &state, next)
        }
        "hide_mascot" => {
            let _ = window.hide();
            Ok(json!({"ok": true, "hidden": true}))
        }
        "set_always_on_top" => {
            let on_top = arg_list.first().and_then(|v| v.as_bool()).unwrap_or(true);
            let _ = window.set_always_on_top(on_top);
            Ok(json!({"ok": true, "always_on_top": on_top}))
        }
        "get_shell_info" => Ok(json!({
            "shell": "tauri-v2",
            "capture_excluded": state.wda_excluded.load(Ordering::SeqCst),
            "sidecar_active": state.sidecar.is_active(),
            "mode": state.mode.lock().map(|m| m.clone()).unwrap_or_default(),
        })),
        "save_settings" => {
            if let Some(first) = arg_list.first() {
                let parsed: Option<Value> = match first {
                    Value::String(s) => serde_json::from_str(s).ok(),
                    v @ Value::Object(_) => Some(v.clone()),
                    _ => None,
                };
                if let Some(obj) = parsed
                    && let Some(top) = obj.get("always_on_top").and_then(|v| v.as_bool())
                {
                    let _ = window.set_always_on_top(top);
                }
            }
            if state.sidecar.is_active() {
                state.sidecar.call(&method, arg_list)
            } else {
                Ok(json!({"success": true, "offline_preview": true}))
            }
        }
        _ => {
            if state.sidecar.is_active() {
                state.sidecar.call(&method, arg_list)
            } else if method == "get_settings" {
                Ok(json!({
                    "config": {
                        "model": "gemini-3.5-flash-lite",
                        "execution_mode": "background",
                        "drive_consent": false,
                        "voice_pipeline": "modular",
                        "live_model": "gemini-2.5-flash-native-audio-preview-09-2025",
                        "live_video_fps": 1.0,
                        "pointer_grounder_backend": "auto",
                        "pointer_grounder_url": "",
                        "pointer_grounder_model": "gemini-3.5-flash",
                        "active_avatar": "genie",
                        "always_on_top": true
                    },
                    "microphones": [],
                    "execution_mode": "background",
                    "drive_consent": false,
                    "skydive_active": false,
                    "live_ready": false,
                    "keys_configured": {},
                    "shell": "tauri-v2"
                }))
            } else if method == "run_diagnostics" {
                Ok(json!({
                    "mic": false,
                    "audio_out": true,
                    "capture_excluded": state.wda_excluded.load(Ordering::SeqCst),
                    "driver_backend": "rust",
                    "hooks_available": false,
                    "voice_pipeline": "modular",
                    "live_ready": false,
                    "grounder_backend": "auto",
                    "shell": "tauri-v2",
                    "sidecar_active": false
                }))
            } else {
                Ok(json!({"ok": true, "offline_preview": true, "method": method}))
            }
        }
    }
}

fn setup_tray(app: &tauri::App) -> Result<(), Box<dyn std::error::Error>> {
    let show_i = MenuItem::with_id(app, "show", "Show Jinni (Genie)", true, None::<&str>)?;
    let orb_i = MenuItem::with_id(app, "orb", "Compact Orb", true, None::<&str>)?;
    let robot_i = MenuItem::with_id(app, "robot", "3D Robot Mascot", true, None::<&str>)?;
    let stop_i = MenuItem::with_id(app, "stop", "Emergency Stop", true, None::<&str>)?;
    let quit_i = MenuItem::with_id(app, "quit", "Quit Jinni", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&show_i, &orb_i, &robot_i, &stop_i, &quit_i])?;

    let mut builder = TrayIconBuilder::new()
        .menu(&menu)
        .tooltip("Project Jini — AI Companion");
    if let Some(icon) = app.default_window_icon() {
        builder = builder.icon(icon.clone());
    }
    builder
        .on_menu_event(|app, event| {
            let state = app.state::<Arc<ShellState>>();
            match event.id.as_ref() {
                "show" => {
                    if let Some(w) = app.get_webview_window("main") {
                        let _ = switch_window_mode(&w, &state, "expanded");
                    }
                }
                "orb" => {
                    if let Some(w) = app.get_webview_window("main") {
                        let _ = switch_window_mode(&w, &state, "compact");
                    }
                }
                "robot" => {
                    if let Some(w) = app.get_webview_window("main") {
                        let _ = switch_window_mode(&w, &state, "robot");
                    }
                }
                "stop" => {
                    let _ = state.sidecar.call("emergency_stop", vec![]);
                    if let Some(w) = app.get_webview_window("main") {
                        let _ = w.eval("window.jini && window.jini.hideConfirmation();");
                    }
                }
                "quit" => {
                    state.sidecar.shutdown();
                    app.exit(0);
                }
                _ => {}
            }
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                ..
            } = event
            {
                let app = tray.app_handle();
                if let Some(w) = app.get_webview_window("main") {
                    let state = app.state::<Arc<ShellState>>();
                    let _ = switch_window_mode(&w, &state, "expanded");
                }
            }
        })
        .build(app)?;
    Ok(())
}

fn main() {
    let opts = CliOpts::from_args();
    let app = tauri::Builder::default()
        .setup(move |app| {
            let sidecar = if !opts.no_sidecar
                && let Some((py, entry)) = resolve_python_and_entry(&opts)
            {
                SidecarBridge::spawn(&py, &entry, app.handle().clone()).unwrap_or_else(|e| {
                    eprintln!("[jinni-shell] sidecar fallback ({e})");
                    SidecarBridge::inactive()
                })
            } else {
                SidecarBridge::inactive()
            };

            let wda_ok = app
                .get_webview_window("main")
                .map(|w| win_native::exclude_from_capture(window_hwnd(&w)))
                .unwrap_or(false);

            let shared = Arc::new(ShellState {
                sidecar,
                wda_excluded: AtomicBool::new(wda_ok),
                mode: Mutex::new("expanded".to_string()),
            });
            app.manage(shared);
            let _ = setup_tray(app);
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![jinni_rpc])
        .build(tauri::generate_context!())
        .expect("error building Jinni Tauri v2 application");

    app.run(|app_handle, event| {
        if let tauri::RunEvent::Exit = event {
            if let Some(state) = app_handle.try_state::<Arc<ShellState>>() {
                state.sidecar.shutdown();
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn mode_dimensions_cover_all_three_hud_forms() {
        assert_eq!(mode_dimensions("expanded"), (540.0, 760.0));
        assert_eq!(mode_dimensions("compact"), (144.0, 144.0));
        assert_eq!(mode_dimensions("robot"), (240.0, 290.0));
    }

    #[test]
    fn resize_direction_parses_cardinal_and_diagonal_tokens() {
        assert_eq!(parse_resize_dir("nw"), 13);
        assert_eq!(parse_resize_dir("se"), 17);
        assert_eq!(parse_resize_dir("north"), 12);
        assert_eq!(parse_resize_dir("e"), 11);
    }
}
