# What happens when someone's phone reports a new location:
# arrival/departure alerts, low battery alerts, drive tracking and weather alerts.
import json
import math
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.request import Request, urlopen

import db as database

DRIVE_MPH = 10        # at or above this speed someone counts as driving
STOPPED_MPH = 3       # below this speed someone counts as stopped
STOP_SECONDS = 120    # stopped for this long ends a drive
GAP_SECONDS = 180     # no updates for this long also ends a drive
MIN_DRIVE_MILES = 0.1
ROUTE_DAYS = 60       # drives older than this are deleted
POINT_METERS = 15     # a path point is saved after moving this far
LOW_BATTERY = 20
NOTIFICATION_DAYS = 30  # notifications older than this are deleted
PLACE_BUFFER = 30     # meters past a place's edge before someone counts as gone
WEATHER_EVERY = 600   # seconds between weather checks for one person


def meters_between(lat1, lng1, lat2, lng2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371000 * 2 * math.asin(math.sqrt(a))


def miles_between(lat1, lng1, lat2, lng2):
    return meters_between(lat1, lng1, lat2, lng2) / 1609.344


def seconds_since(iso):
    return (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).total_seconds()


def notify(db, user_ids, kind, message, key=None):
    for user_id in user_ids:
        db.execute(
            "INSERT OR IGNORE INTO Notifications (userId, type, message, time, uniqueKey)"
            " VALUES (?, ?, ?, ?, ?)",
            (user_id, kind, message, database.now(), key),
        )


def only_if_on(db, user_ids, setting):
    # Keeps the people who have this notification turned on.
    if setting not in database.SETTINGS or not user_ids:
        return []
    marks = ",".join("?" * len(user_ids))
    rows = db.execute(
        "SELECT userId FROM User WHERE " + setting + " = 1 AND userId IN (" + marks + ")",
        list(user_ids),
    ).fetchall()
    return [r["userId"] for r in rows]


def circle_member_ids(db, circle_id, except_id, skip_muted=False):
    # skip_muted leaves out people who muted this circle's notifications.
    # An SOS never skips anyone.
    rows = db.execute(
        "SELECT userId FROM CircleMembers WHERE circleId = ? AND userId != ?"
        + (" AND muted = 0" if skip_muted else ""),
        (circle_id, except_id),
    ).fetchall()
    return [r["userId"] for r in rows]


def circle_phones(db, circle_id, except_id):
    rows = db.execute(
        "SELECT phoneNumber FROM User JOIN CircleMembers USING (userId)"
        " WHERE circleId = ? AND userId != ? AND phoneNumber != ''",
        (circle_id, except_id),
    ).fetchall()
    return [r["phoneNumber"] for r in rows]


def circle_mate_ids(db, user_id):
    # People who share a circle with this user and have not muted it.
    # Someone in two shared circles only needs one of them unmuted.
    rows = db.execute(
        "SELECT DISTINCT b.userId FROM CircleMembers a JOIN CircleMembers b"
        " ON a.circleId = b.circleId WHERE a.userId = ? AND b.userId != ? AND b.muted = 0",
        (user_id, user_id),
    ).fetchall()
    return [r["userId"] for r in rows]


def record_location(db, user_id, lat, lng, speed=None, battery=None, when=None):
    """Saves a new location (speed in mph, battery in percent) and reacts to it."""
    when = when or datetime.now(timezone.utc)
    user = db.execute("SELECT * FROM User WHERE userId = ?", (user_id,)).fetchone()
    had_location = user["lastLatitude"] is not None

    # Some devices report no speed, so work it out from the last position.
    if speed is None and had_location and user["lastUpdated"]:
        seconds = (when - datetime.fromisoformat(user["lastUpdated"])).total_seconds()
        if 1 <= seconds <= 120:
            miles = miles_between(user["lastLatitude"], user["lastLongitude"], lat, lng)
            speed = miles / seconds * 3600

    db.execute(
        "UPDATE User SET lastLatitude = ?, lastLongitude = ?, lastUpdated = ?, lastSpeed = ?,"
        " batteryLevel = COALESCE(?, batteryLevel) WHERE userId = ?",
        (lat, lng, when.isoformat(timespec="seconds"), speed, battery, user_id),
    )

    if had_location:
        check_places(db, user, lat, lng)
    check_battery(db, user, battery)
    update_route(db, user, lat, lng, speed, when)
    db.commit()


def check_places(db, user, lat, lng):
    places = db.execute(
        "SELECT Places.* FROM Places JOIN CircleMembers USING (circleId)"
        " WHERE CircleMembers.userId = ?",
        (user["userId"],),
    ).fetchall()
    for place in places:
        distance = meters_between(lat, lng, place["latitude"], place["longitude"])
        visit = db.execute(
            "SELECT inside FROM PlaceVisits WHERE placeId = ? AND userId = ?",
            (place["placeId"], user["userId"]),
        ).fetchone()

        if visit is not None:
            inside = bool(visit["inside"])
        else:
            # First time for this place, so start from where they were before
            inside = meters_between(
                user["lastLatitude"], user["lastLongitude"], place["latitude"], place["longitude"]
            ) <= place["radius"]

        # Coming in counts at the edge, going out only counts a little past it,
        # so a GPS that wobbles at the edge doesn't keep sending alerts.
        leave_at = place["radius"] + max(PLACE_BUFFER, place["radius"] * 0.25)
        if inside and distance > leave_at:
            now_inside = False
        elif not inside and distance <= place["radius"]:
            now_inside = True
        else:
            now_inside = inside

        if visit is None or now_inside != inside:
            db.execute(
                "INSERT OR REPLACE INTO PlaceVisits (placeId, userId, inside) VALUES (?, ?, ?)",
                (place["placeId"], user["userId"], int(now_inside)),
            )
        if now_inside == inside:
            continue

        verb = "arrived at" if now_inside else "left"
        others = circle_member_ids(db, place["circleId"], user["userId"], skip_muted=True)
        notify(
            db,
            only_if_on(db, others, "arrivalNotifications"),
            "place",
            user["firstName"] + " " + verb + " " + place["name"],
        )


def check_battery(db, user, battery):
    old = user["batteryLevel"]
    if battery is None or old is None or not (old > LOW_BATTERY >= battery):
        return
    ids = only_if_on(db, circle_mate_ids(db, user["userId"]), "lowBatteryNotifications")
    notify(db, ids, "battery", user["firstName"] + "'s battery is at " + str(battery) + "%")


def update_route(db, user, lat, lng, speed, when):
    user_id = user["userId"]
    stamp = when.isoformat(timespec="seconds")
    route = db.execute(
        "SELECT * FROM Routes WHERE userId = ? AND finished = 0", (user_id,)
    ).fetchone()

    # Updates stopped coming, so that drive is over.
    if route is not None:
        gap = (when - datetime.fromisoformat(route["endTime"])).total_seconds()
        if gap > GAP_SECONDS:
            finish_route(db, route["routeId"])
            route = None

    if route is None:
        if speed is not None and speed >= DRIVE_MPH:
            cur = db.execute(
                "INSERT INTO Routes (userId, startingLat, startingLong, endLat, endLong,"
                " secondsTaken, distanceMiles, topSpeed, startTime, endTime, lastMoving)"
                " VALUES (?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?)",
                (user_id, lat, lng, lat, lng, speed, stamp, stamp, stamp),
            )
            add_route_point(db, cur.lastrowid, lat, lng, stamp, speed)
        return

    miles = route["distanceMiles"] + miles_between(route["endLat"], route["endLong"], lat, lng)
    moving = speed is not None and speed >= STOPPED_MPH
    last_moving = stamp if moving else route["lastMoving"]
    seconds = int((when - datetime.fromisoformat(route["startTime"])).total_seconds())
    db.execute(
        "UPDATE Routes SET endLat = ?, endLong = ?, endTime = ?, secondsTaken = ?,"
        " distanceMiles = ?, topSpeed = ?, lastMoving = ? WHERE routeId = ?",
        (lat, lng, stamp, seconds, miles, max(route["topSpeed"], speed or 0),
         last_moving, route["routeId"]),
    )

    last = last_route_point(db, route["routeId"])
    if last is None or meters_between(last["latitude"], last["longitude"], lat, lng) >= POINT_METERS:
        add_route_point(db, route["routeId"], lat, lng, stamp, speed)

    stopped_for = (when - datetime.fromisoformat(last_moving)).total_seconds()
    if stopped_for >= STOP_SECONDS:
        finish_route(db, route["routeId"])


def add_route_point(db, route_id, lat, lng, stamp, speed):
    db.execute(
        "INSERT INTO RoutePoints (routeId, latitude, longitude, time, speed)"
        " VALUES (?, ?, ?, ?, ?)",
        (route_id, lat, lng, stamp, speed),
    )


def last_route_point(db, route_id):
    return db.execute(
        "SELECT * FROM RoutePoints WHERE routeId = ? ORDER BY pointId DESC LIMIT 1",
        (route_id,),
    ).fetchone()


def finish_route(db, route_id):
    route = db.execute(
        "SELECT Routes.*, User.firstName FROM Routes JOIN User USING (userId)"
        " WHERE routeId = ?",
        (route_id,),
    ).fetchone()
    if route["distanceMiles"] < MIN_DRIVE_MILES:
        db.execute("DELETE FROM Routes WHERE routeId = ?", (route_id,))
        return
    db.execute("UPDATE Routes SET finished = 1 WHERE routeId = ?", (route_id,))
    # Make sure the path ends where the drive ended
    last = last_route_point(db, route_id)
    if last is None or meters_between(last["latitude"], last["longitude"], route["endLat"], route["endLong"]) >= 1:
        add_route_point(db, route_id, route["endLat"], route["endLong"], route["endTime"], None)
    minutes = max(1, round(route["secondsTaken"] / 60))
    paused = db.execute("SELECT pauseSharing FROM User WHERE userId = ?", (route["userId"],)).fetchone()
    if paused["pauseSharing"]:
        return  # Nobody hears about the drive of someone who paused sharing
    ids = only_if_on(db, circle_mate_ids(db, route["userId"]), "completedDriveNotifications")
    notify(
        db,
        ids,
        "drive",
        "%s finished a drive (%.1f mi, %d min)" % (route["firstName"], route["distanceMiles"], minutes),
    )


last_cleanup = 0


def delete_old_routes(db):
    # The path points are deleted along with their route.
    cutoff = datetime.now(timezone.utc) - timedelta(days=ROUTE_DAYS)
    db.execute("DELETE FROM Routes WHERE startTime < ?", (cutoff.isoformat(timespec="seconds"),))
    # Old notifications and place states of places that are gone
    old = datetime.now(timezone.utc) - timedelta(days=NOTIFICATION_DAYS)
    db.execute("DELETE FROM Notifications WHERE time < ?", (old.isoformat(timespec="seconds"),))
    db.execute("DELETE FROM PlaceVisits WHERE placeId NOT IN (SELECT placeId FROM Places)")
    db.commit()


def finish_stale_routes(db):
    global last_cleanup
    if time.time() - last_cleanup > 3600:
        last_cleanup = time.time()
        delete_old_routes(db)

    # A phone that went quiet never sends the update that ends its drive.
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=GAP_SECONDS)
    old = db.execute(
        "SELECT routeId FROM Routes WHERE finished = 0 AND endTime < ?",
        (cutoff.isoformat(timespec="seconds"),),
    ).fetchall()
    for row in old:
        finish_route(db, row["routeId"])
    db.commit()


last_address_try = 0
address_thread = None


def reverse_geocode(lat, lng):
    # Turns coordinates into a street address using OpenStreetMap's Nominatim
    request = Request(
        "https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=18&lat=%.6f&lon=%.6f" % (lat, lng),
        headers={"User-Agent": "SafetyCircles school project"},
    )
    try:
        with urlopen(request, timeout=8) as response:
            data = json.load(response)
    except Exception:
        return None

    parts = data.get("address", {})
    street = " ".join(x for x in (parts.get("house_number"), parts.get("road")) if x)
    town = parts.get("city") or parts.get("town") or parts.get("village") or parts.get("suburb")
    text = ", ".join(x for x in (street, town) if x)
    return (text or data.get("display_name") or "")[:250] or None


def fill_addresses_later():
    # Looks up missing route addresses in the background, one lookup per second
    global last_address_try, address_thread
    if address_thread is not None and address_thread.is_alive():
        return
    if time.time() - last_address_try < 30:
        return
    last_address_try = time.time()
    address_thread = threading.Thread(target=fill_addresses, daemon=True)
    address_thread.start()


def fill_addresses():
    db = database.connect()
    try:
        rows = db.execute(
            "SELECT routeId, startingLat, startingLong, endLat, endLong, finished,"
            " startAddress, endAddress FROM Routes"
            " WHERE startAddress IS NULL OR (finished = 1 AND endAddress IS NULL)"
            " ORDER BY startTime DESC LIMIT 20"
        ).fetchall()
        for row in rows:
            if row["startAddress"] is None:
                found = reverse_geocode(row["startingLat"], row["startingLong"])
                if found is None:
                    return
                db.execute("UPDATE Routes SET startAddress = ? WHERE routeId = ?", (found, row["routeId"]))
                db.commit()
                time.sleep(1.1)
            if row["finished"] and row["endAddress"] is None:
                found = reverse_geocode(row["endLat"], row["endLong"])
                if found is None:
                    return
                db.execute("UPDATE Routes SET endAddress = ? WHERE routeId = ?", (found, row["routeId"]))
                db.commit()
                time.sleep(1.1)
    finally:
        db.close()



last_weather_check = {}


def check_weather_later(user_id, lat, lng):
    # Asks the National Weather Service in the background, at most every 10 minutes.
    if time.time() - last_weather_check.get(user_id, 0) < WEATHER_EVERY:
        return
    last_weather_check[user_id] = time.time()
    threading.Thread(target=check_weather, args=(user_id, lat, lng), daemon=True).start()


def check_weather(user_id, lat, lng):
    request = Request(
        "https://api.weather.gov/alerts/active?point=%.4f,%.4f" % (lat, lng),
        headers={"User-Agent": "SafetyCircles school project", "Accept": "application/geo+json"},
    )
    try:
        with urlopen(request, timeout=8) as response:
            alerts = json.load(response)["features"]
    except Exception:
        return

    db = database.connect()
    try:
        for alert in alerts:
            info = alert["properties"]
            if info.get("severity") not in ("Severe", "Extreme"):
                continue
            message = info["event"] + ": " + (info.get("headline") or "")
            # The alert id is the key, so the same alert is only sent once.
            notify(db, [user_id], "weather", message[:250], key=alert["id"])
        db.commit()
    finally:
        db.close()
