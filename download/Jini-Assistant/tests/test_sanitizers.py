"""Unit tests for tools/sanitizers.py"""
import pytest
from tools.sanitizers import sanitize_app_name, validate_shell_command


def test_sanitize_app_name_valid():
    assert sanitize_app_name("notepad") == "notepad"
    assert sanitize_app_name("Chrome") == "chrome"
    assert sanitize_app_name("vscode.exe") == "vscode"
    assert sanitize_app_name("msedge") == "msedge"


def test_sanitize_app_name_injection_blocked():
    assert sanitize_app_name("notepad & calc.exe") is None
    assert sanitize_app_name("cmd.exe | whoami") is None
    assert sanitize_app_name("../../evil.exe") is None
    assert sanitize_app_name("calc; reboot") is None
    assert sanitize_app_name("") is None
    assert sanitize_app_name(" " * 5) is None


def test_validate_shell_command():
    ok, _ = validate_shell_command("Get-Process | Select-Object -First 5")
    assert ok is True

    bad, reason = validate_shell_command("format C: /y")
    assert bad is False
    assert "destructive" in reason
