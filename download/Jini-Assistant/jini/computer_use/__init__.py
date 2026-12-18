"""Jinni Phase 3 Computer-Use Engine: instant actions, OS verifiers, Decider, HybridResolver, Routines, AppNotes & Loop."""

from jini.computer_use.app_notes import AppNotesError, AppNotesManager, app_key
from jini.computer_use.decider import (
    Answer,
    LocalHeuristicDecider,
    MalformedDecision,
    Question,
    StructuredDecider,
    make_gate_decider,
)
from jini.computer_use.grounder import PointerGrounder, build_default_grounder_fn, encode_grounding_jpeg
from jini.computer_use.instant import (
    command_requires_drive,
    execute_instant_command,
    is_browser_window,
    parse_instant_command,
    safe_background_target_app,
)
from jini.computer_use.live_bridge import LiveDesktopBridge
from jini.computer_use.loop import ComputerUseLoop, LoopResult, StepRecord
from jini.computer_use.resolver import FoundTarget, HybridResolver, match_ax
from jini.computer_use.routines import Routine, RoutineError, RoutineManager, RoutineRecorder, RoutineStep
from jini.computer_use.verify_os import (
    ElementStateChanged,
    FocusChanged,
    HybridVerifier,
    RoiChanged,
    VerifyResult,
    VerifyVerdict,
    WindowTitleContains,
    verify_os,
)

__all__ = [
    "Answer",
    "AppNotesError",
    "AppNotesManager",
    "ComputerUseLoop",
    "ElementStateChanged",
    "FocusChanged",
    "FoundTarget",
    "HybridResolver",
    "HybridVerifier",
    "LiveDesktopBridge",
    "LocalHeuristicDecider",
    "LoopResult",
    "MalformedDecision",
    "PointerGrounder",
    "Question",
    "build_default_grounder_fn",
    "encode_grounding_jpeg",
    "RoiChanged",
    "Routine",
    "RoutineError",
    "RoutineManager",
    "RoutineRecorder",
    "RoutineStep",
    "StepRecord",
    "StructuredDecider",
    "VerifyResult",
    "VerifyVerdict",
    "WindowTitleContains",
    "app_key",
    "execute_instant_command",
    "is_browser_window",
    "make_gate_decider",
    "match_ax",
    "parse_instant_command",
    "verify_os",
]
