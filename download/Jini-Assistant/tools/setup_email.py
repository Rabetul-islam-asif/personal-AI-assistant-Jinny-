import imaplib
import os
import re
import ssl
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(BASE_DIR, ".env")


def validate_app_password_format(password: str) -> bool:
    clean = re.sub(r"\s+", "", password)
    return len(clean) == 16 and clean.isalnum()


def test_imap_connection(
    email_address: str, app_password: str, server: str = "imap.gmail.com"
) -> tuple[bool, str]:
    clean_pwd = re.sub(r"\s+", "", app_password)
    context = ssl.create_default_context()
    try:
        with imaplib.IMAP4_SSL(server, 993, ssl_context=context) as imap:
            imap.login(email_address.strip(), clean_pwd)
            return True, "Login successful! Connection verified."
    except Exception as e:
        return False, str(e)


def save_credentials_to_env(
    email_address: str, app_password: str, env_path: str = ENV_PATH
):
    clean_pwd = re.sub(r"\s+", "", app_password)
    lines = []
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                if not line.startswith("EMAIL_ADDRESS=") and not line.startswith(
                    "EMAIL_APP_PASSWORD="
                ):
                    lines.append(line)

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
        choice = (
            input("Do you still want to save these credentials? (y/n): ")
            .strip()
            .lower()
        )
        if choice == "y":
            save_credentials_to_env(email_in, pwd_in)
            print("Saved.")
            return True
        return False


if __name__ == "__main__":
    success = run_setup()
    sys.exit(0 if success else 1)
