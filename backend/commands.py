# Terminal commands, run through the main file:
#   py backend/app.py createuser
#   py backend/app.py listusers
# app.py hands them to run() below. `py backend/app.py help` lists them all.
import argparse
import getpass
import sqlite3
import sys
from datetime import datetime

import db
import sms
import tracking
from config import DATABASE


check_email = None


def ask(label, given):
    # Uses the value from the command line, or asks for it
    return given if given else input(label + ": ").strip()


def find_user(email):
    user = db.get_user_by_email(email.strip().lower())
    if user is None:
        sys.exit("No account with the email " + email)
    return user


def ask_password():
    password = getpass.getpass("Password (at least 8 characters): ")
    if getpass.getpass("Repeat password: ") != password:
        sys.exit("The passwords do not match.")
    if not 8 <= len(password) <= 128:
        sys.exit("The password needs 8 to 128 characters.")
    return password


def list_users(args):
    users = db.get_all_users()
    for u in users:
        circles = len(db.get_circles(u["userId"]))
        print("%-4d %-30s %-16s %s (%d circles)" % (
            u["userId"], u["email"], u["phoneNumber"] or "no phone",
            u["firstName"] + " " + u["lastName"], circles))
    print(len(users), "accounts")


def create_user(args):
    first = ask("First name", args.first)
    last = ask("Last name", args.last)
    email = ask("Email", args.email).lower()
    phone = sms.clean_number(ask("Phone number", args.phone))
    if not first or not last or len(first) > 50 or len(last) > 50:
        sys.exit("Enter a first and last name (50 characters or fewer).")
    if not check_email(email):
        sys.exit("That is not a valid email address.")
    if phone is None:
        sys.exit("That is not a valid phone number.")
    if db.get_user_by_phone(phone) is not None:
        sys.exit("An account with that phone number already exists.")
    password = ask_password()
    if db.add_user(first, last, email, phone, password) is None:
        sys.exit("An account with that email already exists.")
    print("Created the account for", email)


def delete_user(args):
    user = find_user(args.email)
    if not args.yes:
        answer = input("Delete %s and all their data? Type yes: " % user["email"])
        if answer.strip().lower() != "yes":
            sys.exit("Nothing was deleted.")
    db.delete_user(user["userId"])
    print("Deleted", user["email"])


def set_password(args):
    user = find_user(args.email)
    db.set_password(user["userId"], ask_password())
    print("Password changed. They are signed out everywhere else.")


def test_sms(args):
    number = sms.clean_number(args.phone)
    if number is None:
        sys.exit("That is not a valid phone number.")
    sms.send_one(number, "Safety Circles test text. If you can read this, texts work.")
    print("Done. Anything that went wrong is printed above.")


def cleanup(args):
    # The app does this by itself every hour. This runs it now.
    tracking.delete_old_routes(db.get_db())
    print("Old drives and notifications deleted.")


def backup(args):
    path = args.path or "safetycircles-%s.db" % datetime.now().strftime("%Y-%m-%d-%H%M")
    source = sqlite3.connect(DATABASE)
    target = sqlite3.connect(path)
    with target:
        source.backup(target)
    source.close()
    target.close()
    print("Saved a copy of the database to", path)


COMMANDS = {
    "listusers": (list_users, "Show every account"),
    "createuser": (create_user, "Make an account"),
    "deleteuser": (delete_user, "Delete an account and its data"),
    "setpassword": (set_password, "Change someone's password (a way to reset a forgotten one)"),
    "testsms": (test_sms, "Send a test text to check the Twilio setup"),
    "cleanup": (cleanup, "Delete old drives and notifications now"),
    "backup": (backup, "Save a copy of the database"),
}


def run(argv, app, valid_email):
    # app and valid_email come from app.py, so the site is only loaded once
    global check_email
    check_email = valid_email
    # "create-user" and "createuser" both work
    argv = [argv[0].replace("-", "")] + argv[1:] if argv[0] not in ("-h", "--help") else argv
    if argv[0] == "help":
        argv = ["-h"]

    parser = argparse.ArgumentParser(prog="py backend/app.py", description="Safety Circles commands")
    commands = parser.add_subparsers(dest="command", metavar="command")
    for name, (function, help_text) in COMMANDS.items():
        sub = commands.add_parser(name, help=help_text, description=help_text)
        sub.set_defaults(function=function)
        if name == "createuser":
            for field in ("first", "last", "email", "phone"):
                sub.add_argument("--" + field, help="asked for if left out")
        if name in ("deleteuser", "setpassword"):
            sub.add_argument("email")
        if name == "deleteuser":
            sub.add_argument("--yes", action="store_true", help="don't ask to confirm")
        if name == "testsms":
            sub.add_argument("phone")
        if name == "backup":
            sub.add_argument("path", nargs="?", help="where to save it (default: a dated file here)")

    args = parser.parse_args(argv)

    with app.app_context():
        args.function(args)
