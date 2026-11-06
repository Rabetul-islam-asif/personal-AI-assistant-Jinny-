import email
from email.message import EmailMessage
import pytest
from tools.email_tool import EmailManager

def test_validate_email_address():
    mgr = EmailManager()
    assert mgr.validate_email_address("user@example.com") is True
    assert mgr.validate_email_address("student.123@university.edu.bd") is True
    assert mgr.validate_email_address("invalid-email") is False
    assert mgr.validate_email_address("@missinguser.com") is False

def test_decode_mime_header():
    mgr = EmailManager()
    plain = mgr.decode_mime_header("Simple Subject")
    assert plain == "Simple Subject"
    encoded = mgr.decode_mime_header("=?utf-8?b?4KaG4KaV4Ka+?=")
    assert encoded == "আকা"

def test_extract_body_snippet_plain():
    mgr = EmailManager()
    msg = EmailMessage()
    msg.set_content("Hello Master, here is your project update.")
    snippet = mgr.extract_body_snippet(msg)
    assert "Hello Master" in snippet

def test_extract_body_snippet_html():
    mgr = EmailManager()
    msg = EmailMessage()
    msg.set_content("Plain fallback")
    msg.add_alternative("<p>This is <b>HTML</b> formatted text.</p>", subtype="html")
    snippet = mgr.extract_body_snippet(msg)
    assert "This is HTML formatted text" in snippet or "Plain fallback" in snippet
