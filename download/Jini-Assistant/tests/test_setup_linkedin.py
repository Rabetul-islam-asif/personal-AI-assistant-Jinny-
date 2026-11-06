import os
import pytest
from unittest.mock import patch, MagicMock
from tools.setup_linkedin import setup_linkedin_credentials

def test_setup_linkedin_credentials_success(tmp_path):
    env_file = tmp_path / ".env"
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "sub": "mock_member_777",
        "name": "Asif Rabetul",
        "email": "asif@example.com",
    }
    with patch("requests.get", return_value=mock_resp):
        ok = setup_linkedin_credentials(token="valid_mock_token", env_path=str(env_file))
        assert ok is True
        content = env_file.read_text(encoding="utf-8")
        assert "LINKEDIN_ACCESS_TOKEN=valid_mock_token" in content
        assert "LINKEDIN_PERSON_URN=urn:li:person:mock_member_777" in content

def test_setup_linkedin_credentials_invalid_token(tmp_path):
    env_file = tmp_path / ".env"
    mock_resp = MagicMock()
    mock_resp.status_code = 401
    mock_resp.text = "Unauthorized"
    with patch("requests.get", return_value=mock_resp):
        ok = setup_linkedin_credentials(token="expired_token", env_path=str(env_file))
        assert ok is False
        assert not env_file.exists()
