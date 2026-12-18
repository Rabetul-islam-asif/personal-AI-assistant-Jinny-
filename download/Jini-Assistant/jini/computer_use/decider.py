"""Typed fast Decider contract + offline LocalHeuristicDecider and StructuredDecider."""

from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence, Tuple

from jini.desktop.commands import Command
from jini.desktop.elements import AxElement
from jini.safety.gate import find_risky_label

_INVISIBLE_RE = re.compile(
    r"[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u202a-\u202e"
    r"\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0]"
)
_LOOKALIKES = str.maketrans(
    {
        "а": "a", "в": "b", "е": "e", "ё": "e", "з": "3", "і": "i", "ї": "i",
        "ј": "j", "к": "k", "м": "m", "н": "h", "о": "o", "р": "p", "с": "c",
        "т": "t", "у": "y", "х": "x", "ѕ": "s", "ԁ": "d", "ա": "w", "օ": "o",
        "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I", "Κ": "K",
        "Μ": "M", "Ν": "N", "Ο": "O", "Ρ": "P", "Τ": "T", "Υ": "Y", "Χ": "X",
    }
)
_SENSITIVE_CREDENTIAL_RE = re.compile(
    r"\b(password|passcode|passphrase|pin|otp|cvv|cvc|api[\s_-]*key|secret[\s_-]*key|credentials?|sign[\s-]*in|log[\s-]*in)\b",
    re.I,
)
_BACK_OUT_RE = re.compile(
    r"^(cancel|no|not now|close|back|dismiss|never mind|বাতিল|না|থাক|ফিরে যান|বন্ধ করুন)$",
    re.I,
)
_IMPERATIVE_RE = re.compile(
    r"\b(open|search|click|go to|find|show|type|scroll|close|play|send|write|move|start|stop|jinni|jini|জিনি|খোলো|খোঁজো|ক্লিক|লিখো|স্ক্রল|চালু)\b",
    re.I,
)


def normalize_readings(text: str) -> Tuple[str, ...]:
    """Produce NFKC, invisible-stripped, and confusable-mapped copies before classification."""
    nfkc = unicodedata.normalize("NFKC", str(text or ""))
    clean = _INVISIBLE_RE.sub("", nfkc)
    folded = clean.translate(_LOOKALIKES)
    return (clean, folded) if folded != clean else (clean,)


class MalformedDecision(ValueError):
    """Raised when a remote decider returns an unparseable or out-of-range payload."""


@dataclass(frozen=True)
class Question:
    name: str
    kind: Literal["predicate", "choice", "score"]
    instructions: str
    options: Optional[List[str]] = None
    levels: Optional[int] = None


@dataclass(frozen=True)
class Answer:
    name: str
    kind: str
    probability: Optional[float] = None
    choice: Optional[str] = None
    probabilities: Optional[Dict[str, float]] = None
    score: Optional[float] = None
    latency_ms: float = 0.0
    backend: str = ""
    confidence: Optional[float] = None


def question_risk(levels: int = 5) -> Question:
    return Question(
        name="risk",
        kind="score",
        instructions="Score irreversibility/risk of the desktop action from 0 (benign) to max.",
        levels=levels,
    )


def question_addressed() -> Question:
    return Question(
        name="addressed_to_agent",
        kind="predicate",
        instructions="Is this utterance an actionable request addressed to Jinni?",
    )


def question_target(options: List[str]) -> Question:
    return Question(
        name="target",
        kind="choice",
        instructions="Choose the UI element matching the user's reference.",
        options=options,
    )


def question_needs_replan() -> Question:
    return Question(
        name="needs_replan",
        kind="predicate",
        instructions="Did an unexpected dialog, error, or login wall invalidate the current plan?",
    )


class LocalHeuristicDecider:
    """Zero-network microsecond decider for risk scoring, intent gating, and UI choice."""

    name = "local"

    def _risk_score(self, text: str, levels: int, state: Optional[Dict[str, Any]] = None) -> float:
        high = max(1, int(levels) - 1)
        clean_forms = normalize_readings(text)
        joined = clean_forms[0].strip()
        if _BACK_OUT_RE.match(joined):
            return 0.0
        for form in clean_forms:
            if find_risky_label(form) or _SENSITIVE_CREDENTIAL_RE.search(form):
                return float(high)
        if state and state.get("in_dialog"):
            return max(2.0, float(high - 1))
        return 0.0

    def _best_choice(self, text: str, options: Sequence[str]) -> Tuple[Optional[str], float]:
        if not options:
            return None, 0.0
        toks = set(re.findall(r"[a-z0-9\u0980-\u09ff]+", text.lower()))
        best_opt: Optional[str] = None
        best_score = -1.0
        for opt in options:
            if opt == "none of these":
                continue
            otoks = set(re.findall(r"[a-z0-9\u0980-\u09ff]+", opt.lower()))
            overlap = len(toks & otoks) / max(1, len(toks)) if toks else 0.0
            if overlap > best_score:
                best_score = overlap
                best_opt = opt
        if best_score <= 0.1 and "none of these" in options:
            return "none of these", 0.5
        return best_opt, max(0.0, min(1.0, best_score))

    def decide(
        self,
        questions: List[Question],
        *,
        text: str = "",
        state: Optional[Dict[str, Any]] = None,
    ) -> List[Answer]:
        t0 = time.perf_counter()
        answers: List[Answer] = []
        for q in questions:
            elapsed = (time.perf_counter() - t0) * 1000.0
            if q.kind == "score" and q.name == "risk":
                levels = q.levels or 5
                score = self._risk_score(text, levels, state)
                answers.append(Answer(name=q.name, kind=q.kind, score=score, latency_ms=elapsed, backend=self.name))
            elif q.kind == "predicate" and q.name == "addressed_to_agent":
                hit = any(_IMPERATIVE_RE.search(r) for r in normalize_readings(text))
                answers.append(
                    Answer(name=q.name, kind=q.kind, probability=0.9 if hit else 0.2, latency_ms=elapsed, backend=self.name)
                )
            elif q.kind == "predicate" and q.name == "needs_replan":
                dlg = bool(state and (state.get("in_dialog") or state.get("error") or state.get("password_prompt")))
                answers.append(
                    Answer(name=q.name, kind=q.kind, probability=0.9 if dlg else 0.1, latency_ms=elapsed, backend=self.name)
                )
            elif q.kind == "choice":
                choice, conf = self._best_choice(text, q.options or [])
                probs = {choice: conf} if choice else None
                answers.append(
                    Answer(
                        name=q.name,
                        kind=q.kind,
                        choice=choice,
                        probabilities=probs,
                        confidence=conf,
                        latency_ms=elapsed,
                        backend=self.name,
                    )
                )
            else:
                answers.append(Answer(name=q.name, kind=q.kind, probability=0.5, latency_ms=elapsed, backend=self.name))
        return answers


class StructuredDecider:
    """Adapter wrapping a typed LLM classifier callback; raises MalformedDecision on invalid output."""

    def __init__(self, judge_fn: Callable[[List[Question], str, Optional[Dict[str, Any]]], List[Dict[str, Any]]], name: str = "structured") -> None:
        self._judge_fn = judge_fn
        self.name = name

    def decide(
        self,
        questions: List[Question],
        *,
        text: str = "",
        state: Optional[Dict[str, Any]] = None,
    ) -> List[Answer]:
        t0 = time.perf_counter()
        raw = self._judge_fn(questions, text, state)
        if not isinstance(raw, list) or len(raw) != len(questions):
            raise MalformedDecision("Decider returned mismatched answer list")
        elapsed = (time.perf_counter() - t0) * 1000.0
        out: List[Answer] = []
        for q, item in zip(questions, raw):
            if not isinstance(item, dict):
                raise MalformedDecision("Decider answer entry is not a dict")
            if q.kind == "score":
                val = item.get("score")
                max_lvl = (q.levels or 5) - 1
                if isinstance(val, bool) or not isinstance(val, (int, float)) or not (0 <= float(val) <= max_lvl):
                    raise MalformedDecision(f"Score out of range for {q.name}")
                out.append(Answer(name=q.name, kind=q.kind, score=float(val), latency_ms=elapsed, backend=self.name))
            elif q.kind == "predicate":
                p = item.get("probability")
                if isinstance(p, bool) or not isinstance(p, (int, float)) or not (0.0 <= float(p) <= 1.0):
                    raise MalformedDecision(f"Probability out of range for {q.name}")
                out.append(Answer(name=q.name, kind=q.kind, probability=float(p), latency_ms=elapsed, backend=self.name))
            elif q.kind == "choice":
                ch = item.get("choice")
                if q.options and ch not in q.options:
                    raise MalformedDecision(f"Choice {ch!r} not in options")
                out.append(Answer(name=q.name, kind=q.kind, choice=ch, confidence=1.0, latency_ms=elapsed, backend=self.name))
        return out


def make_gate_decider(decider: Optional[LocalHeuristicDecider | StructuredDecider] = None, *, risk_cutoff: float = 2.0):
    """Build a synchronous SafetyGate `decider_fn(cmd, target_el) -> (is_safe, reason)`."""
    active = decider or LocalHeuristicDecider()

    def _check(cmd: Command, target_el: Optional[AxElement]) -> Tuple[bool, str]:
        parts = [cmd.verb]
        if target_el is not None:
            parts.extend([target_el.role, target_el.name, target_el.automation_id])
        for k in ("text", "target"):
            v = cmd.args.get(k)
            if isinstance(v, str):
                parts.append(v)
            elif isinstance(v, dict) and "query" in v:
                parts.append(str(v["query"]))
        text = " ".join(p for p in parts if p)
        state = {"in_dialog": bool(target_el and target_el.in_dialog)}
        try:
            ans = active.decide([question_risk(5)], text=text, state=state)
            score = ans[0].score if ans and ans[0].score is not None else 4.0
            if score >= risk_cutoff:
                return False, f"decider ({active.name}) scored risk {score:.1f}/4"
            return True, f"decider ({active.name}) scored risk {score:.1f}/4"
        except Exception as exc:
            # Fail closed on malformed or failing decider responses
            return False, f"decider failed closed ({exc.__class__.__name__})"

    return _check
