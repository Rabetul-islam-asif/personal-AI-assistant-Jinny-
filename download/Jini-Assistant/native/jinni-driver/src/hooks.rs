//! Dedicated WH_KEYBOARD_LL + WH_MOUSE_LL OS hook thread for Esc x2 KillSwitch & physical takeover detection.

use std::sync::atomic::{AtomicBool, AtomicU32, AtomicU64, Ordering};
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant};

use serde::Serialize;
use tokio::sync::broadcast;
use windows::Win32::Foundation::{HINSTANCE, LPARAM, LRESULT, WPARAM};
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::System::Threading::GetCurrentThreadId;
use windows::Win32::UI::WindowsAndMessaging::{
    CallNextHookEx, DispatchMessageW, GetMessageW, HC_ACTION, KBDLLHOOKSTRUCT, MSG, MSLLHOOKSTRUCT, PostThreadMessageW,
    SetWindowsHookExW, TranslateMessage, UnhookWindowsHookEx, WH_KEYBOARD_LL, WH_MOUSE_LL, WM_KEYDOWN, WM_KEYUP,
    WM_LBUTTONDOWN, WM_MBUTTONDOWN, WM_MOUSEMOVE, WM_MOUSEWHEEL, WM_QUIT, WM_RBUTTONDOWN, WM_SYSKEYDOWN, WM_SYSKEYUP,
};

use crate::input::EVENT_TAG;

const VK_ESCAPE: u32 = 0x1B;
const VK_MEDIA_PLAY_PAUSE: u32 = 0xB3;
const VK_GAMEPAD_FIRST: u32 = 0xC3;
const VK_GAMEPAD_LAST: u32 = 0xDA;
const ESC_WINDOW_SECS: f64 = 1.0;
const MOVE_DEADBAND_PX: i32 = 24;

/// Ignore latched media play/pause & gamepad controller VK codes that aren't human keyboard typing.
pub fn is_ignored_hook_vk(vk: u32) -> bool {
    vk == VK_MEDIA_PLAY_PAUSE || (VK_GAMEPAD_FIRST..=VK_GAMEPAD_LAST).contains(&vk)
}

#[derive(Debug, Clone, Serialize)]
pub struct HookEventMsg {
    pub kind: String, // "escape" | "key_down" | "mouse_move" | "mouse_click" | "mouse_wheel" | "hooks_lost"
    pub ts: f64,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub x: Option<i32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub y: Option<i32>,
    pub detail: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Pumped {
    Message,
    Quit,
    Failed,
}

pub fn pumped(ret: i32) -> Pumped {
    match ret {
        0 => Pumped::Quit,
        -1 => Pumped::Failed,
        _ => Pumped::Message,
    }
}

struct ArbiterState {
    last_esc: Option<Instant>,
    last_move: Option<(i32, i32)>,
}

static ARBITER: OnceLock<Mutex<ArbiterState>> = OnceLock::new();
static TX_BUS: OnceLock<broadcast::Sender<HookEventMsg>> = OnceLock::new();
static LOST: AtomicBool = AtomicBool::new(false);
static THREAD_ID: AtomicU32 = AtomicU32::new(0);
static USER_INPUT_SEQ: AtomicU64 = AtomicU64::new(0);

pub fn user_input_seq() -> u64 {
    USER_INPUT_SEQ.load(Ordering::Acquire)
}

#[cfg(test)]
pub(crate) fn bump_user_input_seq() -> u64 {
    USER_INPUT_SEQ.fetch_add(1, Ordering::AcqRel) + 1
}

fn emit(kind: &str, x: Option<i32>, y: Option<i32>, detail: &str) {
    if let Some(tx) = TX_BUS.get() {
        let _ = tx.send(HookEventMsg {
            kind: kind.to_string(),
            ts: crate::protocol::now_secs(),
            x,
            y,
            detail: detail.to_string(),
        });
    }
}

fn observe_key(wparam: u32, vk: u32, extra: usize) {
    if extra == EVENT_TAG {
        return;
    }
    if wparam != WM_KEYDOWN && wparam != WM_SYSKEYDOWN {
        let _ = WM_KEYUP;
        let _ = WM_SYSKEYUP;
        return;
    }
    if is_ignored_hook_vk(vk) {
        return;
    }
    USER_INPUT_SEQ.fetch_add(1, Ordering::AcqRel);
    if vk == VK_ESCAPE {
        let now = Instant::now();
        let mtx = ARBITER.get_or_init(|| {
            Mutex::new(ArbiterState {
                last_esc: None,
                last_move: None,
            })
        });
        if let Ok(mut st) = mtx.lock() {
            if let Some(prev) = st.last_esc
                && now.duration_since(prev).as_secs_f64() <= ESC_WINDOW_SECS
            {
                st.last_esc = None;
                emit("escape", None, None, "Hardware Esc pressed twice within 1.0s");
                return;
            }
            st.last_esc = Some(now);
            emit("escape", None, None, "Hardware Esc key pressed");
        }
    } else {
        emit("key_down", None, None, "Physical key press detected");
    }
}

fn observe_mouse(wparam: u32, x: i32, y: i32, extra: usize) {
    if extra == EVENT_TAG {
        return;
    }
    match wparam {
        WM_LBUTTONDOWN | WM_RBUTTONDOWN | WM_MBUTTONDOWN => {
            USER_INPUT_SEQ.fetch_add(1, Ordering::AcqRel);
            emit("mouse_click", Some(x), Some(y), "Physical mouse click detected");
        }
        WM_MOUSEWHEEL => {
            USER_INPUT_SEQ.fetch_add(1, Ordering::AcqRel);
            emit("mouse_wheel", Some(x), Some(y), "Physical mouse wheel detected");
        }
        WM_MOUSEMOVE => {
            let mtx = ARBITER.get_or_init(|| {
                Mutex::new(ArbiterState {
                    last_esc: None,
                    last_move: None,
                })
            });
            if let Ok(mut st) = mtx.lock() {
                if let Some((lx, ly)) = st.last_move {
                    if (x - lx).abs() >= MOVE_DEADBAND_PX || (y - ly).abs() >= MOVE_DEADBAND_PX {
                        st.last_move = Some((x, y));
                        USER_INPUT_SEQ.fetch_add(1, Ordering::AcqRel);
                        emit("mouse_move", Some(x), Some(y), "Physical pointer move exceeded deadband");
                    }
                } else {
                    st.last_move = Some((x, y));
                }
            }
        }
        _ => {}
    }
}

unsafe extern "system" fn kb_proc(code: i32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    if code == HC_ACTION as i32 {
        let k = unsafe { &*(lparam.0 as *const KBDLLHOOKSTRUCT) };
        observe_key(wparam.0 as u32, k.vkCode, k.dwExtraInfo);
    }
    unsafe { CallNextHookEx(None, code, wparam, lparam) }
}

unsafe extern "system" fn mouse_proc(code: i32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    if code == HC_ACTION as i32 {
        let m = unsafe { &*(lparam.0 as *const MSLLHOOKSTRUCT) };
        observe_mouse(wparam.0 as u32, m.pt.x, m.pt.y, m.dwExtraInfo);
    }
    unsafe { CallNextHookEx(None, code, wparam, lparam) }
}

#[derive(Clone)]
pub struct HookMonitor {
    rx: broadcast::Sender<HookEventMsg>,
}

impl HookMonitor {
    pub fn start() -> Self {
        let tx = TX_BUS
            .get_or_init(|| {
                let (s, _) = broadcast::channel(64);
                s
            })
            .clone();
        if THREAD_ID.load(Ordering::SeqCst) == 0 {
            let _ = std::thread::Builder::new()
                .name("jinni-ll-hooks".into())
                .spawn(move || unsafe {
                    let tid = GetCurrentThreadId();
                    THREAD_ID.store(tid, Ordering::SeqCst);
                    let module = GetModuleHandleW(None).ok().map(|m| HINSTANCE(m.0));
                    let kb = SetWindowsHookExW(WH_KEYBOARD_LL, Some(kb_proc), module, 0);
                    let ms = SetWindowsHookExW(WH_MOUSE_LL, Some(mouse_proc), module, 0);
                    if kb.is_err() || ms.is_err() {
                        LOST.store(true, Ordering::SeqCst);
                        emit("hooks_lost", None, None, "Failed to install low-level hooks");
                    } else {
                        let mut msg = MSG::default();
                        loop {
                            let r = GetMessageW(&mut msg, None, 0, 0).0;
                            match pumped(r) {
                                Pumped::Message => {
                                    let _ = TranslateMessage(&msg);
                                    DispatchMessageW(&msg);
                                }
                                Pumped::Quit => break,
                                Pumped::Failed => {
                                    LOST.store(true, Ordering::SeqCst);
                                    emit("hooks_lost", None, None, "GetMessageW failed on hook pump");
                                    break;
                                }
                            }
                        }
                    }
                    if let Ok(h) = kb {
                        let _ = UnhookWindowsHookEx(h);
                    }
                    if let Ok(h) = ms {
                        let _ = UnhookWindowsHookEx(h);
                    }
                    THREAD_ID.store(0, Ordering::SeqCst);
                });
            std::thread::sleep(Duration::from_millis(20));
        }
        Self { rx: tx }
    }

    pub fn subscribe(&self) -> broadcast::Receiver<HookEventMsg> {
        self.rx.subscribe()
    }

    pub fn is_healthy(&self) -> bool {
        !LOST.load(Ordering::SeqCst) && THREAD_ID.load(Ordering::SeqCst) != 0
    }

    pub fn stop(&self) {
        let tid = THREAD_ID.load(Ordering::SeqCst);
        if tid != 0 {
            unsafe {
                let _ = PostThreadMessageW(tid, WM_QUIT, WPARAM(0), LPARAM(0));
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn getmessage_sentinel_distinguishes_quit_and_error() {
        assert_eq!(pumped(1), Pumped::Message);
        assert_eq!(pumped(0), Pumped::Quit);
        assert_eq!(pumped(-1), Pumped::Failed);
    }

    #[test]
    fn media_play_pause_and_gamepad_vks_are_ignored() {
        assert!(is_ignored_hook_vk(0xB3));
        assert!(is_ignored_hook_vk(0xC3));
        assert!(is_ignored_hook_vk(0xDA));
        assert!(!is_ignored_hook_vk(0x1B));
        assert!(!is_ignored_hook_vk(0x41));
        assert!(!is_ignored_hook_vk(0xB2));
        assert!(!is_ignored_hook_vk(0xDB));
    }
}
