# Technical Design: Voice-Enabled Email Manager Tool for Project Jini

**Date:** 2026-11-06  
**Status:** Approved for Implementation  
**Target:** Project Jini Desktop Assistant (`download/Jini-Assistant`)  
**Feature:** Voice-Dictated Email Sending, Inbox Reading, and Search via IMAP/SMTP  

---

## 1. Overview & Objective

The Email Manager Tool enables Jini to autonomously read, search, and send emails via voice commands in natural Bengali or English.

When summoned, the user can speak commands such as:
- *"আমার নতুন কোনো ইমেইল এসেছে কি? চেক করো।"* (Did any new emails arrive? Check.)
- *"প্রফেসর আহমেদের কোনো ইমেইল আছে?"* (Is there any email from Professor Ahmed?)
- *"রাকিবকে একটি ইমেইল পাঠাও যে কাল দুপুর ১২টায় প্রজেক্ট মিটিং হবে।"* (Send Rakib an email that the project meeting is tomorrow at 12 PM.)

Jini securely connects to the user's email account (Gmail, Outlook, Yahoo, or university webmail) over SSL/TLS, decodes multi-part MIME messages, generates concise Bengali digests, and securely drafts and sends emails guarded by Jini's verbal confirmation gate.

---

## 2. Architecture & Data Flow

```
                      +-----------------------------------+
                      |         User Voice / Hotkey       |
                      +-----------------+-----------------+
                                        |
                                        v
                      +-----------------+-----------------+
                      |     Jini Brain (Gemini 3.5 Flash) |
                      +-----------------+-----------------+
                                        |
               (Function Call: tool_read_unread_emails / tool_send_email)
                                        |
                                        v
+---------------------------------------+---------------------------------------+
|                         tools/email_tool.py                                   |
|                                                                               |
|  1. Configuration: Reads EMAIL_ADDRESS & EMAIL_APP_PASSWORD from .env         |
|  2. IMAP SSL (imap.gmail.com:993):                                            |
|     - imap.search(None, 'UNSEEN')                                             |
|     - email.message_from_bytes() -> Decode Subject, From, Date, Body preview |
|  3. SMTP SSL (smtp.gmail.com:465):                                            |
|     - Guarded by Verbal Confirmation Gate ("কাকে পাঠাব? হ্যাঁ বললে পাঠাব")    |
|     - MIMEMultipart + MIMEText message delivery                               |
+---------------------------------------+---------------------------------------+
                                        |
                          (Structured JSON Results)
                                        |
                                        v
                      +-----------------+-----------------+
                      | Gemini 3.5 Flash Bengali Persona  |
                      |   Speaks concise Bengali summary  |
                      +-----------------+-----------------+
                                        |
                                        v
                      +-----------------+-----------------+
                      | Jini Overlay + Edge-TTS Voice Out |
                      |    (talking.webm + audio playback)|
                      +-----------------------------------+
```

---

## 3. Detailed Component Specifications

### 3.1 Dependencies
Uses Python's built-in standard library modules:
* `imaplib` (IMAP4 over SSL)
* `smtplib` (SMTP over SSL)
* `email` (MIME parsing, multipart handling, header decoding)
* `ssl` (TLS/SSL context verification)

**Zero external package dependencies required.**

### 3.2 Configuration & Security Architecture
* **Environment Configuration (`.env`):**
  ```env
  EMAIL_ADDRESS=user@gmail.com
  EMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx
  EMAIL_IMAP_SERVER=imap.gmail.com
  EMAIL_SMTP_SERVER=smtp.gmail.com
  EMAIL_SMTP_PORT=465
  ```
* **Security & Privacy Rules:**
  - Credentials reside only in `.env` and are loaded via `os.environ`.
  - `.env` is strictly `.gitignore` protected.
  - Passwords are never logged, printed, or sent in LLM prompts.
  - Outgoing emails **must** pass through the spoken confirmation gate (`CONFIRMED_ACTIONS`) before `smtplib` transmits anything.

### 3.3 Module: `tools/email_tool.py`

#### Class `EmailManager`
* **`__init__()`**: Loads configuration from `os.environ` with sensible Gmail defaults.
* **`is_configured() -> bool`**: Returns `True` if both `EMAIL_ADDRESS` and `EMAIL_APP_PASSWORD` are present and non-empty.
* **`read_unread_emails(limit: int = 5, folder: str = "INBOX") -> list[dict]`**:
  * Connects to IMAP server over SSL with timeout.
  * Selects folder (default `"INBOX"`).
  * Executes search `(UNSEEN)`.
  * Fetches the latest `N` emails.
  * Decodes MIME headers (`Subject`, `From`, `Date`).
  * Extracts plain-text body snippet (stripping HTML tags if only HTML part is present).
  * Returns list of email summaries sorted newest first.
* **`search_emails(query: str, limit: int = 3) -> list[dict]`**:
  * Executes IMAP search using `(OR FROM "query" SUBJECT "query")` or general keyword search.
  * Returns structured matching emails.
* **`send_email(to_address: str, subject: str, body: str) -> dict`**:
  * Validates recipient email syntax.
  * Composes `MIMEMultipart` with `From`, `To`, `Subject`, and `MIMEText(body, 'plain', 'utf-8')`.
  * Connects to SMTP server over SSL, logs in, and sends message.
  * Returns `{"done": True, "to": to_address, "subject": subject}`.

#### Exposed Tools for Gemini 3.5 Flash
```python
def tool_read_unread_emails(limit: int = 5) -> dict:
    """Read recent unread emails from your inbox and get a summarized breakdown."""
    ...

def tool_search_emails(query: str, limit: int = 3) -> dict:
    """Search your inbox for emails matching a sender name, topic, or keyword."""
    ...

def tool_send_email(to_address: str, subject: str, body: str) -> dict:
    """Send an email to a recipient. Destructive/outward action: will be confirmed before sending."""
    ...
```

### 3.4 Setup Utility: `tools/setup_email.py`
A lightweight setup wizard:
1. Prompts the user for their email address and 16-character App Password.
2. Explains where to get a Google App Password (`https://myaccount.google.com/apppasswords`).
3. Appends/updates `EMAIL_ADDRESS` and `EMAIL_APP_PASSWORD` in `download/Jini-Assistant/.env`.
4. Runs a live IMAP connection test to verify login validity and reports immediate success or error.

### 3.5 Integration in `jini_assistant.py`
* Import tools from `tools.email_tool`.
* Add `tool_read_unread_emails`, `tool_search_emails`, and `tool_send_email` to `TOOL_FUNCTIONS`.
* Add `"send_email"` and `"tool_send_email"` to `CONFIRMED_ACTIONS` in `jini_assistant.py` so Jini automatically triggers the confirmation gate:
  > *"আকা, [to_address]-কে '[subject]' বিষয়ে ইমেইলটি পাঠাব কি? হ্যাঁ বললে পাঠিয়ে দেব।"*
* Update `SYSTEM_PROMPT` to guide natural Bengali responses for email reading and dictation.

---

## 4. Error Handling & Edge Cases

| Scenario | Behavior |
|---|---|
| Credentials missing in `.env` | Tool returns `{"configured": False, "why": "Email credentials not configured in .env. Run tools/setup_email.py"}`. Jini asks user to set up credentials. |
| Zero unread emails | Returns `{"count": 0}`. Jini reports: *"আকা, আপনার ইনবক্সে কোনো নতুন অপঠিত ইমেইল নেই।"* |
| Invalid recipient address | Validates regex; if invalid, returns error: *"ইমেইল ঠিকানাটি সঠিক নয় আকা, আবার বলুন।"* |
| IMAP/SMTP Connection Timeout | Gracefully caught in try/except; Jini states: *"দুঃখিত আকা, ইমেইল সার্ভারের সাথে সংযোগ করা যাচ্ছে না। একটু পর চেষ্টা করুন।"* |
| User declines confirmation | Jini speaks: *"ঠিক আছে আকা, বাতিল করে দিলাম।"* and does NOT call `send_email`. |

---

## 5. Verification Plan

1. **Unit Tests (`tests/test_email_tool.py`):**
   * Mock IMAP server response parsing (MIME header decoding, multipart body extraction).
   * Email address regex validation.
   * Send email confirmation gate test.
2. **Setup Script Verification:**
   * Run `tools/setup_email.py` test helper.
3. **Brain Routing & Subsystem Suite:**
   * Verify Gemini 3.5 Flash routes queries like *"আমার কোনো নতুন ইমেইল আছে?"* to `tool_read_unread_emails`.
   * Add Subsystem #10 to `test_all_subsystems.py` and confirm all 10 subsystems pass.
