import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import g
from werkzeug.security import check_password_hash, generate_password_hash

import sms
from config import DATABASE, DEMO_PHONE

SCHEMA = Path(__file__).resolve().parent / "schema.sql"

SETTINGS = (
    "pauseSharing",
    "arrivalNotifications",
    "lowBatteryNotifications",
    "completedDriveNotifications",
    "severeWeatherNotifications",
)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect():
    db = sqlite3.connect(DATABASE)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = connect()
    db.executescript(SCHEMA.read_text())
    # Databases made before the address columns existed need them added
    columns = [row[1] for row in db.execute("PRAGMA table_info(Routes)")]
    for name in ("startAddress", "endAddress"):
        if name not in columns:
            db.execute("ALTER TABLE Routes ADD COLUMN %s VARCHAR(255)" % name)
    # The same for the invite codes of circles
    columns = [row[1] for row in db.execute("PRAGMA table_info(Circle)")]
    if "inviteCode" not in columns:
        db.execute("ALTER TABLE Circle ADD COLUMN inviteCode VARCHAR(10)")
    # Muting a circle's notifications
    columns = [row[1] for row in db.execute("PRAGMA table_info(CircleMembers)")]
    if "muted" not in columns:
        db.execute("ALTER TABLE CircleMembers ADD COLUMN muted INT NOT NULL DEFAULT 0")
    # Unread notifications. The ones that already exist count as read.
    columns = [row[1] for row in db.execute("PRAGMA table_info(Notifications)")]
    if "isRead" not in columns:
        db.execute("ALTER TABLE Notifications ADD COLUMN isRead INT NOT NULL DEFAULT 0")
        db.execute("UPDATE Notifications SET isRead = 1")
    if db.execute("SELECT COUNT(*) FROM User").fetchone()[0] == 0:
        add_example_data(db)
    lock_example_accounts(db)
    set_demo_phone(db)
    fill_invite_codes(db)
    db.commit()
    db.close()


# No 0, O, 1 or I, so a code is easy to read out loud
CODE_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def new_invite_code(db):
    while True:
        code = "".join(secrets.choice(CODE_LETTERS) for _ in range(6))
        if db.execute("SELECT 1 FROM Circle WHERE inviteCode = ?", (code,)).fetchone() is None:
            return code


def fill_invite_codes(db):
    # Circles made before invite codes existed get one
    for row in db.execute("SELECT circleId FROM Circle WHERE inviteCode IS NULL").fetchall():
        db.execute(
            "UPDATE Circle SET inviteCode = ? WHERE circleId = ?",
            (new_invite_code(db), row["circleId"]),
        )
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS CircleInviteCode ON Circle(inviteCode)")


def set_demo_phone(db):
    # DEMO_PHONE from .env is Vincent's number, so SOS texts from John reach your phone
    number = sms.clean_number(DEMO_PHONE)
    if number:
        db.execute("UPDATE User SET phoneNumber = ? WHERE email = 'vincent@example.com'", (number,))


def lock_example_accounts(db):
    # The example accounts are entered with the demo button, never with a password.
    # Older databases gave them the password "password", so replace that.
    for row in db.execute("SELECT userId, passwordHash FROM User WHERE email LIKE '%@example.com'").fetchall():
        if check_password_hash(row["passwordHash"], "password"):
            db.execute(
                "UPDATE User SET passwordHash = ? WHERE userId = ?",
                (generate_password_hash(secrets.token_hex(32)), row["userId"]),
            )


def add_example_data(db):
    password = generate_password_hash(secrets.token_hex(32))
    # John is the account you sign in as. His location comes from the browser.
    people = [
        ("John", "john@example.com", None, None, None),
        ("Vincent", "vincent@example.com", 38.627, -90.1994, 85),
        ("Jessica", "jessica@example.com", 38.5834, -90.4068, 70),
        ("Victoria", "victoria@example.com", 38.6489, -90.3301, 55),
    ]
    ids = {}
    for first, email, lat, lng, battery in people:
        cur = db.execute(
            "INSERT INTO User (firstName, lastName, email, phoneNumber, passwordHash,"
            " lastLatitude, lastLongitude, lastUpdated, batteryLevel)"
            " VALUES (?, 'Demo', ?, '', ?, ?, ?, ?, ?)",
            (first, email, password, lat, lng, now() if lat is not None else None, battery),
        )
        ids[first] = cur.lastrowid

    circles = {
        "Family": ["John", "Vincent", "Jessica"],
        "Friends": ["John", "Victoria"],
    }
    for name, members in circles.items():
        circle_id = db.execute(
            "INSERT INTO Circle (name, ownerId) VALUES (?, ?)", (name, ids["John"])
        ).lastrowid
        for member in members:
            db.execute(
                "INSERT INTO CircleMembers (circleId, userId) VALUES (?, ?)",
                (circle_id, ids[member]),
            )


def get_user(user_id):
    return get_db().execute("SELECT * FROM User WHERE userId = ?", (user_id,)).fetchone()


def get_user_by_email(email):
    return get_db().execute("SELECT * FROM User WHERE email = ?", (email,)).fetchone()


def get_user_by_phone(phone):
    return get_db().execute("SELECT * FROM User WHERE phoneNumber = ?", (phone,)).fetchone()


def add_user(first_name, last_name, email, phone, password):
    # Only the hash is saved, never the password. Returns None if the email is taken.
    db = get_db()
    try:
        cur = db.execute(
            "INSERT INTO User (firstName, lastName, email, phoneNumber, passwordHash)"
            " VALUES (?, ?, ?, ?, ?)",
            (first_name, last_name, email, phone, generate_password_hash(password)),
        )
    except sqlite3.IntegrityError:
        return None
    db.commit()
    return cur.lastrowid


def get_circles(user_id):
    return get_db().execute(
        "SELECT Circle.circleId, Circle.name FROM Circle"
        " JOIN CircleMembers USING (circleId)"
        " WHERE CircleMembers.userId = ? ORDER BY Circle.name",
        (user_id,),
    ).fetchall()


def get_circle(circle_id, user_id):
    # Only returns the circle if this user is a member of it.
    return get_db().execute(
        "SELECT Circle.* FROM Circle JOIN CircleMembers USING (circleId)"
        " WHERE Circle.circleId = ? AND CircleMembers.userId = ?",
        (circle_id, user_id),
    ).fetchone()


def create_circle(user_id, name):
    db = get_db()
    cur = db.execute(
        "INSERT INTO Circle (name, ownerId, inviteCode) VALUES (?, ?, ?)",
        (name, user_id, new_invite_code(db)),
    )
    db.execute(
        "INSERT INTO CircleMembers (circleId, userId) VALUES (?, ?)", (cur.lastrowid, user_id)
    )
    db.commit()
    return cur.lastrowid


def get_circle_by_code(code):
    return get_db().execute("SELECT * FROM Circle WHERE inviteCode = ?", (code,)).fetchone()


def get_my_circles(user_id):
    return get_db().execute(
        "SELECT Circle.* FROM Circle JOIN CircleMembers USING (circleId)"
        " WHERE CircleMembers.userId = ? ORDER BY Circle.name",
        (user_id,),
    ).fetchall()


def get_circle_people(circle_id):
    return get_db().execute(
        "SELECT User.userId, User.firstName, User.lastName FROM User"
        " JOIN CircleMembers USING (userId) WHERE CircleMembers.circleId = ?"
        " ORDER BY User.firstName",
        (circle_id,),
    ).fetchall()


def rename_circle(circle_id, name):
    db = get_db()
    db.execute("UPDATE Circle SET name = ? WHERE circleId = ?", (name, circle_id))
    db.commit()


def change_invite_code(circle_id):
    db = get_db()
    db.execute(
        "UPDATE Circle SET inviteCode = ? WHERE circleId = ?", (new_invite_code(db), circle_id)
    )
    db.commit()


def add_member(circle_id, user_id):
    db = get_db()
    db.execute(
        "INSERT OR IGNORE INTO CircleMembers (circleId, userId) VALUES (?, ?)",
        (circle_id, user_id),
    )
    db.execute("DELETE FROM CircleRequests WHERE circleId = ? AND userId = ?", (circle_id, user_id))
    db.commit()


def remove_member(circle_id, user_id):
    # Also ends an SOS they had on in this circle
    db = get_db()
    db.execute("DELETE FROM CircleMembers WHERE circleId = ? AND userId = ?", (circle_id, user_id))
    db.execute(
        "DELETE FROM PlaceVisits WHERE userId = ? AND placeId IN"
        " (SELECT placeId FROM Places WHERE circleId = ?)",
        (user_id, circle_id),
    )
    db.execute(
        "UPDATE Alerts SET resolved = 1 WHERE circleId = ? AND userId = ?", (circle_id, user_id)
    )
    db.commit()


def delete_circle(circle_id):
    db = get_db()
    db.execute(
        "DELETE FROM PlaceVisits WHERE placeId IN (SELECT placeId FROM Places WHERE circleId = ?)",
        (circle_id,),
    )
    for table in ("Places", "Alerts", "CircleMembers", "CircleRequests"):
        db.execute("DELETE FROM " + table + " WHERE circleId = ?", (circle_id,))
    db.execute("DELETE FROM Circle WHERE circleId = ?", (circle_id,))
    db.commit()


def get_request(circle_id, user_id):
    return get_db().execute(
        "SELECT * FROM CircleRequests WHERE circleId = ? AND userId = ?", (circle_id, user_id)
    ).fetchone()


def add_request(circle_id, user_id, invited_by):
    db = get_db()
    db.execute(
        "INSERT OR IGNORE INTO CircleRequests (circleId, userId, invitedBy, time)"
        " VALUES (?, ?, ?, ?)",
        (circle_id, user_id, invited_by, now()),
    )
    db.commit()


def delete_request(circle_id, user_id):
    db = get_db()
    db.execute("DELETE FROM CircleRequests WHERE circleId = ? AND userId = ?", (circle_id, user_id))
    db.commit()


def get_join_requests(circle_id):
    # People who asked to join with the code and wait for the owner
    return get_db().execute(
        "SELECT User.userId, User.firstName, User.lastName FROM CircleRequests"
        " JOIN User USING (userId) WHERE circleId = ? AND invitedBy IS NULL ORDER BY time",
        (circle_id,),
    ).fetchall()


def get_my_requests(user_id):
    return get_db().execute(
        "SELECT CircleRequests.circleId, Circle.name, CircleRequests.invitedBy,"
        " User.firstName AS inviter FROM CircleRequests JOIN Circle USING (circleId)"
        " LEFT JOIN User ON User.userId = CircleRequests.invitedBy"
        " WHERE CircleRequests.userId = ? ORDER BY CircleRequests.time",
        (user_id,),
    ).fetchall()


def get_circle_members(circle_id, viewer_id):
    # Someone who paused sharing stays on the map at the last place they were seen,
    # marked as paused. Their battery and speed are hidden from the others.
    hidden = "(pauseSharing = 1 AND userId != ?1)"
    return get_db().execute(
        "SELECT userId, firstName, lastLatitude AS lat, lastLongitude AS lng,"
        " lastUpdated AS updated, pauseSharing AS paused,"
        " CASE WHEN " + hidden + " THEN NULL ELSE batteryLevel END AS battery,"
        " CASE WHEN " + hidden + " THEN NULL ELSE lastSpeed END AS speed"
        " FROM User JOIN CircleMembers USING (userId)"
        " WHERE CircleMembers.circleId = ?2 ORDER BY firstName",
        (viewer_id, circle_id),
    ).fetchall()


def shares_circle(user_a, user_b):
    row = get_db().execute(
        "SELECT 1 FROM CircleMembers a JOIN CircleMembers b ON a.circleId = b.circleId"
        " WHERE a.userId = ? AND b.userId = ? LIMIT 1",
        (user_a, user_b),
    ).fetchone()
    return row is not None


def get_settings(user_id):
    row = get_db().execute(
        "SELECT " + ", ".join(SETTINGS) + " FROM User WHERE userId = ?", (user_id,)
    ).fetchone()
    return {key: bool(row[key]) for key in SETTINGS}


def set_setting(user_id, key, value):
    if key not in SETTINGS:
        raise ValueError("Unknown setting: " + key)
    db = get_db()
    db.execute("UPDATE User SET " + key + " = ? WHERE userId = ?", (int(value), user_id))
    db.commit()


def update_account(user_id, first_name, last_name, email, phone):
    db = get_db()
    db.execute(
        "UPDATE User SET firstName = ?, lastName = ?, email = ?, phoneNumber = ?"
        " WHERE userId = ?",
        (first_name, last_name, email, phone, user_id),
    )
    db.commit()


def set_password(user_id, new_password):
    db = get_db()
    db.execute(
        "UPDATE User SET passwordHash = ? WHERE userId = ?",
        (generate_password_hash(new_password), user_id),
    )
    db.commit()


def get_user_places(user_id):
    # Every place in every circle this user belongs to.
    return get_db().execute(
        "SELECT Places.*, Circle.name AS circleName, Circle.ownerId AS ownerId"
        " FROM Places JOIN Circle USING (circleId)"
        " JOIN CircleMembers USING (circleId)"
        " WHERE CircleMembers.userId = ? ORDER BY Circle.name, Places.name",
        (user_id,),
    ).fetchall()


def get_circle_places(circle_id):
    return get_db().execute(
        "SELECT * FROM Places WHERE circleId = ? ORDER BY name", (circle_id,)
    ).fetchall()


def add_place(user_id, circle_id, name, address, lat, lng, radius):
    db = get_db()
    cur = db.execute(
        "INSERT INTO Places (userId, circleId, name, address, latitude, longitude, radius)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (user_id, circle_id, name, address, lat, lng, radius),
    )
    db.commit()
    return cur.lastrowid


# Only the person who made the place, or the circle's owner, can change or delete it.
CAN_CHANGE_PLACE = (
    "placeId = ? AND (userId = ? OR circleId IN (SELECT circleId FROM Circle WHERE ownerId = ?))"
)


def delete_place(place_id, user_id):
    db = get_db()
    db.execute(
        "DELETE FROM PlaceVisits WHERE placeId IN (SELECT placeId FROM Places WHERE "
        + CAN_CHANGE_PLACE + ")",
        (place_id, user_id, user_id),
    )
    cur = db.execute(
        "DELETE FROM Places WHERE " + CAN_CHANGE_PLACE, (place_id, user_id, user_id)
    )
    db.commit()
    return cur.rowcount > 0


def update_place(place_id, user_id, name, address, lat, lng, radius):
    db = get_db()
    cur = db.execute(
        "UPDATE Places SET name = ?, address = ?, latitude = ?, longitude = ?, radius = ?"
        " WHERE " + CAN_CHANGE_PLACE,
        (name, address, lat, lng, radius, place_id, user_id, user_id),
    )
    if cur.rowcount > 0:
        # It may have moved, so nobody is inside it until their next update says so
        db.execute("DELETE FROM PlaceVisits WHERE placeId = ?", (place_id,))
    db.commit()
    return cur.rowcount > 0


def add_alert(circle_id, user_id, lat, lng):
    db = get_db()
    db.execute(
        "INSERT INTO Alerts (circleId, userId, name, latitude, longitude, time)"
        " VALUES (?, ?, 'SOS', ?, ?, ?)",
        (circle_id, user_id, lat, lng, now()),
    )
    db.commit()


def resolve_alerts(user_id):
    # Ends this person's active SOS alerts and returns the circles they were sent to.
    db = get_db()
    circles = [
        r["circleId"]
        for r in db.execute(
            "SELECT DISTINCT circleId FROM Alerts WHERE userId = ? AND resolved = 0", (user_id,)
        )
    ]
    db.execute("UPDATE Alerts SET resolved = 1 WHERE userId = ? AND resolved = 0", (user_id,))
    db.commit()
    return circles


def get_active_alert(user_id, circle_id=None):
    # This person's SOS that has not been ended yet, if there is one
    sql = (
        "SELECT Alerts.*, Circle.name AS circleName FROM Alerts JOIN Circle USING (circleId)"
        " WHERE Alerts.userId = ? AND Alerts.resolved = 0"
    )
    values = [user_id]
    if circle_id is not None:
        sql += " AND Alerts.circleId = ?"
        values.append(circle_id)
    return get_db().execute(sql + " ORDER BY Alerts.time DESC", values).fetchone()


def get_alerts_for_me(user_id):
    # SOS alerts that are still on, from other people in any of my circles
    return get_db().execute(
        "SELECT Alerts.alertId, Alerts.latitude, Alerts.longitude, User.firstName,"
        " Circle.name AS circleName"
        " FROM Alerts JOIN User USING (userId) JOIN Circle USING (circleId)"
        " WHERE Alerts.resolved = 0 AND Alerts.userId != ?1 AND Alerts.circleId IN"
        " (SELECT circleId FROM CircleMembers WHERE userId = ?1)"
        " ORDER BY Alerts.time",
        (user_id,),
    ).fetchall()


def count_recent_alerts(user_id, minutes):
    since = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(timespec="seconds")
    return get_db().execute(
        "SELECT COUNT(*) FROM Alerts WHERE userId = ? AND time > ?", (user_id, since)
    ).fetchone()[0]


def update_alert_location(user_id, lat, lng):
    # While an SOS is on, its spot follows the person
    db = get_db()
    db.execute(
        "UPDATE Alerts SET latitude = ?, longitude = ? WHERE userId = ? AND resolved = 0",
        (lat, lng, user_id),
    )
    db.commit()


def get_alerts(circle_id):
    return get_db().execute(
        "SELECT User.userId, User.firstName, Alerts.name, Alerts.latitude, Alerts.longitude, Alerts.time"
        " FROM Alerts JOIN User USING (userId)"
        " WHERE Alerts.circleId = ? AND Alerts.resolved = 0"
        " ORDER BY Alerts.time DESC LIMIT 10",
        (circle_id,),
    ).fetchall()


def get_notifications(user_id, after=None):
    if after is None:
        return get_db().execute(
            "SELECT * FROM Notifications WHERE userId = ? ORDER BY notificationId DESC LIMIT 50",
            (user_id,),
        ).fetchall()
    return get_db().execute(
        "SELECT * FROM Notifications WHERE userId = ? AND notificationId > ?"
        " ORDER BY notificationId",
        (user_id, after),
    ).fetchall()


def count_unread_notifications(user_id):
    return get_db().execute(
        "SELECT COUNT(*) FROM Notifications WHERE userId = ? AND isRead = 0", (user_id,)
    ).fetchone()[0]


def mark_notifications_read(user_id):
    db = get_db()
    db.execute("UPDATE Notifications SET isRead = 1 WHERE userId = ?", (user_id,))
    db.commit()


def clear_notifications(user_id):
    db = get_db()
    db.execute("DELETE FROM Notifications WHERE userId = ?", (user_id,))
    db.commit()


def get_last_notification_id(user_id):
    row = get_db().execute(
        "SELECT MAX(notificationId) AS last FROM Notifications WHERE userId = ?", (user_id,)
    ).fetchone()
    return row["last"] or 0


def get_routes(user_id):
    return get_db().execute(
        "SELECT * FROM Routes WHERE userId = ? ORDER BY startTime DESC", (user_id,)
    ).fetchall()


def delete_route(route_id, user_id):
    # Only your own finished drives. The path points go with it.
    db = get_db()
    cur = db.execute(
        "DELETE FROM Routes WHERE routeId = ? AND userId = ? AND finished = 1",
        (route_id, user_id),
    )
    db.commit()
    return cur.rowcount > 0


def get_muted_circle_ids(user_id):
    rows = get_db().execute(
        "SELECT circleId FROM CircleMembers WHERE userId = ? AND muted = 1", (user_id,)
    ).fetchall()
    return [r["circleId"] for r in rows]


def set_circle_muted(circle_id, user_id, muted):
    db = get_db()
    db.execute(
        "UPDATE CircleMembers SET muted = ? WHERE circleId = ? AND userId = ?",
        (1 if muted else 0, circle_id, user_id),
    )
    db.commit()


def get_route(route_id):
    return get_db().execute("SELECT * FROM Routes WHERE routeId = ?", (route_id,)).fetchone()


def get_route_points(route_id):
    return get_db().execute(
        "SELECT latitude, longitude, speed FROM RoutePoints WHERE routeId = ? ORDER BY pointId",
        (route_id,),
    ).fetchall()
