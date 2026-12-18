"""Safety harness package for Project Jini v3."""

from jini.safety.consent import ConsentStore
from jini.safety.gate import (
    ConfirmRegistry,
    ConfirmationResolution,
    GateDecision,
    GateVerdict,
    PendingConfirmation,
    SafetyGate,
    fast_name_ok,
    is_affirmative_text,
)
from jini.safety.killswitch import KillSwitch
from jini.safety.modes import ExecutionMode, ModeManager
from jini.safety.repeat_guard import RepeatGuard

__all__ = [
    "ConfirmRegistry",
    "ConfirmationResolution",
    "ConsentStore",
    "ExecutionMode",
    "GateDecision",
    "GateVerdict",
    "KillSwitch",
    "ModeManager",
    "PendingConfirmation",
    "RepeatGuard",
    "SafetyGate",
    "fast_name_ok",
    "is_affirmative_text",
]
