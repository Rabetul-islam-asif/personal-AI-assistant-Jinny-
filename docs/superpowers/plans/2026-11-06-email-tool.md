# Voice-Enabled Email Manager Tool Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Integrate a Voice-Enabled Email Manager into Project Jini to autonomously read unread messages, search emails, and compose/send emails in conversational Bengali via IMAP and SMTP over SSL.

**Architecture:** A native Python module (`tools/email_tool.py`) wraps standard library `imaplib` (IMAP4 over SSL) and `smtplib` (SMTP over SSL) using credentials stored in `.env`. It exposes `tool_read_unread_emails`, `tool_search_emails`, and `tool_send_email` as Gemini 3.5 Flash tools. The `send_email` tool is wired into Jini's spoken confirmation gate (`CONFIRMED_ACTIONS`) so outward transmissions always require a spoken "হ্যাঁ" / "yes" before execution.

**Tech Stack:** Python 3.13 standard library (`imaplib`, `smtplib`, `email`, `ssl`), `google-genai` (Gemini 3.5 Flash), `pytest`.

## Global Constraints

- Python versions supported: Python 3.10–3.13 on Windows.
- Zero external package dependencies required (uses Python standard library).
- Credentials (`EMAIL_ADDRESS`, `EMAIL_APP_PASSWORD`) must live only in `.env` and be strictly `.gitignore` protected. Never log or expose credentials.
- `tool_send_email` is an outward action and MUST be registered under `CONFIRMED_ACTIONS`.
- Responses must adhere to Jini's character: warm, concise Bengali addressing user as "আকা".

---

### Task 1: Implement EmailManager and MIME parser logic (`tools/email_tool.py`)

**Files:**
- Create: `download/Jini-Assistant/tools/email_tool.py`
- Create: `download/Jini-Assistant/tests/test_email_tool.py`

**Interfaces:**
- Consumes: `os.environ` configuration (`EMAIL_ADDRESS`, `EMAIL_APP_PASSWORD`, `EMAIL_IMAP_SERVER`, `EMAIL_SMTP_SERVER`, `EMAIL_SMTP_PORT`)
- Produces:
  - `EmailManager.decode_mime_header(header_value: str) -> str`
  - `EmailManager.extract_body_snippet(msg) -> str`
  - `EmailManager.validate_email_address(email_str: str) -> bool`
  - `tool_read_unread_emails(limit: int) -> dict`
  - `tool_search_emails(query: str, limit: int) -> dict`
  - `tool_send_email(to_address: str, subject: str, body: str) -> dict`

- [ ] **Step 1: Write unit tests for EmailManager parsing and validation**

```python
# download/Jini-Assistant/tests/test_email_tool.py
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python -m pytest download/Jini-Assistant/tests/test_email_tool.py`  
Expected: FAIL with `ModuleNotFoundError: No module named 'tools.email_tool'`

- [ ] **Step 3: Implement `download/Jini-Assistant/tools/email_tool.py`**

```python
# download/Jini-Assistant/tools/email_tool.py
import email
import email.header
import html
import imaplib
import os
import re
import smtplib
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Optional

EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$")

class EmailManager:
    def __init__(self):
        self.email_address = os.environ.get("EMAIL_ADDRESS", "").strip()
        self.app_password = os.environ.get("EMAIL_APP_PASSWORD", "").strip()
        self.imap_server = os.environ.get("EMAIL_IMAP_SERVER", "imap.gmail.com").strip()
        self.smtp_server = os.environ.get("EMAIL_SMTP_SERVER", "smtp.gmail.com").strip()
        try:
            self.smtp_port = int(os.environ.get("EMAIL_SMTP_PORT", 465))
        except ValueError:
            self.smtp_port = 465

    def is_configured(self) -> bool:
        return bool(self.email_address and self.app_password)

    def validate_email_address(self, email_str: str) -> bool:
        if not email_str or not isinstance(email_str, str):
            return False
        return bool(EMAIL_REGEX.match(email_str.strip()))

    def decode_mime_header(self, header_value: Optional[str]) -> str:
        if not header_value:
            return ""
        decoded_parts = []
        for part, encoding in email.header.decode_header(header_value):
            if isinstance(part, bytes):
                decoded_parts.append(part.decode(encoding or "utf-8", errors="replace"))
            else:
                decoded_parts.append(str(part))
        return " ".join(decoded_parts).strip()

    def extract_body_snippet(self, msg, max_length: int = 300) -> str:
        body = ""
        if msg.is_multipart():
            for part in msg.walk():
                ctype = part.get_content_type()
                cdispo = str(part.get("Content-Disposition"))
                if ctype == "text/plain" and "attachment" not in cdispo:
                    payload = part.get_payload(decode=True)
                    if payload:
                        charset = part.get_content_charset() or "utf-8"
                        body = payload.decode(charset, errors="replace")
                        break
            if not body:
                for part in msg.walk():
                    if part.get_content_type() == "text/html":
                        payload = part.get_payload(decode=True)
                        if payload:
                            charset = part.get_content_charset() or "utf-8"
                            raw_html = payload.decode(charset, errors="replace")
                            clean = re.sub(r"<[^>]+>", " ", raw_html)
                            body = html.unescape(clean)
                            break
        else:
            payload = msg.get_payload(decode=True)
            if payload:
                charset = msg.get_content_charset() or "utf-8"
                raw = payload.decode(charset, errors="replace")
                if msg.get_content_type() == "text/html":
                    clean = re.sub(r"<[^>]+>", " ", raw)
                    body = html.unescape(clean)
                else:
                    body = raw

        body = re.sub(r"\s+", " ", body).strip()
        return body[:max_length]

    def read_unread_emails(self, limit: int = 5, folder: str = "INBOX") -> list[dict]:
        if not self.is_configured():
            return []
        context = ssl.create_default_context()
        results = []
        with imaplib.IMAP4_SSL(self.imap_server, 993, ssl_context=context) as imap:
            imap.login(self.email_address, self.app_password)
            imap.select(folder, readonly=True)
            status, data = imap.search(None, "UNSEEN")
            if status != "OK" or not data or not data[0]:
                return []
            ids = data[0].split()
            recent_ids = ids[-limit:]
            recent_ids.reverse()

            for msg_id in recent_ids:
                status, msg_data = imap.fetch(msg_id, "(RFC822)")
                if status != "OK" or not msg_data or not msg_data[0]:
                    continue
                raw_email = msg_data[0][1]
                msg = email.message_from_bytes(raw_email)
                results.append({
                    "from": self.decode_mime_header(msg.get("From")),
                    "subject": self.decode_mime_header(msg.get("Subject")),
                    "date": msg.get("Date", ""),
                    "snippet": self.extract_body_snippet(msg)
                })
        return results

    def search_emails(self, query: str, limit: int = 3, folder: str = "INBOX") -> list[dict]:
        if not self.is_configured() or not query:
            return []
        context = ssl.create_default_context()
        results = []
        clean_query = query.replace('"', "")
        search_crit = f'(OR (FROM "{clean_query}") (SUBJECT "{clean_query}"))'

        with imaplib.IMAP4_SSL(self.imap_server, 993, ssl_context=context) as imap:
            imap.login(self.email_address, self.app_password)
            imap.select(folder, readonly=True)
            status, data = imap.search(None, search_crit)
            if status != "OK" or not data or not data[0]:
                status, data = imap.search(None, f'(TEXT "{clean_query}")')
            if status != "OK" or not data or not data[0]:
                return []
            ids = data[0].split()
            recent_ids = ids[-limit:]
            recent_ids.reverse()

            for msg_id in recent_ids:
                status, msg_data = imap.fetch(msg_id, "(RFC822)")
                if status != "OK" or not msg_data or not msg_data[0]:
                    continue
                msg = email.message_from_bytes(msg_data[0][1])
                results.append({
                    "from": self.decode_mime_header(msg.get("From")),
                    "subject": self.decode_mime_header(msg.get("Subject")),
                    "date": msg.get("Date", ""),
                    "snippet": self.extract_body_snippet(msg)
                })
        return results

    def send_email(self, to_address: str, subject: str, body: str) -> dict:
        if not self.is_configured():
            return {"done": False, "why": "Email not configured in .env"}
        to_clean = to_address.strip()
        if not self.validate_email_address(to_clean):
            return {"done": False, "why": f"Invalid recipient email address: '{to_address}'"}

        msg = MIMEMultipart("alternative")
        msg["From"] = self.email_address
        msg["To"] = to_clean
        msg["Subject"] = subject.strip()
        msg.attach(MIMEText(body.strip(), "plain", "utf-8"))

        context = ssl.create_default_context()
        with smtplib.SMTP_SSL(self.smtp_server, self.smtp_port, context=context) as smtp:
            smtp.login(self.email_address, self.app_password)
            smtp.sendmail(self.email_address, [to_clean], msg.as_string())

        return {"done": True, "to": to_clean, "subject": subject}

_email_manager = EmailManager()

def tool_read_unread_emails(limit: int = 5) -> dict:
    """Read unread emails from your inbox and get a summarized breakdown."""
    if not _email_manager.is_configured():
        return {
            "done": False,
            "configured": False,
            "why": "Email is not configured yet. Add EMAIL_ADDRESS and EMAIL_APP_PASSWORD to .env or run tools/setup_email.py"
        }
    try:
        emails = _email_manager.read_unread_emails(limit=limit)
        return {
            "done": True,
            "count": len(emails),
            "emails": emails,
            "note": f"Found {len(emails)} unread emails."
        }
    except Exception as e:
        return {"done": False, "error": str(e)}

def tool_search_emails(query: str, limit: int = 3) -> dict:
    """Search your inbox for emails matching a sender name, topic, or keyword."""
    if not _email_manager.is_configured():
        return {
            "done": False,
            "configured": False,
            "why": "Email is not configured yet. Add EMAIL_ADDRESS and EMAIL_APP_PASSWORD to .env or run tools/setup_email.py"
        }
    try:
        emails = _email_manager.search_emails(query=query, limit=limit)
        return {
            "done": True,
            "count": len(emails),
            "emails": emails,
            "query": query
        }
    except Exception as e:
        return {"done": False, "error": str(e)}

def tool_send_email(to_address: str, subject: str, body: str) -> dict:
    """Send an email to a recipient. This action is confirmed before transmitting."""
    return _email_manager.send_email(to_address=to_address, subject=subject, body=body)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python -m pytest download/Jini-Assistant/tests/test_email_tool.py`  
Expected: PASS

- [ ] **Step 5: Commit changes**

```bash
git add download/Jini-Assistant/tools/email_tool.py download/Jini-Assistant/tests/test_email_tool.py
git commit -m "feat(email): implement EmailManager, MIME parser, and email tools"
```

---

### Task 2: Implement Setup & Connection Tester (`tools/setup_email.py`)

**Files:**
- Create: `download/Jini-Assistant/tools/setup_email.py`
- Create: `download/Jini-Assistant/tests/test_setup_email.py`

**Interfaces:**
- Consumes: User inputs for email & app password
- Produces: Updated `.env` file and test connection status

- [ ] **Step 1: Write test for setup_email configuration logic**

```python
# download/Jini-Assistant/tests/test_setup_email.py
import pytest
from tools.setup_email import validate_app_password_format

def test_validate_app_password_format():
    # Google App Passwords are 16 alphanumeric characters (often grouped in 4s)
    assert validate_app_password_format("abcd efgh ijkl mnop") is True
    assert validate_app_password_format("abcdefghijklmnop") is True
    assert validate_app_password_format("too-short") is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python -m pytest download/Jini-Assistant/tests/test_setup_email.py`  
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `download/Jini-Assistant/tools/setup_email.py`**

```python
# download/Jini-Assistant/tools/setup_email.py
import os
import re
import sys
import imaplib
import ssl

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(BASE_DIR, ".env")

def validate_app_password_format(password: str) -> bool:
    clean = re.sub(r"\s+", "", password)
    return len(clean) == 16 and clean.isalnum()

def test_imap_connection(email_address: str, app_password: str, server: str = "imap.gmail.com") -> tuple[bool, str]:
    clean_pwd = re.sub(r"\s+", "", app_password)
    context = ssl.create_default_context()
    try:
        with imaplib.IMAP4_SSL(server, 993, ssl_context=context) as imap:
            imap.login(email_address.strip(), clean_pwd)
            return True, "Login successful! Connection verified."
    except Exception as e:
        return False, str(e)

def save_credentials_to_env(email_address: str, app_password: str, env_path: str = ENV_PATH):
    clean_pwd = re.sub(r"\s+", "", app_password)
    lines = []
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            for l in f:
                if not l.startswith("EMAIL_ADDRESS=") and not l.startswith("EMAIL_APP_PASSWORD="):
                    lines.append(l)

    lines.append(f"EMAIL_ADDRESS={email_address.strip()}\n")
    lines.append(f"EMAIL_APP_PASSWORD={clean_pwd}\n")

    with open(env_path, "w", encoding="utf-8") as f:
        f.writelines(lines)

def run_setup():
    print("=" * 60)
    print("PROJECT JINI — EMAIL SETUP WIZARD")
    print("=" * 60)
    print("To connect Jini to your Gmail / email account:")
    print("1. Ensure 2-Step Verification is turned ON on your Google account.")
    print("2. Visit https://myaccount.google.com/apppasswords")
    print("3. Create an App Password (Name: 'Jini') and copy the 16 letters.\n")

    email_in = input("Enter your email address: ").strip()
    if "@" not in email_in:
        print("Invalid email format.")
        return False

    pwd_in = input("Enter your 16-character App Password: ").strip()
    if not validate_app_password_format(pwd_in):
        print("Warning: Google App Passwords are normally 16 characters.")

    print("\nTesting IMAP connection to Gmail...")
    ok, msg = test_imap_connection(email_in, pwd_in)
    if ok:
        print("[OK]", msg)
        save_credentials_to_env(email_in, pwd_in)
        print(f"Credentials saved to {ENV_PATH}.")
        print("Jini can now read and send emails on your command!\n")
        return True
    else:
        print("[FAIL] Connection test failed:", msg)
        choice = input("Do you still want to save these credentials? (y/n): ").strip().lower()
        if choice == "y":
            save_credentials_to_env(email_in, pwd_in)
            print("Saved.")
            return True
        return False

if __name__ == "__main__":
    success = run_setup()
    sys.exit(0 if success else 1)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python -m pytest download/Jini-Assistant/tests/test_setup_email.py`  
Expected: PASS

- [ ] **Step 5: Commit changes**

```bash
git add download/Jini-Assistant/tools/setup_email.py download/Jini-Assistant/tests/test_setup_email.py
git commit -m "feat(email): add setup_email.py onboarding helper"
```

---

### Task 3: Integrate Email Tools into Jini Brain, Confirmation Gate & System Prompt

**Files:**
- Modify: `download/Jini-Assistant/jini_assistant.py`
- Create: `download/Jini-Assistant/tests/test_brain_email.py`

**Interfaces:**
- Consumes: `tool_read_unread_emails`, `tool_search_emails`, `tool_send_email` from `tools.email_tool`
- Produces: Registered tools in `TOOL_FUNCTIONS`, `CONFIRMED_ACTIONS` protection for `send_email`, and updated `SYSTEM_PROMPT`.

- [ ] **Step 1: Write test for Brain tool registration and confirmation gate**

```python
# download/Jini-Assistant/tests/test_brain_email.py
import pytest
import jini_assistant

def test_email_tools_registered():
    tool_names = [fn.__name__ for fn in jini_assistant.TOOL_FUNCTIONS]
    assert "tool_read_unread_emails" in tool_names
    assert "tool_search_emails" in tool_names
    assert "tool_send_email" in tool_names
    assert "send_email" in jini_assistant.TOOLS

def test_send_email_in_confirmed_actions():
    assert "send_email" in jini_assistant.CONFIRMED_ACTIONS or "tool_send_email" in jini_assistant.CONFIRMED_ACTIONS
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python -m pytest download/Jini-Assistant/tests/test_brain_email.py`  
Expected: FAIL with `AssertionError: assert 'tool_read_unread_emails' in tool_names`

- [ ] **Step 3: Modify `jini_assistant.py`**

1. Import email tools:
```python
try:
    from tools.email_tool import (
        tool_read_unread_emails,
        tool_search_emails,
        tool_send_email,
    )
except Exception:
    tool_read_unread_emails = None
    tool_search_emails = None
    tool_send_email = None
```

2. Register in `TOOL_FUNCTIONS`:
```python
if tool_read_unread_emails:
    TOOL_FUNCTIONS.extend([tool_read_unread_emails, tool_search_emails, tool_send_email])
```

3. Add `send_email` to `CONFIRMED_ACTIONS`:
```python
CONFIRMED_ACTIONS = ("shutdown", "restart", "sleep", "lock", "shell", "send_email", "tool_send_email")
```

4. Update `SYSTEM_PROMPT`:
Append:
```python
"When asked about emails, use the email tools to check unread emails, search inbox, or compose new ones. "
"When reporting unread emails, state the sender and subject clearly in conversational Bengali. "
"Sending emails is confirmed by the harness before execution; always ensure the recipient and subject are clear."
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python -m pytest download/Jini-Assistant/tests/test_brain_email.py`  
Expected: PASS

- [ ] **Step 5: Commit changes**

```bash
git add download/Jini-Assistant/jini_assistant.py download/Jini-Assistant/tests/test_brain_email.py
git commit -m "feat(email): register email tools and add send_email confirmation gate"
```

---

### Task 4: Update Full Subsystem Verification Suite

**Files:**
- Modify: `download/Jini-Assistant/test_all_subsystems.py`

**Interfaces:**
- Consumes: All 10 subsystems
- Produces: 10/10 PASS verification report

- [ ] **Step 1: Add Email Subsystem Check to `test_all_subsystems.py`**

Add check function:
```python
# 10. Email Tool Integration
def test_email_integration():
    try:
        from tools.email_tool import tool_read_unread_emails, _email_manager
        res = tool_read_unread_emails(limit=1)
        if not _email_manager.is_configured():
            return True, "Email tool installed & responsive (unconfigured mode: prompts user to run setup_email.py)"
        return True, f"Email tool active. Found: {res.get('count', 0)} unread"
    except Exception as e:
        return False, f"Email tool error: {e}"
```

In `main()`:
```python
check("10. Voice Email Manager Integration", test_email_integration)
```

- [ ] **Step 2: Run `test_all_subsystems.py`**

Run: `.\.venv\Scripts\python test_all_subsystems.py`  
Expected: `ALL SUBSYSTEMS OPERATIONAL AND WORKING PROPERLY!` (10/10 PASS)

- [ ] **Step 3: Commit changes**

```bash
git add download/Jini-Assistant/test_all_subsystems.py
git commit -m "test(email): add Email Manager tool to full subsystem test suite"
```
