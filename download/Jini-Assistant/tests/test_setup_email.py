import pytest
from tools.setup_email import validate_app_password_format

def test_validate_app_password_format():
    # Google App Passwords are 16 alphanumeric characters (often grouped in 4s)
    assert validate_app_password_format("abcd efgh ijkl mnop") is True
    assert validate_app_password_format("abcdefghijklmnop") is True
    assert validate_app_password_format("too-short") is False
    assert validate_app_password_format("invalid!special#char") is False
