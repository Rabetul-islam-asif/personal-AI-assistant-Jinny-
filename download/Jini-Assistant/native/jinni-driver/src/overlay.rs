//! Click-through UpdateLayeredWindow Guide HUD powered by tiny-skia + cosmic-text + WDA_EXCLUDEFROMCAPTURE.

use std::ffi::c_void;
use std::sync::mpsc::{self, Sender};

use cosmic_text::{Attrs, Buffer, Color as CtColor, Family, FontSystem, Metrics, Shaping, SwashCache};
use serde::Deserialize;
use tiny_skia::{Color, Paint, PathBuilder, Pixmap, Stroke, Transform};
use windows::Win32::Foundation::{COLORREF, HWND, LPARAM, LRESULT, POINT, SIZE, WPARAM};
use windows::Win32::Graphics::Dwm::DwmFlush;
use windows::Win32::Graphics::Gdi::{
    AC_SRC_ALPHA, AC_SRC_OVER, BI_RGB, BITMAPINFO, BITMAPINFOHEADER, BLENDFUNCTION, CreateCompatibleDC,
    CreateDIBSection, DIB_RGB_COLORS, DeleteDC, DeleteObject, GetDC, ReleaseDC, SelectObject,
};
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::UI::WindowsAndMessaging::{
    CreateWindowExW, DefWindowProcW, DispatchMessageW, GetMessageW, HTTRANSPARENT, LoadCursorW, MSG, PeekMessageW,
    PM_REMOVE, PostMessageW, RegisterClassW, SW_HIDE, SW_SHOWNOACTIVATE, SetWindowDisplayAffinity, ShowWindow,
    TranslateMessage, ULW_ALPHA, UpdateLayeredWindow, WDA_EXCLUDEFROMCAPTURE, WM_NCHITTEST, WM_USER, WNDCLASSW,
    WS_EX_LAYERED, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST, WS_EX_TRANSPARENT, WS_POPUP, IDC_ARROW,
};
use windows::core::w;

use crate::input::virtual_bounds;
use crate::probe::DpiGuard;

const WM_APPLY_SHAPES: u32 = WM_USER + 41;
const WM_CLEAR_SHAPES: u32 = WM_USER + 42;

#[derive(Debug, Clone, Deserialize)]
pub struct OverlayShape {
    pub kind: String, // "box" | "circle" | "arrow" | "label"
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

enum OverlayMsg {
    Draw(Vec<OverlayShape>),
    Clear,
}

pub struct OverlayManager {
    tx: Sender<OverlayMsg>,
    hwnd_val: isize,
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

fn render_shapes_pixmap(
    vx: i32,
    vy: i32,
    w: u32,
    h: u32,
    shapes: &[OverlayShape],
    font_sys: &mut FontSystem,
    swash: &mut SwashCache,
) -> Option<Pixmap> {
    let mut pixmap = Pixmap::new(w.max(1), h.max(1))?;
    for sh in shapes {
        let (r, g, b, a) = parse_rgba(&sh.color);
        let mut stroke_paint = Paint::default();
        stroke_paint.set_color_rgba8(r, g, b, a);
        stroke_paint.anti_alias = true;
        let stroke = Stroke {
            width: sh.stroke_width.max(1.5),
            ..Default::default()
        };

        let mut text_anchor: Option<(f32, f32)> = None;

        if sh.kind == "box"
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
            text_anchor = Some((rect.x(), (rect.y() - 26.0).max(4.0)));
        } else if sh.kind == "circle"
            && let Some(pt) = sh.point
        {
            let cx = (pt[0] - vx as f64) as f32;
            let cy = (pt[1] - vy as f64) as f32;
            let rad = sh.radius.unwrap_or_else(|| sh.rect.map(|rc| rc[2] as f32 / 2.0).unwrap_or(20.0)).max(6.0);
            if let Some(path) = PathBuilder::from_circle(cx, cy, rad) {
                pixmap.stroke_path(&path, &stroke_paint, &stroke, Transform::identity(), None);
            }
            text_anchor = Some((cx + rad + 6.0, cy - 10.0));
        } else if sh.kind == "arrow"
            && let (Some(p1), Some(p2)) = (sh.point, sh.to_point)
        {
            let mut pb = PathBuilder::new();
            pb.move_to((p1[0] - vx as f64) as f32, (p1[1] - vy as f64) as f32);
            pb.line_to((p2[0] - vx as f64) as f32, (p2[1] - vy as f64) as f32);
            if let Some(path) = pb.finish() {
                pixmap.stroke_path(&path, &stroke_paint, &stroke, Transform::identity(), None);
            }
            text_anchor = Some(((p1[0] - vx as f64) as f32, (p1[1] - vy as f64) as f32 - 22.0));
        } else if let Some(pt) = sh.point {
            text_anchor = Some(((pt[0] - vx as f64) as f32, (pt[1] - vy as f64) as f32));
        }

        if !sh.text.trim().is_empty()
            && let Some((tx, ty)) = text_anchor
        {
            let mut buffer = Buffer::new(font_sys, Metrics::new(16.0, 22.0));
            buffer.set_size(font_sys, Some(420.0), Some(120.0));
            buffer.set_text(font_sys, sh.text.trim(), Attrs::new().family(Family::SansSerif), Shaping::Advanced);
            buffer.shape_until_scroll(font_sys, false);

            if let Some(pill) =
                tiny_skia::Rect::from_xywh(tx.max(2.0), ty.max(2.0), 260.0_f32.min((w as f32 - tx).max(1.0)), 26.0)
            {
                let mut bg = Paint::default();
                bg.set_color(Color::from_rgba8(14, 18, 28, 220));
                pixmap.fill_rect(pill, &bg, Transform::identity(), None);
            }

            let txt_col = CtColor::rgba(255, 255, 255, 255);
            buffer.draw(font_sys, swash, txt_col, |gx, gy, _gw, _gh, color| {
                let px = tx as i32 + gx + 8;
                let py = ty as i32 + gy + 3;
                if px >= 0 && py >= 0 && (px as u32) < w && (py as u32) < h && color.a() > 0 {
                    let idx = (py as usize * w as usize + px as usize) * 4;
                    let data = pixmap.data_mut();
                    let ca = color.a() as f32 / 255.0;
                    data[idx] = (color.r() as f32 * ca) as u8;
                    data[idx + 1] = (color.g() as f32 * ca) as u8;
                    data[idx + 2] = (color.b() as f32 * ca) as u8;
                    data[idx + 3] = color.a().max(data[idx + 3]);
                }
            });
        }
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
                    let _ = DwmFlush();
                }
                let _ = hwnd_tx.send(hwnd.0 as isize);
                if hwnd.0.is_null() {
                    return;
                }

                let mut font_sys = FontSystem::new();
                let mut swash = SwashCache::new();
                let mut msg = MSG::default();
                while GetMessageW(&mut msg, None, 0, 0).0 > 0 {
                    if msg.message == WM_APPLY_SHAPES || msg.message == WM_CLEAR_SHAPES {
                        while let Ok(cmd) = rx.try_recv() {
                            match cmd {
                                OverlayMsg::Clear => {
                                    let _ = ShowWindow(hwnd, SW_HIDE);
                                    let _ = DwmFlush();
                                }
                                OverlayMsg::Draw(shapes) => {
                                    let [vx, vy, vw, vh] = virtual_bounds();
                                    let cw = (vw as u32).clamp(1, 3840);
                                    let ch = (vh as u32).clamp(1, 2160);
                                    if let Some(pix) = render_shapes_pixmap(vx, vy, cw, ch, &shapes, &mut font_sys, &mut swash) {
                                        let _ = SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE);
                                        push_pixmap_to_hwnd(hwnd, vx, vy, &pix);
                                        let _ = ShowWindow(hwnd, SW_SHOWNOACTIVATE);
                                        let _ = DwmFlush();
                                    }
                                }
                            }
                        }
                    } else {
                        let _ = TranslateMessage(&msg);
                        DispatchMessageW(&msg);
                    }
                    while PeekMessageW(&mut msg, None, 0, 0, PM_REMOVE).as_bool() {
                        let _ = TranslateMessage(&msg);
                        DispatchMessageW(&msg);
                    }
                }
            });

        let hwnd_val = hwnd_rx.recv_timeout(std::time::Duration::from_secs(2)).unwrap_or(0);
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
}
