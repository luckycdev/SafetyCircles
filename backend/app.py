import hashlib
import math
import re
import secrets
import time
from datetime import timedelta
from pathlib import Path

from flask import Flask, abort, jsonify, request, session, send_from_directory
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

import db
import demo
import sms
import tracking
from config import COOKIE_SECURE, DEBUG, DEMO_LOGIN, EXAMPLE_USER_ID, HOST, PORT, SECRET_KEY

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
PANELS = ("places", "settings", "account", "notifications", "routes", "circles")

app = Flask(__name__)
app.secret_key = SECRET_KEY
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=COOKIE_SECURE,
    PERMANENT_SESSION_LIFETIME=timedelta(days=14),
    # Nobody needs to send more than a small JSON body
    MAX_CONTENT_LENGTH=64 * 1024,
)
app.teardown_appcontext(db.close_db)

# These can be opened without being logged in. Everything else needs a login.
PUBLIC_PATHS = (
    "/", "/login.css", "/login.js",
    "/api/login", "/api/login/demo", "/api/register", "/api/logout",
)

# Used to check a password even when the email does not exist, so a wrong
# email and a wrong password take the same time.
FAKE_HASH = generate_password_hash(secrets.token_hex(16))

# Failed logins per address, to slow down password guessing
FAILED_LOGINS = {}
MAX_FAILS = 8
FAIL_WINDOW = 300

# Accounts made per address, so nobody can fill the database with fake ones
NEW_ACCOUNTS = {}
MAX_NEW_ACCOUNTS = 5

# So nobody can use the SOS button to spam their circle with texts
MAX_SOS_PER_HOUR = 5


@app.before_request
def same_site_only():
    # A form on another website must not be able to act as a logged in user.
    # Browsers say where a request came from, so refuse other sites.
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        origin = request.headers.get("Origin")
        if origin is not None and origin.rstrip("/") != request.host_url.rstrip("/"):
            return fail("Request blocked.", 403)


@app.before_request
def require_login():
    if request.path in PUBLIC_PATHS:
        return
    if logged_in_user() is None:
        session.clear()
        return fail("Please log in.", 401)


# What the browser may load. Scripts only come from this site and Leaflet.
CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self' https://unpkg.com",
    "style-src 'self' 'unsafe-inline' https://unpkg.com",
    "img-src 'self' data: https://*.tile.openstreetmap.org https://unpkg.com",
    "connect-src 'self' https://nominatim.openstreetmap.org",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])


@app.after_request
def safe_headers(response):
    response.headers["Content-Security-Policy"] = CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    # Map tiles need to know which site asks for them, so the origin is still sent
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(self), camera=(), microphone=()"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    if COOKIE_SECURE:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    # Pages and data for one person should never be kept by the browser
    if request.path == "/" or request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.errorhandler(Exception)
def handle_error(error):
    # Never show a stack trace or file path to the person using the site
    if isinstance(error, HTTPException):
        if request.path.startswith("/api/"):
            return fail(error.name, error.code)
        return error
    app.logger.exception("Unexpected error")
    return fail("Something went wrong.", 500)


def password_stamp(user):
    # Changes whenever the password changes, so old logins stop working
    return hashlib.sha256(user["passwordHash"].encode()).hexdigest()[:16]


def logged_in_user():
    if "userId" not in session:
        return None
    user = db.get_user(session["userId"])
    if user is None or session.get("stamp") != password_stamp(user):
        return None
    return user


def start_session(user_id):
    session.clear()
    session["userId"] = user_id
    session["stamp"] = password_stamp(db.get_user(user_id))
    session.permanent = True


def wait_seconds():
    # How long this address has to wait after too many wrong passwords
    now = time.time()
    recent = [t for t in FAILED_LOGINS.get(request.remote_addr, []) if now - t < FAIL_WINDOW]
    FAILED_LOGINS[request.remote_addr] = recent
    if len(recent) >= MAX_FAILS:
        return int(FAIL_WINDOW - (now - recent[0])) + 1
    return 0


def is_demo_account(user):
    return user["userId"] == EXAMPLE_USER_ID or user["email"] == "vincent@example.com"


def valid_email(email):
    return len(email) <= 100 and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) is not None


def fail(message, code=400):
    return jsonify({"error": message}), code


@app.route("/")
def index():
    # The login page is all you see until you are logged in
    if logged_in_user() is None:
        return send_from_directory(FRONTEND_DIR, "login.html")
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/login.css")
def login_css():
    return send_from_directory(FRONTEND_DIR, "login.css")


@app.route("/login.js")
def login_script():
    return send_from_directory(FRONTEND_DIR, "login.js")


@app.route("/api/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or {}
    first = str(data.get("firstName") or "").strip()
    last = str(data.get("lastName") or "").strip()
    email = str(data.get("email") or "").strip().lower()
    phone = str(data.get("phoneNumber") or "").strip()
    password = str(data.get("password") or "")

    if not first or not last or len(first) > 50 or len(last) > 50:
        return fail("Enter a first and last name.")
    if not valid_email(email):
        return fail("Enter a valid email address.")
    phone = sms.clean_number(phone)
    if phone is None:
        return fail("Enter a valid phone number, so your circle can text you in an emergency.")
    if len(password) < 8:
        return fail("The password needs at least 8 characters.")
    if len(password) > 128:
        return fail("The password can be at most 128 characters.")

    now = time.time()
    recent = [t for t in NEW_ACCOUNTS.get(request.remote_addr, []) if now - t < 3600]
    if len(recent) >= MAX_NEW_ACCOUNTS:
        return fail("Too many new accounts from this address. Try again later.", 429)
    NEW_ACCOUNTS[request.remote_addr] = recent + [now]

    # A new account starts with no circles. The example circles belong to the demo.
    user_id = db.add_user(first, last, email, phone, password)
    if user_id is None:
        return fail("An account with that email already exists.", 409)
    start_session(user_id)
    return jsonify({"loggedIn": True})


@app.route("/api/login", methods=["POST"])
def login():
    wait = wait_seconds()
    if wait:
        return fail("Too many wrong passwords. Try again in %d seconds." % wait, 429)

    data = request.get_json(silent=True) or {}
    email = str(data.get("email") or "").strip().lower()
    password = str(data.get("password") or "")[:128]

    found = db.get_user_by_email(email)
    stored = found["passwordHash"] if found else FAKE_HASH
    if not check_password_hash(stored, password) or found is None:
        FAILED_LOGINS.setdefault(request.remote_addr, []).append(time.time())
        return fail("Wrong email or password.", 401)

    FAILED_LOGINS.pop(request.remote_addr, None)
    start_session(found["userId"])
    return jsonify({"loggedIn": True})


@app.route("/api/login/demo", methods=["POST"])
def login_demo():
    # John is the main demo account. Vincent is there to see an SOS from the other side.
    data = request.get_json(silent=True) or {}
    if data.get("user") == "vincent":
        user = db.get_user_by_email("vincent@example.com")
    else:
        user = db.get_user(EXAMPLE_USER_ID)
    if not DEMO_LOGIN or user is None:
        abort(404)
    start_session(user["userId"])
    return jsonify({"loggedIn": True})


@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"loggedIn": False})


@app.route("/index.css")
def css():
    return send_from_directory(FRONTEND_DIR, "index.css")


@app.route("/<name>.js")
def script(name):
    if name not in ("index", "panels"):
        abort(404)
    return send_from_directory(FRONTEND_DIR, name + ".js")


@app.route("/<name>.html")
def panel(name):
    if name not in PANELS:
        abort(404)
    return send_from_directory(FRONTEND_DIR, name + ".html")


@app.route("/api/user")
def user():
    me = db.get_user(session["userId"])
    circles = db.get_circles(me["userId"])
    sos = db.get_active_alert(me["userId"])
    return jsonify({
        "userId": me["userId"],
        "name": me["firstName"] + " " + me["lastName"],
        "isDemo": me["userId"] == EXAMPLE_USER_ID,
        "circles": [{"circleId": c["circleId"], "name": c["name"]} for c in circles],
        "sos": {"circleId": sos["circleId"], "name": sos["circleName"]} if sos else None,
    })


@app.route("/api/circles/<int:circle_id>")
def circle(circle_id):
    found = db.get_circle(circle_id, session["userId"])
    if found is None:
        abort(404)
    tracking.finish_stale_routes(db.get_db())
    places = db.get_circle_places(circle_id)

    alerts = db.get_alerts(circle_id)
    sos_users = [a["userId"] for a in alerts]

    members = []
    for m in db.get_circle_members(circle_id, session["userId"]):
        place = None
        driving = None
        # An SOS ignores paused sharing
        paused = bool(m["paused"]) and m["userId"] not in sos_users
        if m["lat"] is not None and not paused:
            for p in places:
                if tracking.meters_between(m["lat"], m["lng"], p["latitude"], p["longitude"]) <= p["radius"]:
                    place = p["name"]
                    break
            # Driving from the moment a drive starts until it ends, even at a red light
            recent = tracking.seconds_since(m["updated"]) < 60
            on_route = db.get_db().execute(
                "SELECT 1 FROM Routes WHERE userId = ? AND finished = 0", (m["userId"],)
            ).fetchone()
            if recent and on_route:
                driving = round(m["speed"] or 0)
        members.append({
            "userId": m["userId"],
            "firstName": m["firstName"],
            "lat": m["lat"],
            "lng": m["lng"],
            "updated": m["updated"],
            "battery": m["battery"],
            "speed": driving,
            "place": place,
            "paused": paused,
            "sos": m["userId"] in sos_users,
        })

    return jsonify({
        "name": found["name"],
        "members": members,
        "places": [
            {"placeId": p["placeId"], "name": p["name"], "lat": p["latitude"],
             "lng": p["longitude"], "radius": p["radius"]}
            for p in places
        ],
        "alerts": [
            {"firstName": a["firstName"], "name": a["name"], "lat": a["latitude"],
             "lng": a["longitude"], "time": a["time"]}
            for a in alerts
        ],
    })


def full_name(person):
    return person["firstName"] + " " + person["lastName"]


def circle_for_owner(circle_id):
    # The circle if you are in it and own it, otherwise a 404 or 403 right away
    found = db.get_circle(circle_id, session["userId"])
    if found is None:
        abort(404)
    if found["ownerId"] != session["userId"]:
        abort(403)
    return found


def circle_notify(user_ids, message):
    conn = db.get_db()
    tracking.notify(conn, user_ids, "circle", message)
    conn.commit()


@app.errorhandler(403)
def forbidden(error):
    return fail("Only the owner of the circle can do that.", 403)


@app.route("/api/manage")
def manage():
    # Everything the Manage circle panel shows
    me = session["userId"]
    muted = db.get_muted_circle_ids(me)
    circles = []
    for c in db.get_my_circles(me):
        owner = c["ownerId"] == me
        circles.append({
            "muted": c["circleId"] in muted,
            "circleId": c["circleId"],
            "name": c["name"],
            "code": c["inviteCode"],
            "isOwner": owner,
            "members": [
                {"userId": p["userId"], "name": full_name(p),
                 "isOwner": p["userId"] == c["ownerId"], "isYou": p["userId"] == me}
                for p in db.get_circle_people(c["circleId"])
            ],
            "requests": [
                {"userId": p["userId"], "name": full_name(p)}
                for p in db.get_join_requests(c["circleId"])
            ] if owner else [],
        })

    invites, waiting = [], []
    for r in db.get_my_requests(me):
        if r["invitedBy"] is None:
            waiting.append({"circleId": r["circleId"], "name": r["name"]})
        else:
            invites.append({"circleId": r["circleId"], "name": r["name"], "from": r["inviter"]})
    return jsonify({"circles": circles, "invites": invites, "waiting": waiting})


@app.route("/api/circles", methods=["POST"])
def create_circle():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name") or "").strip()
    if not name or len(name) > 50:
        return fail("Give the circle a name of up to 50 characters.")
    circle_id = db.create_circle(session["userId"], name)
    return jsonify({"circleId": circle_id})


@app.route("/api/circles/join", methods=["POST"])
def join_circle():
    data = request.get_json(silent=True) or {}
    code = re.sub(r"[^A-Za-z0-9]", "", str(data.get("code") or "")).upper()
    found = db.get_circle_by_code(code) if code else None
    if found is None:
        return fail("That code is not right.", 404)

    me = db.get_user(session["userId"])
    if db.get_circle(found["circleId"], me["userId"]):
        return fail("You are already in that circle.", 409)

    # Someone who was invited can just come in
    pending = db.get_request(found["circleId"], me["userId"])
    if pending and pending["invitedBy"] is not None:
        db.add_member(found["circleId"], me["userId"])
        return jsonify({"joined": True, "name": found["name"]})

    db.add_request(found["circleId"], me["userId"], None)
    circle_notify([found["ownerId"]], "%s wants to join %s." % (full_name(me), found["name"]))
    return jsonify({"requested": True, "name": found["name"]})


@app.route("/api/circles/<int:circle_id>/invite", methods=["POST"])
def invite_to_circle(circle_id):
    found = db.get_circle(circle_id, session["userId"])
    if found is None:
        abort(404)
    me = db.get_user(session["userId"])

    who = str((request.get_json(silent=True) or {}).get("who") or "").strip()
    if "@" in who:
        person = db.get_user_by_email(who.lower())
    else:
        number = sms.clean_number(who)
        if number is None:
            return fail("Enter an email address or a phone number.")
        person = db.get_user_by_phone(number)

    # The answer is the same whether or not the account exists, so this can't be
    # used to find out who has an account
    answer = jsonify({"message": "If that account exists, they now have an invite."})
    if person is None or person["userId"] == me["userId"]:
        return answer
    if db.get_circle(circle_id, person["userId"]) or db.get_request(circle_id, person["userId"]):
        return answer

    db.add_request(circle_id, person["userId"], me["userId"])
    circle_notify([person["userId"]], "%s invited you to join %s." % (full_name(me), found["name"]))
    return answer


@app.route("/api/circles/<int:circle_id>/requests/<int:user_id>", methods=["POST"])
def answer_join_request(circle_id, user_id):
    # The owner accepts or turns down someone who asked with the code
    found = circle_for_owner(circle_id)
    asked = db.get_request(circle_id, user_id)
    if asked is None or asked["invitedBy"] is not None:
        abort(404)

    if (request.get_json(silent=True) or {}).get("accept"):
        db.add_member(circle_id, user_id)
        circle_notify([user_id], "You joined %s." % found["name"])
    else:
        db.delete_request(circle_id, user_id)
        circle_notify([user_id], "Your request to join %s was turned down." % found["name"])
    return jsonify({"done": True})


@app.route("/api/invites/<int:circle_id>", methods=["POST"])
def answer_invite(circle_id):
    # You accept or turn down an invite from a member
    me = db.get_user(session["userId"])
    asked = db.get_request(circle_id, me["userId"])
    if asked is None or asked["invitedBy"] is None:
        abort(404)

    if (request.get_json(silent=True) or {}).get("accept"):
        db.add_member(circle_id, me["userId"])
        found = db.get_circle(circle_id, me["userId"])
        circle_notify([asked["invitedBy"]], "%s joined %s." % (full_name(me), found["name"]))
    else:
        db.delete_request(circle_id, me["userId"])
    return jsonify({"done": True})


@app.route("/api/circles/<int:circle_id>/rename", methods=["POST"])
def rename_circle(circle_id):
    circle_for_owner(circle_id)
    name = str((request.get_json(silent=True) or {}).get("name") or "").strip()
    if not name or len(name) > 50:
        return fail("Give the circle a name of up to 50 characters.")
    db.rename_circle(circle_id, name)
    return jsonify({"done": True})


@app.route("/api/circles/<int:circle_id>/mute", methods=["POST"])
def mute_circle(circle_id):
    # Anyone in the circle can mute it for themselves. SOS alerts still come through.
    if db.get_circle(circle_id, session["userId"]) is None:
        abort(404)
    muted = bool((request.get_json(silent=True) or {}).get("muted"))
    db.set_circle_muted(circle_id, session["userId"], muted)
    return jsonify({"muted": muted})


@app.route("/api/circles/<int:circle_id>/code", methods=["POST"])
def new_circle_code(circle_id):
    circle_for_owner(circle_id)
    db.change_invite_code(circle_id)
    return jsonify({"done": True})


@app.route("/api/circles/<int:circle_id>/members/<int:user_id>", methods=["DELETE"])
def remove_circle_member(circle_id, user_id):
    found = circle_for_owner(circle_id)
    if user_id == found["ownerId"]:
        return fail("The owner can't be removed. Delete the circle instead.")
    if db.get_circle(circle_id, user_id) is None:
        abort(404)
    db.remove_member(circle_id, user_id)
    circle_notify([user_id], "You were removed from %s." % found["name"])
    return jsonify({"done": True})


@app.route("/api/circles/<int:circle_id>/leave", methods=["POST"])
def leave_circle(circle_id):
    found = db.get_circle(circle_id, session["userId"])
    if found is None:
        abort(404)
    if found["ownerId"] == session["userId"]:
        return fail("The owner can't leave. Delete the circle instead.")
    me = db.get_user(session["userId"])
    db.remove_member(circle_id, me["userId"])
    circle_notify([found["ownerId"]], "%s left %s." % (full_name(me), found["name"]))
    return jsonify({"done": True})


@app.route("/api/circles/<int:circle_id>", methods=["DELETE"])
def delete_circle(circle_id):
    found = circle_for_owner(circle_id)
    others = tracking.circle_member_ids(db.get_db(), circle_id, session["userId"])
    db.delete_circle(circle_id)
    circle_notify(others, "%s was deleted by its owner." % found["name"])
    return jsonify({"done": True})


def read_coordinates(data):
    # Returns (lat, lng), or None if they are missing or out of range.
    try:
        lat = float(data["lat"])
        lng = float(data["lng"])
    except (KeyError, TypeError, ValueError):
        return None
    if -90 <= lat <= 90 and -180 <= lng <= 180:
        return lat, lng
    return None


def read_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    # nan and infinity would break the math later
    return number if math.isfinite(number) else None


@app.route("/api/location", methods=["POST"])
def location():
    data = request.get_json(silent=True) or {}
    coords = read_coordinates(data)
    if coords is None:
        return fail("Bad coordinates.")
    me = session["userId"]
    on_sos = db.get_active_alert(me) is not None
    if db.get_settings(me)["pauseSharing"] and not on_sos:
        return jsonify({"paused": True})
    if on_sos:
        db.update_alert_location(me, *coords)

    speed = read_number(data.get("speed"))
    battery = read_number(data.get("battery"))
    if battery is not None:
        battery = max(0, min(100, round(battery)))
    tracking.record_location(db.get_db(), me, coords[0], coords[1], speed, battery)

    if db.get_settings(me)["severeWeatherNotifications"]:
        tracking.check_weather_later(me, coords[0], coords[1])
    return jsonify({"paused": False})


@app.route("/api/alerts", methods=["POST"])
def alerts():
    data = request.get_json(silent=True) or {}
    circle_id = data.get("circleId")
    found = db.get_circle(circle_id, session["userId"])
    if found is None:
        abort(404)
    me = db.get_user(session["userId"])

    # Pressing the button twice shouldn't text everyone twice
    if db.get_active_alert(me["userId"], circle_id):
        return jsonify({"sent": True, "already": True})
    if db.count_recent_alerts(me["userId"], 60) >= MAX_SOS_PER_HOUR:
        return fail("You started too many SOS alerts in the last hour.", 429)

    # The coordinates are optional: an SOS still goes out if the GPS fails.
    coords = read_coordinates(data) or (None, None)
    db.add_alert(circle_id, me["userId"], *coords)

    message = "%s sent an SOS alert in %s." % (me["firstName"], found["name"])
    conn = db.get_db()
    others = tracking.circle_member_ids(conn, circle_id, me["userId"])
    tracking.notify(conn, others, "sos", message)
    conn.commit()

    if coords[0] is None:
        text = message + " Their location is not available yet, open Safety Circles."
    else:
        text = message + " Location: " + sms.maps_link(*coords)
    sms.send_later(tracking.circle_phones(conn, circle_id, me["userId"]), text)
    return jsonify({"sent": True})


@app.route("/api/alerts/active")
def active_alerts():
    return jsonify({"items": [
        {"id": a["alertId"], "firstName": a["firstName"], "circle": a["circleName"],
         "lat": a["latitude"], "lng": a["longitude"]}
        for a in db.get_alerts_for_me(session["userId"])
    ]})


@app.route("/api/alerts/resolve", methods=["POST"])
def resolve_alerts():
    me = db.get_user(session["userId"])
    conn = db.get_db()
    for circle_id in db.resolve_alerts(me["userId"]):
        circle_name = db.get_circle(circle_id, me["userId"])["name"]
        message = "%s ended their SOS alert in %s." % (me["firstName"], circle_name)
        others = tracking.circle_member_ids(conn, circle_id, me["userId"])
        tracking.notify(conn, others, "sos_end", message)
        sms.send_later(tracking.circle_phones(conn, circle_id, me["userId"]), message)
    conn.commit()
    return jsonify({"resolved": True})


@app.route("/api/settings", methods=["GET", "POST"])
def settings():
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        if data.get("setting") not in db.SETTINGS or "value" not in data:
            return fail("Unknown setting.")
        db.set_setting(session["userId"], data["setting"], bool(data["value"]))
    return jsonify(db.get_settings(session["userId"]))


@app.route("/api/places", methods=["GET", "POST"])
def places():
    me = session["userId"]
    if request.method == "GET":
        return jsonify([
            {
                "placeId": p["placeId"],
                "name": p["name"],
                "address": p["address"],
                "radius": p["radius"],
                "circleId": p["circleId"],
                "circleName": p["circleName"],
                "lat": p["latitude"],
                "lng": p["longitude"],
                "canDelete": me in (p["userId"], p["ownerId"]),
            }
            for p in db.get_user_places(me)
        ])

    data = request.get_json(silent=True) or {}
    fields, problem = read_place(data)
    if problem:
        return fail(problem)
    if db.get_circle(data.get("circleId"), me) is None:
        return fail("Pick one of your circles.")
    place_id = db.add_place(me, data["circleId"], *fields)
    return jsonify({"placeId": place_id})


def read_place(data):
    # The name, address, spot and radius of a place, or a message about what is wrong
    name = str(data.get("name") or "").strip()
    coords = read_coordinates(data)
    radius = read_number(data.get("radius"))
    if not name or len(name) > 50:
        return None, "Give the place a name (50 characters or fewer)."
    if coords is None:
        return None, "Choose a spot on the map first."
    if radius is None or not 25 <= radius <= 5000:
        return None, "The radius must be between 25 and 5000 meters."
    address = str(data.get("address") or "").strip()[:255]
    return (name, address, coords[0], coords[1], radius), None


@app.route("/api/places/<int:place_id>", methods=["PUT"])
def edit_place(place_id):
    fields, problem = read_place(request.get_json(silent=True) or {})
    if problem:
        return fail(problem)
    if not db.update_place(place_id, session["userId"], *fields):
        abort(404)
    return jsonify({"saved": True})


@app.route("/api/places/<int:place_id>", methods=["DELETE"])
def delete_place(place_id):
    if not db.delete_place(place_id, session["userId"]):
        abort(404)
    return jsonify({"deleted": True})


@app.route("/api/account", methods=["GET", "POST"])
def account():
    me = db.get_user(session["userId"])
    if request.method == "POST":
        if is_demo_account(me):
            return fail("The demo account can't be changed. Create your own account.", 403)
        data = request.get_json(silent=True) or {}
        first = str(data.get("firstName") or "").strip()
        last = str(data.get("lastName") or "").strip()
        email = str(data.get("email") or "").strip().lower()
        phone = str(data.get("phoneNumber") or "").strip()
        if not first or not last or len(first) > 50 or len(last) > 50:
            return fail("Enter a first and last name.")
        if not valid_email(email):
            return fail("Enter a valid email address.")
        phone = sms.clean_number(phone)
        if phone is None:
            return fail("Enter a valid phone number, so your circle can text you in an emergency.")
        # Changing the email takes over the login, so it needs the password
        if email != me["email"]:
            if not check_password_hash(me["passwordHash"], str(data.get("password") or "")[:128]):
                FAILED_LOGINS.setdefault(request.remote_addr, []).append(time.time())
                return fail("Enter your current password to change your email.", 403)
        other = db.get_user_by_email(email)
        if other is not None and other["userId"] != me["userId"]:
            return fail("That email is already used by another account.", 409)
        db.update_account(me["userId"], first, last, email, phone)
        me = db.get_user(me["userId"])
    return jsonify({
        "firstName": me["firstName"],
        "lastName": me["lastName"],
        "email": me["email"],
        "phoneNumber": me["phoneNumber"],
        "name": me["firstName"] + " " + me["lastName"],
    })


@app.route("/api/password", methods=["POST"])
def password():
    me = db.get_user(session["userId"])
    if is_demo_account(me):
        return fail("The demo account can't be changed. Create your own account.", 403)
    wait = wait_seconds()
    if wait:
        return fail("Too many wrong passwords. Try again in %d seconds." % wait, 429)
    data = request.get_json(silent=True) or {}
    if not check_password_hash(me["passwordHash"], str(data.get("current") or "")[:128]):
        FAILED_LOGINS.setdefault(request.remote_addr, []).append(time.time())
        return fail("Your current password is wrong.", 403)
    new_password = str(data.get("new") or "")
    if len(new_password) < 8:
        return fail("The new password needs at least 8 characters.")
    if len(new_password) > 128:
        return fail("The new password can be at most 128 characters.")
    db.set_password(me["userId"], new_password)
    # Other logged in devices are signed out, this one stays signed in
    session["stamp"] = password_stamp(db.get_user(me["userId"]))
    return jsonify({"changed": True})


@app.route("/api/notifications")
def notifications():
    tracking.finish_stale_routes(db.get_db())
    me = session["userId"]
    items = db.get_notifications(me, request.args.get("after", type=int))
    return jsonify({
        "items": [
            {"id": n["notificationId"], "type": n["type"], "message": n["message"],
             "time": n["time"], "read": bool(n["isRead"])}
            for n in items
        ],
        "lastId": db.get_last_notification_id(me),
        "unread": db.count_unread_notifications(me),
    })


@app.route("/api/notifications/read", methods=["POST"])
def read_notifications():
    db.mark_notifications_read(session["userId"])
    return jsonify({"done": True})


@app.route("/api/notifications", methods=["DELETE"])
def clear_notifications():
    db.clear_notifications(session["userId"])
    return jsonify({"done": True})


@app.route("/api/users/<int:user_id>/routes")
def routes(user_id):
    me = session["userId"]
    if user_id != me and not db.shares_circle(me, user_id):
        abort(404)
    tracking.finish_stale_routes(db.get_db())
    tracking.fill_addresses_later()
    person = db.get_user(user_id)
    return jsonify({
        "name": person["firstName"],
        "mine": user_id == me,
        "routes": [
            {
                "routeId": r["routeId"],
                "start": {"lat": r["startingLat"], "lng": r["startingLong"]},
                "end": {"lat": r["endLat"], "lng": r["endLong"]},
                "startTime": r["startTime"],
                "seconds": r["secondsTaken"],
                "miles": r["distanceMiles"],
                "topSpeed": r["topSpeed"],
                "startAddress": r["startAddress"],
                "endAddress": r["endAddress"],
                "active": not r["finished"],
            }
            for r in db.get_routes(user_id)
        ],
    })


@app.route("/api/routes/<int:route_id>", methods=["DELETE"])
def delete_route(route_id):
    if not db.delete_route(route_id, session["userId"]):
        abort(404)
    return jsonify({"deleted": True})


@app.route("/api/routes/<int:route_id>")
def route_path(route_id):
    route = db.get_route(route_id)
    me = session["userId"]
    if route is None or (route["userId"] != me and not db.shares_circle(me, route["userId"])):
        abort(404)
    return jsonify({
        "points": [
            {"lat": pt["latitude"], "lng": pt["longitude"], "speed": pt["speed"]}
            for pt in db.get_route_points(route_id)
        ],
    })


@app.route("/api/demo", methods=["POST"])
def demo_action():
    if session["userId"] != EXAMPLE_USER_ID:
        return fail("The demo tools only work on the demo account.", 403)
    data = request.get_json(silent=True) or {}
    try:
        message = demo.run(db.get_db(), str(data.get("action")))
    except ValueError as error:
        return fail(str(error))
    return jsonify({"message": message})


if __name__ == "__main__":
    db.init_db()
    conn = db.connect()
    demo.add_example_routes(conn)
    tracking.delete_old_routes(conn)
    conn.close()
    if DEBUG:
        print("Debug mode is on. Never use it on a network other people can reach.")
    if HOST != "127.0.0.1" and not COOKIE_SECURE:
        print("Warning: the site is open to your network over plain HTTP.")
    if DEMO_LOGIN and not DEBUG:
        print("Note: DEMO_LOGIN is on, set it to False in config.py before a real deployment.")
    app.run(host=HOST, port=PORT, debug=DEBUG)
