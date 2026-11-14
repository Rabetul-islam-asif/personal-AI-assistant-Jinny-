"""
Project Jini - Persistent Memory & Long-Term Context Store.
Implements SQLite WAL-mode Profile Facts store and FTS5 conversational memory.
Eliminates session amnesia across restarts without adding external dependencies.
"""
from __future__ import annotations

import os
import re
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional

from jini.core.config import BASE_DIR, CONFIG
from jini.core.logging_setup import log

DEFAULT_MEMORY_DB = os.path.join(BASE_DIR, "data", "memory.db")


class MemoryStore:
    """Thread-safe SQLite persistent memory store with FTS5 lexical search."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or CONFIG.get("memory_db", DEFAULT_MEMORY_DB)
        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        # Enable Write-Ahead Logging (WAL) for high concurrency
        try:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA synchronous = NORMAL;")
        except Exception:
            pass
        return conn

    def _init_db(self):
        with self._lock:
            with self._get_conn() as conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS profile_facts (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL,
                        category TEXT DEFAULT 'general',
                        confidence REAL DEFAULT 1.0,
                        updated_at INTEGER NOT NULL
                    );
                """)
                # Try creating FTS5 table; if FTS5 is not compiled, fallback to regular table
                try:
                    conn.execute("""
                        CREATE VIRTUAL TABLE IF NOT EXISTS conversation_fts USING fts5 (
                            turn_id UNINDEXED,
                            user_text,
                            assistant_text,
                            timestamp UNINDEXED
                        );
                    """)
                except sqlite3.OperationalError:
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS conversation_fts (
                            turn_id INTEGER PRIMARY KEY AUTOINCREMENT,
                            user_text TEXT,
                            assistant_text TEXT,
                            timestamp INTEGER
                        );
                    """)
                conn.commit()

        # Seed core baseline identity facts if empty
        if not self.get_facts(limit=1):
            self.seed_defaults()

    def seed_defaults(self):
        defaults = [
            ("user_university", "Stamford University Bangladesh", "academic"),
            ("user_department", "Department of Computer Science and Engineering (CSE)", "academic"),
            ("user_batch", "Batch 83B", "academic"),
            ("user_role", "My revered master (আমার সম্মানিত মালিক / আকা)", "persona"),
        ]
        for key, val, cat in defaults:
            self.upsert_fact(key, val, category=cat, confidence=1.0)

    def upsert_fact(self, key: str, value: str, category: str = "general", confidence: float = 1.0) -> bool:
        """Stores or updates a long-term fact about the user or preferences."""
        if not key or not value:
            return False
        clean_key = key.strip().lower().replace(" ", "_")
        clean_val = value.strip()
        now = int(time.time())
        with self._lock:
            try:
                with self._get_conn() as conn:
                    conn.execute("""
                        INSERT INTO profile_facts (key, value, category, confidence, updated_at)
                        VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT(key) DO UPDATE SET
                            value = excluded.value,
                            category = excluded.category,
                            confidence = excluded.confidence,
                            updated_at = excluded.updated_at;
                    """, (clean_key, clean_val, category, confidence, now))
                    conn.commit()
                return True
            except Exception as e:
                log(f"memory upsert failed: {e}")
                return False

    def get_fact(self, key: str) -> Optional[str]:
        clean_key = key.strip().lower().replace(" ", "_")
        with self._lock:
            with self._get_conn() as conn:
                cur = conn.execute("SELECT value FROM profile_facts WHERE key = ? LIMIT 1;", (clean_key,))
                row = cur.fetchone()
                return row["value"] if row else None

    def get_facts(self, limit: int = 15) -> List[Dict[str, Any]]:
        with self._lock:
            with self._get_conn() as conn:
                cur = conn.execute(
                    "SELECT key, value, category, confidence, updated_at FROM profile_facts ORDER BY updated_at DESC LIMIT ?;",
                    (limit,)
                )
                return [dict(r) for r in cur.fetchall()]

    def get_facts_prompt_preamble(self, limit: int = 15) -> str:
        """Generates dynamic Bengali context string to inject into SYSTEM_PROMPT."""
        facts = self.get_facts(limit=limit)
        if not facts:
            return ""
        lines = [f"- {f['key']}: {f['value']}" for f in facts]
        return "\n[PERSISTENT LONG-TERM MEMORY ABOUT MASTER]:\n" + "\n".join(lines) + "\n"

    def record_turn(self, user_text: str, assistant_text: str) -> None:
        """Records conversational turn into search history."""
        if not user_text and not assistant_text:
            return
        now = int(time.time())
        turn_id = f"turn_{now}_{threading.get_ident()}"
        with self._lock:
            try:
                with self._get_conn() as conn:
                    conn.execute("""
                        INSERT INTO conversation_fts (turn_id, user_text, assistant_text, timestamp)
                        VALUES (?, ?, ?, ?);
                    """, (turn_id, user_text or "", assistant_text or "", now))
                    conn.commit()
            except Exception as e:
                log(f"memory turn recording failed: {e}")

    def search_history(self, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        """Searches past interactions across sessions using FTS5."""
        if not query:
            return []
        cleaned_query = re.sub(r"[^\w\s]", "", query).strip()
        if not cleaned_query:
            return []

        with self._lock:
            try:
                with self._get_conn() as conn:
                    # Try FTS5 MATCH
                    try:
                        cur = conn.execute(
                            "SELECT user_text, assistant_text, timestamp FROM conversation_fts WHERE conversation_fts MATCH ? ORDER BY timestamp DESC LIMIT ?;",
                            (cleaned_query, limit)
                        )
                        return [dict(r) for r in cur.fetchall()]
                    except sqlite3.OperationalError:
                        # Fallback LIKE query
                        cur = conn.execute(
                            "SELECT user_text, assistant_text, timestamp FROM conversation_fts WHERE user_text LIKE ? OR assistant_text LIKE ? ORDER BY timestamp DESC LIMIT ?;",
                            (f"%{cleaned_query}%", f"%{cleaned_query}%", limit)
                        )
                        return [dict(r) for r in cur.fetchall()]
            except Exception:
                return []

    def extract_facts_async(self, user_text: str, assistant_text: str):
        """Asynchronously extracts structured facts in background thread."""
        def worker():
            try:
                self._extract_deterministic_facts(user_text)
            except Exception as e:
                log(f"fact extraction notice: {e}")

        threading.Thread(target=worker, daemon=True, name="FactExtractor").start()

    def _extract_deterministic_facts(self, text: str):
        """Rule-based instant fact extraction for high-confidence items."""
        if not text:
            return
        t = text.lower()
        # Favorite / preferences
        m = re.search(r"(?:my favorite|আমার প্রিয়|আমার পছন্দ|amar priyo)\s+([a-z0-9_]+)\s+(?:is|holo|hocche|হলো)\s+([^\.,!?]+)", t)
        if m:
            item, val = m.group(1).strip(), m.group(2).strip()
            self.upsert_fact(f"favorite_{item}", val, category="preference")


# Global singleton instance
_global_memory: Optional[MemoryStore] = None
_memory_lock = threading.Lock()


def get_memory_store() -> MemoryStore:
    global _global_memory
    with _memory_lock:
        if _global_memory is None:
            _global_memory = MemoryStore()
        return _global_memory


def tool_remember_user_fact(key: str, value: str, category: str = "general") -> Dict[str, Any]:
    """Save an important user preference, personal detail, or long-term fact to persistent memory."""
    k = (key or "").strip()
    v = (value or "").strip()
    if not k or not v:
        return {"done": False, "why": "Both key and value are required to remember a fact."}
    store = get_memory_store()
    ok = store.upsert_fact(key=k, value=v, category=(category or "general").strip() or "general", confidence=1.0)
    return {"done": ok, "key": k, "value": v, "category": category}


def tool_recall_past_conversations(query: str, limit: int = 5) -> Dict[str, Any]:
    """Search past voice or text conversations with the user using full-text memory search."""
    q = (query or "").strip()
    if not q:
        return {"done": False, "why": "Search query cannot be empty.", "matches": []}
    store = get_memory_store()
    try:
        safe_limit = max(1, min(20, int(limit)))
    except Exception:
        safe_limit = 5
    matches = store.search_history(query=q, limit=safe_limit)
    return {"done": True, "count": len(matches), "matches": matches}
