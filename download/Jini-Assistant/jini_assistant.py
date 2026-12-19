#!/usr/bin/env python3
"""
Project Jini — the brain, V2 (implements the Optimized Build Plan).

Modularized architecture with backward-compatible facade:
  * jini.core: Configuration, environment fallback, logging, millisecond instrumentation
  * jini.audio: TTS engine, persistent mixer audio playback, local & cloud wake-words
  * jini.brain: Gemini LLM client, automatic function calling gate, reasoning brain
  * jini.ui: Win32 native window styles, transparent HUD, JS bridge, hotkeys, tray
  * tools/*: Academic, communication, system control, internet, and self-healing tools
"""

import io
import os
import collections
import queue

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import re
import subprocess
import sys
import threading
import time

# ----------------------------------------------------------------- Backward-Compatible Facade Exports
from jini.audio.stt import (
    BANGLISH_PRIME_PROMPT as BANGLISH_PRIME_PROMPT,
)
from jini.audio.stt import (
    resolve_microphone_index as resolve_microphone_index,
)
from jini.audio.stt import (
    transcribe,
)
from jini.audio.stt import (
    transcribe_gemini as transcribe_gemini,
)
from jini.audio.stt import (
    transcribe_google as transcribe_google,
)
from jini.audio.stt import (
    transcribe_groq as transcribe_groq,
)
from jini.audio.tts import (
    TTSEngine,
    VoiceOut,
    speak_line,
)
from jini.audio.wake import (
    CloudWake as CloudWake,
)
from jini.audio.wake import (
    LocalWake as LocalWake,
)
from jini.audio.wake import (
    build_wake,
)
from jini.brain.client import (
    _client as _client,
)
from jini.brain.client import (
    _client_cached_key as _client_cached_key,
)
from jini.brain.client import (
    _client_lock as _client_lock,
)
from jini.brain.client import (
    brain_available,
    genai_client,
)
from jini.brain.client import (
    disable_afc as disable_afc,
)
from jini.brain.engine import (
    CONFIRMED_ACTIONS as CONFIRMED_ACTIONS,
)
from jini.brain.engine import (
    SYSTEM_PROMPT as SYSTEM_PROMPT,
)
from jini.brain.engine import (
    Brain,
)
from jini.core.config import (
    _CONFIG_PATH as _CONFIG_PATH,
)
from jini.core.config import (
    ASSETS,
    BASE_DIR,
    CONFIG,
    EXIT_PHRASES,
    L,
)
from jini.core.config import (
    PREWARM as PREWARM,
)
from jini.core.config import (
    TTS_CACHE as TTS_CACHE,
)

# ----------------------------------------------------------------- Phase 3 Desktop & Safety Singletons
_desktop_lock = threading.RLock()
_desktop_driver = None
_mode_manager = None
_kill_switch = None
_confirm_registry = None
_safety_gate = None
_numbered_badges = None
_action_journal = None
_task_files = None
_active_bridge = None
_active_overlay = None
_active_wake_event = None

_voice_reload_event = threading.Event()
_live_runtime_lock = threading.RLock()
_active_live_session = None
_active_live_bridge = None
_active_mic_streamer = None
_active_reload_fn = None

_follow_up_lock = threading.Lock()
_follow_up_queue: collections.deque[str] = collections.deque(maxlen=20)


def enqueue_follow_up(text: str) -> bool:
    """Queue a chained follow-up command (max 20) to execute right after the active step."""
    cleaned = str(text or "").strip()
    if not cleaned:
        return False
    with _follow_up_lock:
        if len(_follow_up_queue) >= 20:
            return False
        _follow_up_queue.append(cleaned)
    return True


def pop_follow_up() -> str | None:
    """Pop the next queued chained command, if any."""
    with _follow_up_lock:
        return _follow_up_queue.popleft() if _follow_up_queue else None


def clear_follow_ups() -> int:
    """Cancel all pending chained follow-up commands (e.g., on Stop / KillSwitch / exit)."""
    with _follow_up_lock:
        n = len(_follow_up_queue)
        _follow_up_queue.clear()
        return n


def _parse_quick_open_url(text: str) -> str | None:
    """Match 0ms EN/BN website/URL open phrases (`'open classroom.google.com'`, `'দারাজ খোলো'`)."""
    from jini.desktop.open_links import instant_link, link_error

    raw = " ".join(str(text or "").strip().rstrip(".!?।\u0964").split())
    if not raw:
        return None
    target = ""
    m_en = re.fullmatch(r"(?:open|go\s+to|launch|visit)\s+(?:the\s+)?(.{1,200})", raw, re.IGNORECASE)
    if m_en:
        target = m_en.group(1).strip().strip("\"'")
    else:
        m_bn = re.fullmatch(r"(.{1,120}?)\s*(?:টা|এ)?\s*(?:খোলো|খুলুন|চালু\s*করো|ওপেন\s*করো)", raw)
        if m_bn:
            target = m_bn.group(1).strip().strip("\"'")
    if not target:
        return None
    url = instant_link(target)
    if not url:
        return None
    if link_error(url) is not None:
        return None
    if not url.lower().startswith(("http://", "https://")):
        return None
    return url


def _open_url_instant(url: str, drv=None) -> dict:
    """Open or reuse a browser tab or installed PWA for a safe https:// URL (Background mode, no Drive popup)."""
    from jini.desktop.open_links import KNOWN_SITE_ALIASES
    from jini.desktop.start_apps import launch_installed_app
    from jini.desktop.window_control import find_site_window

    try:
        if drv is not None:
            site_win = find_site_window(drv.list_windows(), url)
            if site_win is not None and drv.focus_window(site_win.title):
                get_action_journal().add(f"switched to {url}")
                return {"ok": True, "url": url, "reused": True, "title": site_win.title}
    except Exception:
        pass
    # Prefer installed desktop/PWA app (e.g. Brave YouTube PWA / Chrome Classroom PWA) when URL is a root homepage.
    clean_u = str(url or "").strip().rstrip("/").lower()
    for alias, alias_url in KNOWN_SITE_ALIASES.items():
        if alias_url.rstrip("/").lower() == clean_u and alias.isascii():
            launched = launch_installed_app(alias)
            if launched is not None:
                get_action_journal().add(f"opened app {launched.name}")
                return {"ok": True, "url": url, "reused": False, "launched_app": launched.name, "is_pwa": launched.is_pwa}
            break
    try:
        import webbrowser

        webbrowser.open(url)
        get_action_journal().add(f"opened {url}")
        return {"ok": True, "url": url, "reused": False}
    except Exception as exc:
        return {"ok": False, "url": url, "error": str(exc)}


def _open_app_or_site(app_name: str, fallback_url: str = "", drv=None) -> dict:
    """Reuse open window/PWA/tab -> launch installed Store/PWA app -> fallback URL/AppOpener."""
    from jini.desktop.start_apps import launch_installed_app
    from jini.desktop.window_control import find_app_window, find_site_window, restore_and_focus_window

    if drv is None:
        try:
            drv = get_desktop_driver()
            drv.start()
        except Exception:
            drv = None
    if drv is not None:
        try:
            wins = drv.list_windows()
            app_win = find_app_window(wins, app_name)
            if app_win is not None:
                reused = restore_and_focus_window(app_name, drv) or (app_win if drv.focus_window(app_win.title) else None)
                if reused is not None:
                    get_action_journal().add(f"switched to {app_name}")
                    return {"ok": True, "reused": True, "title": reused.title, "app": app_name}
            if fallback_url:
                site_win = find_site_window(wins, fallback_url)
                if site_win is not None and drv.focus_window(site_win.title):
                    get_action_journal().add(f"switched to {app_name}")
                    return {"ok": True, "reused": True, "title": site_win.title, "app": app_name}
        except Exception:
            pass
    launched = launch_installed_app(app_name)
    if launched is not None:
        get_action_journal().add(f"opened app {launched.name}")
        return {"ok": True, "reused": False, "launched_app": launched.name, "is_pwa": launched.is_pwa, "app": app_name}
    if fallback_url:
        return _open_url_instant(fallback_url, drv)
    return {"ok": False, "error": f"{app_name} not found"}


def _parse_select_target_intent(text: str) -> str | None:
    """Match universal EN/BN selection/click phrases (`'select 1st profile'`, `'click 2nd notification'`)."""
    raw = " ".join(str(text or "").strip().rstrip(".!?।\u0964").split())
    if not raw or len(raw) > 120:
        return None
    low = raw.lower()
    # Let numbered-badge handler own `'click 7'` / `'click number 3'`.
    if re.fullmatch(r"(?:click|tap|press)\s+(?:number\s+)?(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)", low):
        return None
    # Skip explicit keyboard chords / mouse-at-pointer verbs already owned by instant.py.
    if low in ("click", "double click", "right click", "select all"):
        return None
    m_en = re.fullmatch(r"(?:select|choose|pick|click|tap)(?:\s+(?:on|the))?\s+(.{2,80})", raw, re.IGNORECASE)
    if m_en:
        target = m_en.group(1).strip().strip("\"'")
        if target and not re.match(r"^(?:all|none|this|that|it|here)$", target, re.IGNORECASE):
            return target
    m_bn = re.fullmatch(
        r"(.{2,60}?)\s*(?:টা|টি|এ|তে)?\s*(?:সিলেক্ট\s*করো|সিলেক্ট\s*করুন|বেছে\s*নাও|বেছে\s*নিন|ক্লিক\s*করো|ক্লিক\s*করুন|চাপো)",
        raw,
    )
    if m_bn:
        cand = m_bn.group(1).strip().strip("\"'")
        if not re.search(r"^(?:নম্বর|নাম্বার)\b|[\d০-৯]+\s*(?:নম্বর|নাম্বার)", cand):
            return cand
    return None


def _try_instant_select_target(target: str, drv, *, speak=None, listen_once=None) -> str | None:
    """Resolve `target` via HybridResolver (UIA ordinal/fuzzy -> warm OCR -> grounder) with SafetyGate."""
    from jini.desktop.commands import parse_command
    from jini.desktop.driver_base import pixel_to_norm
    from jini.safety.gate import GateVerdict
    from jini.safety.modes import ExecutionMode

    resolver = _make_hybrid_resolver(drv)
    ax_table = drv.read_ax_tree()
    hit = resolver.resolve(target, ax_table=ax_table)
    if hit is None:
        return None

    mm = get_mode_manager()
    gate = get_safety_gate()
    reg = get_confirm_registry()
    el = ax_table.get(hit.element_index) if hit.element_index is not None else None
    active_win = drv.active_window()
    active_app = active_win.title if active_win is not None else ""

    if el is not None:
        cmd = parse_command({"verb": "el_press", "args": {"index": el.index}})
        eff_mode = mm.mode
    else:
        nx, ny = pixel_to_norm(drv, hit.x, hit.y)
        cmd = parse_command({"verb": "click", "args": {"target": {"norm": [nx, ny]}}})
        eff_mode = mm.mode

    dec = gate.evaluate(cmd, mode=eff_mode, target_el=el, active_app=active_app)
    if dec.verdict == GateVerdict.DENY:
        return f"আকা, নিরাপত্তার কারণে এটি ব্লক করা হয়েছে: {dec.reason}"
    if dec.verdict == GateVerdict.CONFIRM:
        pending = reg.create(
            summary=f"select '{target}': {dec.reason}",
            tier=dec.tier,
            reason=dec.reason,
            action_repr=f"{cmd.verb} {cmd.args}",
        )
        if not _confirm_via_hud(
            pending,
            speak=speak,
            listen_once=listen_once,
            voice_prompt=f"আকা, '{target}'-এ ক্লিক করার আগে অনুমতি চাই ({dec.reason})—'হ্যাঁ' বলুন অথবা Confirm চাপুন।",
        ):
            return f"আকা, এটি চালানোর আগে নিশ্চিত করতে হবে: {dec.reason}"

    res = drv.execute(cmd, mode=eff_mode, target_el=el, ax_table=ax_table)
    if res.ok:
        get_action_journal().add(f"selected {target}")
        return "হুকুম তামিল করেছি আকা!"
    if el is None and eff_mode == ExecutionMode.BACKGROUND and res.error_code in ("requires_drive", "off_target_window"):
        if _confirm_drive_escalation("মাউস ক্লিক নিয়ন্ত্রণ", res.message, speak=speak, listen_once=listen_once):
            res2 = drv.execute(cmd, mode=ExecutionMode.DRIVE, target_el=el, ax_table=ax_table)
            if res2.ok:
                get_action_journal().add(f"selected {target}")
                return "হুকুম তামিল করেছি আকা!"
    return None


def _parse_in_window_search_query(text: str) -> str | None:
    """Match contextual follow-up `'search love song'` / `'love song সার্চ করো'` (not store/web searches)."""
    raw = " ".join(str(text or "").strip().rstrip(".!?।\u0964").split())
    if not raw or len(raw) > 160:
        return None
    low = raw.lower()
    if any(
        skip in low
        for skip in (
            "search online", "search web", "search product", "find product",
            "on google", "in google", "on daraz", "on startech", "on amazon",
            "on ryans", "on pickaboo", "new tab", "নতুন ট্যাব", "দারাজ", "স্টারটেক", "আমাজন",
            "ইন্টারনেটে", "অনলাইনে", "দাম", "price",
        )
    ):
        return None
    m_en = re.fullmatch(r"(?:search(?:\s+for)?|find)\s+(.{1,100})", raw, re.IGNORECASE)
    if m_en:
        q = m_en.group(1).strip().strip("\"'")
        if q and not re.match(r"^(?:the\s+)?(?:price|product|assignment|deadline|class|email|mail)\b", q, re.IGNORECASE):
            return q
    m_bn = re.fullmatch(r"(.{1,80}?)\s+(?:সার্চ\s*করো|সার্চ\s*করুন|খোঁজো|খুঁজে\s*দাও)", raw)
    if m_bn:
        return m_bn.group(1).strip().strip("\"'")
    return None


def _try_in_window_search(query: str, drv) -> dict | None:
    """Search `query` right inside the already-open YouTube PWA/tab or active browser window (no extra tab!)."""
    from jini.desktop.commands import parse_command
    from jini.desktop.elements import TEXT_ROLES
    from jini.desktop.window_control import find_site_window, is_browser_window
    from jini.safety.modes import ExecutionMode

    try:
        wins = drv.list_windows()
    except Exception:
        return None
    yt_win = find_site_window(wins, "https://www.youtube.com")
    active = drv.active_window()
    target_win = None
    is_yt = False
    if yt_win is not None and (active is None or active.hwnd == yt_win.hwnd or "jini" in (active.title or "").lower() or "youtube" in (active.title or "").lower()):
        target_win = yt_win
        is_yt = True
    elif yt_win is not None and any("youtube" in w.lower() for w, _ in get_action_journal().recent()[-3:]):
        target_win = yt_win
        is_yt = True
    elif active is not None and is_browser_window(active):
        target_win = active
        is_yt = "youtube" in (active.title or "").lower()

    if target_win is None:
        return None

    try:
        drv.focus_window(target_win.title)
        ax = drv.read_ax_tree()
        search_el = next(
            (
                el for el in ax
                if el.enabled
                and not el.is_password
                and el.role in (TEXT_ROLES | {"searchfield", "combobox", "edit"})
                and "search" in (el.name or "").lower()
                and (not is_yt or "address" not in (el.name or "").lower())
            ),
            None,
        )
        if search_el is not None:
            r_type = drv.execute(
                parse_command({"verb": "el_type", "args": {"index": search_el.index, "text": query}}),
                mode=ExecutionMode.BACKGROUND,
                target_el=search_el,
                ax_table=ax,
            )
            if r_type.ok:
                search_btn = next(
                    (
                        el for el in ax
                        if el.enabled and el.role == "button" and "search" in (el.name or "").lower() and "voice" not in (el.name or "").lower()
                    ),
                    None,
                )
                if search_btn is not None:
                    drv.execute(
                        parse_command({"verb": "el_press", "args": {"index": search_btn.index}}),
                        mode=ExecutionMode.BACKGROUND,
                        target_el=search_btn,
                        ax_table=ax,
                    )
                    get_action_journal().add(f"searched {query} in {target_win.title[:40]}")
                    return {"ok": True, "reused": True, "via": "uia-search", "window": target_win.title}
                if get_mode_manager().mode == ExecutionMode.DRIVE:
                    drv.execute(parse_command({"verb": "press", "args": {"keys": ["enter"]}}), mode=ExecutionMode.DRIVE)
                    get_action_journal().add(f"searched {query} in {target_win.title[:40]}")
                    return {"ok": True, "reused": True, "via": "uia-type+enter", "window": target_win.title}
        if get_mode_manager().mode == ExecutionMode.DRIVE and is_yt:
            import urllib.parse

            search_url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query)
            drv.execute(parse_command({"verb": "press", "args": {"keys": ["ctrl", "l"]}}), mode=ExecutionMode.DRIVE)
            drv.execute(parse_command({"verb": "type", "args": {"text": search_url}}), mode=ExecutionMode.DRIVE)
            drv.execute(parse_command({"verb": "press", "args": {"keys": ["enter"]}}), mode=ExecutionMode.DRIVE)
            get_action_journal().add(f"searched {query} in YouTube")
            return {"ok": True, "reused": True, "via": "ctrl+l", "window": target_win.title}
    except Exception:
        pass
    return None


def _parse_quick_open_app(text: str) -> str | None:
    """Match simple EN/BN app launch clause (`'open notepad'`, `'নোটপ্যাড খোলো'`) for known apps only."""
    from jini.desktop.window_control import APP_ALIASES, APP_EXES, canonical_app_name

    raw = " ".join(str(text or "").strip().lower().rstrip(".!?।\u0964").split())
    if not raw:
        return None
    known = set(APP_EXES.keys()) | set(APP_ALIASES.keys())
    m_en = re.fullmatch(r"(?:open|launch|start)\s+(?:the\s+|my\s+)?(.{1,32}?)(?:\s+app)?", raw)
    if m_en and m_en.group(1).strip() in known:
        return canonical_app_name(m_en.group(1).strip())
    m_bn = re.fullmatch(r"(.{1,32}?)\s*(?:টা|কে)?\s*(?:খোলো|খুলুন|চালু\s*করো|ওপেন\s*করো)", raw)
    if m_bn and m_bn.group(1).strip() in known:
        return canonical_app_name(m_bn.group(1).strip())
    return None


def request_voice_pipeline_reload() -> None:
    """Signal the running worker loop to hot-reload Live/Modular voice pipelines."""
    _voice_reload_event.set()


def reload_voice_pipeline() -> bool:
    """Synchronously reload active worker voice pipeline when bound, else schedule reload."""
    with _live_runtime_lock:
        fn = _active_reload_fn
    if fn is not None:
        return bool(fn())
    request_voice_pipeline_reload()
    return False


def sync_live_execution_mode(mode=None) -> bool:
    """Propagate execution mode updates to any active LiveSession immediately."""
    resolved = mode if mode is not None else get_mode_manager().mode
    with _live_runtime_lock:
        session = _active_live_session
        if session is not None and hasattr(session, "set_execution_mode"):
            session.set_execution_mode(resolved)
            return True
    return False


def _release_live_audio_on_kill() -> None:
    """Immediately flush live playback, stop mic capture, clear badges & drop queued follow-ups when KillSwitch fires."""
    if not get_kill_switch().stopped:
        return
    clear_follow_ups()
    if _numbered_badges is not None:
        try:
            _numbered_badges.clear(_desktop_driver)
        except Exception:
            pass
    with _live_runtime_lock:
        brg = _active_live_bridge
        mic_pump = _active_mic_streamer
    if brg is not None and getattr(brg, "audio_output", None) is not None:
        try:
            brg.audio_output.flush_interrupt()
        except Exception:
            pass
    if mic_pump is not None:
        try:
            mic_pump.set_active(False, wait=False)
        except Exception:
            pass


def get_mode_manager():
    global _mode_manager
    with _desktop_lock:
        if _mode_manager is None:
            from jini.safety.modes import ModeManager

            _mode_manager = ModeManager(
                initial_mode=str(CONFIG.get("execution_mode", "background") or "background"),
                drive_consent=bool(CONFIG.get("drive_consent", False)),
            )
        return _mode_manager


def get_kill_switch():
    global _kill_switch
    with _desktop_lock:
        if _kill_switch is None:
            from jini.safety.killswitch import KillSwitch

            _kill_switch = KillSwitch()
        return _kill_switch


def get_confirm_registry():
    global _confirm_registry
    with _desktop_lock:
        if _confirm_registry is None:
            from jini.safety.gate import ConfirmRegistry

            _confirm_registry = ConfirmRegistry(default_ttl_s=float(CONFIG.get("confirm_timeout_s", 30)))
        return _confirm_registry


def get_safety_gate():
    global _safety_gate
    with _desktop_lock:
        if _safety_gate is None:
            from jini.computer_use.decider import LocalHeuristicDecider, make_gate_decider
            from jini.safety.gate import SafetyGate

            _safety_gate = SafetyGate(decider_fn=make_gate_decider(LocalHeuristicDecider()))
        return _safety_gate


def get_numbered_badges():
    global _numbered_badges
    with _desktop_lock:
        if _numbered_badges is None:
            from jini.computer_use.numbers import NumberedBadgesController

            _numbered_badges = NumberedBadgesController()
        return _numbered_badges


def get_action_journal():
    global _action_journal
    with _desktop_lock:
        if _action_journal is None:
            from jini.computer_use.journal import Journal

            _action_journal = Journal()
        return _action_journal


def get_task_files():
    global _task_files
    with _desktop_lock:
        if _task_files is None:
            from jini.computer_use.task_files import TaskFiles

            _task_files = TaskFiles()
        return _task_files


def submit_command_text(text: str) -> dict:
    """Route typed text from the floating command bar: instant -> live session -> queued Brain turn."""
    cleaned = str(text or "").strip()
    if not cleaned:
        return {"ok": False, "error": "empty_command"}
    ks = get_kill_switch()
    if ks.stopped:
        return {"ok": False, "error": "emergency_stop_active"}

    instant_reply = try_instant_desktop_text(cleaned)
    if instant_reply is not None:
        if _active_overlay is not None:
            try:
                _active_overlay.set_state("idle", instant_reply[:160])
            except Exception:
                pass
        return {"ok": True, "route": "instant", "reply": instant_reply}

    with _live_runtime_lock:
        sess = _active_live_session
    if sess is not None and getattr(sess, "is_connected", False):
        try:
            if sess.send_text(cleaned):
                return {"ok": True, "route": "live", "reply": "Sent to live session."}
        except Exception:
            pass

    if not enqueue_follow_up(cleaned):
        return {"ok": False, "error": "queue_full"}
    if _active_wake_event is not None:
        try:
            _active_wake_event.set()
        except Exception:
            pass
    return {"ok": True, "route": "queued", "reply": "Queued."}


def get_desktop_driver():
    """Return shared DesktopDriver (native Rust driver when available, else PythonDesktopDriver) wired to KillSwitch."""
    global _desktop_driver
    ks = get_kill_switch()
    mm = get_mode_manager()
    with _desktop_lock:
        if _desktop_driver is None:
            from jini.desktop.rust_client import create_desktop_driver

            drv = create_desktop_driver(
                prefer_native=True,
                enable_hooks=bool(CONFIG.get("driver_enable_hooks", True)),
            )
            ks.register_release_callback(drv.release_all)

            def _on_hook(ev: dict) -> None:
                kind = ev.get("kind")
                ts = ev.get("ts")
                if kind == "hooks_lost":
                    ks.on_hooks_lost()
                elif kind == "escape":
                    ks.on_escape(ts=ts)
                elif kind in ("key_down", "mouse_move", "mouse_click", "mouse_wheel"):
                    ks.on_user_input(kind, mm.mode, ts=ts, x=ev.get("x"), y=ev.get("y"))

            drv.subscribe_hooks(_on_hook)
            _desktop_driver = drv
        return _desktop_driver


def prewarm_desktop_driver_async() -> None:
    """Start the native desktop driver & hooks in the background so the first mouse command runs in <15ms."""
    if not CONFIG.get("driver_prewarm", True):
        return

    def _warm():
        try:
            drv = get_desktop_driver()
            drv.start()
        except Exception as e:
            log(f"driver prewarm skipped: {e.__class__.__name__}: {e}")

    threading.Thread(target=_warm, daemon=True, name="DriverPrewarm").start()


def try_instant_desktop_text(text: str, *, speak=None, listen_once=None) -> str | None:
    """Execute 0ms instant mouse/key/window/chained phrases (Background-first, EN/BN Drive escalation)."""
    try:
        from jini.computer_use.instant import (
            execute_instant_command,
            is_browser_chord_candidate,
            parse_instant_command,
            parse_shell_app_intent,
            parse_window_command,
            split_chained_command,
        )
        from jini.computer_use.numbers import parse_number_command
        from jini.desktop.window_control import execute_window_op
        from jini.safety.modes import ExecutionMode
    except Exception:
        return None

    head, chained_rest = split_chained_command(text)
    if not chained_rest:
        head = text

    badges = get_numbered_badges()
    num_cmd = parse_number_command(head, active=badges.active)
    select_target = _parse_select_target_intent(head) if num_cmd is None else None
    in_win_search = _parse_in_window_search_query(head)
    quick_url = _parse_quick_open_url(head)
    quick_app = _parse_quick_open_app(head) if chained_rest else None
    win_cmd = parse_window_command(head)
    is_instant = (
        parse_instant_command(head) is not None
        or parse_shell_app_intent(head) is not None
        or is_browser_chord_candidate(head)
    )
    if (
        select_target is None
        and in_win_search is None
        and quick_url is None
        and quick_app is None
        and win_cmd is None
        and num_cmd is None
        and not is_instant
    ):
        return None

    ks = get_kill_switch()
    if ks.aborted:
        clear_follow_ups()
        badges.clear(_desktop_driver)
        return "আকা, জরুরি স্টপ বা ইউজার টেকওভার চালু আছে—মাউস কমান্ড এখন থামানো হয়েছে।"

    drv = get_desktop_driver()
    drv.start()

    def _finish_ok(msg: str) -> str:
        if chained_rest:
            enqueue_follow_up(chained_rest)
        return msg

    if select_target is not None and not is_instant:
        sel_reply = _try_instant_select_target(select_target, drv, speak=speak, listen_once=listen_once)
        if sel_reply is not None:
            return _finish_ok(sel_reply)
        if in_win_search is None and quick_url is None and quick_app is None and win_cmd is None and num_cmd is None:
            return None

    if in_win_search is not None:
        s_out = _try_in_window_search(in_win_search, drv)
        if s_out is not None and s_out.get("ok"):
            return _finish_ok(f"হুকুম তামিল করেছি আকা—খোলা উইন্ডোতেই '{in_win_search}' সার্চ করে দিলাম!")
        if quick_url is None and quick_app is None and win_cmd is None and num_cmd is None and not is_instant:
            return None

    if quick_url is not None:
        u_out = _open_url_instant(quick_url, drv)
        if u_out.get("ok"):
            if u_out.get("reused"):
                return _finish_ok("হুকুম তামিল করেছি আকা—খোলা উইন্ডোটিই সামনে নিয়ে এসেছি!")
            if u_out.get("launched_app"):
                return _finish_ok(f"হুকুম তামিল করেছি আকা—ইনস্টল করা {u_out['launched_app']} অ্যাপটি খুলে দিয়েছি!")
            return _finish_ok("হুকুম তামিল করেছি আকা—ব্রাউজারে খুলে দিয়েছি!")
        return f"আকা, লিংকটি খোলা যায়নি: {u_out.get('error', '')}"

    if num_cmd is not None:
        mm = get_mode_manager()
        gate = get_safety_gate()
        reg = get_confirm_registry()
        # When numbered badges are NOT active and user says e.g. 'click 2' (no 'number' word),
        # try matching a real UIA button ('Two' / '2') first before returning 'no active badge'.
        if (
            isinstance(num_cmd, int)
            and num_cmd > 0
            and not badges.active
            and is_instant
            and "number" not in head.lower()
            and "নম্বর" not in head
            and "নাম্বার" not in head
        ):
            res_btn = execute_instant_command(
                head,
                driver=drv,
                safety_gate=gate,
                mode=mm.mode,
                exclude_hwnds=_hud_exclude_hwnds(),
                skip_drive_verbs_in_background=True,
            )
            if res_btn is not None:
                if res_btn.ok:
                    return _finish_ok("হুকুম তামিল করেছি আকা!")
                if res_btn.error_code == "gate_denied":
                    return f"আকা, নিরাপত্তার কারণে এটি ব্লক করা হয়েছে: {res_btn.message}"
                if res_btn.error_code == "requires_confirm":
                    return f"আকা, এটি চালানোর আগে নিশ্চিত করতে হবে: {res_btn.message}"

        def _confirm_badge(el, reason: str, tier: int) -> bool:
            pending = reg.create(
                summary=f"click #{el.index}: {reason}",
                tier=tier,
                reason=reason,
                action_repr=f"el_press #{el.index}",
            )
            return _confirm_via_hud(
                pending,
                speak=speak,
                listen_once=listen_once,
                voice_prompt=f"আকা, এই বাটনে ক্লিক করার আগে অনুমতি চাই ({reason})—'হ্যাঁ' বলুন অথবা Confirm চাপুন।",
            )

        res_num = badges.handle_command(
            num_cmd,
            driver=drv,
            safety_gate=gate,
            mode=mm.mode,
            confirm_fn=_confirm_badge,
        )
        if res_num.ok:
            if num_cmd == "show":
                return f"আকা, {res_num.count}টি নম্বর দেখালাম—'click 1' অথবা 'hide numbers' বলুন।"
            if num_cmd == "hide":
                return "আকা, নম্বরগুলো লুকিয়ে দিলাম।"
            return _finish_ok("হুকুম তামিল করেছি আকা!")
        if res_num.error_code == "gate_denied":
            return f"আকা, নিরাপত্তার কারণে এটি ব্লক করা হয়েছে: {res_num.message}"
        if res_num.error_code == "requires_confirm":
            return f"আকা, এটি চালানোর আগে নিশ্চিত করতে হবে: {res_num.message}"
        return f"আকা, {res_num.message}"

    if quick_app is not None:
        out = tool_control_applications(quick_app, "open")
        if out.get("done"):
            return _finish_ok("হুকুম তামিল করেছি আকা!")
        return f"আকা, {quick_app} খোলা যায়নি: {out.get('why', '')}"

    if win_cmd is not None:
        op, app = win_cmd
        res_win = execute_window_op(app, op, driver=drv)
        if res_win.get("ok"):
            get_action_journal().add(f"{op.replace('_', ' ')} {app}")
            if op == "close_window" and res_win.get("still_open"):
                return "আকা, বন্ধ করার অনুরোধ পাঠিয়েছি—সেভ প্রম্পট থাকলে একটু দেখে নিন।"
            return _finish_ok("হুকুম তামিল করেছি আকা!")
        return f"আকা, উইন্ডো কাজটি করা যায়নি: {res_win.get('error', '')}"

    mm = get_mode_manager()
    gate = get_safety_gate()
    reg = get_confirm_registry()
    excl = _hud_exclude_hwnds()

    def _confirm_action(cmd, reason: str, tier: int) -> bool:
        pending = reg.create(
            summary=f"{cmd.verb}: {reason}",
            tier=tier,
            reason=reason,
            action_repr=f"{cmd.verb} {cmd.args}",
        )
        return _confirm_via_hud(
            pending,
            speak=speak,
            listen_once=listen_once,
            voice_prompt=f"আকা, এটি চালানোর আগে অনুমতি চাই ({reason})—'হ্যাঁ' বলুন অথবা Confirm চাপুন।",
        )

    res = execute_instant_command(
        head,
        driver=drv,
        safety_gate=gate,
        mode=mm.mode,
        confirm_fn=_confirm_action,
        exclude_hwnds=excl,
        skip_drive_verbs_in_background=True,
    )
    if res is None:
        return None
    if res.ok:
        return _finish_ok("হুকুম তামিল করেছি আকা!")
    if res.via == "gate-deny" or res.error_code == "password_protected":
        return f"আকা, নিরাপত্তার কারণে এটি ব্লক করা হয়েছে: {res.message}"
    if res.error_code == "requires_confirm":
        return f"আকা, এটি চালানোর আগে নিশ্চিত করতে হবে: {res.message}"

    if mm.mode == ExecutionMode.BACKGROUND and res.error_code in (
        "requires_drive",
        "off_target_window",
        "no_target_app",
        "stale_target",
        "bad_command",
    ):
        if _confirm_drive_escalation(
            "মাউস ও কীবোর্ড নিয়ন্ত্রণ",
            res.message,
            speak=speak,
            listen_once=listen_once,
        ):
            res2 = execute_instant_command(
                head,
                driver=drv,
                safety_gate=gate,
                mode=ExecutionMode.DRIVE,
                confirm_fn=_confirm_action,
                exclude_hwnds=excl,
            )
            if res2 is not None and res2.ok:
                return _finish_ok("হুকুম তামিল করেছি আকা!")
            if res2 is not None and res2.error_code == "requires_confirm":
                return f"আকা, এটি চালানোর আগে নিশ্চিত করতে হবে: {res2.message}"
            if res2 is not None:
                return f"আকা, এটি এখন চালানো যাচ্ছে না (drive মোড): {res2.message}"
        return "আকা, Drive মোডের অনুমতি পাওয়া যায়নি—মাউস কমান্ড বাতিল করলাম।"

    return f"আকা, এটি এখন চালানো যাচ্ছে না ({mm.mode.value} মোড): {res.message}"


def _hud_exclude_hwnds() -> list[int]:
    hwnds: list[int] = []
    try:
        if _active_bridge is not None:
            h = int(getattr(_active_bridge, "_hwnd", 0) or 0)
            if h:
                hwnds.append(h)
            rw = getattr(_active_bridge, "_robot_layered", None)
            if rw is not None and getattr(rw, "hwnd", 0):
                hwnds.append(int(rw.hwnd))
    except Exception:
        pass
    return hwnds
from jini.core.config import (
    YES_WORDS as YES_WORDS,
)
from jini.core.config import (
    _load_env_fallback as _load_env_fallback,
)
from jini.core.config import (
    save_config_file as save_config_file,
)
from jini.core.logging_setup import (
    _LOG_DIR as _LOG_DIR,
)
from jini.core.logging_setup import (
    Perf,
    log,
)
from jini.core.logging_setup import (
    _file_logger as _file_logger,
)
from jini.ui.bridge import (
    JiniBridge,
    Overlay,
)
from jini.ui.window import (
    _cursor_working_area as _cursor_working_area,
)
from jini.ui.window import (
    configure_native_window,
    make_window,
    start_hotkey,
    start_tray,
)
from jini.ui.window import (
    screen_size as screen_size,
)
from jini.ui.window import (
    window_geometry as window_geometry,
)

# ----------------------------------------------------------------- Module registration & single-instance mutex
# Ensure running as `python jini_assistant.py` (__main__) still exposes sys.modules["jini_assistant"].
sys.modules.setdefault("jini_assistant", sys.modules[__name__])

_SINGLE_INSTANCE_MUTEX = None
_MUTEX_ACQUIRED = False


def _acquire_single_instance_mutex():
    """Acquire the Windows single-instance mutex once when launched interactively."""
    global _SINGLE_INSTANCE_MUTEX, _MUTEX_ACQUIRED
    if _MUTEX_ACQUIRED:
        return
    if (
        sys.platform != "win32"
        or "pytest" in sys.modules
        or "PYTEST_CURRENT_TEST" in os.environ
        or any("pytest" in arg for arg in sys.argv)
    ):
        return
    already_exists = False
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("project.jini.ai.assistant.v2")
        kernel32 = ctypes.windll.kernel32
        _SINGLE_INSTANCE_MUTEX = kernel32.CreateMutexW(None, False, "ProjectJini_SingleInstance_Mutex")
        if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            already_exists = True
            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW(None, "Jini")
            if hwnd:
                user32.ShowWindow(hwnd, 9)
                user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
                user32.SetForegroundWindow(hwnd)
        else:
            _MUTEX_ACQUIRED = True
    except Exception:
        pass
    if already_exists:
        sys.exit(0)

# ----------------------------------------------------------------- Optional 3rd party libs
try:
    import webview
except Exception:
    webview = None

try:
    import pygame
except Exception:
    pygame = None

try:
    import edge_tts
except Exception:
    edge_tts = None

try:
    from google import genai
    from google.genai import types as gtypes
except Exception:
    genai = None
    gtypes = None

try:
    import speech_recognition as sr
except Exception:
    sr = None

try:
    import pyautogui
    pyautogui.FAILSAFE = True
except Exception:
    pyautogui = None

try:
    import psutil
except Exception:
    psutil = None


# ================================================================== Built-in Tools
def tool_play_youtube_video(query: str) -> dict:
    """Play or search a video/song on YouTube, reusing any open YouTube PWA/tab first (no extra tab!)."""
    import urllib.parse

    search_url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query)
    try:
        from jini.desktop.commands import parse_command
        from jini.desktop.elements import TEXT_ROLES
        from jini.desktop.window_control import find_site_window
        from jini.safety.modes import ExecutionMode

        drv = get_desktop_driver()
        drv.start()
        yt_win = find_site_window(drv.list_windows(), search_url)
        if yt_win is not None and drv.focus_window(yt_win.title):
            # 1. Background-safe UIA in-place Search box (works WITHOUT Drive mode!)
            try:
                ax = drv.read_ax_tree()
                search_el = next(
                    (
                        el for el in ax
                        if el.enabled
                        and not el.is_password
                        and el.role in (TEXT_ROLES | {"searchfield", "combobox", "edit"})
                        and "search" in (el.name or "").lower()
                        and "address" not in (el.name or "").lower()
                    ),
                    None,
                )
                search_btn = next(
                    (
                        el for el in ax
                        if el.enabled
                        and el.role == "button"
                        and "search" in (el.name or "").lower()
                        and "voice" not in (el.name or "").lower()
                    ),
                    None,
                )
                if search_el is not None and search_btn is not None:
                    r_t = drv.execute(
                        parse_command({"verb": "el_type", "args": {"index": search_el.index, "text": query}}),
                        mode=ExecutionMode.BACKGROUND,
                        target_el=search_el,
                        ax_table=ax,
                    )
                    if r_t.ok:
                        r_p = drv.execute(
                            parse_command({"verb": "el_press", "args": {"index": search_btn.index}}),
                            mode=ExecutionMode.BACKGROUND,
                            target_el=search_btn,
                            ax_table=ax,
                        )
                        if r_p.ok:
                            get_action_journal().add(f"searched {query} in YouTube")
                            return {"done": True, "played": query, "reused_tab": True, "via": "uia-search"}
            except Exception:
                pass
            # 2. Drive mode address-bar navigation inside the same YouTube tab/PWA
            if get_mode_manager().mode == ExecutionMode.DRIVE:
                drv.execute(parse_command({"verb": "press", "args": {"keys": ["ctrl", "l"]}}), mode=ExecutionMode.DRIVE)
                drv.execute(parse_command({"verb": "type", "args": {"text": search_url}}), mode=ExecutionMode.DRIVE)
                drv.execute(parse_command({"verb": "press", "args": {"keys": ["enter"]}}), mode=ExecutionMode.DRIVE)
                get_action_journal().add(f"searched {query} in YouTube")
                return {"done": True, "played": query, "reused_tab": True, "via": "ctrl+l"}
    except Exception:
        pass
    try:
        from tools.offline_intent_engine import _play_youtube_async
        _play_youtube_async(query)
    except Exception:
        import webbrowser
        webbrowser.open(search_url)
    get_action_journal().add(f"opened youtube {query}")
    return {"done": True, "played": query, "reused_tab": False}


def tool_control_applications(app_name: str, action: str = "open") -> dict:
    """Open (with window reuse & foreground check) or gracefully close (`SC_CLOSE`) an application."""
    try:
        from tools.sanitizers import sanitize_app_name
        name = sanitize_app_name(app_name)
    except Exception:
        name = app_name.strip().lower() if re.fullmatch(r"[a-z0-9_.-]+", app_name.strip().lower()) else None
    if not name:
        return {"done": False, "why": "invalid or unsafe app name"}

    from jini.desktop.window_control import (
        execute_window_op,
        restore_and_focus_window,
        verify_app_opened,
    )

    act = str(action or "open").strip().lower()
    if act == "close":
        try:
            drv = get_desktop_driver()
            drv.start()
            close_res = execute_window_op(name, "close_window", driver=drv)
            if close_res.get("ok"):
                get_action_journal().add(f"closed {name}")
                return {
                    "done": True,
                    "app": name,
                    "action": "close",
                    "graceful": True,
                    "still_open": bool(close_res.get("still_open")),
                    "message": close_res.get("message", ""),
                }
        except Exception:
            pass
        try:
            import AppOpener
            AppOpener.close(name, match_depth=2, throw_error=False, output=False)
            return {"done": True, "app": name, "action": "close", "graceful": False}
        except Exception:
            return {"done": False, "app": name, "action": "close", "why": f"No open window found for {name}"}

    before_proc = ""
    drv = None
    try:
        drv = get_desktop_driver()
        drv.start()
        active_before = drv.active_window()
        before_proc = active_before.process_name if active_before else ""
        reused = restore_and_focus_window(name, drv)
        if reused is not None:
            get_action_journal().add(f"switched to {name}")
            return {
                "done": True,
                "app": name,
                "action": "open",
                "reused": True,
                "verified": True,
                "title": reused.title,
            }
    except Exception:
        drv = None

    # Prefer Windows Store / MSIX / Chrome-Brave-Edge PWA registered under Start Menu (shell:AppsFolder)
    try:
        from jini.desktop.start_apps import launch_installed_app

        launched_app = launch_installed_app(name)
        if launched_app is not None:
            get_action_journal().add(f"opened app {launched_app.name}")
            return {
                "done": True,
                "app": name,
                "action": "open",
                "reused": False,
                "launched_via": "appsfolder",
                "is_pwa": launched_app.is_pwa,
                "display_name": launched_app.name,
            }
    except Exception:
        pass

    if os.name == "nt" and name in ("notepad", "paint", "calculator", "explorer"):
        subprocess.run(["cmd", "/c", "start", "", name], shell=False)
    else:
        try:
            import AppOpener  # best app matching when present
            AppOpener.open(name, match_depth=2, throw_error=False, output=False)
        except ImportError:
            if os.name != "nt":
                return {"done": False, "why": "app control needs Windows"}
            subprocess.run(["cmd", "/c", "start", "", name], shell=False)

    verified_info = None
    if drv is not None:
        try:
            verified_info = verify_app_opened(
                name,
                drv,
                before_proc=before_proc,
                exclude_hwnds=_hud_exclude_hwnds(),
                timeout_s=2.0,
            )
        except Exception:
            verified_info = None
    get_action_journal().add(f"opened {name}")
    return {
        "done": True,
        "app": name,
        "action": "open",
        "reused": False,
        "verified": None if verified_info is None else bool(verified_info.get("ok")),
        "foreground": verified_info.get("found") if isinstance(verified_info, dict) else "",
    }


def _parse_pointer_arg(raw: str) -> dict:
    """Parse optional coordinate/offset string ('0.5,0.5' | 'rel 60 -20' | 'left 60') or default to at_pointer."""
    txt = (raw or "").strip()
    if not txt:
        return {"at_pointer": True}
    cleaned = txt.replace(",", " ").split()
    dir_vecs = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
    if cleaned[0].lower() == "rel" and len(cleaned) >= 3:
        return {"rel": (int(round(float(cleaned[1]))), int(round(float(cleaned[2]))))}
    if cleaned[0].lower() in dir_vecs:
        vec = dir_vecs[cleaned[0].lower()]
        step = int(round(float(cleaned[1]))) if len(cleaned) >= 2 else 60
        step = max(1, min(2000, step))
        return {"rel": (vec[0] * step, vec[1] * step)}
    if len(cleaned) >= 2:
        return {"norm": (float(cleaned[0]), float(cleaned[1]))}
    return {"at_pointer": True}


def tool_keyboard_mouse_media(key_action: str, key: str = "") -> dict:
    """Media, mouse pointer, Unicode typing & hotkeys routed through SafetyGate, ExecutionMode & DesktopDriver."""
    from jini.desktop.commands import CommandParseError, parse_command
    from jini.safety.gate import GateVerdict
    from jini.safety.modes import ExecutionMode

    act = (key_action or "").strip().lower()
    presses = {
        "volumeup": "volumeup", "volume up": "volumeup",
        "volumedown": "volumedown", "volume down": "volumedown",
        "mute": "volumemute", "play": "playpause", "pause": "playpause",
        "play/pause": "playpause", "next": "nexttrack",
        "previous": "prevtrack", "prev": "prevtrack",
    }
    if act in presses:
        if pyautogui is None:
            return {"done": False, "why": "pyautogui missing for media keys"}
        n = 10 if "volume" in act else 1
        for _ in range(n):
            pyautogui.press(presses[act])
        return {"done": True, "action": act, "key": key, "via": "media-key"}

    try:
        if act == "type" and key:
            raw_cmd = {"verb": "type", "args": {"text": key}}
        elif act == "press" and key:
            keys = [k.strip().lower() for k in key.split("+") if k.strip()]
            raw_cmd = {"verb": "press", "args": {"keys": keys}}
        elif act in ("scroll_up", "scroll_down"):
            dy = 3 if act == "scroll_up" else -3
            raw_cmd = {"verb": "scroll", "args": {"target": _parse_pointer_arg(key), "dx": 0, "dy": dy}}
        elif act in ("click", "left_click"):
            raw_cmd = {"verb": "click", "args": {"target": _parse_pointer_arg(key), "button": "left", "count": 1}}
        elif act in ("double_click", "double"):
            raw_cmd = {"verb": "double", "args": {"target": _parse_pointer_arg(key), "button": "left", "count": 2}}
        elif act == "right_click":
            raw_cmd = {"verb": "right_click", "args": {"target": _parse_pointer_arg(key), "button": "right", "count": 1}}
        elif act == "middle_click":
            raw_cmd = {"verb": "click", "args": {"target": _parse_pointer_arg(key), "button": "middle", "count": 1}}
        elif act in ("move", "move_rel"):
            tgt = _parse_pointer_arg(key)
            if tgt.get("at_pointer"):
                return {"done": False, "why": "move requires coordinates ('x y') or offset ('right 60' / 'rel dx dy')"}
            raw_cmd = {"verb": "move", "args": {"target": tgt}}
        elif act == "drag":
            nums = [float(x) for x in (key or "").replace(",", " ").split()]
            if len(nums) != 4:
                return {"done": False, "why": "drag requires 4 normalized coordinates: 'x1 y1 x2 y2'"}
            raw_cmd = {
                "verb": "drag",
                "args": {"from_target": {"norm": (nums[0], nums[1])}, "to_target": {"norm": (nums[2], nums[3])}},
            }
        else:
            return {"done": False, "why": "unknown action"}
        cmd = parse_command(raw_cmd)
    except (CommandParseError, ValueError) as exc:
        return {"done": False, "why": str(exc)}
    mm = get_mode_manager()
    ks = get_kill_switch()
    if ks.aborted:
        return {"done": False, "why": f"Stopped by KillSwitch ({ks.reason or 'aborted'})"}

    drv = get_desktop_driver()
    drv.start()
    active_app = ""
    try:
        cur_win = drv.active_window()
        active_app = (cur_win.process_name or cur_win.title) if cur_win else ""
    except Exception:
        active_app = ""
    gate = get_safety_gate()
    decision = gate.evaluate(cmd, mode=mm.mode, active_app=active_app)
    if decision.verdict == GateVerdict.DENY:
        return {"done": False, "why": f"SafetyGate denied: {decision.reason}"}
    if decision.verdict == GateVerdict.CONFIRM:
        pending = get_confirm_registry().create(
            summary=f"{cmd.verb}: {decision.reason}",
            tier=decision.tier,
            reason=decision.reason,
            action_repr=f"{cmd.verb} {cmd.args}",
        )
        if not _confirm_via_hud(pending):
            return {"done": False, "requires_confirm": True, "why": f"Confirmation required: {decision.reason}"}
    if mm.mode == ExecutionMode.BACKGROUND:
        if cmd.verb in ("click", "double", "right_click", "scroll"):
            from jini.computer_use.instant import safe_background_target_app

            eff_app = safe_background_target_app(drv, _hud_exclude_hwnds())
            if eff_app:
                bg_res = drv.execute(cmd, mode=ExecutionMode.BACKGROUND, target_app=eff_app)
                if bg_res.ok:
                    return {"done": True, "action": act, "key": key, "via": bg_res.via, "why": bg_res.message}
        if not _confirm_drive_escalation(f"'{act}' অ্যাকশন", f"Direct HID action '{act}' requires Drive mode"):
            return {
                "done": False,
                "action": act,
                "requires_drive_consent": True,
                "why": f"Direct HID action '{act}' requires Drive mode (current mode: {mm.mode.value})",
            }
    elif mm.mode != ExecutionMode.DRIVE:
        return {
            "done": False,
            "why": f"Action '{act}' not allowed in {mm.mode.value} mode",
        }

    res = drv.execute(cmd, mode=ExecutionMode.DRIVE)
    return {"done": bool(res.ok), "action": act, "key": key, "via": res.via, "why": res.message}


def tool_system_power_and_shell(action: str, command: str = "") -> dict:
    """System control. action: shutdown | restart | sleep | lock | status | shell.
    'shell' runs a PowerShell command from `command`. Destructive actions are
    confirmed by the harness with a spoken yes before this runs."""
    action = action.strip().lower()
    if action == "shutdown":
        os.system("shutdown /s /t 20")
        return {"done": True, "action": "shutdown", "note": "20 s delay"}
    if action == "restart":
        os.system("shutdown /r /t 20")
        return {"done": True, "action": "restart", "note": "20 s delay"}
    if action == "sleep":
        os.system("rundll32.exe powrprof.dll,SetSuspendState 0,1,0")
        return {"done": True, "action": "sleep"}
    if action == "lock":
        os.system("rundll32.exe user32.dll,LockWorkStation")
        return {"done": True, "action": "lock"}
    if action == "status":
        if psutil is None:
            return {"done": False, "why": "psutil missing"}
        b = psutil.sensors_battery()
        return {
            "cpu": psutil.cpu_percent(interval=0.4),
            "memory": psutil.virtual_memory().percent,
            "battery": f"{b.percent}%" + (" (charging)" if b.power_plugged else " (on battery)") if b else None
        }
    if action in ("abort_shutdown", "cancel_shutdown"):
        os.system("shutdown /a")
        return {"done": True, "action": "abort_shutdown", "note": "shutdown cancelled"}
    if action == "shell" and command:
        try:
            from tools.sanitizers import validate_shell_command
            is_safe, reason = validate_shell_command(command)
            if not is_safe:
                return {"done": False, "why": reason}
        except Exception as exc:
            return {"done": False, "why": f"Shell validator failed: {exc}"}
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", command],
            capture_output=True, text=True, timeout=25
        )
        return {"done": out.returncode == 0, "output": (out.stdout or out.stderr)[-800:]}
    return {"done": False, "why": "unknown action"}


def tool_look_at_screen(question: str) -> dict:
    """Capture a HUD-excluded screen snapshot via DesktopDriver and answer a visual question."""
    if genai is None:
        return {"done": False, "why": "screen vision not available"}

    img_bytes = None
    mime_type = "image/jpeg"
    try:
        frame = get_desktop_driver().capture_snapshot(exclude_hwnds=_hud_exclude_hwnds())
        if frame.jpeg_bytes:
            img_bytes = frame.jpeg_bytes
    except Exception:
        img_bytes = None

    if img_bytes is None:
        if pyautogui is None:
            return {"done": False, "why": "screen capture unavailable"}
        buf = io.BytesIO()
        try:
            im = pyautogui.screenshot()
            im.save(buf, format="PNG")
            img_bytes = buf.getvalue()
            mime_type = "image/png"
        except Exception as e:
            return {"done": False, "why": f"screen capture unavailable: {e}"}

    try:
        raw_m = str(CONFIG.get("model", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite")
        vision_model = (
            "gemini-3.5-flash-lite"
            if raw_m.startswith("groq:") or raw_m.startswith("gemini-2.")
            else raw_m
        )
        r = genai_client().models.generate_content(
            model=vision_model,
            contents=[
                gtypes.Part.from_bytes(data=img_bytes, mime_type=mime_type),
                f"Look at this screenshot and answer in Bengali, briefly: {question}",
            ],
        )
        return {"done": True, "answer": r.text or ""}
    except Exception as e:
        return {"done": False, "why": str(e)}


def _default_desktop_planner(ctx: dict) -> dict:
    if genai is None or not os.environ.get("GEMINI_API_KEY"):
        return {"commands": [], "done": True, "summary": "No vision planner key configured."}
    from jini.computer_use.grounder import encode_grounding_jpeg

    frame = ctx["frame"]
    plan_jpeg, _w, _h = encode_grounding_jpeg(frame, max_edge=1280, quality=60)
    img_bytes = plan_jpeg or frame.jpeg_bytes
    ax_text = ctx["ax_table"].format_for_prompt(max_items=60)
    journal_text = str(ctx.get("journal") or "").strip()
    journal_block = f"{journal_text}\n" if journal_text else ""
    open_wins_text = str(ctx.get("open_windows") or "").strip()
    if not open_wins_text:
        try:
            from jini.desktop.window_control import format_open_windows_for_prompt

            drv_ref = _desktop_driver
            if drv_ref is not None:
                open_wins_text = format_open_windows_for_prompt(drv_ref.list_windows(), max_items=10)
        except Exception:
            open_wins_text = ""
    wins_block = f"{open_wins_text}\n" if open_wins_text else ""
    frame_note = "" if ctx.get("frame_changed", True) else "(Screen unchanged since last step.)\n"
    prompt = (
        f"Goal: {ctx['goal']}\nMode: {ctx['mode']}\nActive Window: {frame.active_window_title}\n"
        f"{frame_note}{wins_block}{journal_block}{ctx['app_notes']}\nControls:\n{ax_text}\n"
        "Emit up to 5 concise single-line commands, one per line, ending with `done \"summary\"`:\n"
        "- #N controls: `el_press #1`, `el_type #1 \"text\"`, `el_focus #1`, `scroll #1 -3`.\n"
        "- URLs/apps: `open \"https://...\"`, `open \"notepad\"`, `press win`, `wait 400`, `type \"<app>\"`, `press enter`.\n"
        "- Unlisted targets (normalized [0..1] coords): `click 0.5 0.5`, `double 0.25 0.40`, `click \"label\"`."
    )
    raw_m = str(CONFIG.get("model", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite")
    vmodel = raw_m if raw_m.startswith("gemini-") else "gemini-3.5-flash-lite"
    client = genai_client()
    img_part = gtypes.Part.from_bytes(data=img_bytes, mime_type="image/jpeg")

    if hasattr(client.models, "generate_content_stream"):
        def _stream_lines():
            buf = ""
            emitted = 0
            for chunk in client.models.generate_content_stream(
                model=vmodel,
                contents=[img_part, prompt],
            ):
                piece = getattr(chunk, "text", None) or ""
                if not piece:
                    continue
                buf += piece
                while "\n" in buf and emitted < 5:
                    line, buf = buf.split("\n", 1)
                    clean = line.strip()
                    if clean and not clean.startswith("```"):
                        emitted += 1
                        yield clean
                if emitted >= 5:
                    break
            tail = buf.strip()
            if tail and emitted < 5 and not tail.startswith("```"):
                yield tail

        return {"commands": _stream_lines(), "done": False}

    resp = client.models.generate_content(
        model=vmodel,
        contents=[img_part, prompt],
    )
    lines = [ln.strip() for ln in (resp.text or "").splitlines() if ln.strip() and not ln.strip().startswith("```")]
    return {"commands": lines[:5], "done": any(ln.lower().startswith("done") for ln in lines)}


def _has_live_hud_surface(ov) -> bool:
    if ov is None:
        return False
    if hasattr(ov, "win"):
        return getattr(ov, "win", None) is not None
    if hasattr(ov, "_emit_fn"):
        return getattr(ov, "_emit_fn", None) is not None
    return callable(getattr(ov, "show_confirmation", None))


def _confirm_via_hud(
    pending,
    *,
    speak=None,
    listen_once=None,
    voice_prompt: str | None = None,
    timeout_s: float | None = None,
) -> bool:
    """Display local HUD banner and/or accept spoken EN/BN confirmation via ConfirmRegistry."""
    ttl = float(timeout_s if timeout_s is not None else CONFIG.get("confirm_timeout_s", 30))
    ttl = max(0.05, ttl)
    reg = get_confirm_registry()
    ks = get_kill_switch()
    has_hud = _has_live_hud_surface(_active_overlay)
    has_voice = callable(listen_once)
    if not has_hud and not has_voice:
        return False

    ks.set_reviewing(True)
    if has_hud and hasattr(_active_overlay, "show_confirmation"):
        try:
            display = str(pending.summary or "")
            if getattr(pending, "reason", "") and str(pending.reason) not in display:
                display = f"{display} — {pending.reason}" if display else str(pending.reason)
            _active_overlay.show_confirmation(
                pending.confirm_id,
                display,
                timeout_s=int(max(1, round(ttl))),
            )
        except Exception:
            pass

    if has_voice:
        if callable(speak):
            prompt_text = voice_prompt or (
                f"আকা, {pending.summary} — অনুমোদন করবেন? 'হ্যাঁ' বা 'Yes' বলুন অথবা Confirm চাপুন।"
            )
            try:
                speak(prompt_text, end_state="listening")
            except TypeError:
                speak(prompt_text)

        def _voice_waiter():
            from jini.safety.gate import is_affirmative_text

            try:
                try:
                    ans = listen_once(timeout=min(10, ttl))
                except TypeError:
                    ans = listen_once()
                if ans:
                    reg.resolve(
                        pending.confirm_id,
                        bool(is_affirmative_text(ans, YES_WORDS)),
                        source="local_voice",
                        synthetic=False,
                    )
                elif not has_hud:
                    reg.resolve(pending.confirm_id, False, source="local_voice", synthetic=False)
            except (KeyError, TimeoutError):
                pass
            except Exception:
                if not has_hud:
                    try:
                        reg.resolve(pending.confirm_id, False, source="local_voice", synthetic=False)
                    except Exception:
                        pass

        threading.Thread(target=_voice_waiter, daemon=True, name="VoiceConfirmWaiter").start()

    try:
        res = reg.wait_for(pending.confirm_id, timeout_s=ttl)
        approved = bool(res and res.approved)
        if res is not None:
            ks.mark_confirm_answered()
        else:
            ks.set_reviewing(False)
        return approved
    finally:
        if ks.reason is None:
            ks.set_reviewing(False)
        if has_hud and hasattr(_active_overlay, "hide_confirmation"):
            try:
                _active_overlay.hide_confirmation()
            except Exception:
                pass


def _confirm_drive_escalation(
    action_label_bn: str,
    reason: str,
    *,
    speak=None,
    listen_once=None,
    timeout_s: float | None = None,
) -> bool:
    """Safely switch from BACKGROUND -> DRIVE for an explicit user command after local consent."""
    from jini.safety.modes import ExecutionMode

    mm = get_mode_manager()
    if mm.mode == ExecutionMode.DRIVE:
        return True
    if mm.mode != ExecutionMode.BACKGROUND:
        return False

    def _sync_hud_drive() -> None:
        if _active_overlay is not None and hasattr(_active_overlay, "set_execution_mode"):
            try:
                _active_overlay.set_execution_mode("drive", False)
            except Exception:
                pass

    if mm.drive_consent:
        mm.set_mode(ExecutionMode.DRIVE)
        _sync_hud_drive()
        return True

    ttl = float(timeout_s if timeout_s is not None else CONFIG.get("confirm_timeout_s", 30))
    pending = get_confirm_registry().create(
        summary=f"Enable Drive Mode for {action_label_bn}",
        tier=2,
        reason=reason or "Physical mouse/keyboard control requires Drive mode",
        action_repr=f"set_execution_mode drive ({action_label_bn})",
        ttl_s=ttl,
    )
    approved = _confirm_via_hud(
        pending,
        speak=speak,
        listen_once=listen_once,
        voice_prompt=(
            f"আকা, {action_label_bn} চালাতে সরাসরি মাউস/কীবোর্ড (Drive মোড) চালু করব? "
            "'হ্যাঁ' বা 'Yes' বলুন অথবা Confirm চাপুন।"
        ),
        timeout_s=ttl,
    )
    if not approved:
        return False
    mm.set_mode(ExecutionMode.DRIVE, grant_drive_consent=True)
    save_config_file({"execution_mode": "drive", "drive_consent": True})
    sync_live_execution_mode(ExecutionMode.DRIVE)
    _sync_hud_drive()
    log("execution mode escalated -> drive (local HUD/voice consent)")
    return True


def _handle_tool_drive_escalation(result: dict, *, speak=None, listen_once=None) -> bool:
    """Used by Brain._run_tool when an explicit user mouse/key tool hits Background consent wall."""
    if not isinstance(result, dict) or not result.get("requires_drive_consent"):
        return False
    return _confirm_drive_escalation(
        str(result.get("action") or "মাউস/কীবোর্ড কমান্ড"),
        str(result.get("why") or ""),
        speak=speak,
        listen_once=listen_once,
    )


def _make_hybrid_resolver(driver=None):
    from jini.computer_use.decider import LocalHeuristicDecider
    from jini.computer_use.grounder import build_default_grounder_fn
    from jini.computer_use.ocr import build_local_ocr_grounder
    from jini.computer_use.resolver import HybridResolver

    drv = driver if driver is not None else get_desktop_driver()
    ocr_fn = build_local_ocr_grounder() if CONFIG.get("local_ocr_enabled", True) else None
    return HybridResolver(
        driver=drv,
        chooser_decider=LocalHeuristicDecider(),
        ocr_fn=ocr_fn,
        grounder_fn=build_default_grounder_fn(),
        grounder_name=str(CONFIG.get("pointer_grounder_backend") or "auto"),
    )


def create_live_desktop_session(
    *,
    system_instruction: str | None = None,
    on_audio_received=None,
    on_text_received=None,
    on_input_transcript=None,
    on_interrupted=None,
    on_turn_completed=None,
    on_disconnect=None,
    api_key: str | None = None,
    audio_output=None,
):
    """Build a LiveSession + LiveDesktopBridge wired to DesktopDriver, PointerGrounder, SafetyGate, LiveAudioOutput & EchoGate."""
    from jini.audio.echo_gate import EchoGate
    from jini.audio.live_audio import LiveAudioOutput
    from jini.audio.live_session import LiveSession
    from jini.computer_use.live_bridge import LiveDesktopBridge
    from jini.safety.repeat_guard import RepeatGuard

    drv = get_desktop_driver()
    drv.start()
    mm = get_mode_manager()
    ks = get_kill_switch()
    gate = get_safety_gate()
    reg = get_confirm_registry()

    def _confirm_cmd(cmd, reason: str, tier: int) -> bool:
        pending = reg.create(
            summary=f"{cmd.verb}: {reason}",
            tier=tier,
            reason=reason,
            action_repr=f"{cmd.verb} {cmd.args}",
        )
        return _confirm_via_hud(pending)

    echo_gate = EchoGate() if CONFIG.get("echo_gate_enabled", True) else None
    if audio_output is None and on_audio_received is None:
        audio_output = LiveAudioOutput(echo_gate=echo_gate)

    def _handle_audio(pcm_bytes: bytes) -> None:
        if audio_output is not None:
            audio_output.write_pcm(pcm_bytes)
        if on_audio_received is not None:
            on_audio_received(pcm_bytes)

    def _handle_interrupted() -> None:
        if audio_output is not None:
            audio_output.flush_interrupt()
        if on_interrupted is not None:
            on_interrupted()

    audio_cb = (
        _handle_audio
        if (audio_output is not None and on_audio_received is not None)
        else (audio_output.write_pcm if audio_output is not None else on_audio_received)
    )
    interrupt_cb = _handle_interrupted if (audio_output is not None or on_interrupted is not None) else None

    def _confirm_live_drive(reason: str) -> bool:
        return _confirm_drive_escalation("লাইভ মাউস কন্ট্রোল", reason)

    bridge = LiveDesktopBridge(
        driver=drv,
        resolver=_make_hybrid_resolver(drv),
        mode_manager=mm,
        safety_gate=gate,
        kill_switch=ks,
        confirm_fn=_confirm_cmd,
        drive_consent_fn=_confirm_live_drive,
        exclude_hwnds_fn=_hud_exclude_hwnds,
        planner_fn=_default_desktop_planner,
        tool_functions=TOOL_FUNCTIONS,
        audio_output=audio_output,
    )
    session = LiveSession(
        api_key=api_key,
        system_instruction=system_instruction or SYSTEM_PROMPT,
        tools=TOOL_FUNCTIONS,
        on_audio_received=audio_cb,
        on_text_received=on_text_received,
        on_input_transcript=on_input_transcript,
        on_interrupted=interrupt_cb,
        on_turn_completed=on_turn_completed,
        on_tool_cancelled=bridge.handle_cancellation,
        on_disconnect=on_disconnect,
        model=CONFIG.get("live_model"),
        echo_gate=echo_gate,
        safety_gate=gate,
        repeat_guard=RepeatGuard(),
        execution_mode=mm.mode,
        tool_executor=bridge.execute_tool,
        max_video_fps=CONFIG.get("live_video_fps", 1.0),
        enable_builtin_desktop_tools=True,
    )
    return session, bridge


def tool_computer_use(goal: str, target_app: str = "", mode: str = "") -> dict:
    """Execute a bounded Perceive -> Plan -> Gate -> Act -> Verify desktop goal."""
    from jini.computer_use.app_notes import AppNotesManager
    from jini.computer_use.loop import ComputerUseLoop
    from jini.computer_use.routines import RoutineManager
    from jini.safety.modes import ModeManager

    clean_goal = (goal or "").strip()
    if not clean_goal:
        return {"done": False, "why": "goal is required"}
    mm = get_mode_manager()
    active_mode = mm.mode
    if mode:
        try:
            parsed = ModeManager.parse_mode(mode)
            if parsed.value == "drive" and not mm.drive_consent:
                if _has_live_hud_surface(_active_overlay):
                    if _confirm_drive_escalation(
                        "মাউস/কীবোর্ড কন্ট্রোল (Drive মোড)",
                        "Physical mouse/keyboard automation requires Drive mode consent",
                    ):
                        active_mode = parsed
                    else:
                        return {"done": False, "why": "Drive mode consent declined"}
                else:
                    return {
                        "done": False,
                        "requires_drive_consent": True,
                        "action": "মাউস/কীবোর্ড কন্ট্রোল (Drive মোড)",
                        "why": "Drive mode requires explicit drive_consent=True in HUD settings",
                    }
            else:
                active_mode = parsed
        except ValueError as exc:
            return {"done": False, "why": str(exc)}

    drv = get_desktop_driver()
    loop = ComputerUseLoop(
        driver=drv,
        planner_fn=_default_desktop_planner,
        mode_manager=mm,
        safety_gate=get_safety_gate(),
        kill_switch=get_kill_switch(),
        confirm_registry=get_confirm_registry(),
        confirm_fn=_confirm_via_hud,
        resolver=_make_hybrid_resolver(drv),
        app_notes=AppNotesManager(),
        routine_manager=RoutineManager(),
        journal=get_action_journal(),
    )
    res = loop.run(clean_goal, target_app=target_app or None, mode=active_mode, exclude_hwnds=_hud_exclude_hwnds())
    if (
        not res.ok
        and res.aborted_reason in ("requires_drive", "off_target_window")
        and active_mode == ExecutionMode.BACKGROUND
        and not mm.drive_consent
    ):
        return {
            "done": False,
            "requires_drive_consent": True,
            "action": "মাউস/কীবোর্ড কন্ট্রোল (Drive মোড)",
            "why": res.summary or "Physical cursor control requires Drive mode consent",
        }
    return {
        "done": res.ok,
        "summary": res.summary,
        "steps_run": res.steps_run,
        "aborted_reason": res.aborted_reason,
    }


def tool_annotate_screen(instruction: str, action: str = "draw") -> dict:
    """Draw or clear click-through Guide annotations (`box`, `circle`, `label`, `clear`)."""
    from jini.desktop.driver_base import OverlayShape

    act = (action or "draw").strip().lower()
    drv = get_desktop_driver()
    if act == "clear":
        ok = drv.clear_overlay()
        return {"done": bool(ok), "action": "clear"}
    text = (instruction or "").strip()
    if not text:
        return {"done": False, "why": "instruction text required"}
    ok = drv.draw_overlay([OverlayShape(kind="label", point=(960, 120), text=text[:160])])
    return {"done": bool(ok), "action": "draw", "text": text[:160]}


def tool_run_ui_routine(name: str, action: str = "run", inputs_json: str = "") -> dict:
    """List, replay in 0 LLM tokens (with optional JSON `{{var}}` inputs), or delete saved safe UI routines."""
    from jini.computer_use.routines import RoutineManager

    mgr = RoutineManager()
    act = (action or "run").strip().lower()
    if act == "list":
        items = mgr.list_routines()
        return {"done": True, "count": len(items), "routines": [r["name"] for r in items]}
    clean_name = (name or "").strip().lower()
    if not clean_name:
        return {"done": False, "why": "routine name is required"}
    if act == "delete":
        return {"done": bool(mgr.delete(clean_name)), "name": clean_name}
    parsed_inputs = None
    if inputs_json and str(inputs_json).strip():
        try:
            loaded = json.loads(str(inputs_json))
        except Exception:
            return {"done": False, "why": "inputs_json must be valid JSON object"}
        if not isinstance(loaded, dict):
            return {"done": False, "why": "inputs_json must be a JSON object"}
        parsed_inputs = loaded
    res = mgr.replay(
        clean_name,
        driver=get_desktop_driver(),
        safety_gate=get_safety_gate(),
        kill_switch=get_kill_switch(),
        mode=get_mode_manager().mode,
        inputs=parsed_inputs,
    )
    return {"done": bool(res.get("ok")), **res}


def tool_save_screenshot(folder: str = "") -> dict:
    """Capture a HUD-excluded desktop screenshot and save it safely as PNG in Pictures/Jini or allowed folder."""
    import io

    from jini.computer_use.task_files import TaskFileError

    try:
        drv = get_desktop_driver()
        drv.start()
        frame = drv.capture_snapshot(exclude_hwnds=_hud_exclude_hwnds())
        png_bytes = b""
        if getattr(frame, "image", None) is not None:
            buf = io.BytesIO()
            frame.image.save(buf, format="PNG")
            png_bytes = buf.getvalue()
        elif getattr(frame, "jpeg_bytes", b""):
            from PIL import Image

            img = Image.open(io.BytesIO(frame.jpeg_bytes))
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            png_bytes = buf.getvalue()
        saved_path = get_task_files().save_screenshot(png_bytes, folder=(folder or "").strip().lower() or None)
        get_action_journal().add(f"saved screenshot {os.path.basename(saved_path)}")
        return {"done": True, "path": saved_path, "name": os.path.basename(saved_path)}
    except (TaskFileError, Exception) as exc:
        return {"done": False, "why": str(exc)}


def tool_attach_browser_file(file_name: str = "") -> dict:
    """Verify a selected or named user file (no traversal/symlinks) and attach it to a browser Open dialog."""
    from jini.computer_use.task_files import TaskFileError, attach_file_to_browser_dialog

    try:
        tf = get_task_files()
        clean_name = str(file_name or "").strip()
        if clean_name:
            target = tf.select_file(clean_name)
        else:
            target = tf.verified_current()
        res = attach_file_to_browser_dialog(target)
        get_action_journal().add(f"attached file {os.path.basename(target)}")
        return {"done": bool(res.get("ok")), **res}
    except (TaskFileError, Exception) as exc:
        return {"done": False, "why": str(exc)}


def tool_check_today_classroom() -> dict:
    """Hybrid Classroom check: routine + API (if OAuth connected) or zero-setup logged-in Chrome fallback."""
    parts_bn: list[str] = []
    out: dict = {"done": True, "routine": None, "api_connected": False, "browser_fallback": False}

    # 1. Fast local routine + Messenger changes (<10 ms)
    try:
        if tool_get_today_class_schedule is not None:
            sched = tool_get_today_class_schedule("today")
            out["routine"] = sched
            classes = sched.get("classes") or []
            if classes:
                names = ", ".join(str(c.get("course") or c.get("subject") or "") for c in classes[:4] if isinstance(c, dict))
                parts_bn.append(f"আজকে {len(classes)}টি ক্লাস আছে ({names})")
            else:
                parts_bn.append("আজকের রুটিনে কোনো নির্ধারিত ক্লাস নেই")
    except Exception:
        pass

    # 2. Fast silent API path when Google Classroom OAuth is connected
    try:
        if tool_check_classroom_deadlines is not None:
            dl = tool_check_classroom_deadlines(days_ahead=0)
            if dl.get("configured", True) and dl.get("done"):
                out["api_connected"] = True
                out["deadlines"] = dl.get("deadlines", [])
                count = int(dl.get("count") or 0)
                parts_bn.append(f"আজকে জমা দেওয়ার মতো {count}টি অ্যাসাইনমেন্ট আছে")
                if tool_get_classroom_announcements is not None:
                    ann = tool_get_classroom_announcements(limit=3)
                    out["announcements"] = ann.get("announcements", [])
                    if out["announcements"]:
                        parts_bn.append(f"সাম্প্রতিক {len(out['announcements'])}টি নোটিশ পাওয়া গেছে")
                out["summary_bn"] = "আকা, " + "। ".join(parts_bn) + "।"
                return out
    except Exception:
        pass

    # 3. Zero-setup logged-in Chrome fallback (opens classroom.google.com in Background mode!)
    out["browser_fallback"] = True
    drv = None
    try:
        drv = get_desktop_driver()
        drv.start()
    except Exception:
        drv = None
    open_res = _open_app_or_site("google classroom", "https://classroom.google.com", drv)
    out["opened"] = bool(open_res.get("ok"))

    visible_note = ""
    if drv is not None and open_res.get("ok"):
        try:
            time.sleep(0.4 if open_res.get("reused") else 1.2)
            ax = drv.read_ax_tree()
            labels = [el.name.strip() for el in ax if el.name and el.name.strip()][:20]
            joined = " ".join(labels).lower()
            if "sign in" in joined and "accounts.google" in joined:
                visible_note = "ক্লাসরুম খুলে দিয়েছি—দয়া করে একবার ক্রোমে সাইন ইন করে নিন"
            elif genai is not None and os.environ.get("GEMINI_API_KEY"):
                frame = drv.capture_snapshot(exclude_hwnds=_hud_exclude_hwnds())
                from jini.computer_use.grounder import encode_grounding_jpeg

                jpg, _w, _h = encode_grounding_jpeg(frame, max_edge=1280, quality=60)
                if jpg:
                    resp = genai_client().models.generate_content(
                        model=str(CONFIG.get("model", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite"),
                        contents=[
                            gtypes.Part.from_bytes(data=jpg, mime_type="image/jpeg"),
                            "Summarize any visible Google Classroom assignments due today, notices, or class updates in 1-2 short natural Bengali sentences. If a Google sign-in screen is shown, just say to sign in.",
                        ],
                    )
                    visible_note = str(getattr(resp, "text", "") or "").strip()
        except Exception:
            pass

    if visible_note:
        parts_bn.append(visible_note)
    elif open_res.get("ok"):
        parts_bn.append("গুগল ক্লাসরুম ব্রাউজারে খুলে দিয়েছি—দেখতে চাইলে বলুন 'স্ক্রিনে কী আছে'")
    out["summary_bn"] = "আকা, " + "। ".join(parts_bn) + "।"
    return out


def tool_manage_app_note(app_name: str, action: str = "list", note: str = "", index: int = 0) -> dict:
    """List, add, or remove per-app contextual notes (strictly isolated from SafetyGate)."""
    from jini.computer_use.app_notes import AppNotesError, AppNotesManager

    mgr = AppNotesManager()
    act = (action or "list").strip().lower()
    try:
        if act == "list":
            if app_name:
                return {"done": True, "app": app_name, "notes": mgr.for_app(app_name)}
            all_notes = mgr.list_notes()
            return {"done": True, "apps": all_notes}
        if act == "add":
            updated = mgr.add(app_name, note)
            return {"done": True, "app": app_name, "notes": updated}
        if act == "remove":
            updated = mgr.remove(app_name, index=index if index > 0 else None)
            return {"done": True, "app": app_name, "notes": updated}
        return {"done": False, "why": f"Unknown action: {act}"}
    except AppNotesError as exc:
        return {"done": False, "why": str(exc)}


# ----------------------------------------------------------------- External Tools Import
try:
    from tools.classroom_tool import (
        tool_check_classroom_deadlines,
        tool_get_classroom_announcements,
    )
except Exception:
    tool_check_classroom_deadlines = None
    tool_get_classroom_announcements = None

try:
    from tools.email_tool import (
        tool_read_unread_emails,
        tool_search_emails,
        tool_send_email,
    )
except Exception:
    tool_read_unread_emails = None
    tool_search_emails = None
    tool_send_email = None

try:
    from tools.linkedin_tool import (
        tool_draft_linkedin_post,
        tool_get_linkedin_status,
        tool_publish_linkedin_post,
    )
except Exception:
    tool_draft_linkedin_post = None
    tool_publish_linkedin_post = None
    tool_get_linkedin_status = None

try:
    from tools.messenger_tool import (
        tool_get_class_messenger_updates,
        tool_summarize_messenger_announcements,
    )
except Exception:
    tool_get_class_messenger_updates = None
    tool_summarize_messenger_announcements = None

try:
    from tools.briefing_tool import tool_get_all_today_updates
except Exception:
    tool_get_all_today_updates = None

try:
    from tools.routine_tool import (
        tool_check_class_changes,
        tool_get_today_class_schedule,
    )
except Exception:
    tool_get_today_class_schedule = None
    tool_check_class_changes = None

try:
    from tools.telegram_bridge import (
        tool_get_telegram_status,
        tool_send_telegram_message,
    )
except Exception:
    tool_send_telegram_message = None
    tool_get_telegram_status = None

try:
    from tools.lab_report_tool import tool_generate_lab_report
except Exception:
    tool_generate_lab_report = None

try:
    from tools.proactive_scheduler import (
        tool_check_upcoming_departure_alerts,
        tool_get_active_reminders,
        tool_set_voice_reminder,
    )
except Exception:
    tool_set_voice_reminder = None
    tool_get_active_reminders = None
    tool_check_upcoming_departure_alerts = None

try:
    from tools.internet_tool import (
        tool_get_live_news,
        tool_get_weather,
        tool_lookup_wikipedia,
        tool_search_products,
        tool_search_web,
    )
except Exception:
    tool_get_weather = None
    tool_get_live_news = None
    tool_search_web = None
    tool_search_products = None
    tool_lookup_wikipedia = None

try:
    from tools.turn_controller import (
        BargeInListener,
        TurnController,
        TurnState,
        is_backchannel,
        is_incomplete_thought,
        split_sentences,
    )
except Exception:
    TurnController = None
    TurnState = None
    BargeInListener = None
    split_sentences = None

    def is_backchannel(x):
        return False

    def is_incomplete_thought(x):
        return False

try:
    from tools.offline_intent_engine import (
        classify_model_error,
        execute_offline_intent,
        parse_offline_intent,
    )
except Exception:
    parse_offline_intent = None
    execute_offline_intent = None
    classify_model_error = None

try:
    from tools.model_manager import (
        ModelManager,
        TaskType,
        classify_task,
        tool_get_model_status,
        tool_heal_model_registry,
        tool_run_system_self_diagnostic,
    )
    model_manager = ModelManager()
except Exception:
    ModelManager = None
    TaskType = None
    classify_task = None
    tool_get_model_status = None
    tool_run_system_self_diagnostic = None
    tool_heal_model_registry = None
    model_manager = None

try:
    from tools.memory_store import (
        tool_recall_past_conversations,
        tool_remember_user_fact,
    )
except Exception:
    tool_remember_user_fact = None
    tool_recall_past_conversations = None

try:
    from tools.ui_automation import (
        tool_focus_window,
        tool_list_open_windows,
    )
except Exception:
    tool_focus_window = None
    tool_list_open_windows = None


TOOL_FUNCTIONS = [
    tool_play_youtube_video,
    tool_control_applications,
    tool_keyboard_mouse_media,
    tool_system_power_and_shell,
    tool_look_at_screen,
]
if tool_check_classroom_deadlines:
    TOOL_FUNCTIONS.extend([tool_check_classroom_deadlines, tool_get_classroom_announcements])
if tool_read_unread_emails:
    TOOL_FUNCTIONS.extend([tool_read_unread_emails, tool_search_emails, tool_send_email])
if tool_draft_linkedin_post:
    TOOL_FUNCTIONS.extend([tool_draft_linkedin_post, tool_publish_linkedin_post, tool_get_linkedin_status])
if tool_get_class_messenger_updates:
    TOOL_FUNCTIONS.extend([tool_get_class_messenger_updates, tool_summarize_messenger_announcements])
if tool_get_all_today_updates:
    TOOL_FUNCTIONS.append(tool_get_all_today_updates)
if tool_get_today_class_schedule:
    TOOL_FUNCTIONS.extend([tool_get_today_class_schedule, tool_check_class_changes])
if tool_send_telegram_message:
    TOOL_FUNCTIONS.extend([tool_send_telegram_message, tool_get_telegram_status])
if tool_generate_lab_report:
    TOOL_FUNCTIONS.append(tool_generate_lab_report)
if tool_set_voice_reminder:
    TOOL_FUNCTIONS.extend([tool_set_voice_reminder, tool_get_active_reminders, tool_check_upcoming_departure_alerts])
if tool_get_weather:
    TOOL_FUNCTIONS.extend([tool_get_weather, tool_get_live_news, tool_search_web, tool_search_products, tool_lookup_wikipedia])
if tool_get_model_status:
    TOOL_FUNCTIONS.append(tool_get_model_status)
if tool_run_system_self_diagnostic:
    TOOL_FUNCTIONS.extend([tool_run_system_self_diagnostic, tool_heal_model_registry])
if tool_remember_user_fact:
    TOOL_FUNCTIONS.extend([tool_remember_user_fact, tool_recall_past_conversations])
if tool_focus_window:
    TOOL_FUNCTIONS.extend([tool_focus_window, tool_list_open_windows])
TOOL_FUNCTIONS.extend([
    tool_computer_use,
    tool_annotate_screen,
    tool_run_ui_routine,
    tool_manage_app_note,
    tool_save_screenshot,
    tool_attach_browser_file,
    tool_check_today_classroom,
])

_external_mcp_clients = []
try:
    if CONFIG.get("mcp_servers"):
        from jini.mcp.client import load_external_mcp_tools

        _mcp_fns, _external_mcp_clients = load_external_mcp_tools(CONFIG.get("mcp_servers"))
        TOOL_FUNCTIONS.extend(_mcp_fns)
except Exception as _mcp_err:
    log(f"external MCP init skipped: {_mcp_err}")

TOOLS = {fn.__name__: fn for fn in TOOL_FUNCTIONS}
for fn in TOOL_FUNCTIONS:
    if fn.__name__.startswith("tool_"):
        TOOLS[fn.__name__[5:]] = fn


# ================================================================== Recognition
# `transcribe` is imported and re-exported from `jini.audio.stt` above


def is_exit(text):
    t = text.lower().strip()
    return any(p in t for p in EXIT_PHRASES)


# ================================================================== Worker Loop
def _open_configured_microphone(sr_mod, rec, mic_lock, configured_name=None):
    """Open and calibrate the selected microphone (or system default when unset)."""
    if sr_mod is None:
        return None
    mic_name = CONFIG.get("microphone", "default") if configured_name is None else configured_name
    idx = resolve_microphone_index(mic_name)
    for _attempt in range(3):
        try:
            candidate = sr_mod.Microphone(device_index=idx) if idx is not None else sr_mod.Microphone()
            if rec is not None:
                with mic_lock:
                    with candidate as source:
                        try:
                            rec.adjust_for_ambient_noise(source, duration=0.6)
                        except Exception as ae:
                            rec.energy_threshold = 3000.0
                            log(f"ambient noise calibration notice: {ae} (default threshold {rec.energy_threshold})")
            log(f"microphone active and calibrated (device={mic_name}, index={idx})")
            return candidate
        except Exception:
            time.sleep(0.3)
    return None


def jini_worker(stop_event, wake_event, overlay, engine, session_active):
    voice_out = VoiceOut()
    rec = sr.Recognizer() if sr is not None else None
    if rec:
        rec.dynamic_energy_threshold = True
        rec.pause_threshold = 0.8
        rec.non_speaking_duration = 0.4

    tc = TurnController(energy_threshold=850.0, min_speech_ms=220, talking_threshold=2200.0) if TurnController else None
    mic_lock = threading.Lock()
    barge_in_mon = BargeInListener(tc, mic_lock=mic_lock) if (BargeInListener and tc) else None
    active_mic_name = str(CONFIG.get("microphone", "default") or "default")
    mic = _open_configured_microphone(sr, rec, mic_lock, active_mic_name)
    if mic is not None and tc is not None and rec is not None and hasattr(tc, "calibrate_ambient"):
        tc.calibrate_ambient(getattr(rec, "energy_threshold", 0.0))
    if mic is None:
        log("microphone unavailable at boot — hotkey/tray/gui mic still work")
    if barge_in_mon and mic is not None:
        barge_in_mon.start()

    console_mode = "--text" in sys.argv or (
        mic is None and sys.stdin is not None and sys.stdin.isatty()
    )
    typed = queue.Queue()
    pending = []
    if console_mode:
        def console_reader():
            log("typed chat mode: type a command after each 'you> ' prompt")
            while not stop_event.is_set():
                try:
                    typed.put(input("you> ").strip())
                except (EOFError, RuntimeError, OSError):
                    time.sleep(5)
        threading.Thread(target=console_reader, daemon=True).start()

    brain = Brain(tools=TOOLS, tool_functions=TOOL_FUNCTIONS, on_state=overlay.set_state) if brain_available() else None
    if brain is None:
        log("brain disabled: set GEMINI_API_KEY (setx GEMINI_API_KEY \"key\")")
    prewarm_desktop_driver_async()

    from jini.audio.live_audio import LiveMicStreamer, register_live_runtime_hooks

    live_session = None
    live_bridge = None
    live_mic = None
    live_disconnected = threading.Event()
    live_exit_requested = threading.Event()
    live_last_activity = [time.monotonic()]
    live_suppressed_this_session = False

    def _touch_live_activity():
        live_last_activity[0] = time.monotonic()

    def _on_live_input_transcript(txt: str):
        _touch_live_activity()
        cleaned = str(txt or "").strip()
        if cleaned:
            log(f"live heard transcript: {cleaned!r}")
            if is_exit(cleaned):
                live_exit_requested.set()

    def _stop_live_stack():
        nonlocal live_session, live_bridge, live_mic
        with _live_runtime_lock:
            mic_ref, bridge_ref, sess_ref = live_mic, live_bridge, live_session
            live_mic = None
            live_bridge = None
            live_session = None
            globals()["_active_mic_streamer"] = None
            globals()["_active_live_bridge"] = None
            globals()["_active_live_session"] = None
        if mic_ref is not None:
            try:
                mic_ref.stop()
            except Exception:
                pass
        if bridge_ref is not None:
            try:
                bridge_ref.stop()
            except Exception:
                pass
        if sess_ref is not None:
            try:
                sess_ref.stop()
            except Exception:
                pass

    def _start_live_stack() -> bool:
        nonlocal live_session, live_bridge, live_mic
        if str(CONFIG.get("voice_pipeline", "modular") or "modular").strip().lower() != "live":
            return False
        live_disconnected.clear()
        live_exit_requested.clear()
        try:
            sess, brg = create_live_desktop_session(
                on_text_received=lambda txt: (
                    _touch_live_activity(),
                    overlay.set_state("speaking", str(txt or "")[:120]),
                ),
                on_input_transcript=_on_live_input_transcript,
                on_interrupted=lambda: (_touch_live_activity(), overlay.set_state("listening", "")),
                on_turn_completed=lambda: (_touch_live_activity(), overlay.set_state("listening", "")),
                on_disconnect=lambda reason: (
                    live_disconnected.set(),
                    log(f"live session disconnected -> modular fallback ({reason})"),
                ),
            )
            if sess.is_available() and sess.start():
                mic_pump = LiveMicStreamer(
                    sess.send_audio,
                    mic_lock=mic_lock,
                    device_index_resolver=lambda: resolve_microphone_index(CONFIG.get("microphone", "default")),
                    on_error=lambda _exc: live_disconnected.set(),
                )
                brg.start_video_streamer(sess, active_fn=session_active.is_set)
                with _live_runtime_lock:
                    live_session = sess
                    live_bridge = brg
                    live_mic = mic_pump
                    globals()["_active_live_session"] = sess
                    globals()["_active_live_bridge"] = brg
                    globals()["_active_mic_streamer"] = mic_pump
                log("live multimodal desktop voice+vision pipeline armed (active only during summon)")
                return True
            brg.stop()
            sess.stop()
        except Exception as e:
            log(f"live session startup skipped: {e.__class__.__name__}: {e}")
        return False

    get_kill_switch().register_release_callback(_release_live_audio_on_kill)

    def _reload_worker_voice_pipeline() -> bool:
        nonlocal live_suppressed_this_session
        _voice_reload_event.clear()
        live_suppressed_this_session = False
        _stop_live_stack()
        _ensure_brain()
        ok = _start_live_stack()
        _sync_double_space_watcher()
        log(f"voice pipeline reloaded (pipeline={CONFIG.get('voice_pipeline', 'modular')}, live_started={ok})")
        return ok

    double_space_watcher = None

    def _on_double_space():
        if session_active.is_set():
            live_exit_requested.set()
            session_active.clear()
            clear_follow_ups()
            overlay.set_state("idle", "")
        else:
            wake_event.set()

    def _on_single_space():
        with _live_runtime_lock:
            mic_ref = live_mic
        if mic_ref is not None and getattr(mic_ref, "is_active", False):
            try:
                muted_now = not mic_ref.is_muted()
                mic_ref.set_muted(muted_now)
                overlay.set_state("idle" if muted_now else "listening", "Mic muted" if muted_now else "")
            except Exception:
                pass

    def _sync_double_space_watcher():
        nonlocal double_space_watcher
        enabled = bool(CONFIG.get("double_space_live_toggle", False)) and not console_mode
        if enabled and double_space_watcher is None:
            try:
                from jini.audio.double_space import DoubleSpaceWatcher

                w = DoubleSpaceWatcher(on_double=_on_double_space, on_single=_on_single_space)
                if w.start():
                    double_space_watcher = w
                    log("double-space live toggle watcher started (opt-in)")
            except Exception as e:
                log(f"double-space watcher unavailable: {e.__class__.__name__}")
        elif not enabled and double_space_watcher is not None:
            try:
                double_space_watcher.stop()
            except Exception:
                pass
            double_space_watcher = None

    with _live_runtime_lock:
        globals()["_active_reload_fn"] = _reload_worker_voice_pipeline
        globals()["_active_wake_event"] = wake_event
    register_live_runtime_hooks(
        on_reload=request_voice_pipeline_reload,
        on_mode_change=sync_live_execution_mode,
    )
    _start_live_stack()
    _sync_double_space_watcher()

    pending_alerts = []

    def alert_poller():
        while not stop_event.is_set():
            if stop_event.wait(15):
                break
            try:
                from tools.proactive_scheduler import _scheduler
                alerts = list(_scheduler.check_departure_alerts() or [])
                for r in (_scheduler.check_due_reminders() or []):
                    if isinstance(r, dict) and r.get("message"):
                        alerts.append({"message": f"আকা, আপনার রিমাইন্ডারের সময় হয়েছে: {r['message']}"})
                for a in alerts:
                    msg = a.get("message") if isinstance(a, dict) else None
                    if msg and msg not in pending_alerts:
                        pending_alerts.append(msg)
                if pending_alerts and not session_active.is_set():
                    wake_event.set()
            except Exception as e:
                log(f"alert poller error: {e.__class__.__name__}: {e}")

    threading.Thread(target=alert_poller, daemon=True, name="AlertPoller").start()

    try:
        from tools.telegram_bridge import _telegram_bridge
        if _telegram_bridge.start_polling(stop_event):
            log("telegram command poller started")
    except Exception as e:
        log(f"telegram poller skipped: {e.__class__.__name__}: {e}")

    voice_hit = threading.Event()
    wake = None

    if mic is not None:
        wake = build_wake(rec, mic, mic_lock, session_active)

        def wake_listener():
            while not stop_event.is_set():
                if session_active.is_set():
                    time.sleep(0.3)
                    continue
                try:
                    wake.wait(stop_event=stop_event)
                    if not session_active.is_set() and not stop_event.is_set():
                        voice_hit.set()
                except Exception as e:
                    log(f"wake engine stopped: {e.__class__.__name__}: {e}")
                    time.sleep(2)
        threading.Thread(target=wake_listener, daemon=True).start()

    def _ensure_active_mic():
        nonlocal mic, active_mic_name, wake
        desired = str(CONFIG.get("microphone", "default") or "default")
        if desired == active_mic_name and mic is not None:
            return mic
        if sr is None:
            return mic
        new_mic = _open_configured_microphone(sr, rec, mic_lock, desired)
        if new_mic is not None:
            mic = new_mic
            active_mic_name = desired
            if tc is not None and rec is not None and hasattr(tc, "calibrate_ambient"):
                tc.calibrate_ambient(getattr(rec, "energy_threshold", 0.0))
            if wake is not None and hasattr(wake, "mic"):
                wake.mic = new_mic
            log(f"microphone switched dynamically -> {desired}")
        return mic

    def _ensure_brain():
        nonlocal brain
        if brain is None and brain_available():
            brain = Brain(tools=TOOLS, tool_functions=TOOL_FUNCTIONS, on_state=overlay.set_state)
            log("brain initialized dynamically after API key setup")
        return brain

    def speak(text, end_state="idle"):
        return speak_line(text, overlay, voice_out, engine, end_state, turn_controller=tc)

    def listen_once(timeout=None):
        if console_mode:
            if pending:
                return pending.pop(0)
            try:
                text = typed.get(timeout=timeout or CONFIG["command_max_s"])
            except queue.Empty:
                return None
            log(f"typed: {text!r}")
            return text or None

        if tc and tc.has_barge_in_audio() and rec is not None:
            audio = tc.get_barge_in_audio()
            if audio is not None:
                log("processing preemptively captured barge-in audio...")
                overlay.set_state("thinking", L["thinking_hint"])
                text, how = transcribe(rec, audio)
                log(f"interruption heard ({how}): {text!r}")
                if text and any(c.isalnum() for c in text):
                    return text

        if tc and TurnState is not None:
            tc.stop_talking(TurnState.IDLE)

        active_mic = _ensure_active_mic()
        if active_mic is None:
            return None
        timeout = timeout or CONFIG["command_max_s"]
        overlay.set_state("listening", "")
        try:
            with mic_lock:
                with active_mic as source:
                    audio = rec.listen(source, timeout=timeout, phrase_time_limit=timeout)
        except sr.WaitTimeoutError:
            overlay.set_state("idle")
            return None
        except Exception as e:
            log(f"listen error: {type(e).__name__}: {e}")
            overlay.set_state("idle")
            return None
        overlay.set_state("thinking", L["thinking_hint"])
        text, how = transcribe(rec, audio)
        log(f"heard ({how}): {text!r}")

        if text and is_incomplete_thought and is_incomplete_thought(text):
            log(f"incomplete thought detected ({text!r}) -> listening for continuation...")
            overlay.set_state("listening", text + " ...")
            try:
                with mic_lock:
                    with active_mic as source:
                        cont_audio = rec.listen(source, timeout=3.5, phrase_time_limit=timeout)
                overlay.set_state("thinking", L["thinking_hint"])
                cont_text, _ = transcribe(rec, cont_audio)
                if cont_text:
                    log(f"continuation heard: {cont_text!r}")
                    text = f"{text} {cont_text}".strip()
            except Exception:
                pass

        if text and (not text.strip(" .\t\r\n,?!;:-`'\"—–") or not any(c.isalnum() for c in text)):
            text = None
        return text

    def wait_for_summon():
        while not stop_event.is_set():
            if _voice_reload_event.is_set():
                _reload_worker_voice_pipeline()
            if console_mode:
                try:
                    line = typed.get(timeout=0.4)
                except queue.Empty:
                    pass
                else:
                    if line:
                        pending.append(line)
                        return "typed"
            if voice_hit.is_set():
                voice_hit.clear()
                return "voice"
            if wake_event.is_set():
                wake_event.clear()
                return "manual"
            time.sleep(0.04)
        return None

    def _wait_live_ready(timeout_s: float = 2.5) -> bool:
        if live_session is None:
            return False
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline and not stop_event.is_set():
            if live_session.is_connected:
                return True
            if live_disconnected.is_set():
                return False
            thr = getattr(live_session, "_thread", None)
            if thr is not None and not thr.is_alive():
                return False
            stop_event.wait(0.05)
        return bool(live_session is not None and live_session.is_connected)

    def _run_live_voice_session() -> str:
        """Stream full-duplex audio while connected; return outcome ('exit'|'killed'|'idle'|'fallback')."""
        nonlocal session_open
        if tc and TurnState is not None:
            tc.stop_talking(TurnState.IDLE)
        if live_disconnected.is_set() and str(CONFIG.get("voice_pipeline", "modular")).strip().lower() == "live":
            _reload_worker_voice_pipeline()
        if not _wait_live_ready():
            return "fallback"
        if live_mic is None or live_session is None or not live_session.is_connected:
            return "fallback"

        live_disconnected.clear()
        live_exit_requested.clear()
        _touch_live_activity()
        sync_live_execution_mode()
        overlay.set_state("listening", "")
        if not live_mic.set_active(True):
            return "fallback"

        idle_limit = max(20.0, float(CONFIG.get("live_idle_timeout_s", 45.0)))
        try:
            while session_open and not stop_event.is_set() and session_active.is_set():
                if _voice_reload_event.is_set():
                    live_mic.set_active(False, wait=True)
                    _reload_worker_voice_pipeline()
                    if (
                        str(CONFIG.get("voice_pipeline", "modular")).strip().lower() != "live"
                        or not _wait_live_ready()
                        or live_mic is None
                    ):
                        return "fallback"
                    _touch_live_activity()
                    live_mic.set_active(True)
                    continue
                if get_kill_switch().stopped:
                    if live_bridge is not None and getattr(live_bridge, "audio_output", None) is not None:
                        live_bridge.audio_output.flush_interrupt()
                    overlay.set_state("idle", "")
                    session_open = False
                    session_active.clear()
                    return "killed"
                if live_exit_requested.is_set():
                    speak(L["farewell"])
                    overlay.set_state("dismiss")
                    session_open = False
                    session_active.clear()
                    return "exit"
                if live_disconnected.is_set() or live_session is None or not live_session.is_connected or not live_mic.is_active:
                    log("live session disconnected -> falling back seamlessly to modular voice mode")
                    overlay.set_state("listening", "")
                    return "fallback"
                if (time.monotonic() - live_last_activity[0]) >= idle_limit:
                    overlay.set_state("idle", "")
                    session_open = False
                    session_active.clear()
                    return "idle"
                stop_event.wait(0.05)
        finally:
            if live_mic is not None:
                live_mic.set_active(False, wait=True)
        return "idle"

    while not stop_event.is_set():
        source = wait_for_summon()
        if source is None:
            break
        perf = Perf()
        session_active.set()
        overlay.set_state("summon")
        voice_out.play_chime("summon")
        perf.lap("wake->summon")
        speak(L["greeting"])
        perf.lap("greeting")
        if pending_alerts:
            for am in list(pending_alerts):
                speak(am)
            pending_alerts.clear()
        misses = 0
        session_open = True
        live_suppressed_this_session = False
        turn_idx = 0
        while session_open and not stop_event.is_set():
            if _voice_reload_event.is_set():
                _reload_worker_voice_pipeline()
            want_live = (
                not live_suppressed_this_session
                and not console_mode
                and mic is not None
                and str(CONFIG.get("voice_pipeline", "modular") or "modular").strip().lower() == "live"
                and live_session is not None
            )
            if want_live:
                live_outcome = _run_live_voice_session()
                if live_outcome == "fallback":
                    live_suppressed_this_session = True
                elif live_outcome in ("exit", "killed", "idle") or not session_open:
                    perf.stop({"mode": f"live:{live_outcome}"})
                    continue
            turn_idx += 1
            if turn_idx > 1:
                perf = Perf()
            queued_next = pop_follow_up()
            text = queued_next if queued_next is not None else listen_once()
            if queued_next is not None:
                log(f"executing chained follow-up: {queued_next!r}")
            if not text or not any(c.isalnum() for c in text):
                misses += 1
                if misses == 1:
                    continue
                elif misses == 2:
                    speak("আকা, আমি শুনছি, হুকুম করুন...")
                    continue
                elif misses >= 4:
                    overlay.set_state("idle", "")
                    session_open = False
                    session_active.clear()
                    perf.stop()
                    continue
                continue
            misses = 0
            if is_exit(text):
                clear_follow_ups()
                get_numbered_badges().clear(_desktop_driver)
                speak(L["farewell"])
                overlay.set_state("dismiss")
                session_open = False
                session_active.clear()
                perf.stop()
                continue
            instant_reply = try_instant_desktop_text(text, speak=speak, listen_once=listen_once)
            if instant_reply is not None:
                perf.lap("instant")
                speak(instant_reply)
                perf.lap("speak")
                perf.stop({"mode": "instant"})
                continue
            if live_session is not None and live_session.is_connected and live_session.send_text(text):
                perf.lap("live")
                perf.stop({"mode": "live"})
                continue
            active_brain = _ensure_brain()
            if active_brain is None:
                intent = parse_offline_intent(text) if parse_offline_intent else None
                if intent:
                    reply = execute_offline_intent(intent)
                else:
                    reply = "আকা, ক্লাউড এআই ব্রেন সংযোগ নেই, তবে লোকাল পিসি ও ক্লাস রুটিনের মতো অফলাইন কমান্ড আমি চালাতে পারছি!"
                perf.lap("offline")
                speak(reply)
                perf.lap("speak")
                perf.stop({"mode": "offline"})
                continue
            perf.lap("stt")
            overlay.set_state("thinking", L["thinking_hint"])
            if tc:
                tc.start_thinking()
            try:
                use_stream_tts = CONFIG.get("tts_mode", "clause_pipelined") == "clause_pipelined"
                reply = active_brain.ask(text, speak, listen_once, stream_speak=use_stream_tts)
            except Exception as e:
                log(f"brain error: {e.__class__.__name__}: {e}")
                intent = parse_offline_intent(text) if parse_offline_intent else None
                if intent:
                    reply = execute_offline_intent(intent)
                elif classify_model_error:
                    reply = classify_model_error(e)
                else:
                    reply = L["sorry"]
            perf.lap("brain")
            if tc and tc.is_interrupted():
                log("interruption occurred during thinking phase; aborting old response")
                overlay.set_state("listening", "")
                continue
            if not getattr(active_brain, "last_turn_spoken", False):
                speak(reply or L["not_understood"])
            if not (tc and tc.is_interrupted()):
                voice_out.play_chime("done")
            perf.lap("speak")
            perf.stop()

    if double_space_watcher is not None:
        try:
            double_space_watcher.stop()
        except Exception:
            pass
    get_numbered_badges().clear(_desktop_driver)
    with _live_runtime_lock:
        globals()["_active_reload_fn"] = None
        globals()["_active_wake_event"] = None
    _stop_live_stack()


# ================================================================== Main / Lifecycle
def quick_self_check():
    """The lines that answer 'why is nothing loading'. Read them first."""
    log(f"python {sys.version.split()[0]} on {sys.platform}")
    if webview is None:
        log("BLOCKER: pywebview missing ->  pip install pywebview   "
            "(or run:  python doctor.py --fix)")
    missing = [
        f for f in ("summon", "idle", "listening", "magic", "talking", "dismiss")
        if not os.path.exists(os.path.join(ASSETS, f + ".webm"))
    ]
    if missing:
        log(f"BLOCKER: overlay clips missing in assets/: {missing}")
    if not os.path.exists(os.path.join(BASE_DIR, "overlay.html")):
        log("BLOCKER: overlay.html missing next to jini_assistant.py")
    if not os.environ.get("GEMINI_API_KEY"):
        log("WARNING: GEMINI_API_KEY not set — brain disabled.  "
            "PowerShell:  setx GEMINI_API_KEY \"your key\"  (then reopen Jini)")
    else:
        log("brain: GEMINI_API_KEY found")


def on_window_loaded(overlay, session_active, wake_event):
    """Show Jini immediately at boot in the configured avatar mode and keep him visible."""
    hotkey_label = str(CONFIG.get("hotkey", "ctrl+alt+j") or "ctrl+alt+j").upper()
    avatar_mode = str(CONFIG.get("active_avatar", "genie") or "genie").lower()
    log(f"overlay window loaded — active_avatar={avatar_mode}")
    if overlay and overlay.win:
        configure_native_window(overlay.win)
    if "--demo" in sys.argv:
        wake_event.set()
    if CONFIG["boot_hint"]:
        overlay.set_state(
            "summon",
            f"জিনি প্রস্তুত! বলুন 'Hey Jini' বা চাপুন {hotkey_label}"
        )


def main():
    from jini.core.cli import dispatch_cli

    cli_rc = dispatch_cli()
    if cli_rc is not None:
        raise SystemExit(cli_rc)
    _acquire_single_instance_mutex()
    log("boot")
    quick_self_check()
    try:
        import speech_recognition as sr_mod
        sr_mod.Microphone.get_pyaudio()
    except Exception:
        pass
    engine = TTSEngine(CONFIG["voice"], CONFIG["rate"])
    stop_event = threading.Event()
    wake_event = threading.Event()
    session_active = threading.Event()
    bridge = JiniBridge(
        wake_event,
        session_active,
        mode_manager=get_mode_manager(),
        killswitch=get_kill_switch(),
        confirm_registry=get_confirm_registry(),
    )
    window = make_window(bridge)
    bridge.set_window(window)
    overlay = Overlay(window, bridge)
    global _active_bridge, _active_overlay
    _active_bridge = bridge
    _active_overlay = overlay
    start_hotkey(wake_event, bridge)
    tray = start_tray(wake_event, stop_event, window, bridge)

    def on_window_restored(*a):
        log("window restored from taskbar — Jini ready")
        if bridge:
            bridge.bring_to_front()
        if overlay:
            overlay.set_state("idle", "আকা, আমি উপস্থিত আছি!")

    if window is not None:
        try:
            window.events.loaded += \
                lambda *a: on_window_loaded(overlay, session_active, wake_event)
            window.events.restored += on_window_restored
            window.events.closed += lambda *a: bridge.destroy()
        except Exception as e:
            log(f"window loaded-hook unavailable ({e})")
    elif "--demo" in sys.argv:
        wake_event.set()

    threading.Thread(
        target=jini_worker,
        args=(stop_event, wake_event, overlay, engine, session_active),
        daemon=True
    ).start()

    if window is not None:
        try:
            webview.start()
        except Exception as e:
            log(f"window failed to start: {e.__class__.__name__}: {e}")
            if os.name == "nt":
                log("FIX on Windows: install the WebView2 runtime ->")
                log("   winget install Microsoft.EdgeWebView2Runtime")
            else:
                log("FIX on this system: install pywebview's GUI bindings, e.g.")
                log("   sudo apt install python3-gi gir1.2-webkit2-4.1")
            log("   (or run:  python doctor.py)")
            try:
                input("Press Enter to close...")
            except Exception:
                pass
    else:
        stop_event.wait()
    log("shutting down")
    for _mcp_cli in _external_mcp_clients:
        try:
            _mcp_cli.close()
        except Exception:
            pass
    try:
        if _desktop_driver is not None:
            _desktop_driver.stop()
    except Exception:
        pass
    try:
        from jini.computer_use.ocr import shutdown_ocr_worker

        shutdown_ocr_worker()
    except Exception:
        pass
    try:
        bridge.destroy()
    except Exception:
        pass
    if tray:
        tray.stop()
    try:
        import keyboard
        keyboard.unhook_all()
    except Exception:
        pass
    if pygame is not None:
        try:
            pygame.mixer.quit()
        except Exception:
            pass


if __name__ == "__main__":
    main()
