"""Setup & Verification Wizard for LinkedIn Creator Tool in Project Jini.
Assists the user in verifying and storing their LinkedIn Access Token and Author URN.
"""
from __future__ import annotations

import os
import sys

import requests

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(BASE_DIR, ".env")


def verify_linkedin_token(token: str) -> dict:
    """Validate token against LinkedIn /v2/userinfo endpoint."""
    url = "https://api.linkedin.com/v2/userinfo"
    headers = {"Authorization": f"Bearer {token.strip()}"}
    try:
        resp = requests.get(url, headers=headers, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            return {"valid": True, "data": data}
        return {"valid": False, "status_code": resp.status_code, "error": resp.text}
    except Exception as e:
        return {"valid": False, "error": str(e)}


def update_env_file(key: str, value: str, path: str = ENV_PATH) -> None:
    """Set or update key-value pair in .env file."""
    lines = []
    found = False
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            lines = f.readlines()

    new_lines = []
    for line in lines:
        if line.strip().startswith(f"{key}="):
            new_lines.append(f"{key}={value}\n")
            found = True
        else:
            new_lines.append(line)

    if not found:
        if new_lines and not new_lines[-1].endswith("\n"):
            new_lines.append("\n")
        new_lines.append(f"{key}={value}\n")

    with open(path, "w", encoding="utf-8") as f:
        f.writelines(new_lines)


def setup_linkedin_credentials(token: str, env_path: str = ENV_PATH) -> bool:
    """Verify and persist LinkedIn credentials to .env."""
    token = token.strip()
    if not token:
        print("[FAIL] Token cannot be empty.")
        return False

    print("Verifying token with LinkedIn OpenID (/v2/userinfo)...")
    res = verify_linkedin_token(token)
    if not res.get("valid"):
        print(f"[FAIL] Token verification failed: {res.get('status_code', '')} {res.get('error', '')}")
        return False

    data = res.get("data", {})
    sub = data.get("sub", "")
    name = data.get("name", "LinkedIn Member")
    urn = f"urn:li:person:{sub}"

    print(f"[OK] Successfully verified! Connected identity: {name} (URN: {urn})")
    update_env_file("LINKEDIN_ACCESS_TOKEN", token, path=env_path)
    update_env_file("LINKEDIN_PERSON_URN", urn, path=env_path)
    print(f"[OK] Successfully saved LINKEDIN_ACCESS_TOKEN and LINKEDIN_PERSON_URN to {env_path}")
    return True


def main() -> int:
    print("=" * 64)
    print("PROJECT JINI - LINKEDIN TOOL ONBOARDING WIZARD")
    print("=" * 64)
    print("To connect LinkedIn, you need a Personal Access Token with scopes:")
    print(" - 'w_member_social' (to post updates)")
    print(" - 'openid', 'profile' (to verify identity)")
    print("You can generate a token from your LinkedIn Developer Portal app.")
    print("-" * 64)

    token = os.environ.get("LINKEDIN_ACCESS_TOKEN", "").strip()
    if not token:
        token = input("Enter your LinkedIn Access Token: ").strip()

    if not token:
        print("No token provided. Setup aborted.")
        return 1

    ok = setup_linkedin_credentials(token)
    if ok:
        print("\nLinkedIn integration is fully configured! Jini can now draft and publish posts for you.")
        return 0
    else:
        print("\nSetup failed. Please verify your token and scopes, then try again.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
