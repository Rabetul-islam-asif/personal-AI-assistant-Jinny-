"""Tests for SQLite Profile Facts and Conversation Memory Store."""
import os
import tempfile

import pytest

from tools.memory_store import MemoryStore


@pytest.fixture
def temp_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    yield path
    try:
        os.remove(path)
    except OSError:
        pass


def test_memory_store_seeds_defaults(temp_db):
    mem = MemoryStore(db_path=temp_db)
    facts = mem.get_facts()
    assert len(facts) >= 4
    keys = {f["key"] for f in facts}
    assert "user_university" in keys
    assert "user_batch" in keys
    assert mem.get_fact("user_university") == "Stamford University Bangladesh"
    assert mem.get_fact("user_batch") == "Batch 83B"


def test_memory_store_upsert_and_reboot_persistence(temp_db):
    # Session 1: Store facts
    mem1 = MemoryStore(db_path=temp_db)
    mem1.upsert_fact("favorite_editor", "VS Code", category="tool")
    mem1.upsert_fact("friend_name", "Tanvir", category="social")

    assert mem1.get_fact("favorite_editor") == "VS Code"

    # Session 2: Simulating app reboot with new MemoryStore instance on same file
    mem2 = MemoryStore(db_path=temp_db)
    assert mem2.get_fact("favorite_editor") == "VS Code"
    assert mem2.get_fact("friend_name") == "Tanvir"


def test_get_facts_prompt_preamble(temp_db):
    mem = MemoryStore(db_path=temp_db)
    mem.upsert_fact("favorite_subject", "Operating Systems")
    preamble = mem.get_facts_prompt_preamble(limit=10)
    assert "[PERSISTENT LONG-TERM MEMORY ABOUT MASTER]" in preamble
    assert "favorite_subject: Operating Systems" in preamble


def test_record_turn_and_search_history(temp_db):
    mem = MemoryStore(db_path=temp_db)
    mem.record_turn(
        user_text="CSE 83B er lab report kobe জমা দিতে হবে?",
        assistant_text="আকা, আগামী রবিবার ল্যাব রিপোর্ট জমা দিতে হবে।"
    )

    results = mem.search_history("lab report")
    assert len(results) >= 1
    assert "CSE 83B" in results[0]["user_text"]


def test_rule_based_fact_extraction(temp_db):
    mem = MemoryStore(db_path=temp_db)
    mem._extract_deterministic_facts("amar priyo color holo blue")
    assert mem.get_fact("favorite_color") == "blue"
