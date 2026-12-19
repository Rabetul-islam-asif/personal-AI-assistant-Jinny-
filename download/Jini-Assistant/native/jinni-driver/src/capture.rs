//! D3D11 Windows.Graphics.Capture (persistent frame pools + Private Mode compositing) with GDI monitor fallback.

use std::collections::HashMap;
use std::ffi::c_void;
use std::time::{Duration, Instant};

use serde::Serialize;
use windows::Graphics::Capture::{Direct3D11CaptureFramePool, GraphicsCaptureItem, GraphicsCaptureSession};
use windows::Graphics::DirectX::Direct3D11::IDirect3DDevice;
use windows::Graphics::DirectX::DirectXPixelFormat;
use windows::Graphics::SizeInt32;
use windows::Win32::Foundation::{HMODULE, LPARAM, RECT};
use windows::Win32::Graphics::Direct3D::D3D_DRIVER_TYPE_HARDWARE;
use windows::Win32::Graphics::Direct3D11::{
    D3D11_CPU_ACCESS_READ, D3D11_CREATE_DEVICE_BGRA_SUPPORT, D3D11_MAP_READ, D3D11_MAPPED_SUBRESOURCE,
    D3D11_SDK_VERSION, D3D11_TEXTURE2D_DESC, D3D11_USAGE_STAGING, D3D11CreateDevice, ID3D11Device, ID3D11DeviceContext,
    ID3D11Multithread, ID3D11Texture2D,
};
use windows::Win32::Graphics::Dxgi::IDXGIDevice;
use windows::Win32::Graphics::Gdi::{
    BI_RGB, BITMAPINFO, BITMAPINFOHEADER, BitBlt, CAPTUREBLT, CreateCompatibleBitmap, CreateCompatibleDC,
    DIB_RGB_COLORS, DeleteDC, DeleteObject, EnumDisplayMonitors, GetDC, GetDIBits, GetMonitorInfoW, HDC, HMONITOR,
    MONITORINFO, MONITORINFOEXW, ReleaseDC, SRCCOPY, SelectObject,
};
use windows::Win32::System::WinRT::Direct3D11::{CreateDirect3D11DeviceFromDXGIDevice, IDirect3DDxgiInterfaceAccess};
use windows::Win32::System::WinRT::Graphics::Capture::IGraphicsCaptureItemInterop;
use windows::Win32::UI::HiDpi::{GetDpiForMonitor, MDT_EFFECTIVE_DPI};
use windows::Win32::UI::WindowsAndMessaging::MONITORINFOF_PRIMARY;
use windows::core::{BOOL, Interface};

use crate::frame::{self, Bgra, Layer};
use crate::jpeg::{DEFAULT_QUALITY, JpegEncoder};
use crate::probe;
use crate::winlist;

const PIXEL_FORMAT: DirectXPixelFormat = DirectXPixelFormat::B8G8R8A8UIntNormalized;
const FIRST_FRAME_TIMEOUT: Duration = Duration::from_secs(2);

#[derive(Debug, Clone, Serialize)]
pub struct DisplayInfo {
    pub id: String,
    pub index: u32,
    pub bounds: [i32; 4], // [x, y, w, h]
    pub scale: f64,
    pub primary: bool,
}

pub struct SnapshotOutput {
    pub seq: u32,
    pub width: u32,
    pub height: u32,
    pub scale: f64,
    pub jpeg_bytes: Vec<u8>,
    pub digest: String,
    pub dirty_box: Option<[u32; 4]>,
    pub active_window_title: String,
    pub active_window_pid: u32,
    pub private_mode: bool,
    pub capture_api: String,
}

struct D3dContext {
    device: ID3D11Device,
    context: ID3D11DeviceContext,
    winrt: IDirect3DDevice,
}

impl D3dContext {
    fn new() -> Result<Self, String> {
        let mut device: Option<ID3D11Device> = None;
        let mut context: Option<ID3D11DeviceContext> = None;
        unsafe {
            D3D11CreateDevice(
                None,
                D3D_DRIVER_TYPE_HARDWARE,
                HMODULE::default(),
                D3D11_CREATE_DEVICE_BGRA_SUPPORT,
                None,
                D3D11_SDK_VERSION,
                Some(&mut device),
                None,
                Some(&mut context),
            )
        }
        .map_err(|e| format!("capture: D3D11CreateDevice: {e}"))?;
        let device = device.ok_or("capture: missing D3D11 device")?;
        let context = context.ok_or("capture: missing D3D11 context")?;
        if let Ok(mt) = context.cast::<ID3D11Multithread>() {
            unsafe {
                let _ = mt.SetMultithreadProtected(true);
            }
        }
        let dxgi: IDXGIDevice = device.cast().map_err(|e| format!("capture: DXGI cast: {e}"))?;
        let winrt: IDirect3DDevice = unsafe { CreateDirect3D11DeviceFromDXGIDevice(&dxgi) }
            .and_then(|i| i.cast())
            .map_err(|e| format!("capture: WinRT D3D device: {e}"))?;
        Ok(Self { device, context, winrt })
    }

    fn read_texture(&self, texture: &ID3D11Texture2D, size: SizeInt32) -> Result<Bgra, String> {
        unsafe {
            let mut desc = D3D11_TEXTURE2D_DESC::default();
            texture.GetDesc(&mut desc);
            desc.Usage = D3D11_USAGE_STAGING;
            desc.BindFlags = 0;
            desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ.0 as u32;
            desc.MiscFlags = 0;
            let mut staging: Option<ID3D11Texture2D> = None;
            self.device
                .CreateTexture2D(&desc, None, Some(&mut staging))
                .map_err(|e| format!("capture: staging texture: {e}"))?;
            let staging = staging.ok_or("capture: no staging texture")?;
            self.context.CopyResource(&staging, texture);
            let mut mapped = D3D11_MAPPED_SUBRESOURCE::default();
            self.context
                .Map(&staging, 0, D3D11_MAP_READ, 0, Some(&mut mapped))
                .map_err(|e| format!("capture: Map staging: {e}"))?;
            let w = (size.Width.max(1) as u32).min(desc.Width);
            let h = (size.Height.max(1) as u32).min(desc.Height);
            let pitch = mapped.RowPitch as usize;
            let row = (w as usize) * 4;
            let img = if mapped.pData.is_null() || h == 0 || pitch < row {
                Err("capture: invalid mapped texture bounds".into())
            } else {
                let len = pitch * ((h as usize) - 1) + row;
                let slice = std::slice::from_raw_parts(mapped.pData as *const u8, len);
                Bgra::from_rows(w, h, pitch, slice)
            };
            self.context.Unmap(&staging, 0);
            img
        }
    }
}

struct CaptureStream {
    pool: Direct3D11CaptureFramePool,
    session: GraphicsCaptureSession,
    size: SizeInt32,
    last: Option<Bgra>,
    last_at: Option<Instant>,
}

impl CaptureStream {
    fn open(d3d: &D3dContext, item: GraphicsCaptureItem) -> Result<Self, String> {
        let size = item.Size().map_err(|e| format!("capture: item.Size: {e}"))?;
        let pool = Direct3D11CaptureFramePool::CreateFreeThreaded(&d3d.winrt, PIXEL_FORMAT, 2, size)
            .map_err(|e| format!("capture: CreateFreeThreaded: {e}"))?;
        let session = pool
            .CreateCaptureSession(&item)
            .map_err(|e| format!("capture: CreateCaptureSession: {e}"))?;
        // Suppress yellow Windows capture border if supported on OS build.
        let _ = session.SetIsBorderRequired(false);
        session
            .StartCapture()
            .map_err(|e| format!("capture: StartCapture: {e}"))?;
        Ok(Self {
            pool,
            session,
            size,
            last: None,
            last_at: None,
        })
    }

    fn latest(&mut self, d3d: &D3dContext) -> Result<&Bgra, String> {
        let stale = self
            .last_at
            .map(|t| t.elapsed() > Duration::from_millis(150))
            .unwrap_or(true);
        let deadline = Instant::now()
            + if self.last.is_none() {
                FIRST_FRAME_TIMEOUT
            } else if stale {
                Duration::from_millis(48)
            } else {
                Duration::ZERO
            };
        let mut got_new = false;
        loop {
            let mut newest = None;
            while let Ok(f) = self.pool.TryGetNextFrame() {
                if let Some(old) = newest.replace(f) {
                    let _ = old.Close();
                }
            }
            if let Some(f) = newest {
                let content = f.ContentSize().map_err(|e| format!("capture: ContentSize: {e}"))?;
                if !frame::has_pixels(content.Width, content.Height) {
                    let _ = f.Close();
                } else {
                    let surface = f.Surface().map_err(|e| format!("capture: Surface: {e}"))?;
                    let access: IDirect3DDxgiInterfaceAccess =
                        surface.cast().map_err(|e| format!("capture: interface access: {e}"))?;
                    let texture: ID3D11Texture2D = unsafe { access.GetInterface() }
                        .map_err(|e| format!("capture: texture GetInterface: {e}"))?;
                    let img = d3d.read_texture(&texture, content);
                    let _ = f.Close();
                    if content.Width != self.size.Width || content.Height != self.size.Height {
                        let _ = self.pool.Recreate(&d3d.winrt, PIXEL_FORMAT, 2, content);
                        self.size = content;
                    }
                    self.last = Some(img?);
                    self.last_at = Some(Instant::now());
                    got_new = true;
                }
            }
            if got_new || (self.last.is_some() && !stale) || Instant::now() >= deadline {
                break;
            }
            std::thread::sleep(Duration::from_millis(8));
        }
        self.last
            .as_ref()
            .ok_or_else(|| "capture: WGC timed out waiting for frame".into())
    }
}

impl Drop for CaptureStream {
    fn drop(&mut self) {
        let _ = self.session.Close();
        let _ = self.pool.Close();
    }
}

#[derive(Clone)]
struct MonitorRecord {
    handle: HMONITOR,
    id: String,
    rect: [i32; 4], // [left, top, right, bottom]
    scale: f64,
    primary: bool,
}

unsafe extern "system" fn collect_monitor(m: HMONITOR, _: HDC, _: *mut RECT, lparam: LPARAM) -> BOOL {
    let out = unsafe { &mut *(lparam.0 as *mut Vec<MonitorRecord>) };
    let mut info = MONITORINFOEXW::default();
    info.monitorInfo.cbSize = size_of::<MONITORINFOEXW>() as u32;
    if unsafe { GetMonitorInfoW(m, &mut info as *mut _ as *mut MONITORINFO) }.as_bool() {
        let mut dpi_x = 96u32;
        let mut dpi_y = 96u32;
        let _ = unsafe { GetDpiForMonitor(m, MDT_EFFECTIVE_DPI, &mut dpi_x, &mut dpi_y) };
        let scale = (dpi_x as f64) / 96.0;
        let end = info.szDevice.iter().position(|&c| c == 0).unwrap_or(info.szDevice.len());
        let id = String::from_utf16_lossy(&info.szDevice[..end]);
        let r = info.monitorInfo.rcMonitor;
        out.push(MonitorRecord {
            handle: m,
            id,
            rect: [r.left, r.top, r.right, r.bottom],
            scale: if scale > 0.0 { scale } else { 1.0 },
            primary: (info.monitorInfo.dwFlags & MONITORINFOF_PRIMARY) != 0,
        });
    }
    BOOL(1)
}

fn enumerate_monitors() -> Vec<MonitorRecord> {
    let _dpi = probe::DpiGuard::per_monitor_v2();
    let mut found = Vec::<MonitorRecord>::new();
    let _ = unsafe { EnumDisplayMonitors(None, None, Some(collect_monitor), LPARAM(&mut found as *mut _ as isize)) };
    found.sort_by_key(|m| (!m.primary, m.rect[0], m.rect[1]));
    found
}

fn gdi_grab_rect(rect: [i32; 4]) -> Result<Bgra, String> {
    let _dpi = probe::DpiGuard::per_monitor_v2();
    let x = rect[0];
    let y = rect[1];
    let w = (rect[2] - rect[0]).max(1);
    let h = (rect[3] - rect[1]).max(1);
    unsafe {
        let hdc_screen = GetDC(None);
        if hdc_screen.0.is_null() {
            return Err("capture: GetDC failed".into());
        }
        let hdc_mem = CreateCompatibleDC(Some(hdc_screen));
        let hbm = CreateCompatibleBitmap(hdc_screen, w, h);
        let old = SelectObject(hdc_mem, hbm.into());
        let bit_ok = BitBlt(hdc_mem, 0, 0, w, h, Some(hdc_screen), x, y, SRCCOPY | CAPTUREBLT).is_ok();
        let mut bi = BITMAPINFO {
            bmiHeader: BITMAPINFOHEADER {
                biSize: size_of::<BITMAPINFOHEADER>() as u32,
                biWidth: w,
                biHeight: -h, // top-down BGRA
                biPlanes: 1,
                biBitCount: 32,
                biCompression: BI_RGB.0,
                ..Default::default()
            },
            ..Default::default()
        };
        let mut buf = vec![0u8; (w as usize) * (h as usize) * 4];
        let lines = GetDIBits(
            hdc_mem,
            hbm,
            0,
            h as u32,
            Some(buf.as_mut_ptr() as *mut c_void),
            &mut bi,
            DIB_RGB_COLORS,
        );
        SelectObject(hdc_mem, old);
        let _ = DeleteObject(hbm.into());
        let _ = DeleteDC(hdc_mem);
        ReleaseDC(None, hdc_screen);
        if !bit_ok || lines == 0 {
            return Err("capture: BitBlt/GetDIBits failed".into());
        }
        Ok(Bgra {
            width: w as u32,
            height: h as u32,
            data: buf,
        })
    }
}

pub struct WinCapture {
    d3d: Option<D3dContext>,
    jpeg: JpegEncoder,
    monitors: Vec<MonitorRecord>,
    streams: HashMap<isize, CaptureStream>,
    prev_frame: Option<Bgra>,
    seq: u32,
}

impl WinCapture {
    pub fn new() -> Result<Self, String> {
        let wgc_ok = GraphicsCaptureSession::IsSupported().unwrap_or(false);
        let d3d = if wgc_ok { D3dContext::new().ok() } else { None };
        let jpeg = JpegEncoder::new()?;
        let monitors = enumerate_monitors();
        Ok(Self {
            d3d,
            jpeg,
            monitors,
            streams: HashMap::new(),
            prev_frame: None,
            seq: 0,
        })
    }

    pub fn wgc_active(&self) -> bool {
        self.d3d.is_some()
    }

    pub fn displays(&mut self) -> Vec<DisplayInfo> {
        self.refresh_layout();
        self.monitors
            .iter()
            .enumerate()
            .map(|(i, m)| DisplayInfo {
                id: m.id.clone(),
                index: (i as u32) + 1,
                bounds: [
                    m.rect[0],
                    m.rect[1],
                    (m.rect[2] - m.rect[0]).max(1),
                    (m.rect[3] - m.rect[1]).max(1),
                ],
                scale: m.scale,
                primary: m.primary,
            })
            .collect()
    }

    fn refresh_layout(&mut self) {
        let fresh = enumerate_monitors();
        if fresh.is_empty() {
            return;
        }
        let old_p: Vec<(isize, [i32; 4])> = self.monitors.iter().map(|m| (m.handle.0 as isize, m.rect)).collect();
        let new_p: Vec<(isize, [i32; 4])> = fresh.iter().map(|m| (m.handle.0 as isize, m.rect)).collect();
        for key in winlist::stale_monitor_keys(&old_p, &new_p) {
            self.streams.remove(&key);
        }
        self.monitors = fresh;
    }

    fn interop() -> Result<IGraphicsCaptureItemInterop, String> {
        windows::core::factory::<GraphicsCaptureItem, IGraphicsCaptureItemInterop>()
            .map_err(|e| format!("capture: WGC interop: {e}"))
    }

    fn capture_monitor_wgc(&mut self, display_idx: u32) -> Result<(Bgra, f64), String> {
        let Some(d3d) = self.d3d.as_ref() else {
            return Err("capture: D3D11/WGC unavailable".into());
        };
        let mon = self
            .monitors
            .get(display_idx.saturating_sub(1) as usize)
            .ok_or("capture: unknown display index")?
            .clone();
        let key = -(display_idx as isize);
        if !self.streams.contains_key(&key) {
            let interop = Self::interop()?;
            let item: GraphicsCaptureItem =
                unsafe { interop.CreateForMonitor(mon.handle) }.map_err(|e| format!("capture: CreateForMonitor: {e}"))?;
            self.streams.insert(key, CaptureStream::open(d3d, item)?);
        }
        let stream = self.streams.get_mut(&key).unwrap();
        let was_stale = stream
            .last_at
            .map(|t| t.elapsed() > Duration::from_millis(200))
            .unwrap_or(false);
        // When WGC has been idle (>200ms), its free-threaded 2-frame ring buffer can still hold
        // an older queued frame from before a click/tab switch. Drain stale frames and grab live
        // compositor pixels via GDI instead of returning a buffered frame.
        if was_stale {
            while let Ok(f) = stream.pool.TryGetNextFrame() {
                let _ = f.Close();
            }
            if let Ok(fresh) = gdi_grab_rect(mon.rect) {
                stream.last = Some(fresh.clone());
                stream.last_at = Some(Instant::now());
                return Ok((fresh, mon.scale));
            }
        }
        let wgc_img = stream.latest(d3d)?.clone();
        Ok((wgc_img, mon.scale))
    }

    fn capture_window_wgc(&mut self, hwnd_raw: isize) -> Result<Bgra, String> {
        let Some(d3d) = self.d3d.as_ref() else {
            return Err("capture: Private Mode requires WGC D3D11".into());
        };
        if !self.streams.contains_key(&hwnd_raw) {
            let interop = Self::interop()?;
            let item: GraphicsCaptureItem = unsafe { interop.CreateForWindow(probe::hwnd_from(hwnd_raw)) }
                .map_err(|e| format!("capture: CreateForWindow: {e}"))?;
            self.streams.insert(hwnd_raw, CaptureStream::open(d3d, item)?);
        }
        let stream = self.streams.get_mut(&hwnd_raw).unwrap();
        Ok(stream.latest(d3d)?.clone())
    }

    pub fn snapshot(&mut self, target_app: Option<&str>, private_mode: bool, quality: f32) -> Result<SnapshotOutput, String> {
        self.refresh_layout();
        let (active_title, active_pid, _) = probe::active_window_meta();

        let (raw_img, scale, api_label) = if private_mode {
            let target_name = target_app
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .ok_or("no_target_app")?;
            let binding = probe::find_target(target_name)?;
            let wins = probe::raw_windows();
            let start_fn = probe::memo_start_time();
            let order = winlist::paint_order(&wins, binding, &start_fn);
            if order.is_empty() {
                return Err("no_target_app".into());
            }
            let mon_rect = self
                .monitors
                .first()
                .map(|m| {
                    [
                        m.rect[0] as f64,
                        m.rect[1] as f64,
                        (m.rect[2] - m.rect[0]).max(1) as f64,
                        (m.rect[3] - m.rect[1]).max(1) as f64,
                    ]
                })
                .unwrap_or([0.0, 0.0, 1920.0, 1080.0]);
            let mon_scale = self.monitors.first().map(|m| m.scale).unwrap_or(1.0);

            let live_hwnds: Vec<isize> = order.iter().map(|(h, _)| *h).collect();
            self.streams.retain(|k, _| *k < 0 || live_hwnds.contains(k));

            let mut captured: Vec<(Bgra, [f64; 4])> = Vec::new();
            for (hwnd_raw, rect) in order {
                let (pid_now, _) = probe::owner_of(probe::hwnd_from(hwnd_raw));
                if pid_now != binding.pid || probe::start_time(pid_now) != Some(binding.start_time) {
                    self.streams.remove(&hwnd_raw);
                    continue;
                }
                let img = self.capture_window_wgc(hwnd_raw)?;
                let (pid_after, _) = probe::owner_of(probe::hwnd_from(hwnd_raw));
                if pid_after != binding.pid || probe::start_time(pid_after) != Some(binding.start_time) {
                    self.streams.remove(&hwnd_raw);
                    continue;
                }
                captured.push((img, rect));
            }
            if captured.is_empty() {
                return Err("no_target_app".into());
            }
            let layers: Vec<Layer<'_>> = captured
                .iter()
                .map(|(img, rect)| Layer {
                    image: img,
                    origin: [rect[0], rect[1]],
                    keep: *rect,
                })
                .collect();
            (frame::composite(mon_rect, &layers), mon_scale, "wgc-d3d11-private".to_string())
        } else {
            match self.capture_monitor_wgc(1) {
                Ok((img, scale)) => (img, scale, "wgc-d3d11".to_string()),
                Err(_) => {
                    let mon = self.monitors.first().ok_or("capture: no display found")?.clone();
                    let img = gdi_grab_rect(mon.rect)?;
                    (img, mon.scale, "win32-gdi".to_string())
                }
            }
        };

        let scaled = frame::fit(raw_img, frame::MAX_EDGE);
        let dirty = frame::diff_box(self.prev_frame.as_ref(), &scaled);
        let digest = scaled.digest();
        let jpeg_bytes = self.jpeg.encode(&scaled, if quality > 0.0 { quality } else { DEFAULT_QUALITY })?;
        self.prev_frame = Some(scaled.clone());
        self.seq = self.seq.wrapping_add(1).max(1);

        Ok(SnapshotOutput {
            seq: self.seq,
            width: scaled.width,
            height: scaled.height,
            scale,
            jpeg_bytes,
            digest,
            dirty_box: dirty,
            active_window_title: active_title,
            active_window_pid: active_pid,
            private_mode,
            capture_api: api_label,
        })
    }
}
