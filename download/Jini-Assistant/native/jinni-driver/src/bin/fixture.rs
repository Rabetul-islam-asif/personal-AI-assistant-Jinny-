//! Offline Win32 UIA/Privacy/Capture test target with plain text field, ES_PASSWORD secret field, checkbox, and button.

#[cfg(not(windows))]
fn main() {
    eprintln!("jinni-fixture runs only on Windows");
    std::process::exit(2);
}

#[cfg(windows)]
fn main() {
    if let Err(e) = app::run() {
        eprintln!("jinni-fixture error: {e}");
        std::process::exit(1);
    }
}

#[cfg(windows)]
mod app {
    use std::io::Write;

    use windows::Win32::Foundation::{HWND, LPARAM, LRESULT, WPARAM};
    use windows::Win32::Graphics::Gdi::{COLOR_WINDOW, HBRUSH};
    use windows::Win32::System::LibraryLoader::GetModuleHandleW;
    use windows::Win32::UI::HiDpi::{DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2, SetProcessDpiAwarenessContext};
    use windows::Win32::UI::WindowsAndMessaging::{
        BN_CLICKED, BS_AUTOCHECKBOX, BS_PUSHBUTTON, CreateWindowExW, DefWindowProcW, DispatchMessageW, ES_AUTOHSCROLL,
        ES_PASSWORD, GetDlgItem, GetMessageW, GetWindowTextW, HMENU, IDC_ARROW, KillTimer, LoadCursorW, MSG,
        PostQuitMessage, RegisterClassW, SW_SHOW, SetTimer, ShowWindow, TranslateMessage, WINDOW_EX_STYLE,
        WINDOW_STYLE, WM_COMMAND, WM_DESTROY, WM_TIMER, WNDCLASSW, WS_BORDER, WS_CAPTION, WS_CHILD, WS_SYSMENU,
        WS_TABSTOP, WS_VISIBLE,
    };
    use windows::core::{PCWSTR, w};

    const NAME_ID: i32 = 1;
    const PASSWORD_ID: i32 = 2;
    const BUTTON_ID: i32 = 3;
    const CHECK_ID: i32 = 4;
    const SECRET: PCWSTR = w!("jinni-secret-9f2c");
    const LIFETIME_MS: u32 = 90_000;

    fn read_text(hwnd: HWND, id: i32) -> String {
        unsafe {
            let Ok(child) = GetDlgItem(Some(hwnd), id) else {
                return String::new();
            };
            let mut buf = [0u16; 256];
            let n = GetWindowTextW(child, &mut buf);
            String::from_utf16_lossy(&buf[..n.max(0) as usize])
        }
    }

    extern "system" fn wndproc(hwnd: HWND, msg: u32, wp: WPARAM, lp: LPARAM) -> LRESULT {
        match msg {
            WM_COMMAND
                if (wp.0 & 0xFFFF) as i32 == BUTTON_ID && ((wp.0 >> 16) & 0xFFFF) as u32 == BN_CLICKED =>
            {
                println!("pressed name={}", read_text(hwnd, NAME_ID));
                let _ = std::io::stdout().flush();
                LRESULT(0)
            }
            WM_TIMER => unsafe {
                let _ = KillTimer(Some(hwnd), 1);
                PostQuitMessage(0);
                LRESULT(0)
            },
            WM_DESTROY => unsafe {
                PostQuitMessage(0);
                LRESULT(0)
            },
            _ => unsafe { DefWindowProcW(hwnd, msg, wp, lp) },
        }
    }

    fn make_child(
        parent: HWND,
        class: PCWSTR,
        title: PCWSTR,
        style: u32,
        id: i32,
        rect: [i32; 4],
    ) -> windows::core::Result<HWND> {
        unsafe {
            CreateWindowExW(
                WINDOW_EX_STYLE(0),
                class,
                title,
                WS_CHILD | WS_VISIBLE | WINDOW_STYLE(style),
                rect[0],
                rect[1],
                rect[2],
                rect[3],
                Some(parent),
                Some(HMENU(id as isize as *mut _)),
                None,
                None,
            )
        }
    }

    pub fn run() -> windows::core::Result<()> {
        unsafe {
            let _ = SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
            let inst = GetModuleHandleW(None)?;
            let cls = w!("JinniFixtureWindow");
            let wc = WNDCLASSW {
                lpfnWndProc: Some(wndproc),
                hInstance: inst.into(),
                lpszClassName: cls,
                hCursor: LoadCursorW(None, IDC_ARROW)?,
                hbrBackground: HBRUSH((COLOR_WINDOW.0 + 1) as isize as *mut _),
                ..Default::default()
            };
            RegisterClassW(&wc);
            let hwnd = CreateWindowExW(
                WINDOW_EX_STYLE(0),
                cls,
                w!("Jinni Fixture"),
                WS_CAPTION | WS_SYSMENU | WS_VISIBLE,
                140,
                140,
                460,
                250,
                None,
                None,
                Some(inst.into()),
                None,
            )?;

            make_child(hwnd, w!("STATIC"), w!("Name"), 0, 100, [14, 16, 90, 22])?;
            make_child(
                hwnd,
                w!("EDIT"),
                w!(""),
                (WS_BORDER.0 | WS_TABSTOP.0 | ES_AUTOHSCROLL as u32) as u32,
                NAME_ID,
                [112, 14, 310, 26],
            )?;
            make_child(hwnd, w!("STATIC"), w!("Password"), 0, 101, [14, 54, 90, 22])?;
            let pw = make_child(
                hwnd,
                w!("EDIT"),
                SECRET,
                (WS_BORDER.0 | WS_TABSTOP.0 | ES_PASSWORD as u32 | ES_AUTOHSCROLL as u32) as u32,
                PASSWORD_ID,
                [112, 52, 310, 26],
            )?;
            let _ = pw;
            make_child(
                hwnd,
                w!("BUTTON"),
                w!("Remember session"),
                (WS_TABSTOP.0 | BS_AUTOCHECKBOX as u32) as u32,
                CHECK_ID,
                [112, 92, 220, 24],
            )?;
            make_child(
                hwnd,
                w!("BUTTON"),
                w!("Submit"),
                (WS_TABSTOP.0 | BS_PUSHBUTTON as u32) as u32,
                BUTTON_ID,
                [112, 134, 120, 32],
            )?;

            let _ = ShowWindow(hwnd, SW_SHOW);
            SetTimer(Some(hwnd), 1, LIFETIME_MS, None);
            println!("ready pid={} hwnd={}", std::process::id(), hwnd.0 as isize);
            let _ = std::io::stdout().flush();

            let mut msg = MSG::default();
            while GetMessageW(&mut msg, None, 0, 0).0 > 0 {
                let _ = TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
        }
        Ok(())
    }
}
