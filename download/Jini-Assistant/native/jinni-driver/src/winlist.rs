//! Pure top-level window identity, Store CoreWindow attribution, and layout helpers.

use serde::{Deserialize, Serialize};

pub const FRAME_HOST_CLASS: &str = "ApplicationFrameWindow";
pub const CORE_WINDOW_CLASS: &str = "Windows.UI.Core.CoreWindow";
pub const FRAME_HOST_IMAGE: &str = "ApplicationFrameHost.exe";

pub const SHELL_CLASSES: [&str; 5] = [
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "#32769",
];

pub const FOLDER_CLASSES: [&str; 2] = ["CabinetWClass", "ExploreWClass"];

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub struct TargetBinding {
    pub pid: u32,
    pub start_time: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct WindowInfo {
    pub hwnd: isize,
    pub pid: u32,
    pub title: String,
    pub class_name: String,
    pub bounds: [i32; 4], // [left, top, right, bottom] physical pixels
    pub visible: bool,
    pub iconic: bool,
    pub process_name: String,
}

#[derive(Debug, Clone, Default, PartialEq)]
pub struct RawWindow {
    pub hwnd: isize,
    pub pid: u32,
    pub visible: bool,
    pub cloaked: bool,
    pub iconic: bool,
    pub tool: bool,
    pub bounds: [i32; 4],
    pub class: String,
    pub title: String,
    pub hosted: Vec<(String, u32, isize)>,
    pub frame_host: bool,
}

pub fn filetime(low: u32, high: u32) -> u64 {
    ((high as u64) << 32) | (low as u64)
}

pub fn is_shell_window(class: &str) -> bool {
    SHELL_CLASSES.contains(&class)
}

pub fn is_frame_host_image(image_path: &str) -> bool {
    image_path
        .rsplit(['\\', '/'])
        .next()
        .is_some_and(|f| f.eq_ignore_ascii_case(FRAME_HOST_IMAGE))
}

/// Resolve a Store (UWP) ApplicationFrameWindow back to its child CoreWindow PID & HWND.
pub fn owner(w: &RawWindow) -> (u32, isize) {
    if w.class == FRAME_HOST_CLASS && w.frame_host {
        if let Some((_, pid, hwnd)) = w
            .hosted
            .iter()
            .find(|(class, pid, _)| class == CORE_WINDOW_CLASS && *pid != 0 && *pid != w.pid)
        {
            return (*pid, *hwnd);
        }
    }
    (w.pid, w.hwnd)
}

/// Filter windows UIA traverses for a target app: omit Explorer desktop/taskbar shells when a folder window exists.
pub fn ax_windows(windows: &[(isize, &str)]) -> Vec<isize> {
    let has_folder = windows.iter().any(|(_, class)| FOLDER_CLASSES.contains(class));
    windows
        .iter()
        .filter(|(_, class)| !has_folder || !(class.is_empty() || is_shell_window(class)))
        .map(|(h, _)| *h)
        .collect()
}

/// Return non-iconic, visible, non-cloaked top-level HWNDs + rects belonging to `target` in bottom-to-top paint order.
pub fn paint_order(windows: &[RawWindow], target: TargetBinding, start_of_pid: &dyn Fn(u32) -> Option<u64>) -> Vec<(isize, [f64; 4])> {
    let mut matching: Vec<(isize, [f64; 4])> = Vec::new();
    for w in windows {
        if !w.visible || w.cloaked || w.iconic {
            continue;
        }
        let width = w.bounds[2] - w.bounds[0];
        let height = w.bounds[3] - w.bounds[1];
        if width <= 0 || height <= 0 {
            continue;
        }
        let (owner_pid, _) = owner(w);
        if owner_pid != target.pid {
            continue;
        }
        if start_of_pid(owner_pid) != Some(target.start_time) {
            continue;
        }
        matching.push((
            w.hwnd,
            [
                w.bounds[0] as f64,
                w.bounds[1] as f64,
                width as f64,
                height as f64,
            ],
        ));
    }
    // `EnumWindows` returns top-most first; reverse so bottom-most composites first cleanly.
    matching.reverse();
    matching
}

pub fn stale_monitor_keys(old: &[(isize, [i32; 4])], new: &[(isize, [i32; 4])]) -> Vec<isize> {
    let mut stale = Vec::new();
    for (i, (handle, rect)) in old.iter().enumerate() {
        let survives = new.get(i).is_some_and(|(h, r)| h == handle && r == rect);
        if !survives {
            stale.push(-((i as isize) + 1));
        }
    }
    stale
}

pub fn first_window(candidates: &[isize], fallback: isize) -> isize {
    candidates.iter().copied().find(|&h| h != 0).unwrap_or(fallback)
}

pub fn match_title_or_process(w: &RawWindow, query: &str, proc_name: &str) -> bool {
    let q = query.trim().to_ascii_lowercase();
    if q.is_empty() {
        return false;
    }
    w.title.to_ascii_lowercase().contains(&q) || proc_name.to_ascii_lowercase().contains(&q)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn uwp_frame_host_resolves_to_core_window_child() {
        let raw = RawWindow {
            hwnd: 100,
            pid: 500,
            visible: true,
            class: FRAME_HOST_CLASS.into(),
            frame_host: true,
            hosted: vec![(CORE_WINDOW_CLASS.into(), 900, 200)],
            bounds: [0, 0, 800, 600],
            ..Default::default()
        };
        assert_eq!(owner(&raw), (900, 200));
    }

    #[test]
    fn spoofed_frame_host_class_without_exe_match_is_not_reattributed() {
        let raw = RawWindow {
            hwnd: 100,
            pid: 500,
            visible: true,
            class: FRAME_HOST_CLASS.into(),
            frame_host: false,
            hosted: vec![(CORE_WINDOW_CLASS.into(), 900, 200)],
            ..Default::default()
        };
        assert_eq!(owner(&raw), (500, 100));
    }

    #[test]
    fn ax_windows_excludes_desktop_shell_when_folder_open() {
        let wins = [
            (1, "CabinetWClass"),
            (2, "Progman"),
            (3, "Shell_TrayWnd"),
            (4, ""),
        ];
        assert_eq!(ax_windows(&wins), vec![1]);
    }
}
