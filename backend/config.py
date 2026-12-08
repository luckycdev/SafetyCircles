import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

# Reads backend/.env if it exists (see .env.example)
load_dotenv(Path(__file__).resolve().parent / ".env")


def flag(name):
    # True when the setting is 1, true or yes in the environment or .env
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes")


# Only this computer can reach the site by default. Set HOST=0.0.0.0 to let other
# devices connect (see the README before you do).
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "5000"))

# The Flask debugger lets anyone who reaches it run code. Development only.
DEBUG = flag("DEBUG")

# Turn this on when the site is served over HTTPS, so the login cookie is never
# sent over plain HTTP.
COOKIE_SECURE = flag("COOKIE_SECURE")

# Turn this on when nginx (or another proxy) sits in front of the app, so the app
# sees the real visitor address and whether they used HTTPS.
BEHIND_PROXY = flag("BEHIND_PROXY")

# Where the database and the secret key are kept
DATA_DIR = Path(os.environ.get("SAFETYCIRCLES_DATA_DIR") or Path(__file__).resolve().parent / "data")
DATABASE = DATA_DIR / "safetycircles.db"

# Sent to OpenStreetMap and the weather service so they can reach whoever runs this site
CONTACT = os.environ.get("CONTACT", "").strip() or "no contact given"
USER_AGENT = "SafetyCircles (" + CONTACT + ")"


def get_secret_key():
    # Signs the login cookie. It is made once, saved next to the database and
    # never committed. A SAFETYCIRCLES_SECRET_KEY environment variable wins.
    from_env = os.environ.get("SAFETYCIRCLES_SECRET_KEY")
    if from_env:
        return from_env

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    key_file = DATA_DIR / "secret_key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32))
        try:
            os.chmod(key_file, 0o600)
        except OSError:
            pass
    return key_file.read_text().strip()


SECRET_KEY = get_secret_key()


# Twilio keys for the SOS text messages. See the README.
TWILIO_SID = os.environ.get("TWILIO_ACCOUNT_SID", "")
TWILIO_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "")
TWILIO_FROM = os.environ.get("TWILIO_FROM_NUMBER", "")
