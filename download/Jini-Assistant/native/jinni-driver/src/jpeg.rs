//! Windows Imaging Component (WIC) hardware/OS-native JPEG encoder.

use std::mem::ManuallyDrop;

use windows::Win32::Foundation::HGLOBAL;
use windows::Win32::Graphics::Imaging::{
    CLSID_WICImagingFactory, GUID_ContainerFormatJpeg, GUID_WICPixelFormat24bppBGR, IWICBitmapFrameEncode,
    IWICImagingFactory, WICBitmapEncoderNoCache,
};
use windows::Win32::System::Com::StructuredStorage::{CreateStreamOnHGlobal, IPropertyBag2, PROPBAG2};
use windows::Win32::System::Com::{CLSCTX_INPROC_SERVER, CoCreateInstance, STATFLAG_NONAME, STATSTG, STREAM_SEEK_SET};
use windows::Win32::System::Variant::{VARIANT, VARIANT_0, VARIANT_0_0, VARIANT_0_0_0, VT_R4};
use windows::core::{GUID, PWSTR, w};

use crate::frame::{Bgra, to_bgr24};

pub const DEFAULT_QUALITY: f32 = 0.72;

pub struct JpegEncoder {
    factory: IWICImagingFactory,
}

fn err(what: &str) -> impl Fn(windows::core::Error) -> String + '_ {
    move |e| format!("jpeg: {what}: {e}")
}

impl JpegEncoder {
    pub fn new() -> Result<Self, String> {
        let factory = unsafe { CoCreateInstance(&CLSID_WICImagingFactory, None, CLSCTX_INPROC_SERVER) }
            .map_err(err("WICImagingFactory"))?;
        Ok(Self { factory })
    }

    pub fn encode(&self, img: &Bgra, quality: f32) -> Result<Vec<u8>, String> {
        let (stride, rows) = to_bgr24(img);
        let q = quality.clamp(0.1, 1.0);
        unsafe {
            let stream = CreateStreamOnHGlobal(HGLOBAL::default(), true).map_err(err("CreateStreamOnHGlobal"))?;
            let encoder = self
                .factory
                .CreateEncoder(&GUID_ContainerFormatJpeg, std::ptr::null())
                .map_err(err("CreateEncoder"))?;
            encoder
                .Initialize(&stream, WICBitmapEncoderNoCache)
                .map_err(err("Initialize"))?;
            let mut frame: Option<IWICBitmapFrameEncode> = None;
            let mut props: Option<IPropertyBag2> = None;
            encoder
                .CreateNewFrame(&mut frame, &mut props)
                .map_err(err("CreateNewFrame"))?;
            let frame = frame.ok_or("jpeg: CreateNewFrame returned None")?;
            if let Some(props) = &props {
                let name = w!("ImageQuality");
                let bag = PROPBAG2 {
                    pstrName: PWSTR(name.as_ptr() as *mut u16),
                    ..Default::default()
                };
                let value = VARIANT {
                    Anonymous: VARIANT_0 {
                        Anonymous: ManuallyDrop::new(VARIANT_0_0 {
                            vt: VT_R4,
                            Anonymous: VARIANT_0_0_0 { fltVal: q },
                            ..Default::default()
                        }),
                    },
                };
                let _ = props.Write(1, &bag, &value);
            }
            frame.Initialize(props.as_ref()).map_err(err("frame Initialize"))?;
            frame.SetSize(img.width, img.height).map_err(err("SetSize"))?;
            let mut format: GUID = GUID_WICPixelFormat24bppBGR;
            frame.SetPixelFormat(&mut format).map_err(err("SetPixelFormat"))?;
            if format != GUID_WICPixelFormat24bppBGR {
                return Err("jpeg: encoder refused 24bpp BGR".into());
            }
            frame
                .WritePixels(img.height, stride, &rows)
                .map_err(err("WritePixels"))?;
            frame.Commit().map_err(err("frame Commit"))?;
            encoder.Commit().map_err(err("encoder Commit"))?;

            let mut stat = STATSTG::default();
            stream.Stat(&mut stat, STATFLAG_NONAME).map_err(err("Stat"))?;
            let len = usize::try_from(stat.cbSize).map_err(|_| "jpeg: stream size overflow".to_string())?;
            stream.Seek(0, STREAM_SEEK_SET, None).map_err(err("Seek"))?;
            let mut out = vec![0u8; len];
            let mut read = 0u32;
            stream
                .Read(out.as_mut_ptr().cast(), len as u32, Some(&mut read))
                .ok()
                .map_err(err("Read"))?;
            out.truncate(read as usize);
            if out.len() < 4 || out[..2] != [0xFF, 0xD8] {
                return Err("jpeg: invalid SOI marker".into());
            }
            Ok(out)
        }
    }
}
