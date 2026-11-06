import pytest
import jini_assistant


def test_system_prompt_genie_persona():
    prompt = jini_assistant.SYSTEM_PROMPT
    assert "Aladdin's magic lamp" in prompt or "আলাদিনের চেরাগের জ্বীন" in prompt
    assert "আকা" in prompt
    assert "NEVER talk like a corporate bot" in prompt or "corporate" in prompt
    assert "Stamford University Bangladesh" in prompt
    assert "Batch 83B" in prompt


def test_character_lines_in_l():
    lines = jini_assistant.L
    assert "আকা" in lines["greeting"]
    assert "চেরাগ" in lines["greeting"] or "জ্বীন" in lines["greeting"]
    assert "আকা" in lines["farewell"]
    assert "আকা" in lines["confirm"]
    assert "আকা" in lines["cancelled"]
    assert len(jini_assistant.PREWARM) == len(lines)
