"""Phase C tests: @taskbar/@desktop/@shell UIA scoping, 0-VLM app launch, and Drive consent escalation."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import jini_assistant
from jini.computer_use.instant import (
    execute_instant_command,
    parse_instant_command,
    parse_shell_app_intent,
)
from jini.computer_use.live_bridge import LiveDesktopBridge
from jini.desktop.driver_base import DriverCapabilities, FakeDesktopDriver
from jini.desktop.elements import AxElement, AxElementTable
from jini.desktop.python_driver import parse_shell_scope
from jini.safety.gate import ConfirmRegistry
from jini.safety.killswitch import KillSwitch
from jini.safety.modes import ExecutionMode, ModeManager


class _ShellFakeDriver(FakeDesktopDriver):
    def __init__(self, *, taskbar=(), desktop=(), backend="rust") -> None:
        super().__init__()
        self._tb = list(taskbar)
        self._dt = list(desktop)
        self._backend = backend
        self.queried_apps: list[str | None] = []

    def capabilities(self) -> DriverCapabilities:
        return DriverCapabilities(
            backend=self._backend,
            capture_api="wgc-d3d11",
            wda_excluded=True,
            uia_available=True,
            hooks_available=True,
            private_mode=True,
            background_mode=True,
        )

    def read_ax_tree(self, target_app=None) -> AxElementTable:
        self.queried_apps.append(target_app)
        if target_app == "@taskbar":
            return AxElementTable(self._tb)
        if target_app == "@desktop":
            return AxElementTable(self._dt)
        if target_app == "@shell":
            return AxElementTable(self._tb + self._dt)
        return super().read_ax_tree(target_app=target_app)


def test_shell_scope_and_en_bn_app_intent_parsing() -> None:
    assert parse_shell_scope("@taskbar") == "taskbar"
    assert parse_shell_scope("  @Desktop ") == "desktop"
    assert parse_shell_scope("@SHELL") == "shell"
    assert parse_shell_scope("chrome") is None
    assert parse_shell_scope(None) is None

    assert parse_shell_app_intent("click taskbar Chrome") == ("@taskbar", "chrome")
    assert parse_shell_app_intent("click Chrome on taskbar") == ("@taskbar", "chrome")
    assert parse_shell_app_intent("টাস্কবারে chrome ক্লিক করো") == ("@taskbar", "chrome")
    assert parse_shell_app_intent("double click VS Code on desktop") == ("@desktop", "vs code")
    assert parse_shell_app_intent("ডেস্কটপে vscode ডাবল ক্লিক করো") == ("@desktop", "vscode")
    assert parse_shell_app_intent("open Spotify with mouse") == ("@shell", "spotify")
    assert parse_shell_app_intent("open Chrome using cursor") == ("@shell", "chrome")
    assert parse_shell_app_intent("মাউস দিয়ে chrome খোলো") == ("@shell", "chrome")
    assert parse_shell_app_intent("কার্সর দিয়ে edge ওপেন করো") == ("@shell", "edge")

    # Non-shell phrases stay untouched
    assert parse_shell_app_intent("open chrome") is None
    assert parse_shell_app_intent("click save") is None
    assert parse_shell_app_intent("https://example.com") is None
    # Shell phrases must NOT be misparsed as foreground-window named clicks
    assert parse_instant_command("click taskbar chrome") is None
    assert parse_instant_command("click vscode on desktop") is None


def test_instant_taskbar_and_desktop_app_click_and_fallthrough() -> None:
    tb_chrome = AxElement(
        index=1, role="button", name="Google Chrome", automation_id="chrome_tb", rect=(300, 1036, 48, 44), hwnd=10101
    )
    dt_vscode = AxElement(
        index=1, role="row", name="Visual Studio Code", automation_id="vscode_dt", rect=(40, 120, 80, 90), hwnd=20202
    )
    drv = _ShellFakeDriver(taskbar=[tb_chrome], desktop=[dt_vscode])
    drv.start()

    # 1. Taskbar click in BACKGROUND uses direct ax el_press with 0 screenshots
    res_bg = execute_instant_command(
        "click taskbar chrome",
        driver=drv,
        mode=ExecutionMode.BACKGROUND,
        skip_drive_verbs_in_background=True,
    )
    assert res_bg is not None and res_bg.ok is True
    assert "@taskbar" in drv.queried_apps
    assert drv.executed[-1][0].verb == "el_press"

    # 2. Taskbar click in DRIVE uses smooth cursor click (ease_ms=80 on rust)
    res_drv = execute_instant_command(
        "টাস্কবারে chrome ক্লিক করো",
        driver=drv,
        mode=ExecutionMode.DRIVE,
    )
    assert res_drv is not None and res_drv.ok is True
    assert drv.executed[-1][0].verb == "click"
    assert drv.executed[-1][0].args.get("ease_ms") == 80

    # 3. Desktop app via "open ... with mouse" checks @taskbar first, then @desktop -> requires Drive in BG
    res_dt_bg = execute_instant_command(
        "open Visual Studio Code with mouse",
        driver=drv,
        mode=ExecutionMode.BACKGROUND,
        skip_drive_verbs_in_background=True,
    )
    assert res_dt_bg is not None and res_dt_bg.ok is False
    assert res_dt_bg.error_code == "requires_drive"

    res_dt_drive = execute_instant_command(
        "open Visual Studio Code with mouse",
        driver=drv,
        mode=ExecutionMode.DRIVE,
    )
    assert res_dt_drive is not None and res_dt_drive.ok is True
    assert drv.executed[-1][0].verb == "double"
    assert drv.executed[-1][0].args.get("ease_ms") == 80

    # 4. Absent app returns None so Brain falls through to tool_computer_use / Start menu search
    assert execute_instant_command("open Spotify with mouse", driver=drv, mode=ExecutionMode.DRIVE) is None


def test_tool_computer_use_drive_consent_headless_vs_interactive(monkeypatch: pytest.MonkeyPatch) -> None:
    mm = ModeManager(ExecutionMode.BACKGROUND, drive_consent=False)
    reg = ConfirmRegistry()
    ks = KillSwitch()
    drv = FakeDesktopDriver()
    drv.start()

    monkeypatch.setattr(jini_assistant, "get_mode_manager", lambda: mm)
    monkeypatch.setattr(jini_assistant, "get_confirm_registry", lambda: reg)
    monkeypatch.setattr(jini_assistant, "get_kill_switch", lambda: ks)
    monkeypatch.setattr(jini_assistant, "get_desktop_driver", lambda: drv)
    monkeypatch.setattr(jini_assistant, "save_config_file", lambda _upd: True)
    monkeypatch.setattr(jini_assistant, "_default_desktop_planner", lambda _ctx: {"commands": ["done \"opened\""], "done": True})

    # 1. Headless (no HUD surface): fails closed with requires_drive_consent=True for Brain voice retry
    monkeypatch.setattr(jini_assistant, "_active_overlay", None)
    denied = jini_assistant.tool_computer_use("Open Spotify via Start menu", mode="drive")
    assert denied["done"] is False
    assert denied.get("requires_drive_consent") is True
    assert "drive_consent=True" in denied["why"]
    assert mm.mode == ExecutionMode.BACKGROUND

    # 2. Interactive HUD surface declining consent stays in BACKGROUND
    monkeypatch.setattr(jini_assistant, "_active_overlay", SimpleNamespace(show_confirmation=lambda *a, **kw: None))
    monkeypatch.setattr(jini_assistant, "_confirm_via_hud", lambda *a, **kw: False)
    declined = jini_assistant.tool_computer_use("Open Spotify via Start menu", mode="drive")
    assert declined["done"] is False
    assert mm.mode == ExecutionMode.BACKGROUND

    # 3. Interactive HUD surface approving consent escalates cleanly and runs loop
    monkeypatch.setattr(jini_assistant, "_confirm_via_hud", lambda *a, **kw: True)
    ok = jini_assistant.tool_computer_use("Open Spotify via Start menu", mode="drive")
    assert ok["done"] is True
    assert mm.mode == ExecutionMode.DRIVE
    assert mm.drive_consent is True


def test_live_bridge_drive_consent_fn_enforces_local_mode_manager() -> None:
    drv = FakeDesktopDriver()
    drv.start()

    # Defense-in-depth: callback returning True WITHOUT mutating ModeManager cannot bypass consent
    mm_bad = ModeManager(ExecutionMode.BACKGROUND, drive_consent=False)
    bridge_bad = LiveDesktopBridge(
        driver=drv,
        mode_manager=mm_bad,
        drive_consent_fn=lambda _reason: True,
    )
    blocked = bridge_bad.execute_tool("move", {"rel": [30, 0]})
    assert blocked["ok"] is False
    assert blocked.get("requires_drive_consent") is True
    assert mm_bad.mode == ExecutionMode.BACKGROUND

    # Proper local consent flow through ConfirmRegistry(source="local_hud") escalates and executes
    mm_ok = ModeManager(ExecutionMode.BACKGROUND, drive_consent=False)
    reg = ConfirmRegistry()

    def _local_consent(reason: str) -> bool:
        pending = reg.create("Enable Drive mode for live mouse control?", tier=2, reason=reason)
        reg.resolve(pending.confirm_id, True, source="local_hud", synthetic=False)
        mm_ok.set_mode(ExecutionMode.DRIVE, grant_drive_consent=True)
        return True

    bridge_ok = LiveDesktopBridge(
        driver=drv,
        mode_manager=mm_ok,
        drive_consent_fn=_local_consent,
    )
    allowed = bridge_ok.execute_tool("move", {"rel": [30, 0]})
    assert allowed["ok"] is True
    assert mm_ok.mode == ExecutionMode.DRIVE
    assert mm_ok.drive_consent is True
