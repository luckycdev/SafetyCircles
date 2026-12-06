import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

# Reads backend/.env if it exists (see .env.example)
load_dotenv(Path(__file__).resolve().parent / ".env")

# Only this computer can reach the site by default. To let a phone on your wifi
# try it, set HOST=0.0.0.0 in backend/.env (only on a network you trust).
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "5000"))

# The Flask debugger lets anyone who reaches it run code, so it is off unless
# you turn it on yourself while developing (DEBUG=1 in backend/.env).
DEBUG = os.environ.get("DEBUG", "") == "1"

DATA_DIR = Path(__file__).resolve().parent / "data"
DATABASE = DATA_DIR / "safetycircles.db"

# Set this to True once the site is served over HTTPS, so the login cookie
# is never sent over plain HTTP.
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "") == "1"

# The "Try the demo" button on the login page signs in as this user (John).
# Set DEMO_LOGIN to False to remove it before a real deployment.
DEMO_LOGIN = True
EXAMPLE_USER_ID = 1

# Your own number for testing SOS texts. It goes in backend/.env and is given to
# the example user Vincent when the app starts, so his circle's texts reach you.
DEMO_PHONE = os.environ.get("DEMO_PHONE", "")


def get_secret_key():
    # Signs the login cookie. It is made once, saved next to the database and
    # never committed. A SAFETYCIRCLES_SECRET_KEY environment variable wins.
    from_env = os.environ.get("SAFETYCIRCLES_SECRET_KEY")
    if from_env:
        return from_env

    DATA_DIR.mkdir(exist_ok=True)
    key_file = DATA_DIR / "secret_key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32))
        try:
            os.chmod(key_file, 0o600)
        except OSError:
            pass
    return key_file.read_text().strip()


SECRET_KEY = get_secret_key()


# Twilio keys for the SOS text messages. They go in backend/.env, which is not
# committed. See the README.
TWILIO_SID = os.environ.get("TWILIO_ACCOUNT_SID", "")
TWILIO_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "")
TWILIO_FROM = os.environ.get("TWILIO_FROM_NUMBER", "")
