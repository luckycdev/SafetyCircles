# Buttons in Settings that move the example people around, so every
# notification can be tried without a second phone. Safe to delete later.
import math
import random
from datetime import datetime, timedelta, timezone

import tracking

# Spots around St. Louis that the demo drives go between
SPOTS = [
    (38.627, -90.1994),    # downtown
    (38.5834, -90.4068),   # Kirkwood
    (38.6489, -90.3301),   # Clayton
    (38.6377, -90.2866),   # Forest Park
    (38.5926, -90.3573),   # Webster Groves
    (38.6086, -90.2000),   # Soulard
    (38.6631, -90.5771),   # Chesterfield
]


def person(db, first_name):
    return db.execute("SELECT * FROM User WHERE firstName = ?", (first_name,)).fetchone()


def run(db, action):
    if action in ("jessica-arrive", "jessica-leave"):
        jessica = person(db, "Jessica")
        place = db.execute(
            "SELECT Places.* FROM Places JOIN CircleMembers USING (circleId)"
            " WHERE CircleMembers.userId = ? LIMIT 1",
            (jessica["userId"],),
        ).fetchone()
        if place is None:
            raise ValueError("Create a place in the Family circle first.")
        if action == "jessica-arrive":
            tracking.record_location(db, jessica["userId"], place["latitude"], place["longitude"], 0)
            return "Jessica arrived at " + place["name"] + "."
        tracking.record_location(db, jessica["userId"], place["latitude"] + 0.05, place["longitude"], 0)
        return "Jessica moved away from " + place["name"] + "."

    if action == "vincent-drive":
        vincent = person(db, "Vincent")
        lat, lng = vincent["lastLatitude"], vincent["lastLongitude"]
        step = -0.008 if lat > 38.68 else 0.008
        start = datetime.now(timezone.utc) - timedelta(minutes=12)
        for minute in range(6):
            lat += step
            tracking.record_location(db, vincent["userId"], lat, lng, 33, None, start + timedelta(minutes=minute))
        # Stopped for two minutes, which ends the drive
        tracking.record_location(db, vincent["userId"], lat, lng, 0, None, start + timedelta(minutes=8))
        return "Vincent drove about 3 miles and stopped."

    if action == "victoria-battery":
        victoria = person(db, "Victoria")
        level = 80 if victoria["batteryLevel"] <= tracking.LOW_BATTERY else 15
        tracking.record_location(
            db, victoria["userId"], victoria["lastLatitude"], victoria["lastLongitude"], 0, level
        )
        return "Victoria's battery is now " + str(level) + "%."

    raise ValueError("Unknown demo action.")


def add_example_routes(db):
    # A few past drives for everyone, so the route history has something in it.
    if db.execute("SELECT COUNT(*) FROM RoutePoints").fetchone()[0] > 0:
        return
    rng = random.Random(7)
    now = datetime.now(timezone.utc)
    for user in db.execute("SELECT userId FROM User").fetchall():
        for days_ago in sorted(rng.sample(range(1, 55), 6)):
            start = now - timedelta(days=days_ago, hours=rng.randint(0, 10), minutes=rng.randint(0, 59))
            a, b = rng.sample(SPOTS, 2)
            add_example_drive(db, user["userId"], a, b, start, rng)
    db.commit()


def add_example_drive(db, user_id, a, b, start, rng):
    steps = rng.randint(12, 20)
    # A bend in the road: push the middle of the path to one side
    bend = rng.uniform(-0.2, 0.2)
    path = []
    for i in range(steps + 1):
        t = i / steps
        side = math.sin(math.pi * t) * bend
        path.append((
            a[0] + (b[0] - a[0]) * t - (b[1] - a[1]) * side,
            a[1] + (b[1] - a[1]) * t + (b[0] - a[0]) * side,
        ))

    legs = [
        tracking.miles_between(before[0], before[1], after[0], after[1])
        for before, after in zip(path, path[1:])
    ]
    miles = sum(legs)

    # The drive takes as long as its length needs at a normal average speed
    seconds = int(miles / rng.uniform(22, 42) * 3600)
    speeds = [0] + [leg / (seconds / steps) * 3600 * rng.uniform(0.85, 1.15) for leg in legs]

    stamp = lambda offset: (start + timedelta(seconds=offset)).isoformat(timespec="seconds")
    route_id = db.execute(
        "INSERT INTO Routes (userId, startingLat, startingLong, endLat, endLong, secondsTaken,"
        " distanceMiles, topSpeed, startTime, endTime, lastMoving, finished)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
        (user_id, a[0], a[1], b[0], b[1], seconds, miles, max(speeds),
         stamp(0), stamp(seconds), stamp(seconds)),
    ).lastrowid
    for i, (lat, lng) in enumerate(path):
        tracking.add_route_point(db, route_id, lat, lng, stamp(seconds * i / steps), speeds[i])
