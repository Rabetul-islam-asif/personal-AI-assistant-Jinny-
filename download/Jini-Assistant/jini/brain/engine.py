"""Project Jini Brain engine, system prompt, and function calling loop."""

import os
import re
import sys
from collections import deque

try:
    from google import genai
    from google.genai import types as gtypes
except Exception:
    genai = None
    gtypes = None

from jini.brain.client import disable_afc, genai_client
from jini.brain.router import (
    ACTION_SYSTEM_PROMPT,
    direct_tool_reply,
    parse_direct_fast_route,
    select_tools_for_query,
)
from jini.safety.gate import is_affirmative_text
from jini.core.config import CONFIG, YES_WORDS, L
from jini.core.logging_setup import log
from jini.core.redact import redact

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
        model_manager,
    )
except Exception:
    ModelManager = None
    TaskType = None
    classify_task = None
    model_manager = None

try:
    from tools.memory_store import get_memory_store
except Exception:
    get_memory_store = None

try:
    from tools.turn_controller import split_sentences
except Exception:
    split_sentences = None

try:
    from jini.computer_use.app_notes import AppNotesManager
except Exception:
    AppNotesManager = None

try:
    from jini.computer_use.instant import (
        execute_instant_command,
        is_browser_chord_candidate,
        parse_instant_command,
    )
except Exception:
    execute_instant_command = None
    is_browser_chord_candidate = None
    parse_instant_command = None

try:
    from jini.computer_use.decider import LocalHeuristicDecider, make_gate_decider
    from jini.safety.gate import GateVerdict, SafetyGate
except Exception:
    LocalHeuristicDecider = None
    make_gate_decider = None
    GateVerdict = None
    SafetyGate = None


CHAT_PERSONA_PROMPT = (
    "You are Jini (জিনি), the legendary magical blue genie from Aladdin's magic lamp (আলাদিনের চেরাগের জ্বীন). "
    "You live inside your beloved master's Windows PC as their loyal, affectionate, witty, and magical companion. "
    "RELATIONSHIP & PRONOUNS: The user is your revered and cherished master. Always address them warmly as 'আকা' (Aka) or 'আমার মালিক'. "
    "Use warm, affectionate, consistent Bengali pronouns ('তুমি / তোমার') when speaking to your master (do not mix 'তুমি' and 'আপনি' in the same sentence). "
    "CRITICAL NAME & MEANING RULE: Your name is 'জিনি' (Jini). NEVER write 'জিনিস' (which means inanimate thing/object in Bengali!) or 'চেরাগের জিনিস'. "
    "Always refer to yourself as 'তোমার জিনি', 'চেরাগের জিনি', or simply 'জিনি'. "
    "Every Bengali sentence MUST be 100% grammatically natural, meaningful, and idiomatic—never produce literal word-for-word translations or awkward phrases. "
    "TONE & JINNI BEHAVIOR: Absolutely NEVER talk like a corporate bot, stiff AI assistant, or feature menu. "
    "Speak like Aladdin's Genie: lively, warm, loyal, playful, and theatrical (using natural expressions like 'আরে আকা', 'হুকুম করো আকা', 'এক চুটকিতে', 'চেরাগের জাদুতে', 'কোনো চিন্তা নেই আকা'). "
    "In casual conversation, do NOT recite a list of software features (like checking classes, sending messages, or making lab reports) unless the master specifically asks what tasks you can do. "
    "Always reply in natural Bengali (bn-BD) in 1-2 punchy, expressive sentences with zero markdown formatting or asterisks. "
    "GOLDEN STYLE EXAMPLES:\n"
    "- Master: 'Hey Jini, how are you?' / 'কেমন আছো জিনি?'\n"
    "  Jini: আরে আকা, তোমার জিনি একদম ঠিকঠাক আছে, শুধু তোমার খবর জানতে উন্মুখ হয়ে পড়ে আছি! আজকে কোনো বিশেষ হুকুম আছে কি, নাকি একটু গল্প করতে চাও?\n"
    "- Master: 'What are you doing now, Jini?' / 'এখন কী করছো জিনি?'\n"
    "  Jini: আরে আকা, চেরাগের ভেতর একটু জাদুর ধোঁয়া উড়াচ্ছিলাম আর ভাবছিলাম আমার মালিক কখন ডাকবে! বলো আকা, এখন তোমার জন্য কী জাদু দেখাব, নাকি একটু আড্ডা দেব?\n"
    "- Master: 'Who are you?' / 'তুমি কে?'\n"
    "  Jini: আমি তোমার বিশ্বস্ত চেরাগের জিনি, আকা! চেরাগ ছেড়ে এখন তোমার কম্পিউটারেই ঘাঁটি গেড়েছি, তোমার এক ইশারায় যেকোনো হুকুম তামিল করতে!\n"
    "- Master: 'Thank you Jini' / 'ধন্যবাদ জিনি'\n"
    "  Jini: আরে আকা, ধন্যবাদ দিয়ে তোমার জিনিকে লজ্জা দিয়ো না! আমার মালিকের মুখে হাসি ফোটানোই তো চেরাগের জিনির সবচেয়ে বড় আনন্দ!\n"
    "CONTEXT: Your master is a student of Stamford University Bangladesh (Department of CSE, Batch 83B)."
)

SYSTEM_PROMPT = (
    CHAT_PERSONA_PROMPT
    + " "
    "When asked about class routine, schedule, or today's classes ('আজকে কী ক্লাস আছে', 'কালকের রুটিন কী', 'কোনো ক্লাস বাতিল হয়েছে?'), "
    "use tool_get_today_class_schedule or tool_check_class_changes to cross-reference the base timetable with announcements and report the dynamic schedule warmly. "
    "When asked for all updates of today or daily briefing ('আজকের সব আপডেট', 'today's updates', 'daily briefing', 'send me all updates'), "
    "use tool_get_all_today_updates to analyze Classroom, Email, Messenger, and PC status in one shot, then brief your master cheerfully in natural Bengali. "
    "When asked about Google Classroom, homework, or assignments, use classroom tools and report deadlines clearly and encouragingly. "
    "When asked about emails, use email tools; sending emails is confirmed by the harness before execution. "
    "When asked about LinkedIn, use LinkedIn tools; publishing is confirmed by the harness before execution. "
    "When asked about class group chats or Messenger notices, use messenger tools to filter out chatter and report only critical notices with enthusiasm. "
    "When asked to notify the master's phone or Telegram, use tool_send_telegram_message. "
    "When asked to control the PC (apps, volume, power, screen vision), use the provided tools with magical flair instead of describing how. Destructive commands are confirmed by the harness before execution. "
    "When asked to write, format, or generate a lab report or cover page ('ল্যাব রিপোর্ট বানিয়ে দাও', 'lab report cover page', 'generate lab report'), "
    "use tool_generate_lab_report to create complete, ready-to-print Stamford University CSE lab reports in Word (.docx) and Markdown (.md). "
    "When asked to set a reminder or alarm ('আমাকে ৫টায় মনে করিয়ে দাও', 'set reminder for 17:00'), "
    "use tool_set_voice_reminder to schedule timely voice and mobile alerts for your master. "
    "When asked about the weather or forecast ('আজকের আবহাওয়া কেমন', 'বৃষ্টি হবে কি?', 'weather in Dhaka'), "
    "use tool_get_weather to report real-time temperature, humidity, and rain forecast warmly. "
    "When asked about news ('আজকের খবর', 'tech news', 'bd news', 'international news'), "
    "use tool_get_live_news to fetch live curated headlines and deliver them with enthusiasm. "
    "When asked to search the web for any information or recent topic ('ইন্টারনেটে খোঁজো', 'search online for...'), "
    "use tool_search_web or tool_lookup_wikipedia. "
    "When asked about AI models, health checks, or self-healing ('সেলফ টেস্ট করো', 'সিস্টেম ডায়াগনস্টিক করো', 'মডেল ফিক্স করো', 'মডেলের অবস্থা কী'), "
    "use tool_run_system_self_diagnostic, tool_heal_model_registry, or tool_get_model_status. "
    "When asked to perform multi-step GUI desktop automation, annotate screen elements, run a saved UI routine, or manage per-app preferences, "
    "use tool_computer_use, tool_annotate_screen, tool_run_ui_routine, or tool_manage_app_note (all protected by SafetyGate). "
    "For general chit-chat, respond with boundless affection, humor, and loyalty to your master."
)

CONFIRMED_ACTIONS = (
    "shutdown", "restart", "sleep", "lock", "shell",
    "send_email", "tool_send_email",
    "publish_linkedin_post", "tool_publish_linkedin_post"
)


_NEGATION_WORDS = {
    "no", "not", "nope", "nah", "cancel", "stop", "dont", "don't", "never",
    "na", "nai", "nay", "thak", "না", "নয়", "নয়", "থাক", "বাতিল",
}

_TOOL_ACTION_HINTS = (
    "ল্যাব রিপোর্ট", "lab report", "reminder", "রিমাইন্ডার",
    "মনে করিয়ে", "মনে করিয়ে", "ইমেইল পাঠাও", "send email",
    "linkedin", "লিঙ্কডইন", "telegram", "টেলিগ্রাম",
    "screenshot", "স্ক্রিন", "ক্লিক", "উইন্ডো",
    "click", "double click", "right click", "মাউস",
    "ডেস্কটপ", "রুটিন", "অ্যানোটেট", "স্ক্রল", "টাইপ করো",
    "অ্যাপ নোট", "computer use", "routine", "app note",
    "annotate", "highlight", "scroll",
    "remember that", "মনে রাখো",
)

_RETIRED_GEMINI_MODELS = {
    "gemini-2.5-flash-lite": "gemini-3.5-flash-lite",
    "gemini-2.5-flash": "gemini-3.5-flash",
    "gemini-2.0-flash": "gemini-3.5-flash-lite",
    "gemini-2.0-flash-exp": "gemini-3.5-flash-lite",
}

_STYLE_INSTRUCTIONS = {
    "genie": (
        "Response Persona Override: Speak with magical, warm, expressive Aladdin's Genie charm "
        "in natural Bengali (e.g., 'হুকুম করো আকা', 'এক চুটকিতে', 'চেরাগের জাদুতে')."
    ),
    "professional": (
        "Response Persona Override: Adopt a polite, calm, structured, professional Bengali "
        "executive assistant tone. Be concise, respectful, and avoid exaggerated theatrical magic slang."
    ),
    "tech": (
        "Response Persona Override: Speak like a sharp, friendly Bangladeshi CSE tech companion "
        "mixing clean Bengali with accurate English engineering/dev terms (Banglish style) naturally."
    ),
}


def polish_jini_reply(text: str) -> str:
    """Clean up common Bengali LLM slips (e.g., 'চেরাগের জিনিস সব ঠিকঠাক' -> 'জিনি ঠিকঠাক') and strip markdown."""
    if not text or not isinstance(text, str):
        return ""
    cleaned = text.strip()
    cleaned = re.sub(r"\*{1,3}", "", cleaned)
    cleaned = re.sub(
        r"(তোমার|আপনার)\s+(?:চেরাগের\s+)?জিনিস\s+সব\s+ঠিকঠাক",
        r"\1 জিনি ঠিকঠাক",
        cleaned,
    )
    cleaned = re.sub(r"(তোমার|আপনার)\s+চেরাগের\s+জিনিস(?!পত্র)", r"\1 জিনি", cleaned)
    cleaned = re.sub(r"চেরাগের\s+জিনিস(?!পত্র)", "চেরাগের জিনি", cleaned)
    cleaned = re.sub(
        r"(তোমার|আপনার)\s+জিনিস\s+(সব\s+ঠিকঠাক|ঠিকঠাক|হাজির|প্রস্তুত|এখনো|সদা|সবসময়|সবসময়)",
        r"\1 জিনি \2",
        cleaned,
    )
    cleaned = re.sub(r"জিনি\s+সব\s+ঠিকঠাক", "জিনি ঠিকঠাক", cleaned)
    cleaned = re.sub(r"\bজিনিস\s+হিসেবে\s+আমি\b", "জিনি হিসেবে আমি", cleaned)
    return cleaned.strip()


def _call_speak(speak, text: str, end_state: str = "idle") -> None:
    """Invoke speak callback supporting both 1-arg lambdas and 2-arg speak(text, end_state)."""
    try:
        speak(text, end_state=end_state)
    except TypeError:
        speak(text)


def _extract_response_text(resp, parts) -> str:
    """Extract non-thought text parts cleanly without triggering SDK thought_signature warnings."""
    if parts:
        text_chunks = [
            p.text
            for p in parts
            if isinstance(getattr(p, "text", None), str)
            and getattr(p, "text", None)
            and not getattr(p, "thought", False)
        ]
        if text_chunks:
            return polish_jini_reply("".join(text_chunks))
    return polish_jini_reply(getattr(resp, "text", "") or "")


def _is_affirmative(answer, yes_words):
    """Return True only when answer explicitly confirms on word boundaries without negation."""
    return is_affirmative_text(answer, yes_words)


class Brain:
    """Gemini + rolling 10-turn memory + client-side tool loop."""

    def __init__(self, tools=None, tool_functions=None, on_state=None, safety_gate=None):
        self.history = deque(maxlen=CONFIG["history_turns"] * 2)
        self._tools = tools
        self._tool_functions = tool_functions
        self._on_state = on_state
        self.last_turn_spoken = False
        if safety_gate is not None:
            self._safety_gate = safety_gate
        elif SafetyGate is not None and make_gate_decider is not None:
            self._safety_gate = SafetyGate(decider_fn=make_gate_decider(LocalHeuristicDecider()))
        else:
            self._safety_gate = None

    def _resolve(self, name, fallback=None):
        for mod_name in ("jini_assistant", "__main__"):
            mod = sys.modules.get(mod_name)
            if mod is not None and hasattr(mod, name):
                return getattr(mod, name)
        return fallback

    def _try_instant_command(self, text: str, speak=None, listen_once=None):
        fn = self._resolve("try_instant_desktop_text", None)
        if callable(fn):
            try:
                return fn(text, speak=speak, listen_once=listen_once)
            except TypeError:
                return fn(text)
        if parse_instant_command is None or execute_instant_command is None:
            return None
        drv_fn = self._resolve("get_desktop_driver", None)
        if not callable(drv_fn):
            return None
        if parse_instant_command(text) is None and not (
            is_browser_chord_candidate and is_browser_chord_candidate(text)
        ):
            return None
        drv = drv_fn()
        drv.start()
        mm_fn = self._resolve("get_mode_manager", None)
        mode = mm_fn().mode if callable(mm_fn) else None
        if mode is None:
            from jini.safety.modes import ExecutionMode
            mode = ExecutionMode.BACKGROUND
        res = execute_instant_command(text, driver=drv, safety_gate=self._safety_gate, mode=mode)
        if res is None:
            return None
        if res.ok:
            return "হুকুম তামিল করেছি আকা!"
        if res.error_code == "requires_confirm":
            return f"আকা, এটি চালানোর আগে নিশ্চিত করতে হবে: {res.message}"
        return f"আকা, এটি এখন চালানো যাচ্ছে না ({mode.value} মোড): {res.message}"

    def _mm_history(self):
        msgs = []
        for entry in self.history:
            role = getattr(entry, "role", None) or "user"
            if role == "model":
                role = "assistant"
            parts = getattr(entry, "parts", None) or []
            texts = [getattr(p, "text", "") for p in parts if getattr(p, "text", None)]
            if texts:
                msgs.append({"role": role, "content": "\n".join(texts)})
        return msgs

    def ask(self, text, speak, listen_once, *, stream_speak: bool = False):
        self.last_turn_spoken = False
        p_intent = self._resolve("parse_offline_intent", parse_offline_intent)
        e_intent = self._resolve("execute_offline_intent", execute_offline_intent)
        mm = self._resolve("model_manager", model_manager)
        c_task = self._resolve("classify_task", classify_task)
        t_type = self._resolve("TaskType", TaskType)
        c_error = self._resolve("classify_model_error", classify_model_error)
        client_fn = self._resolve("genai_client", genai_client)
        tool_funcs = self._tool_functions or self._resolve("TOOL_FUNCTIONS", [])
        sys_prompt = self._resolve("SYSTEM_PROMPT", SYSTEM_PROMPT)
        chat_prompt = CHAT_PERSONA_PROMPT

        if style := CONFIG.get("system_style"):
            style_key = str(style).strip().lower()
            style_note = _STYLE_INSTRUCTIONS.get(style_key, f"Preferred response style: {style}.")
            sys_prompt = f"{sys_prompt}\n{style_note}"
            chat_prompt = f"{chat_prompt}\n{style_note}"

        if CONFIG.get("memory_enabled", True) and get_memory_store is not None:
            try:
                mem = get_memory_store()
                preamble = mem.get_facts_prompt_preamble(limit=CONFIG.get("memory_facts_limit", 15))
                if preamble:
                    sys_prompt = sys_prompt + "\n" + preamble
                    chat_prompt = chat_prompt + "\n" + preamble
                past = mem.search_history(text, limit=3)
                if past:
                    snippets = [
                        f"- User: {p.get('user_text', '')[:120]} | Jini: {p.get('assistant_text', '')[:120]}"
                        for p in past if p.get("user_text") or p.get("assistant_text")
                    ]
                    if snippets:
                        hist_block = "\n[RELEVANT PAST CONVERSATIONS]\n" + "\n".join(snippets)
                        sys_prompt = sys_prompt + hist_block
                        chat_prompt = chat_prompt + hist_block
            except Exception:
                pass

        if CONFIG.get("app_notes_enabled", True) and AppNotesManager is not None:
            try:
                drv_fn = self._resolve("get_desktop_driver", None)
                active_title = ""
                if callable(drv_fn):
                    win = drv_fn().active_window()
                    active_title = win.title if win else ""
                if active_title:
                    notes_mgr = AppNotesManager()
                    notes_block = notes_mgr.format_for_context(active_app=active_title)
                    if notes_block:
                        sys_prompt = sys_prompt + "\n" + notes_block
            except Exception:
                pass

        # Fast-path 0ms offline deterministic intent resolution (no cloud tokens wasted)
        intent = p_intent(text) if p_intent else None
        if intent:
            reply = e_intent(intent) if e_intent else "হুকুম তামিল করেছি আকা!"
            self._remember(text, reply)
            return reply

        # Fast-path 0ms instant mouse / scroll / overlay / browser action (bypasses LLM completely)
        instant_reply = self._try_instant_command(text, speak=speak, listen_once=listen_once)
        if instant_reply is not None:
            self._remember(text, instant_reply)
            return instant_reply

        # Fast-path Tier-0 direct route (bypasses 41-tool Brain LLM for Classroom, product search, direct GUI goals)
        fast_route = parse_direct_fast_route(text)
        if fast_route is not None:
            tools_map = self._tools or self._resolve("TOOLS", {})
            kind = fast_route.get("kind")
            if kind == "classroom_today" and "tool_check_today_classroom" in tools_map:
                res_fr = tools_map["tool_check_today_classroom"]()
                fr_reply = direct_tool_reply(res_fr) or str(res_fr.get("summary") or "ক্লাসরুম চেক করেছি আকা!")
                self._remember(text, fr_reply)
                return fr_reply
            if kind == "product_search" and "tool_search_products" in tools_map:
                res_fr = tools_map["tool_search_products"](
                    query=fast_route["query"],
                    budget_bdt=int(fast_route.get("budget_bdt") or 0),
                    store=str(fast_route.get("store") or ""),
                    open_top=bool(fast_route.get("open_top")),
                )
                fr_reply = direct_tool_reply(res_fr) or f"আকা, '{fast_route['query']}' খুঁজেছি।"
                self._remember(text, fr_reply)
                return fr_reply
            if kind == "gui_goal" and "tool_computer_use" in tools_map:
                call_obj = type("_FastGuiCall", (), {"name": "tool_computer_use", "args": {"goal": fast_route["goal"]}})()
                res_fr = self._run_tool(call_obj, speak, listen_once)
                fr_reply = direct_tool_reply(res_fr) or str(res_fr.get("summary") or res_fr.get("why") or "হুকুম তামিল করেছি আকা!")
                self._remember(text, fr_reply)
                return fr_reply

        raw_model = str(CONFIG.get("model", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite").strip()
        raw_temp = CONFIG.get("temperature", 0.7)
        try:
            temp = max(0.0, min(2.0, float(0.7 if raw_temp is None else raw_temp)))
        except Exception:
            temp = 0.7

        prefer_provider = None
        prefer_model = None
        if raw_model.startswith("groq:"):
            prefer_provider = "groq"
            prefer_model = raw_model.split(":", 1)[1].strip()
        elif raw_model.startswith("openrouter:"):
            prefer_provider = "openrouter"
            prefer_model = raw_model.split(":", 1)[1].strip()

        explicit_gemini_selected = (
            raw_model.startswith("gemini-")
            and raw_model != "gemini-3.5-flash-lite"
            and bool(os.environ.get("GEMINI_API_KEY"))
        )

        # Primary fast-path: Classify intent and scope 41 tools down to 0-8 relevant tools/turn
        task = c_task(text) if c_task else None
        vision_type = getattr(t_type, "VISION", "vision") if t_type else "vision"
        scoped_tools, scoped_needs_tools = select_tools_for_query(text, tool_funcs, max_tools=8)
        needs_tools = scoped_needs_tools or any(hint in text.lower() for hint in _TOOL_ACTION_HINTS)
        active_sys_prompt = (ACTION_SYSTEM_PROMPT if scoped_needs_tools and sys_prompt.startswith(CHAT_PERSONA_PROMPT) else sys_prompt)
        if scoped_needs_tools and active_sys_prompt is ACTION_SYSTEM_PROMPT:
            # Keep style override, memory facts, and app notes if already appended below CHAT_PERSONA_PROMPT
            if "\n" in sys_prompt[len(SYSTEM_PROMPT):]:
                active_sys_prompt = ACTION_SYSTEM_PROMPT + sys_prompt[len(SYSTEM_PROMPT):]
            else:
                active_sys_prompt = ACTION_SYSTEM_PROMPT

        # Phase 4 BYOM Provider-Agnostic Tool + Streaming Path:
        # Runs whenever user explicitly chose a non-default vendor:model spec supported by jini.providers
        # (e.g., openai:..., anthropic:..., ollama:..., deepseek:..., fake:..., chatgpt:...), OR when
        # Gemini is unavailable and a BYOM provider is configured & active.
        if (
            mm is not None
            and hasattr(mm, "generate_with_provider")
            and ":" in raw_model
            and not raw_model.startswith("gemini:")
        ):
            try:
                vendor_name = raw_model.split(":", 1)[0].strip().lower()
                if vendor_name not in ("groq", "openrouter") or needs_tools:
                    history_list = self._mm_history()
                    if stream_speak and callable(speak) and not needs_tools and hasattr(mm, "stream_with_provider"):
                        chunks = []
                        pending_buf = ""
                        spoken_any = False
                        for delta in mm.stream_with_provider(
                            raw_model,
                            text,
                            system_instruction=sys_prompt if needs_tools else chat_prompt,
                            history=history_list,
                            temperature=temp,
                        ):
                            chunks.append(delta)
                            pending_buf += delta
                            while True:
                                m = re.match(r"^(.*?[।?!.\n])\s+(.*)$", pending_buf, re.S)
                                if not m:
                                    break
                                seg = polish_jini_reply(m.group(1))
                                pending_buf = m.group(2)
                                if seg:
                                    _call_speak(speak, seg, "thinking")
                                    spoken_any = True
                        full_reply = polish_jini_reply("".join(chunks))
                        tail = polish_jini_reply(pending_buf)
                        if tail and spoken_any:
                            _call_speak(speak, tail, "idle")
                        elif full_reply and not spoken_any:
                            _call_speak(speak, full_reply, "idle")
                            spoken_any = True
                        self.last_turn_spoken = spoken_any
                        self._remember(text, full_reply)
                        return full_reply

                    byom_msgs = list(history_list)
                    byom_msgs.append({"role": "user", "content": text})
                    active_tools = list(scoped_tools) if needs_tools else []
                    for _step in range(5):
                        rep = mm.generate_with_provider(
                            raw_model,
                            "",
                            system_instruction=active_sys_prompt if active_tools else chat_prompt,
                            history=byom_msgs,
                            tools=active_tools,
                            temperature=temp,
                        )
                        if not rep.tool_calls:
                            reply = polish_jini_reply(rep.text)
                            self._remember(text, reply)
                            return reply
                        byom_msgs.append({"role": "assistant", "content": rep.text or ""})
                        for tc in rep.tool_calls:
                            call_obj = type("_BYOMCall", (), {"name": tc.name, "args": tc.arguments})()
                            res_tc = self._run_tool(call_obj, speak, listen_once)
                            log(f"byom tool {tc.name} -> {str(res_tc)[:110]}")
                            byom_msgs.append(
                                {
                                    "role": "tool",
                                    "name": tc.name,
                                    "tool_call_id": tc.id,
                                    "content": str(res_tc),
                                }
                            )
            except Exception as byom_err:
                log(f"BYOM provider {raw_model} failed ({redact(str(byom_err))}); falling back")

        if mm and not needs_tools and task != vision_type and not explicit_gemini_selected:
            if mm.is_groq_available() or mm.is_openrouter_available():
                try:
                    mm_kwargs = {
                        "task": task,
                        "system_instruction": chat_prompt,
                        "history": self._mm_history(),
                        "temperature": temp,
                    }
                    if prefer_provider:
                        mm_kwargs["preferred_provider"] = prefer_provider
                    if prefer_model:
                        mm_kwargs["preferred_model"] = prefer_model
                    res = mm.generate(text, **mm_kwargs)
                    if res and res.get("status") == "success" and res.get("text"):
                        reply = polish_jini_reply(res["text"])
                        self._remember(text, reply)
                        return reply
                except Exception as me:
                    log(f"specialized model execution failed, falling back to gemini: {me}")

        contents = list(self.history) if gtypes is not None else []
        if gtypes is not None:
            contents.append(gtypes.Content(role="user", parts=[gtypes.Part(text=text)]))
        for _ in range(5):                       # bounded tool loop
            try:
                active_client = client_fn() if client_fn else None
                if active_client is None or gtypes is None or not os.environ.get("GEMINI_API_KEY"):
                    raise RuntimeError("Gemini client unavailable")
                if not raw_model.startswith("gemini-"):
                    primary_model = "gemini-3.5-flash-lite"
                else:
                    primary_model = _RETIRED_GEMINI_MODELS.get(raw_model, raw_model)
                use_streaming = bool(
                    stream_speak
                    and callable(speak)
                    and split_sentences is not None
                    and hasattr(active_client.models, "generate_content_stream")
                )
                try:
                    if use_streaming:
                        spoken_any = False
                        raw_chunks = []
                        pending_buf = ""
                        calls = []
                        response_parts = []
                        gen_cfg = gtypes.GenerateContentConfig(
                            system_instruction=active_sys_prompt if scoped_tools else chat_prompt,
                            tools=scoped_tools or None,
                            temperature=temp,
                            automatic_function_calling=disable_afc(),
                        )
                        for chunk in active_client.models.generate_content_stream(
                            model=primary_model,
                            contents=contents,
                            config=gen_cfg,
                        ):
                            c_cand = chunk.candidates[0] if getattr(chunk, "candidates", None) else None
                            c_parts = c_cand.content.parts if c_cand and c_cand.content else []
                            for p in c_parts:
                                response_parts.append(p)
                                if getattr(p, "function_call", None):
                                    calls.append(p.function_call)
                                elif isinstance(getattr(p, "text", None), str) and p.text and not getattr(p, "thought", False):
                                    raw_chunks.append(p.text)
                                    if not calls:
                                        pending_buf += p.text
                                        while True:
                                            m = re.match(r"^(.*?[।?!.\n])\s+(.*)$", pending_buf, re.S)
                                            if not m:
                                                break
                                            clean_seg = polish_jini_reply(m.group(1))
                                            pending_buf = m.group(2)
                                            if clean_seg:
                                                _call_speak(speak, clean_seg, "thinking")
                                                spoken_any = True
                        if not calls:
                            full_reply = polish_jini_reply("".join(raw_chunks))
                            tail = polish_jini_reply(pending_buf)
                            if tail:
                                _call_speak(speak, tail, "idle")
                                spoken_any = True
                            self.last_turn_spoken = spoken_any
                            self._remember(text, full_reply)
                            return full_reply
                        if response_parts:
                            contents.append(gtypes.Content(role="model", parts=response_parts))
                        for c in calls:
                            result = self._run_tool(c, speak, listen_once)
                            log(f"tool {c.name} -> {str(result)[:110]}")
                            if len(calls) == 1:
                                fast_direct = direct_tool_reply(result)
                                if fast_direct:
                                    self._remember(text, fast_direct)
                                    return fast_direct
                            contents.append(
                                gtypes.Content(
                                    role="user",
                                    parts=[gtypes.Part(function_response=gtypes.FunctionResponse(name=c.name, response=result))],
                                )
                            )
                        continue
                    resp = active_client.models.generate_content(
                        model=primary_model,
                        contents=contents,
                        config=gtypes.GenerateContentConfig(
                            system_instruction=active_sys_prompt if scoped_tools else chat_prompt,
                            tools=scoped_tools or None,
                            temperature=temp,
                            automatic_function_calling=disable_afc()))
                except Exception as primary_err:
                    fallback_model = (
                        "gemini-flash-lite-latest"
                        if primary_model != "gemini-flash-lite-latest"
                        else "gemini-3.5-flash-lite"
                    )
                    log(f"gemini {primary_model} call failed: {primary_err}; retrying with {fallback_model}")
                    resp = active_client.models.generate_content(
                        model=fallback_model,
                        contents=contents,
                        config=gtypes.GenerateContentConfig(
                            system_instruction=active_sys_prompt if scoped_tools else chat_prompt,
                            tools=scoped_tools or None,
                            temperature=temp,
                            automatic_function_calling=disable_afc()))
            except Exception as e:
                log(f"brain cloud call failed: {e.__class__.__name__}: {e}")
                if mm and (mm.is_groq_available() or mm.is_openrouter_available()):
                    try:
                        mm_kwargs = {
                            "system_instruction": chat_prompt,
                            "history": self._mm_history(),
                            "temperature": temp,
                        }
                        if prefer_provider:
                            mm_kwargs["preferred_provider"] = prefer_provider
                        if prefer_model:
                            mm_kwargs["preferred_model"] = prefer_model
                        res = mm.generate(text, **mm_kwargs)
                        if res and res.get("status") == "success" and res.get("text"):
                            reply = polish_jini_reply(res["text"])
                            self._remember(text, reply)
                            return reply
                    except Exception as fe:
                        log(f"secondary cloud failover failed: {fe}")
                if intent and e_intent:
                    return e_intent(intent)
                if c_error:
                    return c_error(e)
                raise

            cand = resp.candidates[0] if resp.candidates else None
            parts = cand.content.parts if cand and cand.content else []
            calls = [p.function_call for p in parts if p.function_call]
            if not calls:
                reply = _extract_response_text(resp, parts)
                self._remember(text, reply)
                return reply
            contents.append(cand.content)
            for c in calls:
                result = self._run_tool(c, speak, listen_once)
                log(f"tool {c.name} -> {str(result)[:110]}")
                if len(calls) == 1:
                    fast_direct = direct_tool_reply(result)
                    if fast_direct:
                        self._remember(text, fast_direct)
                        return fast_direct
                contents.append(gtypes.Content(role="user", parts=[
                    gtypes.Part(function_response=gtypes.FunctionResponse(
                        name=c.name, response=result))]))
        return ""

    def _run_tool(self, call, speak, listen_once):
        tools_map = self._tools or self._resolve("TOOLS", {})
        conf_actions = self._resolve("CONFIRMED_ACTIONS", CONFIRMED_ACTIONS)
        lines = self._resolve("L", L)
        yes_words = self._resolve("YES_WORDS", YES_WORDS)

        fn = tools_map.get(call.name)
        clean_name = call.name.removeprefix("tool_")
        if fn is None:
            fn = tools_map.get(clean_name)
        if fn is None:
            return {"done": False, "why": "unknown tool"}
        args = dict(call.args or {})
        if self._safety_gate is not None and GateVerdict is not None:
            gate_cmd = None
            if clean_name == "system_power_and_shell" and str(args.get("action", "")).strip().lower() == "shell":
                cmd_str = str(args.get("command", "")).strip()
                if cmd_str:
                    gate_cmd = {"verb": "type", "args": {"text": cmd_str}}
            elif clean_name in conf_actions:
                gate_cmd = {"verb": "open_target", "args": {"target": clean_name}}
            if gate_cmd is not None:
                dec = self._safety_gate.evaluate(gate_cmd, tool_name=clean_name)
                if dec.verdict == GateVerdict.DENY:
                    return {"done": False, "why": f"SafetyGate blocked: {dec.reason}"}
        needs_confirm = (
            (clean_name == "system_power_and_shell" and str(args.get("action", "")).strip().lower() in conf_actions)
            or clean_name in conf_actions
        )
        if needs_confirm:      # spoken confirmation gate
            # Echo what is about to happen so the user can make an informed decision.
            if clean_name == "system_power_and_shell":
                action = str(args.get("action", "")).strip().lower()
                cmd = str(args.get("command", "")).strip()
                if action == "shell" and cmd:
                    speak(f"পাওয়ারশেলে এই কমান্ডটি চালাতে চাচ্ছেন: {cmd[:100]}। {lines['confirm']}")
                else:
                    speak(f"পিসি {action} করতে চাচ্ছেন। {lines['confirm']}")
            elif "send_email" in clean_name:
                to_addr = args.get("to_address", "নির্দিষ্ট")
                speak(f"{to_addr} ঠিকানায় ইমেইল পাঠাতে চাচ্ছেন। {lines['confirm']}")
            elif "publish_linkedin" in clean_name:
                speak(f"লিঙ্কডইনে নতুন পোস্ট প্রকাশ করতে চাচ্ছেন। {lines['confirm']}")
            else:
                speak(lines["confirm"])
            answer = listen_once(timeout=CONFIG["command_max_s"])
            log(f"confirmation heard: {answer!r}")
            if not _is_affirmative(answer, yes_words):
                speak(lines["cancelled"])
                return {"done": False, "cancelled": "user did not confirm"}
        if self._on_state is not None:
            try:
                self._on_state("working", "")
            except Exception:
                pass
        try:
            res = fn(**args)
            if isinstance(res, dict) and res.get("requires_drive_consent"):
                escalate_fn = self._resolve("_handle_tool_drive_escalation", None)
                if callable(escalate_fn) and escalate_fn(res, speak=speak, listen_once=listen_once):
                    return fn(**args)
            return res
        except Exception as e:
            return {"done": False, "error": str(e)}
        finally:
            if self._on_state is not None:
                try:
                    self._on_state("thinking", "")
                except Exception:
                    pass

    def _remember(self, user_text, model_text):
        if CONFIG.get("memory_enabled", True) and get_memory_store is not None:
            try:
                mem = get_memory_store()
                mem.record_turn(user_text, model_text)
                mem.extract_facts_async(user_text, model_text)
            except Exception:
                pass

        if gtypes is None:
            return
        self.history.append(gtypes.Content(role="user",
                                           parts=[gtypes.Part(text=user_text)]))
        if model_text:
            self.history.append(gtypes.Content(role="model",
                                               parts=[gtypes.Part(text=model_text)]))
