import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CREDENTIALS_PATH = os.path.join(BASE_DIR, "credentials_classroom.json")
TOKEN_PATH = os.path.join(BASE_DIR, "token_classroom.json")
SCOPES = [
    "https://www.googleapis.com/auth/classroom.courses.readonly",
    "https://www.googleapis.com/auth/classroom.announcements.readonly",
    "https://www.googleapis.com/auth/classroom.coursework.students.readonly",
]


def check_credentials_file(path=CREDENTIALS_PATH):
    if not os.path.exists(path):
        return False, f"Credentials file not found at: {path}"
    return True, "Credentials file found."


def run_setup(creds_path=CREDENTIALS_PATH, token_path=TOKEN_PATH):
    ok, msg = check_credentials_file(creds_path)
    if not ok:
        print("\n" + "=" * 60)
        print("GOOGLE CLASSROOM SETUP — INSTRUCTIONS")
        print("=" * 60)
        print("To connect Jini to your Google Classroom:")
        print("1. Go to Google Cloud Console: https://console.cloud.google.com/")
        print("2. Create a project and enable 'Google Classroom API'.")
        print("3. Under 'Credentials', click 'Create Credentials' -> 'OAuth Client ID'.")
        print("4. Select Application Type: 'Desktop App'.")
        print("5. Download the JSON file and save it as:")
        print(f"   {creds_path}")
        print("6. Run this setup script again: python tools/setup_classroom.py")
        print("=" * 60 + "\n")
        return False

    from google_auth_oauthlib.flow import InstalledAppFlow

    print(f"\nStarting OAuth authentication using {creds_path}...")
    flow = InstalledAppFlow.from_client_secrets_file(creds_path, SCOPES)
    creds = flow.run_local_server(port=0)

    with open(token_path, "w", encoding="utf-8") as f:
        f.write(creds.to_json())
    print(f"Successfully generated token: {token_path}")
    print("Google Classroom is now connected to Project Jini!\n")
    return True


if __name__ == "__main__":
    success = run_setup()
    sys.exit(0 if success else 1)
