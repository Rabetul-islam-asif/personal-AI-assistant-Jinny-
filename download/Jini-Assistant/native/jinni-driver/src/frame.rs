//! BGRA pixel buffers, cropping, scale-to-fit, Private Mode compositing, and dirty_box / xxh3 diffing.

use xxhash_rust::xxh3::xxh3_64;

pub const MAX_EDGE: u32 = 1600;

#[derive(Debug, Clone)]
pub struct Bgra {
    pub width: u32,
    pub height: u32,
    /// Tightly packed BGRA bytes (length == width * height * 4).
    pub data: Vec<u8>,
}

impl Bgra {
    pub fn black(width: u32, height: u32) -> Self {
        let w = width.max(1);
        let h = height.max(1);
        Self {
            width: w,
            height: h,
            data: vec![0u8; (w as usize) * (h as usize) * 4],
        }
    }

    pub fn from_rows(width: u32, height: u32, pitch: usize, rows: &[u8]) -> Result<Self, String> {
        let w = width as usize;
        let h = height as usize;
        let row_bytes = w * 4;
        if w == 0 || h == 0 || pitch < row_bytes || rows.len() < pitch * (h - 1) + row_bytes {
            return Err("frame: invalid BGRA row buffer bounds".into());
        }
        let mut out = vec![0u8; w * h * 4];
        for y in 0..h {
            let src = &rows[y * pitch..y * pitch + row_bytes];
            let dst = &mut out[y * row_bytes..(y + 1) * row_bytes];
            dst.copy_from_slice(src);
        }
        Ok(Self {
            width,
            height,
            data: out,
        })
    }

    pub fn digest(&self) -> String {
        format!("{:016x}", xxh3_64(&self.data))
    }
}

pub fn has_pixels(w: i32, h: i32) -> bool {
    w > 0 && h > 0
}

/// Convert packed BGRA to 4-byte-aligned 24bpp BGR row buffer for WIC JPEG encoding.
pub fn to_bgr24(img: &Bgra) -> (u32, Vec<u8>) {
    let w = img.width as usize;
    let h = img.height as usize;
    let unpadded = w * 3;
    let stride = (unpadded + 3) & !3;
    let mut out = vec![0u8; stride * h];
    for y in 0..h {
        let src_row = &img.data[y * w * 4..(y + 1) * w * 4];
        let dst_row = &mut out[y * stride..y * stride + unpadded];
        for x in 0..w {
            dst_row[x * 3] = src_row[x * 4];
            dst_row[x * 3 + 1] = src_row[x * 4 + 1];
            dst_row[x * 3 + 2] = src_row[x * 4 + 2];
        }
    }
    (stride as u32, out)
}

/// Nearest-neighbor scale-down when max(width, height) > max_edge (keeps sharpness & low latency).
pub fn fit(img: Bgra, max_edge: u32) -> Bgra {
    let longest = img.width.max(img.height);
    if longest <= max_edge || max_edge == 0 {
        return img;
    }
    let scale = max_edge as f64 / longest as f64;
    let new_w = ((img.width as f64 * scale).round() as u32).max(1);
    let new_h = ((img.height as f64 * scale).round() as u32).max(1);
    let mut data = vec![0u8; (new_w as usize) * (new_h as usize) * 4];
    for y in 0..new_h {
        let sy = ((y as usize * img.height as usize) / new_h as usize).min(img.height as usize - 1);
        for x in 0..new_w {
            let sx = ((x as usize * img.width as usize) / new_w as usize).min(img.width as usize - 1);
            let s_idx = (sy * img.width as usize + sx) * 4;
            let d_idx = (y as usize * new_w as usize + x as usize) * 4;
            data[d_idx..d_idx + 4].copy_from_slice(&img.data[s_idx..s_idx + 4]);
        }
    }
    Bgra {
        width: new_w,
        height: new_h,
        data,
    }
}

pub struct Layer<'a> {
    pub image: &'a Bgra,
    pub origin: [f64; 2],
    pub keep: [f64; 4], // [x, y, w, h] screen coords
}

/// Composite bound target windows onto solid black canvas (non-target areas stay pure black in Private Mode).
pub fn composite(region: [f64; 4], layers: &[Layer<'_>]) -> Bgra {
    let rw = region[2].round().max(1.0) as u32;
    let rh = region[3].round().max(1.0) as u32;
    let mut canvas = Bgra::black(rw, rh);
    for layer in layers {
        let x0 = (layer.keep[0] - region[0]).floor().max(0.0) as i32;
        let y0 = (layer.keep[1] - region[1]).floor().max(0.0) as i32;
        let x1 = ((layer.keep[0] + layer.keep[2]) - region[0]).ceil().min(rw as f64) as i32;
        let y1 = ((layer.keep[1] + layer.keep[3]) - region[1]).ceil().min(rh as f64) as i32;
        for cy in y0..y1 {
            let wy = region[1] + cy as f64;
            let sy = (wy - layer.origin[1]).floor() as i32;
            if sy < 0 || sy >= layer.image.height as i32 {
                continue;
            }
            for cx in x0..x1 {
                let wx = region[0] + cx as f64;
                let sx = (wx - layer.origin[0]).floor() as i32;
                if sx < 0 || sx >= layer.image.width as i32 {
                    continue;
                }
                let si = (sy as usize * layer.image.width as usize + sx as usize) * 4;
                let di = (cy as usize * rw as usize + cx as usize) * 4;
                canvas.data[di..di + 4].copy_from_slice(&layer.image.data[si..si + 4]);
            }
        }
    }
    canvas
}

/// Compute tight bounding box `[x, y, w, h]` of changed pixels between two equally-sized frames, or None if identical.
pub fn diff_box(prev: Option<&Bgra>, curr: &Bgra) -> Option<[u32; 4]> {
    let Some(p) = prev else {
        return Some([0, 0, curr.width, curr.height]);
    };
    if p.width != curr.width || p.height != curr.height || p.data.len() != curr.data.len() {
        return Some([0, 0, curr.width, curr.height]);
    }
    if p.data == curr.data {
        return None;
    }
    let w = curr.width as usize;
    let h = curr.height as usize;
    let mut min_x = w;
    let mut min_y = h;
    let mut max_x = 0usize;
    let mut max_y = 0usize;
    for y in 0..h {
        let row_start = y * w * 4;
        let row_end = row_start + w * 4;
        if p.data[row_start..row_end] == curr.data[row_start..row_end] {
            continue;
        }
        if y < min_y {
            min_y = y;
        }
        if y > max_y {
            max_y = y;
        }
        for x in 0..w {
            let idx = row_start + x * 4;
            if p.data[idx..idx + 4] != curr.data[idx..idx + 4] {
                if x < min_x {
                    min_x = x;
                }
                if x > max_x {
                    max_x = x;
                }
            }
        }
    }
    if min_x > max_x || min_y > max_y {
        None
    } else {
        Some([
            min_x as u32,
            min_y as u32,
            (max_x - min_x + 1) as u32,
            (max_y - min_y + 1) as u32,
        ])
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn diff_box_detects_identical_and_changed_region() {
        let a = Bgra::black(100, 80);
        let mut b = a.clone();
        assert_eq!(diff_box(Some(&a), &b), None);

        // Mutate pixel at (25, 40)
        let idx = (40 * 100 + 25) * 4;
        b.data[idx] = 255;
        assert_eq!(diff_box(Some(&a), &b), Some([25, 40, 1, 1]));
    }

    #[test]
    fn composite_keeps_unlisted_regions_black() {
        let win = Bgra {
            width: 20,
            height: 20,
            data: vec![200u8; 20 * 20 * 4],
        };
        let layers = [Layer {
            image: &win,
            origin: [10.0, 10.0],
            keep: [10.0, 10.0, 20.0, 20.0],
        }];
        let out = composite([0.0, 0.0, 50.0, 50.0], &layers);
        assert_eq!(&out.data[0..4], &[0, 0, 0, 0]);
        let inside = (15 * 50 + 15) * 4;
        assert_eq!(&out.data[inside..inside + 4], &[200, 200, 200, 200]);
    }
}
