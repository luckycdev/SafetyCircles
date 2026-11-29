import os
import secrets
from pathlib import Path

HOST = "0.0.0.0"
PORT = 5000

DATA_DIR = Path(__file__).resolve().parent / "data"
DATABASE = DATA_DIR / "safetycircles.db"

# Set this to True once the site is served over HTTPS, so the login cookie
# is never sent over plain HTTP.
COOKIE_SECURE = False

# The "Try the demo" button on the login page signs in as this user (John).
# Set DEMO_LOGIN to False to remove it before a real deployment.
DEMO_LOGIN = True
EXAMPLE_USER_ID = 1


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
    return key_file.read_text().strip()


SECRET_KEY = get_secret_key()
