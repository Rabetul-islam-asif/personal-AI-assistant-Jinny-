import os
import json
import pytest
from tools.setup_messenger import setup_messenger_feed


def test_setup_messenger_feed(tmp_path):
    env_file = tmp_path / ".env"
    feed_file = tmp_path / "messenger_feed.json"

    ok = setup_messenger_feed(
        group_name="CSE 2026 Cohort",
        feed_path=str(feed_file),
        generate_sample=True,
        env_path=str(env_file),
    )
    assert ok is True

    # Verify .env
    env_content = env_file.read_text(encoding="utf-8")
    assert "MESSENGER_GROUP_NAME=CSE 2026 Cohort" in env_content
    assert f"MESSENGER_FEED_PATH={str(feed_file)}" in env_content

    # Verify sample feed file was created
    assert feed_file.exists()
    feed_data = json.loads(feed_file.read_text(encoding="utf-8"))
    assert isinstance(feed_data, list)
    assert len(feed_data) >= 3
    # Verify notice exists
    assert any("Exam" in m.get("text", "") or "Class" in m.get("text", "") or "ক্লাস" in m.get("text", "") for m in feed_data)
