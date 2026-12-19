//! Win32 window enumeration, process start-time binding, Store CoreWindow owner resolution, and DPI helpers.

use std::cell::RefCell;
use std::collections::HashMap;
use std::ffi::c_void;

use windows::Win32::Foundation::{CloseHandle, FILETIME, HANDLE, HWND, LPARAM, RECT, WAIT_TIMEOUT};
use windows::Win32::Graphics::Dwm::{DWMWA_CLOAKED, DWMWA_EXTENDED_FRAME_BOUNDS, DwmGetWindowAttribute};
use windows::Win32::System::Com::{COINIT_MULTITHREADED, CoInitializeEx};
use windows::Win32::System::Threading::{
    AttachThreadInput, GetCurrentThreadId, GetProcessTimes, OpenProcess, PROCESS_NAME_WIN32,
    PROCESS_QUERY_LIMITED_INFORMATION, PROCESS_SYNCHRONIZE, QueryFullProcessImageNameW, WaitForSingleObject,
};
use windows::Win32::UI::HiDpi::{
    DPI_AWARENESS_CONTEXT, DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2, SetProcessDpiAwarenessContext,
    SetThreadDpiAwarenessContext,
};
use windows::Win32::UI::WindowsAndMessaging::{
    BringWindowToTop, EnumChildWindows, EnumWindows, FindWindowExW, GUITHREADINFO, GWL_EXSTYLE, GetClassNameW,
    GetForegroundWindow, GetGUIThreadInfo, GetWindowLongPtrW, GetWindowRect, GetWindowTextW, GetWindowThreadProcessId,
    IsIconic, IsWindowVisible, SW_RESTORE, SetForegroundWindow, ShowWindow, WS_EX_APPWINDOW, WS_EX_TOOLWINDOW,
};
use windows::core::{BOOL, PWSTR, w};

use crate::winlist::{self, RawWindow, TargetBinding, WindowInfo};

pub struct Process(HANDLE);

impl Drop for Process {
    fn drop(&mut self) {
        unsafe {
            let _ = CloseHandle(self.0);
        }
    }
}

pub struct DpiGuard(Option<DPI_AWARENESS_CONTEXT>);

impl DpiGuard {
    pub fn per_monitor_v2() -> Self {
        let prev = unsafe { SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2) };
        if prev.0.is_null() {
            Self(None)
        } else {
            Self(Some(prev))
        }
    }
}

impl Drop for DpiGuard {
    fn drop(&mut self) {
        if let Some(prev) = self.0.take() {
            unsafe {
                let _ = SetThreadDpiAwarenessContext(prev);
            }
        }
    }
}

pub fn init_thread_com_and_dpi() -> Result<(), String> {
    unsafe {
        let _ = SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
        let hr = CoInitializeEx(None, COINIT_MULTITHREADED);
        // S_OK or S_FALSE both mean initialized cleanly. RPC_E_CHANGED_MODE is handled gracefully if caller already chose STA.
        if hr.is_err() && hr != windows::Win32::Foundation::RPC_E_CHANGED_MODE {
            return Err(format!("COM init failed: {}", windows::core::Error::from(hr)));
        }
    }
    Ok(())
}

pub fn hwnd_from(raw: isize) -> HWND {
    HWND(raw as *mut c_void)
}

pub fn open_process(pid: u32) -> Option<Process> {
    if pid == 0 {
        return None;
    }
    unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_SYNCHRONIZE, false, pid) }
        .ok()
        .map(Process)
}

pub fn is_pid_alive(pid: u32) -> bool {
    let Some(p) = open_process(pid) else {
        return false;
    };
    unsafe { WaitForSingleObject(p.0, 0) == WAIT_TIMEOUT }
}

pub fn start_time(pid: u32) -> Option<u64> {
    let p = open_process(pid)?;
    if unsafe { WaitForSingleObject(p.0, 0) != WAIT_TIMEOUT } {
        return None;
    }
    let (mut created, mut exited, mut kernel, mut user) = (
        FILETIME::default(),
        FILETIME::default(),
        FILETIME::default(),
        FILETIME::default(),
    );
    unsafe { GetProcessTimes(p.0, &mut created, &mut exited, &mut kernel, &mut user) }.ok()?;
    let t = winlist::filetime(created.dwLowDateTime, created.dwHighDateTime);
    (t != 0).then_some(t)
}

pub fn memo_start_time() -> impl Fn(u32) -> Option<u64> {
    let cache = RefCell::new(HashMap::<u32, Option<u64>>::new());
    move |pid| *cache.borrow_mut().entry(pid).or_insert_with(|| start_time(pid))
}

pub fn image_path(pid: u32) -> Option<String> {
    let p = open_process(pid)?;
    let mut buf = vec![0u16; 1024];
    let mut len = buf.len() as u32;
    unsafe { QueryFullProcessImageNameW(p.0, PROCESS_NAME_WIN32, PWSTR(buf.as_mut_ptr()), &mut len) }.ok()?;
    Some(String::from_utf16_lossy(&buf[..len as usize]))
}

pub fn process_name(pid: u32) -> String {
    image_path(pid)
        .and_then(|p| p.rsplit(['\\', '/']).next().map(|s| s.to_string()))
        .unwrap_or_default()
}

pub fn pid_of(h: HWND) -> u32 {
    let mut pid = 0u32;
    unsafe { GetWindowThreadProcessId(h, Some(&mut pid)) };
    pid
}

pub fn title_of(h: HWND) -> String {
    let mut buf = [0u16; 512];
    let n = unsafe { GetWindowTextW(h, &mut buf) };
    if n <= 0 {
        return String::new();
    }
    String::from_utf16_lossy(&buf[..n as usize])
}

pub fn class_name(h: HWND) -> String {
    let mut buf = [0u16; 256];
    let n = unsafe { GetClassNameW(h, &mut buf) };
    if n <= 0 {
        return String::new();
    }
    String::from_utf16_lossy(&buf[..n as usize])
}

fn is_cloaked(h: HWND) -> bool {
    let mut cloaked: u32 = 0;
    let hr = unsafe {
        DwmGetWindowAttribute(
            h,
            DWMWA_CLOAKED,
            &mut cloaked as *mut u32 as *mut c_void,
            size_of::<u32>() as u32,
        )
    };
    hr.is_ok() && cloaked != 0
}

fn window_bounds(h: HWND) -> [i32; 4] {
    let _dpi = DpiGuard::per_monitor_v2();
    let mut r = RECT::default();
    let ok = unsafe {
        DwmGetWindowAttribute(
            h,
            DWMWA_EXTENDED_FRAME_BOUNDS,
            &mut r as *mut RECT as *mut c_void,
            size_of::<RECT>() as u32,
        )
    }
    .is_ok();
    if !ok {
        unsafe {
            let _ = GetWindowRect(h, &mut r);
        }
    }
    [r.left, r.top, r.right, r.bottom]
}

unsafe extern "system" fn collect_hwnd(h: HWND, lparam: LPARAM) -> BOOL {
    let out = unsafe { &mut *(lparam.0 as *mut Vec<HWND>) };
    out.push(h);
    BOOL(1)
}

pub fn owner_of(h: HWND) -> (u32, isize) {
    let pid = pid_of(h);
    let cls = class_name(h);
    if cls == winlist::FRAME_HOST_CLASS {
        if let Some(img) = image_path(pid)
            && winlist::is_frame_host_image(&img)
        {
            let mut children = Vec::<HWND>::new();
            let _ = unsafe { EnumChildWindows(Some(h), Some(collect_hwnd), LPARAM(&mut children as *mut _ as isize)) };
            for ch in children {
                let c_cls = class_name(ch);
                let c_pid = pid_of(ch);
                if c_cls == winlist::CORE_WINDOW_CLASS && c_pid != 0 && c_pid != pid {
                    return (c_pid, ch.0 as isize);
                }
            }
        }
    }
    (pid, h.0 as isize)
}

pub fn raw_windows() -> Vec<RawWindow> {
    let _dpi = DpiGuard::per_monitor_v2();
    let mut hwnds = Vec::<HWND>::new();
    let _ = unsafe { EnumWindows(Some(collect_hwnd), LPARAM(&mut hwnds as *mut _ as isize)) };
    let mut out = Vec::with_capacity(hwnds.len());
    for h in hwnds {
        let visible = unsafe { IsWindowVisible(h) }.as_bool();
        if !visible {
            continue;
        }
        let pid = pid_of(h);
        if pid == 0 {
            continue;
        }
        let cls = class_name(h);
        let title = title_of(h);
        let cloaked = is_cloaked(h);
        let iconic = unsafe { IsIconic(h) }.as_bool();
        let ex = unsafe { GetWindowLongPtrW(h, GWL_EXSTYLE) } as u32;
        let tool = (ex & WS_EX_TOOLWINDOW.0) != 0 && (ex & WS_EX_APPWINDOW.0) == 0;
        let bounds = window_bounds(h);

        let mut hosted = Vec::new();
        let mut frame_host = false;
        if cls == winlist::FRAME_HOST_CLASS {
            if let Some(img) = image_path(pid)
                && winlist::is_frame_host_image(&img)
            {
                frame_host = true;
                let mut children = Vec::<HWND>::new();
                let _ = unsafe { EnumChildWindows(Some(h), Some(collect_hwnd), LPARAM(&mut children as *mut _ as isize)) };
                for ch in children {
                    let c_cls = class_name(ch);
                    let c_pid = pid_of(ch);
                    hosted.push((c_cls, c_pid, ch.0 as isize));
                }
            }
        }

        out.push(RawWindow {
            hwnd: h.0 as isize,
            pid,
            visible,
            cloaked,
            iconic,
            tool,
            bounds,
            class: cls,
            title,
            hosted,
            frame_host,
        });
    }
    out
}

pub fn list_windows() -> Vec<WindowInfo> {
    raw_windows()
        .into_iter()
        .filter(|w| !w.cloaked && !w.tool && (!w.title.is_empty() || w.bounds[2] - w.bounds[0] > 40))
        .map(|w| {
            let (real_pid, _) = winlist::owner(&w);
            WindowInfo {
                hwnd: w.hwnd,
                pid: real_pid,
                title: w.title,
                class_name: w.class,
                bounds: w.bounds,
                visible: w.visible,
                iconic: w.iconic,
                process_name: process_name(real_pid),
            }
        })
        .collect()
}

pub fn active_window_meta() -> (String, u32, isize) {
    let fg = unsafe { GetForegroundWindow() };
    if fg.0.is_null() {
        return (String::new(), 0, 0);
    }
    let (pid, root_hwnd) = owner_of(fg);
    let mut title = title_of(fg);
    if title.is_empty() && root_hwnd != fg.0 as isize {
        title = title_of(hwnd_from(root_hwnd));
    }
    (title, pid, root_hwnd)
}

/// Return top-level shell container HWNDs for `@taskbar`, `@desktop`, or `@shell` UIA scoping.
pub fn shell_roots(include_taskbar: bool, include_desktop: bool) -> Vec<(isize, u32)> {
    let mut out: Vec<(isize, u32)> = Vec::new();
    let mut push_unique = |h: HWND| {
        if !h.0.is_null() {
            let raw = h.0 as isize;
            if !out.iter().any(|(existing, _)| *existing == raw) {
                out.push((raw, pid_of(h)));
            }
        }
    };

    unsafe {
        if include_taskbar {
            if let Ok(primary) = FindWindowExW(None, None, w!("Shell_TrayWnd"), None) {
                push_unique(primary);
            }
            let mut prev: Option<HWND> = None;
            while let Ok(sec) = FindWindowExW(None, prev, w!("Shell_SecondaryTrayWnd"), None) {
                if sec.0.is_null() {
                    break;
                }
                push_unique(sec);
                prev = Some(sec);
            }
        }

        if include_desktop {
            let mut found_desktop = false;
            if let Ok(progman) = FindWindowExW(None, None, w!("Progman"), None) {
                if !progman.0.is_null() {
                    if let Ok(def_view) = FindWindowExW(Some(progman), None, w!("SHELLDLL_DefView"), None) {
                        if !def_view.0.is_null() {
                            push_unique(def_view);
                            found_desktop = true;
                        }
                    }
                }
            }
            if !found_desktop {
                let mut prev: Option<HWND> = None;
                while let Ok(worker) = FindWindowExW(None, prev, w!("WorkerW"), None) {
                    if worker.0.is_null() {
                        break;
                    }
                    if let Ok(def_view) = FindWindowExW(Some(worker), None, w!("SHELLDLL_DefView"), None) {
                        if !def_view.0.is_null() {
                            push_unique(def_view);
                            found_desktop = true;
                            break;
                        }
                    }
                    prev = Some(worker);
                }
            }
            if !found_desktop {
                if let Ok(progman) = FindWindowExW(None, None, w!("Progman"), None) {
                    push_unique(progman);
                }
            }
        }
    }
    out
}

pub fn find_target(name: &str) -> Result<TargetBinding, String> {
    let wins = raw_windows();
    let start_fn = memo_start_time();
    for w in &wins {
        if w.cloaked || !w.visible {
            continue;
        }
        let (owner_pid, _) = winlist::owner(w);
        let pname = process_name(owner_pid);
        if winlist::match_title_or_process(w, name, &pname) {
            if let Some(st) = start_fn(owner_pid) {
                return Ok(TargetBinding {
                    pid: owner_pid,
                    start_time: st,
                });
            }
        }
    }
    Err("no_target_app".to_string())
}

pub fn is_foreground_match(
    fg_hwnd: isize,
    fg_pid: u32,
    fg_root: isize,
    target_hwnd: isize,
    target_pid: u32,
) -> bool {
    if fg_hwnd == 0 {
        return false;
    }
    if fg_hwnd == target_hwnd || (fg_root != 0 && fg_root == target_hwnd) {
        return true;
    }
    target_pid != 0 && fg_pid == target_pid
}

fn foreground_matches(target_hwnd: isize, target_pid: u32) -> bool {
    let fg = unsafe { GetForegroundWindow() };
    if fg.0.is_null() {
        return false;
    }
    let (fg_pid, fg_root) = owner_of(fg);
    is_foreground_match(fg.0 as isize, fg_pid, fg_root, target_hwnd, target_pid)
}

pub fn focus_window_by_title(query: &str) -> bool {
    let wins = raw_windows();
    for w in &wins {
        if w.cloaked || !w.visible {
            continue;
        }
        let (owner_pid, _) = winlist::owner(w);
        let pname = process_name(owner_pid);
        if winlist::match_title_or_process(w, query, &pname) {
            let h = hwnd_from(w.hwnd);
            unsafe {
                if IsIconic(h).as_bool() {
                    let _ = ShowWindow(h, SW_RESTORE);
                }
                let _ = SetForegroundWindow(h);
                if foreground_matches(w.hwnd, owner_pid) {
                    return true;
                }
                // Handle Windows foreground-activation lock & UWP ApplicationFrameWindow handoff cleanly.
                let fg = GetForegroundWindow();
                let fg_tid = if !fg.0.is_null() {
                    GetWindowThreadProcessId(fg, None)
                } else {
                    0
                };
                let cur_tid = GetCurrentThreadId();
                let attached = fg_tid != 0 && fg_tid != cur_tid && AttachThreadInput(cur_tid, fg_tid, true).as_bool();
                let _ = BringWindowToTop(h);
                let _ = SetForegroundWindow(h);
                if attached {
                    let _ = AttachThreadInput(cur_tid, fg_tid, false);
                }
                for _ in 0..10 {
                    if foreground_matches(w.hwnd, owner_pid) {
                        return true;
                    }
                    std::thread::sleep(std::time::Duration::from_millis(15));
                }
                return false;
            }
        }
    }
    false
}

#[cfg(test)]
mod tests {
    use super::is_foreground_match;

    #[test]
    fn foreground_match_handles_direct_root_and_uwp_owner() {
        assert!(is_foreground_match(100, 10, 100, 100, 10));
        assert!(is_foreground_match(200, 10, 100, 100, 20));
        assert!(is_foreground_match(200, 42, 300, 100, 42));
        assert!(!is_foreground_match(0, 42, 0, 100, 42));
        assert!(!is_foreground_match(999, 55, 999, 100, 42));
    }
}

pub fn focus_control_hwnd(top_hwnd: isize, pick_fn: &dyn Fn(&[isize], isize) -> isize) -> isize {
    let h = hwnd_from(top_hwnd);
    unsafe {
        let thread = GetWindowThreadProcessId(h, None);
        let mut gui = GUITHREADINFO {
            cbSize: size_of::<GUITHREADINFO>() as u32,
            ..Default::default()
        };
        if GetGUIThreadInfo(thread, &mut gui).is_ok() {
            let candidates = [gui.hwndFocus.0 as isize, gui.hwndCaret.0 as isize, gui.hwndActive.0 as isize];
            return pick_fn(&candidates, top_hwnd);
        }
    }
    top_hwnd
}
