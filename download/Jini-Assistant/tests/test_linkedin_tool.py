import pytest
from unittest.mock import patch, MagicMock
from tools.linkedin_tool import (
    LinkedInManager,
    tool_draft_linkedin_post,
    tool_publish_linkedin_post,
    tool_get_linkedin_status,
)

def test_linkedin_is_configured():
    mgr = LinkedInManager(access_token="test_token", person_urn="urn:li:person:123")
    assert mgr.is_configured() is True
    mgr_empty = LinkedInManager(access_token="", person_urn="")
    assert mgr_empty.is_configured() is False

def test_draft_linkedin_post():
    res = tool_draft_linkedin_post(topic="AI Desktop Assistant in Python", tone="enthusiastic")
    assert res.get("done") is True
    assert "draft" in res
    assert len(res["draft"]) > 10
    assert "#" in res["draft"]

def test_publish_linkedin_post_unconfigured():
    with patch.object(LinkedInManager, "is_configured", return_value=False):
        res = tool_publish_linkedin_post(content="Test post")
        assert res.get("done") is False
        assert res.get("configured") is False

def test_publish_linkedin_post_success():
    mgr = LinkedInManager(access_token="valid_token", person_urn="urn:li:person:12345")
    mock_resp = MagicMock()
    mock_resp.status_code = 201
    mock_resp.headers = {"x-restli-id": "urn:li:share:987654321"}
    mock_resp.json.return_value = {}

    with patch("requests.post", return_value=mock_resp):
        res = mgr.publish_post("Excited to share my project!")
        assert res.get("done") is True
        assert res.get("post_urn") == "urn:li:share:987654321"

def test_get_profile_status():
    mgr = LinkedInManager(access_token="valid_token")
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "sub": "user_abc_123",
        "name": "Asif Rabetul",
        "email": "user@example.com",
    }
    with patch("requests.get", return_value=mock_resp):
        status = mgr.get_profile_status()
        assert status.get("connected") is True
        assert status.get("name") == "Asif Rabetul"
        assert status.get("urn") == "urn:li:person:user_abc_123"
