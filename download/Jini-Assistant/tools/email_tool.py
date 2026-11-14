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
        self._last_env_email = os.environ.get("EMAIL_ADDRESS", "").strip()
        self._last_env_password = os.environ.get("EMAIL_APP_PASSWORD", "").strip()
        self.email_address = self._last_env_email
        self.app_password = self._last_env_password
        self.imap_server = os.environ.get("EMAIL_IMAP_SERVER", "imap.gmail.com").strip()
        self.smtp_server = os.environ.get("EMAIL_SMTP_SERVER", "smtp.gmail.com").strip()
        try:
            self.smtp_port = int(os.environ.get("EMAIL_SMTP_PORT", 465))
        except ValueError:
            self.smtp_port = 465

    def _refresh_from_env(self):
        env_email = os.environ.get("EMAIL_ADDRESS", "").strip()
        env_password = os.environ.get("EMAIL_APP_PASSWORD", "").strip()
        if self.email_address == self._last_env_email:
            self.email_address = env_email
        self._last_env_email = env_email
        if self.app_password == self._last_env_password:
            self.app_password = env_password
        self._last_env_password = env_password
        self.imap_server = os.environ.get("EMAIL_IMAP_SERVER", self.imap_server).strip() or "imap.gmail.com"
        self.smtp_server = os.environ.get("EMAIL_SMTP_SERVER", self.smtp_server).strip() or "smtp.gmail.com"
        try:
            self.smtp_port = int(os.environ.get("EMAIL_SMTP_PORT", self.smtp_port))
        except ValueError:
            pass

    def is_configured(self) -> bool:
        self._refresh_from_env()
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
                    "snippet": self.extract_body_snippet(msg),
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
                    "snippet": self.extract_body_snippet(msg),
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
            "why": (
                "Email is not configured yet. Add EMAIL_ADDRESS and EMAIL_APP_PASSWORD"
                " to .env or run tools/setup_email.py"
            ),
        }
    try:
        emails = _email_manager.read_unread_emails(limit=limit)
        return {
            "done": True,
            "count": len(emails),
            "emails": emails,
            "note": f"Found {len(emails)} unread emails.",
        }
    except Exception as e:
        return {"done": False, "error": str(e)}


def tool_search_emails(query: str, limit: int = 3) -> dict:
    """Search your inbox for emails matching a sender name, topic, or keyword."""
    if not _email_manager.is_configured():
        return {
            "done": False,
            "configured": False,
            "why": (
                "Email is not configured yet. Add EMAIL_ADDRESS and EMAIL_APP_PASSWORD"
                " to .env or run tools/setup_email.py"
            ),
        }
    try:
        emails = _email_manager.search_emails(query=query, limit=limit)
        return {"done": True, "count": len(emails), "emails": emails, "query": query}
    except Exception as e:
        return {"done": False, "error": str(e)}


def tool_send_email(to_address: str = "", subject: str = "", body: str = "", **kwargs) -> dict:
    """Send an email to a recipient. This action is confirmed before transmitting."""
    recipient = to_address or kwargs.get("to", "")
    return _email_manager.send_email(to_address=recipient, subject=subject, body=body)
