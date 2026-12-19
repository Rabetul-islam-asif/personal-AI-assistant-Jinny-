//! Native Jinni Windows Driver Server (WebSocket /v1/driver + HMAC-SHA256 + Dedicated OS COM Actor).

mod capture;
mod frame;
mod hooks;
mod input;
mod jpeg;
mod overlay;
mod probe;
mod protocol;
mod uia;
mod winlist;

use std::io::Write;
use std::sync::mpsc;
use std::time::{Duration, Instant};

use clap::Parser;
use futures_util::{SinkExt, StreamExt};
use serde_json::{Value, json};
use tokio::net::TcpListener;
use tokio::sync::oneshot;
use tokio_tungstenite::accept_async;
use tokio_tungstenite::tungstenite::Message;
use uuid::Uuid;

use crate::capture::WinCapture;
use crate::hooks::HookMonitor;
use crate::input::WinInput;
use crate::overlay::{ActionFx, OverlayManager, OverlayShape};
use crate::protocol::{
    Envelope, MEDIA_KIND_SCREEN_FRAME, compute_owner_proof, pack_media_frame, verify_owner_proof,
};
use crate::uia::WinAx;

#[derive(Parser, Debug)]
#[command(name = "jinni-driver", about = "Native Windows WGC/UIA/Input/Hooks/Overlay Driver")]
struct Args {
    #[arg(long, default_value_t = 0)]
    port: u16,
    #[arg(long)]
    parent_pid: Option<u32>,
    #[arg(long, default_value = "JINNI_DRIVER_TOKEN")]
    token_env: String,
}

enum ActorCmd {
    GetDisplays(oneshot::Sender<Value>),
    GetCursor(oneshot::Sender<Value>),
    ActiveWindow(oneshot::Sender<Value>),
    ListWindows(oneshot::Sender<Value>),
    FocusWindow {
        title: String,
        reply: oneshot::Sender<Value>,
    },
    Capabilities(oneshot::Sender<Value>),
    Snapshot {
        target_app: Option<String>,
        private_mode: bool,
        quality: f32,
        reply: oneshot::Sender<Result<(Vec<u8>, Value), (String, String)>>,
    },
    AxRefresh {
        target_app: Option<String>,
        reply: oneshot::Sender<Result<Value, (String, String)>>,
    },
    ExecCommand {
        verb: String,
        args: Value,
        mode: String,
        target_app: Option<String>,
        reply: oneshot::Sender<Value>,
    },
    OverlayDraw {
        shapes: Vec<OverlayShape>,
        reply: oneshot::Sender<Value>,
    },
    OverlayClear(oneshot::Sender<Value>),
    ReleaseAll(oneshot::Sender<Value>),
}

fn spawn_os_actor(hooks_healthy: bool) -> mpsc::Sender<ActorCmd> {
    let (tx, rx) = mpsc::channel::<ActorCmd>();
    std::thread::Builder::new()
        .name("jinni-os-actor".into())
        .spawn(move || {
            if let Err(e) = probe::init_thread_com_and_dpi() {
                eprintln!("[jinni-driver] COM/DPI init warning: {e}");
            }
            let mut cap = WinCapture::new().expect("capture backend init");
            let mut ax = WinAx::new().expect("UIA backend init");
            let mut inp = WinInput::default();
            let overlay = OverlayManager::start();

            while let Ok(cmd) = rx.recv() {
                match cmd {
                    ActorCmd::GetDisplays(reply) => {
                        let _ = reply.send(json!(cap.displays()));
                    }
                    ActorCmd::GetCursor(reply) => {
                        let (px, py, nx, ny) = input::cursor_pos_info();
                        let _ = reply.send(json!({
                            "x": px,
                            "y": py,
                            "norm": [nx, ny],
                        }));
                    }
                    ActorCmd::ActiveWindow(reply) => {
                        let (title, pid, hwnd) = probe::active_window_meta();
                        let pname = if pid > 0 { probe::process_name(pid) } else { String::new() };
                        let _ = reply.send(json!({
                            "active_window_title": title,
                            "active_window_pid": pid,
                            "hwnd": hwnd,
                            "process_name": pname,
                        }));
                    }
                    ActorCmd::ListWindows(reply) => {
                        let _ = reply.send(json!(probe::list_windows()));
                    }
                    ActorCmd::FocusWindow { title, reply } => {
                        let ok = probe::focus_window_by_title(&title);
                        if ok {
                            let wins = probe::list_windows();
                            if let Some(w) = wins
                                .iter()
                                .find(|w| w.title.to_lowercase().contains(&title.to_lowercase()) || w.process_name.to_lowercase().contains(&title.to_lowercase()))
                            {
                                overlay.emit_fx(ActionFx::Focus {
                                    bounds: w.bounds,
                                    label: w.title.chars().take(36).collect(),
                                });
                            }
                        }
                        let _ = reply.send(json!({"ok": ok}));
                    }
                    ActorCmd::Capabilities(reply) => {
                        let _ = reply.send(json!({
                            "backend": "rust",
                            "capture_api": if cap.wgc_active() { "wgc-d3d11" } else { "win32-gdi" },
                            "wda_excluded": true,
                            "uia_available": true,
                            "hooks_available": hooks_healthy,
                            "private_mode": cap.wgc_active(),
                            "background_mode": true,
                            "displays": cap.displays(),
                        }));
                    }
                    ActorCmd::Snapshot {
                        target_app,
                        private_mode,
                        quality,
                        reply,
                    } => {
                        let res = cap.snapshot(target_app.as_deref(), private_mode, quality).map(|s| {
                            let meta = json!({
                                "seq": s.seq,
                                "width": s.width,
                                "height": s.height,
                                "scale": s.scale,
                                "digest": s.digest,
                                "dirty_box": s.dirty_box,
                                "active_window_title": s.active_window_title,
                                "active_window_pid": s.active_window_pid,
                                "private_mode": s.private_mode,
                                "capture_api": s.capture_api,
                            });
                            (s.jpeg_bytes, meta)
                        }).map_err(|e| {
                            let code = if e.contains("no_target_app") { "no_target_app" } else { "bad_command" };
                            (code.to_string(), e)
                        });
                        let _ = reply.send(res);
                    }
                    ActorCmd::AxRefresh { target_app, reply } => {
                        let res = ax
                            .refresh(target_app.as_deref())
                            .map(|(title, pid, elements)| {
                                json!({
                                    "active_window_title": title,
                                    "active_window_pid": pid,
                                    "elements": elements,
                                })
                            })
                            .map_err(|e| {
                                let code = if e.contains("no_target_app") { "no_target_app" } else { "stale_target" };
                                (code.to_string(), e)
                            });
                        let _ = reply.send(res);
                    }
                    ActorCmd::ExecCommand {
                        verb,
                        args,
                        mode,
                        target_app,
                        reply,
                    } => {
                        let t0 = Instant::now();
                        let is_bg = mode == "background";
                        let before_cur = crate::input::cursor_pixels();
                        // Emit live pre-dispatch visualizers for Drive-mode moves/drags so the rounded black cursor
                        // rides the exact same real OS mouse cursor device in real time.
                        if !is_bg && mode == "drive" {
                            match verb.as_str() {
                                "move" => {
                                    if let Some((px, py, _)) = inp.resolve_target_pixel(args.get("target")) {
                                        let dur = args.get("ease_ms").and_then(|v| v.as_u64()).unwrap_or(140);
                                        overlay.emit_fx(ActionFx::Move {
                                            from: before_cur,
                                            to: (px, py),
                                            duration_ms: dur,
                                            follow_os_cursor: true,
                                        });
                                    }
                                }
                                "drag" => {
                                    if let (Some((sx, sy, _)), Some((ex, ey, _))) = (
                                        inp.resolve_target_pixel(args.get("from_target").or_else(|| args.get("target"))),
                                        inp.resolve_target_pixel(args.get("to_target").or_else(|| args.get("to"))),
                                    ) {
                                        let dur = args.get("ease_ms").and_then(|v| v.as_u64()).unwrap_or(240);
                                        overlay.emit_fx(ActionFx::Drag {
                                            from: (sx, sy),
                                            to: (ex, ey),
                                            duration_ms: dur,
                                            follow_os_cursor: true,
                                        });
                                    }
                                }
                                "click" | "double" | "right_click" => {
                                    if let Some((px, py, _)) = inp.resolve_target_pixel(args.get("target")) {
                                        let btn = if verb == "right_click" {
                                            "right"
                                        } else {
                                            args.get("button").and_then(|v| v.as_str()).unwrap_or("left")
                                        };
                                        let cnt = if verb == "double" {
                                            2
                                        } else {
                                            args.get("count").and_then(|v| v.as_u64()).unwrap_or(1) as u32
                                        };
                                        overlay.emit_fx(ActionFx::Click {
                                            from: before_cur,
                                            to: (px, py),
                                            button: btn.to_string(),
                                            count: cnt,
                                            follow_os_cursor: true,
                                        });
                                    }
                                }
                                "type" => {
                                    let txt = args.get("text").and_then(|v| v.as_str()).unwrap_or("");
                                    overlay.emit_fx(ActionFx::Typing {
                                        text: txt.to_string(),
                                        at: Some(before_cur),
                                        masked: false,
                                    });
                                }
                                "press" => {
                                    let keys: Vec<String> = args
                                        .get("keys")
                                        .and_then(|v| v.as_array())
                                        .map(|arr| arr.iter().filter_map(|x| x.as_str().map(str::to_string)).collect())
                                        .unwrap_or_default();
                                    if !keys.is_empty() {
                                        overlay.emit_fx(ActionFx::Keycap { keys });
                                    }
                                }
                                "scroll" => {
                                    let dy = args.get("dy").or_else(|| args.get("delta")).and_then(|v| v.as_i64()).unwrap_or(-3) as i32;
                                    let dx = args.get("dx").and_then(|v| v.as_i64()).unwrap_or(0) as i32;
                                    let at = inp.resolve_target_pixel(args.get("target")).map(|(x, y, _)| (x, y)).unwrap_or(before_cur);
                                    overlay.emit_fx(ActionFx::Scroll { at, dx, dy });
                                }
                                _ => {}
                            }
                        }

                        let res = exec_one(&verb, &args, &mode, is_bg, target_app.as_deref(), &mut ax, &mut inp);

                        // Emit live visualizers for UIA actions (both Background & Drive) plus Background pointer/scroll actions.
                        if res.is_ok() {
                            match verb.as_str() {
                                "el_press" => {
                                    if let Some(idx) = target_el_index(&args)
                                        && let Some((b, _)) = ax.node_bounds(idx)
                                    {
                                        let cx = b[0] + b[2].max(0) / 2;
                                        let cy = b[1] + b[3].max(0) / 2;
                                        overlay.emit_fx(ActionFx::Focus { bounds: b, label: String::new() });
                                        overlay.emit_fx(ActionFx::Click {
                                            from: before_cur,
                                            to: (cx, cy),
                                            button: "left".to_string(),
                                            count: 1,
                                            follow_os_cursor: false,
                                        });
                                    }
                                }
                                "el_focus" => {
                                    if let Some(idx) = target_el_index(&args)
                                        && let Some((b, _)) = ax.node_bounds(idx)
                                    {
                                        overlay.emit_fx(ActionFx::Focus { bounds: b, label: String::new() });
                                    }
                                }
                                "el_type" => {
                                    let txt = args.get("text").and_then(|v| v.as_str()).unwrap_or("");
                                    let (at, masked) = target_el_index(&args)
                                        .and_then(|idx| ax.node_bounds(idx))
                                        .map(|(b, pw)| (Some((b[0], b[1] + b[3].max(0))), pw))
                                        .unwrap_or((None, false));
                                    overlay.emit_fx(ActionFx::Typing {
                                        text: txt.to_string(),
                                        at,
                                        masked,
                                    });
                                }
                                "click" | "double" | "right_click" if is_bg => {
                                    if let Some((px, py, _)) = inp.resolve_target_pixel(args.get("target")) {
                                        let btn = if verb == "right_click" {
                                            "right"
                                        } else {
                                            args.get("button").and_then(|v| v.as_str()).unwrap_or("left")
                                        };
                                        let cnt = if verb == "double" {
                                            2
                                        } else {
                                            args.get("count").and_then(|v| v.as_u64()).unwrap_or(1) as u32
                                        };
                                        overlay.emit_fx(ActionFx::Click {
                                            from: before_cur,
                                            to: (px, py),
                                            button: btn.to_string(),
                                            count: cnt,
                                            follow_os_cursor: false,
                                        });
                                    }
                                }
                                "scroll" if is_bg => {
                                    let dy = args.get("dy").or_else(|| args.get("delta")).and_then(|v| v.as_i64()).unwrap_or(-3) as i32;
                                    let dx = args.get("dx").and_then(|v| v.as_i64()).unwrap_or(0) as i32;
                                    let at = inp.resolve_target_pixel(args.get("target")).map(|(x, y, _)| (x, y)).unwrap_or(before_cur);
                                    overlay.emit_fx(ActionFx::Scroll { at, dx, dy });
                                }
                                _ => {}
                            }
                        }

                        let elapsed = t0.elapsed().as_secs_f64() * 1000.0;
                        let out = match res {
                            Ok(via) => json!({
                                "ok": true,
                                "via": via,
                                "error_code": "",
                                "detail": "",
                                "elapsed_ms": elapsed,
                                "changed": via != "noop",
                            }),
                            Err((code, msg)) => json!({
                                "ok": false,
                                "via": "",
                                "error_code": code,
                                "detail": msg,
                                "elapsed_ms": elapsed,
                                "changed": false,
                            }),
                        };
                        let _ = reply.send(out);
                    }
                    ActorCmd::OverlayDraw { shapes, reply } => {
                        overlay.draw(shapes);
                        let _ = reply.send(json!({"ok": true}));
                    }
                    ActorCmd::OverlayClear(reply) => {
                        overlay.clear();
                        let _ = reply.send(json!({"ok": true}));
                    }
                    ActorCmd::ReleaseAll(reply) => {
                        let count = inp.release_all();
                        let _ = reply.send(json!({"ok": true, "released": count}));
                    }
                }
            }
            let _ = inp.release_all();
        })
        .expect("spawn os actor");
    tx
}

fn target_el_index(args: &Value) -> Option<usize> {
    if let Some(i) = args.get("index").and_then(|v| v.as_u64()) {
        return Some(i as usize);
    }
    args.get("target")
        .and_then(|t| t.get("element"))
        .and_then(|v| v.as_u64())
        .map(|i| i as usize)
}

fn exec_one(
    verb: &str,
    args: &Value,
    mode: &str,
    is_bg: bool,
    target_app: Option<&str>,
    ax: &mut WinAx,
    inp: &mut WinInput,
) -> Result<&'static str, (&'static str, String)> {
    if mode == "dry-run" {
        return Ok("dry-run");
    }
    if mode == "guide" {
        return match verb {
            "draw" | "say" | "inspect" | "wait" | "done" => Ok("guide-readonly"),
            _ => Err(("bad_command", "Guide mode refuses mutating actions".into())),
        };
    }

    match verb {
        "wait" | "say" | "inspect" | "done" => Ok("noop"),
        "el_focus" => {
            let idx = target_el_index(args).ok_or(("bad_command", "missing element index".into()))?;
            ax.el_focus(idx).map_err(|c| (c, format!("el_focus failed: {c}")))
        }
        "el_press" => {
            let idx = target_el_index(args).ok_or(("bad_command", "missing element index".into()))?;
            ax.el_press(idx, is_bg).map_err(|c| (c, format!("el_press failed: {c}")))
        }
        "el_type" => {
            let idx = target_el_index(args).ok_or(("bad_command", "missing element index".into()))?;
            let txt = args.get("text").and_then(|v| v.as_str()).unwrap_or("");
            let replace = args.get("replace").and_then(|v| v.as_bool()).unwrap_or(false);
            ax.el_type(idx, txt, replace)
                .or_else(|err_code| {
                    if is_bg
                        && err_code == "bad_command"
                        && let Some(t_name) = target_app
                        && let Ok(binding) = probe::find_target(t_name)
                        && let Some((hwnd_raw, is_pw, enabled)) = ax.node_hwnd_state(idx)
                        && !is_pw
                        && enabled
                    {
                        let focus_h = probe::focus_control_hwnd(hwnd_raw, &winlist::first_window);
                        let _ = ax.el_focus(idx);
                        return inp.background_post_text(focus_h, binding, txt);
                    }
                    Err(err_code)
                })
                .map_err(|c| (c, format!("el_type failed: {c}")))
        }
        "move" => {
            let (px, py, in_place) = inp
                .resolve_target_pixel(args.get("target"))
                .ok_or(("bad_command", "move requires norm or rel target".into()))?;
            if is_bg {
                let t_name = target_app.ok_or(("off_target_window", "Background move requires target_app".into()))?;
                let binding = probe::find_target(t_name).map_err(|_| ("no_target_app", "Target window missing".into()))?;
                return inp
                    .background_post_move(binding, px, py)
                    .map_err(|c| (c, format!("background move failed: {c}")));
            }
            if !in_place {
                let ease_ms = args.get("ease_ms").and_then(|v| v.as_u64());
                inp.drive_move_pixel_eased(px, py, ease_ms)
                    .map_err(|e| ("bad_command", e))?;
            }
            Ok("drive-sendinput")
        }
        "click" | "double" | "right_click" => {
            if let Some((px, py, in_place)) = inp.resolve_target_pixel(args.get("target")) {
                let btn = if verb == "right_click" {
                    "right"
                } else {
                    args.get("button").and_then(|v| v.as_str()).unwrap_or("left")
                };
                let count = if verb == "double" {
                    2
                } else {
                    args.get("count").and_then(|v| v.as_u64()).unwrap_or(1) as u32
                };
                if is_bg {
                    let t_name = target_app.ok_or(("off_target_window", "Background pixel click requires target_app".into()))?;
                    let binding = probe::find_target(t_name).map_err(|_| ("no_target_app", "Target window missing".into()))?;
                    return inp
                        .background_post_click_ex(binding, px, py, btn, count)
                        .map_err(|c| (c, format!("background click failed: {c}")));
                }
                let ease_ms = args.get("ease_ms").and_then(|v| v.as_u64());
                let hover_settle_ms = args.get("hover_settle_ms").and_then(|v| v.as_u64());
                inp.drive_click_configured(px, py, btn, count, in_place, ease_ms, hover_settle_ms)
                    .map_err(|e| ("bad_command", e))?;
                return Ok("drive-sendinput");
            }
            Err(("bad_command", "click requires resolved norm, rel, at_pointer, or element".into()))
        }
        "drag" => {
            if is_bg {
                return Err(("bad_command", "Background mode refuses global drag".into()));
            }
            let (sx, sy, _) = inp
                .resolve_target_pixel(args.get("from_target").or_else(|| args.get("target")))
                .ok_or(("bad_command", "drag missing start".into()))?;
            let (ex, ey, _) = inp
                .resolve_target_pixel(args.get("to_target").or_else(|| args.get("to")))
                .ok_or(("bad_command", "drag missing end".into()))?;
            let ease_ms = args.get("ease_ms").and_then(|v| v.as_u64());
            inp.drive_drag_pixels(sx, sy, ex, ey, ease_ms)
                .map_err(|e| ("bad_command", e))?;
            Ok("drive-sendinput")
        }
        "scroll" => {
            let dy = args
                .get("dy")
                .or_else(|| args.get("delta"))
                .and_then(|v| v.as_i64())
                .unwrap_or(-3) as i32;
            let dx = args.get("dx").and_then(|v| v.as_i64()).unwrap_or(0) as i32;
            if is_bg {
                let t_name = target_app.ok_or(("off_target_window", "Background scroll requires target_app".into()))?;
                let binding = probe::find_target(t_name).map_err(|_| ("no_target_app", "Target window missing".into()))?;
                let (px, py, _) = inp
                    .resolve_target_pixel(args.get("target"))
                    .ok_or(("bad_command", "Background scroll requires target coordinates".into()))?;
                return inp
                    .background_post_scroll(binding, px, py, dx, dy)
                    .map_err(|c| (c, format!("background scroll failed: {c}")));
            }
            inp.drive_scroll_target_ex(dx, dy, args.get("target"))
                .map_err(|e| ("bad_command", e))?;
            Ok("drive-sendinput")
        }
        "hold" => {
            if is_bg {
                return Err(("bad_command", "Background mode refuses hold".into()));
            }
            let key = args.get("key").and_then(|v| v.as_str()).unwrap_or("");
            inp.drive_hold(key).map_err(|e| ("bad_command", e))?;
            Ok("drive-sendinput")
        }
        "release" => {
            if is_bg {
                return Err(("bad_command", "Background mode refuses release".into()));
            }
            let key = args.get("key").and_then(|v| v.as_str()).unwrap_or("all");
            inp.drive_release(key).map_err(|e| ("bad_command", e))?;
            Ok("drive-sendinput")
        }
        "type" => {
            if is_bg {
                return Err(("bad_command", "Background mode requires el_type".into()));
            }
            let txt = args.get("text").and_then(|v| v.as_str()).unwrap_or("");
            inp.drive_type(txt).map_err(|e| ("bad_command", e))?;
            Ok("drive-sendinput")
        }
        "press" => {
            if is_bg {
                return Err(("bad_command", "Background mode refuses global key press".into()));
            }
            let keys: Vec<String> = args
                .get("keys")
                .and_then(|v| v.as_array())
                .map(|arr| arr.iter().filter_map(|x| x.as_str().map(str::to_string)).collect())
                .unwrap_or_default();
            inp.drive_press(&keys).map_err(|e| ("bad_command", e))?;
            Ok("drive-sendinput")
        }
        _ => Err(("bad_command", format!("Unsupported verb {verb}"))),
    }
}

fn configure_accepted_stream(stream: &tokio::net::TcpStream) -> bool {
    stream.set_nodelay(true).is_ok()
}

async fn handle_socket(
    stream: tokio::net::TcpStream,
    token: String,
    actor: mpsc::Sender<ActorCmd>,
    hooks: HookMonitor,
    shutdown_tx: tokio::sync::watch::Sender<bool>,
) {
    let _ = configure_accepted_stream(&stream);
    let Ok(ws) = accept_async(stream).await else {
        return;
    };
    let (mut sink, mut source) = ws.split();
    let mut authed = false;
    let mut hook_rx = hooks.subscribe();

    loop {
        tokio::select! {
            ev = hook_rx.recv(), if authed => {
                if let Ok(he) = ev {
                    let env = Envelope::new("hook.event", json!(he), None);
                    if let Ok(txt) = serde_json::to_string(&env) {
                        if sink.send(Message::Text(txt.into())).await.is_err() {
                            break;
                        }
                    }
                }
            }
            msg = source.next() => {
                let Some(Ok(frame)) = msg else { break; };
                let text = match frame {
                    Message::Text(t) => t.to_string(),
                    Message::Close(_) => break,
                    Message::Ping(p) => {
                        let _ = sink.send(Message::Pong(p)).await;
                        continue;
                    }
                    _ => continue,
                };
                let Ok(env) = serde_json::from_str::<Envelope>(&text) else {
                    let err_env = Envelope::error("bad_command", "Invalid JSON envelope", None);
                    let _ = sink.send(Message::Text(serde_json::to_string(&err_env).unwrap().into())).await;
                    continue;
                };

                if env.msg_type == "session.init" {
                    let nonce = env.data.get("owner_nonce").and_then(|v| v.as_str()).unwrap_or("");
                    let proof = env.data.get("owner_proof").and_then(|v| v.as_str()).unwrap_or("");
                    if !verify_owner_proof(&token, nonce, proof) {
                        let rej = Envelope::error("unauthorized", "Invalid owner_proof", Some(env.id));
                        let _ = sink.send(Message::Text(serde_json::to_string(&rej).unwrap().into())).await;
                        break;
                    }
                    authed = true;
                    let d_nonce = Uuid::new_v4().simple().to_string();
                    let d_proof = compute_owner_proof(&token, &d_nonce).unwrap_or_default();
                    let (cap_tx, cap_rx) = oneshot::channel();
                    let _ = actor.send(ActorCmd::Capabilities(cap_tx));
                    let caps = cap_rx.await.unwrap_or_else(|_| json!({}));
                    let ready = Envelope::new("session.ready", json!({
                        "driver_nonce": d_nonce,
                        "driver_proof": d_proof,
                        "capabilities": caps,
                    }), Some(env.id));
                    let _ = sink.send(Message::Text(serde_json::to_string(&ready).unwrap().into())).await;
                    continue;
                }

                if !authed {
                    let rej = Envelope::error("unauthorized", "Handshake required before requests", Some(env.id));
                    let _ = sink.send(Message::Text(serde_json::to_string(&rej).unwrap().into())).await;
                    break;
                }

                match env.msg_type.as_str() {
                    "driver.shutdown" => {
                        let (r_tx, r_rx) = oneshot::channel();
                        let _ = actor.send(ActorCmd::ReleaseAll(r_tx));
                        let _ = r_rx.await;
                        let ack = Envelope::new("command.result", json!({"ok": true, "via": "shutdown"}), Some(env.id));
                        let _ = sink.send(Message::Text(serde_json::to_string(&ack).unwrap().into())).await;
                        let _ = shutdown_tx.send(true);
                        break;
                    }
                    "capture.snapshot" => {
                        let target_app = env.data.get("target_app").and_then(|v| v.as_str()).map(str::to_string);
                        let private_mode = env.data.get("private_mode").and_then(|v| v.as_bool()).unwrap_or(false);
                        let quality = env.data.get("quality").and_then(|v| v.as_f64()).unwrap_or(0.72) as f32;
                        let (r_tx, r_rx) = oneshot::channel();
                        let _ = actor.send(ActorCmd::Snapshot { target_app, private_mode, quality, reply: r_tx });
                        match r_rx.await {
                            Ok(Ok((jpeg_bytes, meta))) => {
                                let seq = meta.get("seq").and_then(|v| v.as_u64()).unwrap_or(1) as u32;
                                let pkt = pack_media_frame(MEDIA_KIND_SCREEN_FRAME, protocol::now_secs(), seq, &jpeg_bytes)
                                    .unwrap_or_default();
                                if sink.send(Message::Binary(pkt.into())).await.is_err() {
                                    break;
                                }
                                let resp = Envelope::new("capture.frame.meta", meta, Some(env.id));
                                let _ = sink.send(Message::Text(serde_json::to_string(&resp).unwrap().into())).await;
                            }
                            Ok(Err((code, msg))) => {
                                let err_env = Envelope::error(&code, &msg, Some(env.id));
                                let _ = sink.send(Message::Text(serde_json::to_string(&err_env).unwrap().into())).await;
                            }
                            Err(_) => break,
                        }
                    }
                    "ax.refresh" => {
                        let target_app = env.data.get("target_app").and_then(|v| v.as_str()).map(str::to_string);
                        let action_kind = env.data.get("op").and_then(|v| v.as_str()).unwrap_or("tree");
                        let reply_val = match action_kind {
                            "displays" => {
                                let (r_tx, r_rx) = oneshot::channel();
                                let _ = actor.send(ActorCmd::GetDisplays(r_tx));
                                Ok(json!({"displays": r_rx.await.unwrap_or_else(|_| json!([]))}))
                            }
                            "active_window" => {
                                let (r_tx, r_rx) = oneshot::channel();
                                let _ = actor.send(ActorCmd::ActiveWindow(r_tx));
                                Ok(r_rx.await.unwrap_or_else(|_| json!({})))
                            }
                            "windows" => {
                                let (r_tx, r_rx) = oneshot::channel();
                                let _ = actor.send(ActorCmd::ListWindows(r_tx));
                                Ok(json!({"windows": r_rx.await.unwrap_or_else(|_| json!([]))}))
                            }
                            "focus_window" => {
                                let title = env.data.get("title").and_then(|v| v.as_str()).unwrap_or("").to_string();
                                let (r_tx, r_rx) = oneshot::channel();
                                let _ = actor.send(ActorCmd::FocusWindow { title, reply: r_tx });
                                Ok(r_rx.await.unwrap_or_else(|_| json!({"ok": false})))
                            }
                            _ => {
                                let (r_tx, r_rx) = oneshot::channel();
                                let _ = actor.send(ActorCmd::AxRefresh { target_app, reply: r_tx });
                                r_rx.await.unwrap_or_else(|_| Err(("stale_target".into(), "actor closed".into())))
                            }
                        };
                        match reply_val {
                            Ok(v) => {
                                let resp = Envelope::new("ax.elements", v, Some(env.id));
                                let _ = sink.send(Message::Text(serde_json::to_string(&resp).unwrap().into())).await;
                            }
                            Err((code, msg)) => {
                                let err_env = Envelope::error(&code, &msg, Some(env.id));
                                let _ = sink.send(Message::Text(serde_json::to_string(&err_env).unwrap().into())).await;
                            }
                        }
                    }
                    "cursor.get" => {
                        let (r_tx, r_rx) = oneshot::channel();
                        let _ = actor.send(ActorCmd::GetCursor(r_tx));
                        let res = r_rx.await.unwrap_or_else(|_| json!({"x": 0, "y": 0, "norm": [0.5, 0.5]}));
                        let resp = Envelope::new("command.result", res, Some(env.id));
                        let _ = sink.send(Message::Text(serde_json::to_string(&resp).unwrap().into())).await;
                    }
                    "command.exec" => {
                        let verb = env.data.get("verb").and_then(|v| v.as_str()).unwrap_or("").to_string();
                        let args = env.data.get("args").cloned().unwrap_or_else(|| json!({}));
                        let mode = env.data.get("mode").and_then(|v| v.as_str()).unwrap_or("background").to_string();
                        let target_app = env.data.get("target_app").and_then(|v| v.as_str()).map(str::to_string);
                        let (r_tx, r_rx) = oneshot::channel();
                        let _ = actor.send(ActorCmd::ExecCommand { verb, args, mode, target_app, reply: r_tx });
                        let res = r_rx.await.unwrap_or_else(|_| json!({"ok": false, "error_code": "bad_command"}));
                        let resp = Envelope::new("command.result", res, Some(env.id));
                        let _ = sink.send(Message::Text(serde_json::to_string(&resp).unwrap().into())).await;
                    }
                    "overlay.draw" => {
                        let shapes: Vec<OverlayShape> = serde_json::from_value(
                            env.data.get("shapes").cloned().unwrap_or_else(|| json!([])),
                        ).unwrap_or_default();
                        let (r_tx, r_rx) = oneshot::channel();
                        let _ = actor.send(ActorCmd::OverlayDraw { shapes, reply: r_tx });
                        let res = r_rx.await.unwrap_or_else(|_| json!({"ok": false}));
                        let resp = Envelope::new("command.result", res, Some(env.id));
                        let _ = sink.send(Message::Text(serde_json::to_string(&resp).unwrap().into())).await;
                    }
                    "overlay.clear" => {
                        let (r_tx, r_rx) = oneshot::channel();
                        let _ = actor.send(ActorCmd::OverlayClear(r_tx));
                        let res = r_rx.await.unwrap_or_else(|_| json!({"ok": false}));
                        let resp = Envelope::new("command.result", res, Some(env.id));
                        let _ = sink.send(Message::Text(serde_json::to_string(&resp).unwrap().into())).await;
                    }
                    "input.release_all" => {
                        let (r_tx, r_rx) = oneshot::channel();
                        let _ = actor.send(ActorCmd::ReleaseAll(r_tx));
                        let res = r_rx.await.unwrap_or_else(|_| json!({"ok": false}));
                        let resp = Envelope::new("command.result", res, Some(env.id));
                        let _ = sink.send(Message::Text(serde_json::to_string(&resp).unwrap().into())).await;
                    }
                    other => {
                        let err_env = Envelope::error("bad_command", &format!("Unsupported type {other}"), Some(env.id));
                        let _ = sink.send(Message::Text(serde_json::to_string(&err_env).unwrap().into())).await;
                    }
                }
            }
        }
    }
}

#[tokio::main]
async fn main() {
    let args = Args::parse();
    let token = std::env::var(&args.token_env).unwrap_or_else(|_| Uuid::new_v4().simple().to_string());
    let hooks = HookMonitor::start();
    let actor = spawn_os_actor(hooks.is_healthy());

    let listener = TcpListener::bind(("127.0.0.1", args.port))
        .await
        .expect("bind loopback websocket port");
    let bound_port = listener.local_addr().unwrap().port();
    println!(
        "{}",
        json!({
            "event": "driver.listening",
            "host": "127.0.0.1",
            "port": bound_port,
            "pid": std::process::id(),
        })
    );
    let _ = std::io::stdout().flush();

    let (shutdown_tx, mut shutdown_rx) = tokio::sync::watch::channel(false);

    if let Some(parent_pid) = args.parent_pid {
        let stx = shutdown_tx.clone();
        tokio::spawn(async move {
            loop {
                tokio::time::sleep(Duration::from_secs(2)).await;
                if !probe::is_pid_alive(parent_pid) {
                    let _ = stx.send(true);
                    break;
                }
            }
        });
    }

    loop {
        tokio::select! {
            _ = tokio::signal::ctrl_c() => break,
            changed = shutdown_rx.changed() => {
                if changed.is_ok() && *shutdown_rx.borrow() {
                    break;
                }
            }
            accepted = listener.accept() => {
                if let Ok((stream, _peer)) = accepted {
                    let tok = token.clone();
                    let act = actor.clone();
                    let hk = hooks.clone();
                    let stx = shutdown_tx.clone();
                    tokio::spawn(async move {
                        handle_socket(stream, tok, act, hk, stx).await;
                    });
                }
            }
        }
    }

    let (r_tx, r_rx) = oneshot::channel();
    let _ = actor.send(ActorCmd::ReleaseAll(r_tx));
    let _ = r_rx.await;
    hooks.stop();
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn accepted_loopback_socket_enables_tcp_nodelay() {
        let listener = TcpListener::bind("127.0.0.1:0").await.expect("bind loopback");
        let addr = listener.local_addr().unwrap();
        let connect_fut = tokio::net::TcpStream::connect(addr);
        let (accept_res, client_res) = tokio::join!(listener.accept(), connect_fut);
        let (srv_stream, _) = accept_res.expect("accept loopback");
        let _cli_stream = client_res.expect("connect loopback");
        assert!(configure_accepted_stream(&srv_stream));
        assert_eq!(srv_stream.nodelay().ok(), Some(true));
    }
}
