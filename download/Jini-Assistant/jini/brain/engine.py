"""Project Jini Brain engine, system prompt, and function calling loop."""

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
from jini.core.config import CONFIG, YES_WORDS, L
from jini.core.logging_setup import log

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
    "remember that", "মনে রাখো",
)

_RETIRED_GEMINI_MODELS = {
    "gemini-2.5-flash-lite": "gemini-3.5-flash-lite",
    "gemini-2.5-flash": "gemini-3.5-flash",
    "gemini-2.0-flash": "gemini-3.5-flash-lite",
    "gemini-2.0-flash-exp": "gemini-3.5-flash-lite",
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
    if not answer or not isinstance(answer, str):
        return False
    tokens = [t for t in re.split(r"[\s,.;:!?।\"()\[\]{}\-/\\]+", answer.lower()) if t]
    if not tokens or any(t in _NEGATION_WORDS for t in tokens):
        return False
    token_set = set(tokens)
    joined = " ".join(tokens)
    for w in yes_words:
        wl = str(w).strip().lower()
        if not wl:
            continue
        if " " in wl:
            if f" {wl} " in f" {joined} ":
                return True
        elif wl in token_set:
            return True
    return False


class Brain:
    """Gemini + rolling 10-turn memory + client-side tool loop."""

    def __init__(self, tools=None, tool_functions=None):
        self.history = deque(maxlen=CONFIG["history_turns"] * 2)
        self._tools = tools
        self._tool_functions = tool_functions

    def _resolve(self, name, fallback=None):
        for mod_name in ("jini_assistant", "__main__"):
            mod = sys.modules.get(mod_name)
            if mod is not None and hasattr(mod, name):
                return getattr(mod, name)
        return fallback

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

    def ask(self, text, speak, listen_once):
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
            sys_prompt = f"{sys_prompt}\nPreferred response style: {style}."
            chat_prompt = f"{chat_prompt}\nPreferred response style: {style}."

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

        # Fast-path 0ms offline deterministic intent resolution (no cloud tokens wasted)
        intent = p_intent(text) if p_intent else None
        if intent:
            reply = e_intent(intent) if e_intent else "হুকুম তামিল করেছি আকা!"
            self._remember(text, reply)
            return reply

        # Primary fast-path: Route all non-tool, non-vision queries through ModelManager (Groq primary)
        task = c_task(text) if c_task else None
        vision_type = getattr(t_type, "VISION", "vision") if t_type else "vision"
        needs_tools = any(hint in text.lower() for hint in _TOOL_ACTION_HINTS)

        if mm and not needs_tools and task != vision_type:
            if mm.is_groq_available() or mm.is_openrouter_available():
                try:
                    res = mm.generate(
                        text,
                        task=task,
                        system_instruction=chat_prompt,
                        history=self._mm_history(),
                    )
                    if res and res.get("status") == "success" and res.get("text"):
                        reply = polish_jini_reply(res["text"])
                        self._remember(text, reply)
                        return reply
                except Exception as me:
                    log(f"specialized model execution failed, falling back to gemini: {me}")

        contents = list(self.history)
        contents.append(gtypes.Content(role="user", parts=[gtypes.Part(text=text)]))
        temp = float(CONFIG.get("temperature", 0.4))
        for _ in range(5):                       # bounded tool loop
            try:
                active_client = client_fn()
                raw_model = str(CONFIG.get("model", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite")
                if raw_model.startswith("groq:"):
                    primary_model = "gemini-3.5-flash-lite"
                else:
                    primary_model = _RETIRED_GEMINI_MODELS.get(raw_model, raw_model)
                try:
                    resp = active_client.models.generate_content(
                        model=primary_model,
                        contents=contents,
                        config=gtypes.GenerateContentConfig(
                            system_instruction=sys_prompt,
                            tools=tool_funcs,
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
                            system_instruction=sys_prompt,
                            tools=tool_funcs,
                            temperature=temp,
                            automatic_function_calling=disable_afc()))
            except Exception as e:
                log(f"brain cloud call failed: {e.__class__.__name__}: {e}")
                if mm and (mm.is_groq_available() or mm.is_openrouter_available()):
                    try:
                        res = mm.generate(
                            text,
                            system_instruction=chat_prompt,
                            history=self._mm_history(),
                        )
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
        try:
            return fn(**args)
        except Exception as e:
            return {"done": False, "error": str(e)}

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
