import os
import pytest
from tools.setup_classroom import check_credentials_file

def test_missing_credentials_file_returns_false():
    ok, msg = check_credentials_file("non_existent_file.json")
    assert ok is False
    assert "not found" in msg.lower()
