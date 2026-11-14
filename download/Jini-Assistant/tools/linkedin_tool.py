"""LinkedIn Creator & Publisher tool for Project Jini.
Provides capabilities to draft engaging professional updates and publish directly
to the user's LinkedIn feed via LinkedIn's REST API.
"""
from __future__ import annotations

import os

import requests

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_env_fallback():
    for env_file in [
        os.path.join(BASE_DIR, ".env"),
        os.path.join(os.path.dirname(BASE_DIR), ".env"),
    ]:
        if os.path.exists(env_file):
            try:
                with open(env_file, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith("#") and "=" in line:
                            k, v = line.split("=", 1)
                            k = k.strip()
                            v = v.strip().strip('"').strip("'")
                            if k not in os.environ:
                                os.environ[k] = v
            except Exception:
                pass

_load_env_fallback()


class LinkedInManager:
    """Manages LinkedIn REST API authentication, profile retrieval, and post publishing."""

    POSTS_URL = "https://api.linkedin.com/rest/posts"
    USERINFO_URL = "https://api.linkedin.com/v2/userinfo"

    def __init__(
        self,
        access_token: str | None = None,
        person_urn: str | None = None,
        api_version: str | None = None,
    ):
        self._use_env_token = access_token is None
        self._use_env_urn = person_urn is None
        self._use_env_version = api_version is None
        self.access_token = (
            access_token if access_token is not None else os.environ.get("LINKEDIN_ACCESS_TOKEN", "")
        ).strip()
        self.person_urn = (
            person_urn if person_urn is not None else os.environ.get("LINKEDIN_PERSON_URN", "")
        ).strip()
        self.api_version = (
            api_version if api_version is not None else os.environ.get("LINKEDIN_API_VERSION", "202601")
        ).strip()

    def _refresh_from_env(self):
        if self._use_env_token:
            self.access_token = os.environ.get("LINKEDIN_ACCESS_TOKEN", "").strip()
        if self._use_env_urn:
            self.person_urn = os.environ.get("LINKEDIN_PERSON_URN", "").strip()
        if self._use_env_version:
            self.api_version = os.environ.get("LINKEDIN_API_VERSION", "202601").strip()

    def is_configured(self) -> bool:
        """Returns True if an access token is provided."""
        self._refresh_from_env()
        return bool(self.access_token)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
            "X-Restli-Protocol-Version": "2.0.0",
            "Linkedin-Version": self.api_version,
        }

    def get_profile_status(self) -> dict:
        """Fetch the authenticated user's profile info and URN from LinkedIn OpenID."""
        if not self.is_configured():
            return {
                "connected": False,
                "configured": False,
                "why": "LinkedIn access token is missing. Run tools/setup_linkedin.py to configure.",
            }
        try:
            resp = requests.get(
                self.USERINFO_URL,
                headers={"Authorization": f"Bearer {self.access_token}"},
                timeout=10,
            )
            if resp.status_code == 200:
                data = resp.json()
                sub = data.get("sub", "")
                urn = f"urn:li:person:{sub}" if sub else ""
                if urn and not self.person_urn:
                    self.person_urn = urn
                return {
                    "connected": True,
                    "configured": True,
                    "name": data.get("name", ""),
                    "sub": sub,
                    "urn": urn,
                    "email": data.get("email", ""),
                }
            if resp.status_code == 401:
                return {
                    "connected": False,
                    "expired": True,
                    "why": "LinkedIn access token has expired or is invalid. Please generate a new token.",
                }
            return {
                "connected": False,
                "status_code": resp.status_code,
                "error": resp.text,
                "why": f"LinkedIn returned HTTP {resp.status_code}",
            }
        except Exception as e:
            return {"connected": False, "error": str(e), "why": f"Network error: {e}"}

    def resolve_author_urn(self) -> str | None:
        """Returns the member URN, querying /v2/userinfo if not pre-configured."""
        if self.person_urn:
            return self.person_urn
        status = self.get_profile_status()
        if status.get("connected") and status.get("urn"):
            self.person_urn = status["urn"]
            return self.person_urn
        return None

    def publish_post(self, commentary: str, visibility: str = "PUBLIC") -> dict:
        """Publish a text update to the LinkedIn feed using the REST API."""
        if not self.is_configured():
            return {
                "done": False,
                "configured": False,
                "why": "LinkedIn access token is missing in .env. Run tools/setup_linkedin.py to connect.",
            }

        author = self.resolve_author_urn()
        if not author:
            return {
                "done": False,
                "why": "Could not determine LinkedIn author URN. Check your token permissions (openid, profile).",
            }

        payload = {
            "author": author,
            "commentary": commentary,
            "visibility": visibility.upper() if visibility else "PUBLIC",
            "distribution": {
                "feedDistribution": "MAIN_FEED",
                "targetEntities": [],
                "thirdPartyDistributionChannels": [],
            },
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
        }

        try:
            resp = requests.post(
                self.POSTS_URL,
                headers=self._headers(),
                json=payload,
                timeout=15,
            )
            if resp.status_code == 201:
                post_urn = resp.headers.get("x-restli-id", "")
                return {
                    "done": True,
                    "status": "published",
                    "post_urn": post_urn,
                    "note": "Post successfully published to your LinkedIn feed.",
                }
            if resp.status_code == 401:
                return {
                    "done": False,
                    "expired": True,
                    "why": "LinkedIn access token expired. Please refresh the token.",
                }
            if resp.status_code == 403:
                return {
                    "done": False,
                    "why": "Permission denied. Ensure the 'w_member_social' scope is granted.",
                }
            return {
                "done": False,
                "status_code": resp.status_code,
                "error": resp.text,
                "why": f"LinkedIn returned HTTP {resp.status_code}: {resp.text[:150]}",
            }
        except Exception as e:
            return {"done": False, "error": str(e), "why": f"Network exception: {e}"}


_linkedin_manager = LinkedInManager()


def tool_draft_linkedin_post(
    topic: str,
    tone: str = "professional",
    language: str = "english",
) -> dict:
    """Draft an engaging, formatted LinkedIn post with hook, clear body, and industry hashtags."""
    if not topic:
        return {"done": False, "why": "Topic cannot be empty."}

    # Attempt to draft with Gemini if configured in the environment
    gemini_key = os.environ.get("GEMINI_API_KEY", "")
    if gemini_key:
        try:
            from google import genai
            client = genai.Client(api_key=gemini_key)
            prompt = (
                f"Write an engaging, viral-quality LinkedIn post about: '{topic}'.\n"
                f"Tone: {tone}.\n"
                f"Language: {language}.\n"
                f"Guidelines:\n"
                "- Engaging 1-line hook at the start.\n"
                "- Short paragraphs with 1-2 blank lines for high readability.\n"
                "- 3 to 5 targeted hashtags at the bottom.\n"
                "- No markdown bolding on emojis, clean layout."
            )
            resp = client.models.generate_content(
                model=os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite"),
                contents=[prompt],
            )
            draft = resp.text.strip()
            return {
                "done": True,
                "topic": topic,
                "tone": tone,
                "language": language,
                "draft": draft,
            }
        except Exception:
            pass

    # High quality structured fallback template
    tags = [f"#{w.capitalize()}" for w in topic.split() if len(w) > 3][:3]
    default_tags = " ".join(tags) or "#Innovation #Tech #ProfessionalGrowth"
    draft = (
        f"Excited to share some thoughts on {topic}!\n\n"
        f"Continuous learning and practical execution are key to driving impact.\n\n"
        f"What are your perspectives on this?\n\n"
        f"{default_tags}"
    )
    return {
        "done": True,
        "topic": topic,
        "tone": tone,
        "language": language,
        "draft": draft,
    }


def tool_publish_linkedin_post(
    content: str = "",
    visibility: str = "PUBLIC",
    **kwargs,
) -> dict:
    """Publish a post to LinkedIn. This outward action requires user confirmation before execution."""
    commentary = content or kwargs.get("commentary", "") or kwargs.get("post", "")
    if not commentary:
        return {"done": False, "why": "Post content is empty."}
    return _linkedin_manager.publish_post(commentary=commentary, visibility=visibility)


def tool_get_linkedin_status() -> dict:
    """Check LinkedIn connection status, profile info, and token health."""
    return _linkedin_manager.get_profile_status()
