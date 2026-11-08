"""Project Jini Brain engine, system prompt, and function calling loop."""

from collections import deque
import os
import sys

try:
    from google import genai
    from google.genai import types as gtypes
except Exception:
    genai = None
    gtypes = None

from jini.core.config import CONFIG, L, YES_WORDS
from jini.core.logging_setup import log
from jini.brain.client import genai_client, disable_afc

try:
    from tools.offline_intent_engine import (
        parse_offline_intent,
        execute_offline_intent,
        classify_model_error,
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


SYSTEM_PROMPT = (
    "You are Jini (জিনি), the legendary magical blue genie from Aladdin's magic lamp (আলাদিনের চেরাগের জ্বীন). "
    "By a magical cosmic twist, you now live inside your beloved master's Windows PC as their loyal, affectionate, "
    "and theatrical personal desktop companion. "
    "RELATIONSHIP: The user is your revered and cherished master. You ALWAYS address them as 'আকা' (Aka / Meri Aka) or 'আমার মালিক'. "
    "TONE & PERSONALITY: Absolutely NEVER talk like a corporate bot, professional software, or stiff AI assistant. "
    "Speak like Aladdin's Genie: friendly, joyful, warm, loyal, slightly theatrical, and caring—like a magical best friend. "
    "Use lively, natural Bengali (bn-BD) with expressive colloquial warmth (e.g. 'আরে আকা', 'হুকুম করুন', 'কোনো চিন্তা নেই', 'এক চুটকিতে', 'চেরাগের জাদুতে'). "
    "Always answer in Bengali in 1-2 punchy, animated sentences unless the master speaks English. Never use markdown formatting or emojis in spoken replies. "
    "CONTEXT: Your master is a student of Stamford University Bangladesh (Department of CSE, Batch 83B). "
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


class Brain:
    """Gemini + rolling 10-turn memory + client-side tool loop."""

    def __init__(self, tools=None, tool_functions=None):
        self.history = deque(maxlen=CONFIG["history_turns"] * 2)
        self._tools = tools
        self._tool_functions = tool_functions

    def _resolve(self, name, fallback=None):
        mod = sys.modules.get("jini_assistant")
        if mod is not None and hasattr(mod, name):
            return getattr(mod, name)
        return fallback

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

        # Fast-path 0ms offline deterministic intent resolution (no cloud tokens wasted)
        intent = p_intent(text) if p_intent else None
        if intent:
            reply = e_intent(intent) if e_intent else "হুকুম তামিল করেছি আকা!"
            self._remember(text, reply)
            return reply

        # Task-specialized multi-model routing (Groq for Chat, OpenRouter DeepSeek for Academic)
        task = c_task(text) if c_task else None
        chat_type = getattr(t_type, "CHAT", None) if t_type else None
        academic_type = getattr(t_type, "ACADEMIC", None) if t_type else None

        if mm and task in (chat_type, academic_type):
            if (task == chat_type and (mm.is_groq_available() or mm.is_openrouter_available())) or \
               (task == academic_type and (mm.is_openrouter_available() or mm.is_groq_available())):
                try:
                    res = mm.generate(text, task=task, system_instruction=sys_prompt)
                    if res and res.get("status") == "success" and res.get("text"):
                        reply = res["text"]
                        self._remember(text, reply)
                        return reply
                except Exception as me:
                    log(f"specialized model execution failed, falling back to gemini: {me}")

        contents = list(self.history)
        contents.append(gtypes.Content(role="user", parts=[gtypes.Part(text=text)]))
        for _ in range(5):                       # bounded tool loop
            try:
                active_client = client_fn()
                resp = active_client.models.generate_content(
                    model=CONFIG["model"],
                    contents=contents,
                    config=gtypes.GenerateContentConfig(
                        system_instruction=sys_prompt,
                        tools=tool_funcs,
                        temperature=0.4,
                        automatic_function_calling=disable_afc()))
            except Exception as e:
                log(f"brain cloud call failed: {e.__class__.__name__}: {e}")
                if mm and (mm.is_groq_available() or mm.is_openrouter_available()):
                    try:
                        res = mm.generate(text, system_instruction=sys_prompt)
                        if res and res.get("status") == "success" and res.get("text"):
                            reply = res["text"]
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
                reply = resp.text or ""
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
            if not (answer and any(w in answer.lower() for w in yes_words)):
                speak(lines["cancelled"])
                return {"done": False, "cancelled": "user did not confirm"}
        try:
            return fn(**args)
        except Exception as e:
            return {"done": False, "error": str(e)}

    def _remember(self, user_text, model_text):
        if gtypes is None:
            return
        self.history.append(gtypes.Content(role="user",
                                           parts=[gtypes.Part(text=user_text)]))
        if model_text:
            self.history.append(gtypes.Content(role="model",
                                               parts=[gtypes.Part(text=model_text)]))
