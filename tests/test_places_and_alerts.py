import db
import tracking
from conftest import site

HOME = {"name": "Home", "radius": 100, "lat": 40.0, "lng": -90.0, "address": "1 Main St"}


def add_place(owner, circle_id, **changes):
    return owner.post("/api/places", {**HOME, "circleId": circle_id, **changes})


def test_create_list_and_check_places(circle_of, make_person):
    owner, member, circle_id = circle_of()
    assert add_place(owner, circle_id).status_code == 200
    assert add_place(owner, circle_id, name=" ").status_code == 400
    assert add_place(owner, circle_id, radius=5).status_code == 400
    assert add_place(owner, circle_id, radius=99999).status_code == 400
    assert add_place(owner, circle_id, lat=200).status_code == 400
    assert add_place(make_person("Stranger"), circle_id).status_code == 400

    seen = member.json("/api/places")
    assert len(seen) == 1 and seen[0]["lat"] == 40.0 and seen[0]["radius"] == 100


def test_edit_and_delete_places(circle_of, make_person):
    owner, member, circle_id = circle_of()
    place_id = add_place(member, circle_id).get_json()["placeId"]
    url = "/api/places/%d" % place_id
    change = {"name": "Home 2", "radius": 200, "lat": 40.01, "lng": -90.0, "address": "new"}

    # The person who made it and the circle's owner can change it, other people can't
    stranger = make_person("Stranger")
    assert stranger.put(url, change).status_code == 404
    assert stranger.delete(url).status_code == 404
    assert owner.put(url, {**change, "radius": 1}).status_code == 400
    assert owner.put(url, change).status_code == 200
    seen = member.json("/api/places")[0]
    assert (seen["name"], seen["radius"], seen["address"]) == ("Home 2", 200, "new")

    assert owner.delete(url).status_code == 200
    assert member.json("/api/places") == []


def test_arrival_and_departure_without_repeats(circle_of):
    owner, member, circle_id = circle_of()
    add_place(owner, circle_id)
    member.messages()

    owner.move(1000)           # far away
    owner.move(50)             # arrives
    assert len(member.messages()) == 1
    for meters in (110, 90, 115, 95, 125):   # wobbling around the edge
        owner.move(meters)
    assert len(member.messages()) == 1
    owner.move(200)            # really leaves
    messages = member.messages()
    assert len(messages) == 2 and messages[0].endswith("left Home")
    owner.move(205)
    assert len(member.messages()) == 2
    owner.move(60)
    assert member.messages()[0].endswith("arrived at Home")


def test_arrival_notifications_can_be_turned_off(circle_of):
    owner, member, circle_id = circle_of()
    add_place(owner, circle_id)
    member.post("/api/settings", {"setting": "arrivalNotifications", "value": False})
    owner.move(1000)
    owner.move(50)
    assert member.messages() == []


def test_muting_a_circle(circle_of, make_person):
    owner, member, circle_id = circle_of()
    add_place(owner, circle_id)
    url = "/api/circles/%d/mute" % circle_id

    assert make_person("Stranger").post(url, {"muted": True}).status_code == 404
    member.post(url, {"muted": True})
    assert member.json("/api/manage")["circles"][0]["muted"] is True
    assert owner.json("/api/manage")["circles"][0]["muted"] is False

    owner.move(1000)
    owner.move(50)
    assert member.messages() == []

    member.post(url, {"muted": False})
    owner.move(1000)
    owner.move(50)
    assert len(member.messages()) == 2


def test_sos_reaches_everyone_even_if_muted(circle_of, texts):
    owner, member, circle_id = circle_of()
    member.post("/api/circles/%d/mute" % circle_id, {"muted": True})

    started = owner.post("/api/alerts", {"circleId": circle_id, "lat": 40.0, "lng": -90.0})
    assert started.status_code == 200
    assert any("SOS" in m for m in member.messages())
    assert len(member.json("/api/alerts/active")["items"]) == 1

    # The text has the name, circle and a Google Maps link, and goes to the other member only
    numbers, text = texts[-1]
    assert numbers == [member.json("/api/account")["phoneNumber"]]
    assert "Owner" in text and "Family" in text and "google.com/maps" in text and "40.0" in text

    # A second press doesn't send everyone another text
    count = len(texts)
    assert owner.post("/api/alerts", {"circleId": circle_id}).get_json()["already"] is True
    assert len(texts) == count

    owner.post("/api/alerts/resolve")
    assert member.json("/api/alerts/active")["items"] == []
    assert any("ended" in m for m in member.messages())


def test_sos_without_location_and_for_strangers(circle_of, make_person, texts):
    owner, member, circle_id = circle_of()
    assert owner.post("/api/alerts", {"circleId": circle_id}).status_code == 200
    assert "not available yet" in texts[-1][1]
    assert make_person("Stranger").post("/api/alerts", {"circleId": circle_id}).status_code == 404


def test_sos_is_limited_per_hour(circle_of):
    owner, member, circle_id = circle_of()
    codes = []
    for _ in range(site.MAX_SOS_PER_HOUR + 2):
        codes.append(owner.post("/api/alerts", {"circleId": circle_id}).status_code)
        owner.post("/api/alerts/resolve")
    assert 429 in codes


def test_bad_numbers_do_not_crash_location(make_person):
    ann = make_person("Ann")
    for bad in ("nan", "inf", "abc", None, -5, 500):
        assert ann.post("/api/location", {"lat": 40, "lng": -90, "battery": bad, "speed": bad}).status_code < 500
    assert ann.post("/api/location", {"lat": 999, "lng": 0}).status_code == 400
    assert ann.post("/api/location", {"lat": "x", "lng": 0}).status_code == 400


def test_pausing_sharing_hides_you(circle_of):
    owner, member, circle_id = circle_of()
    owner.move(50)
    owner.post("/api/settings", {"setting": "pauseSharing", "value": True})
    assert owner.move(60).get_json()["paused"] is True
    people = member.json("/api/circles/%d" % circle_id)["members"]
    me_as_seen = [p for p in people if p["firstName"] == "Owner"][0]
    assert me_as_seen["lat"] is None or me_as_seen.get("paused")


def test_low_battery_alert_once(circle_of):
    owner, member, circle_id = circle_of()
    owner.post("/api/location", {"lat": 40, "lng": -90, "battery": 50})
    owner.post("/api/location", {"lat": 40, "lng": -90, "battery": 15})
    owner.post("/api/location", {"lat": 40, "lng": -90, "battery": 14})
    assert [m for m in member.messages() if "battery" in m] == ["Owner's battery is at 15%"]


def test_notifications_unread_read_clear(circle_of):
    owner, member, circle_id = circle_of()
    add_place(owner, circle_id)
    member.post("/api/notifications/read")
    owner.move(1000)
    owner.move(50)

    data = member.json("/api/notifications")
    assert data["unread"] == 1 and data["items"][0]["read"] is False
    assert member.json("/api/notifications?after=%d" % (data["lastId"] - 1))["unread"] == 1

    member.post("/api/notifications/read")
    data = member.json("/api/notifications")
    assert data["unread"] == 0 and data["items"][0]["read"] is True

    # Clearing only clears your own
    owner_count = len(owner.messages())
    assert member.delete("/api/notifications").status_code == 200
    assert member.messages() == [] and len(owner.messages()) == owner_count


def test_old_notifications_and_drives_are_deleted(make_person):
    ann = make_person("Ann")
    con = db.connect()
    user_id = ann.id
    con.execute("INSERT INTO Notifications (userId, type, message, time) VALUES (?, 'x', 'ancient', '2020-01-01T00:00:00+00:00')", (user_id,))
    con.execute("INSERT INTO Notifications (userId, type, message, time) VALUES (?, 'x', 'new', ?)", (user_id, db.now()))
    con.commit()
    tracking.delete_old_routes(con)
    assert ann.messages() == ["new"]


def test_deleting_your_own_finished_drives(circle_of):
    owner, member, circle_id = circle_of()
    con = db.connect()
    now = db.now()

    def drive(user_id, finished):
        cur = con.execute(
            "INSERT INTO Routes (userId, startingLat, startingLong, endLat, endLong, secondsTaken,"
            " distanceMiles, topSpeed, startTime, endTime, finished, lastMoving)"
            " VALUES (?, 1, 1, 2, 2, 60, 1, 30, ?, ?, ?, ?)", (user_id, now, now, finished, now))
        con.execute("INSERT INTO RoutePoints (routeId, latitude, longitude, time) VALUES (?, 1, 1, ?)", (cur.lastrowid, now))
        con.commit()
        return cur.lastrowid

    owner_id = owner.id
    done, live = drive(owner_id, 1), drive(owner_id, 0)
    assert owner.json("/api/users/%d/routes" % owner_id)["mine"] is True
    assert member.json("/api/users/%d/routes" % owner_id)["mine"] is False

    assert member.delete("/api/routes/%d" % done).status_code == 404
    assert owner.delete("/api/routes/%d" % live).status_code == 404
    assert owner.delete("/api/routes/%d" % done).status_code == 200
    assert con.execute("SELECT COUNT(*) FROM RoutePoints WHERE routeId = ?", (done,)).fetchone()[0] == 0
    assert member.get("/api/routes/%d" % done).status_code == 404


def test_other_people_cannot_see_my_drives(circle_of, make_person):
    owner, member, circle_id = circle_of()
    stranger = make_person("Stranger")
    assert stranger.get("/api/users/%d/routes" % owner.id).status_code == 404
    assert stranger.get("/api/circles/%d" % circle_id).status_code == 404


# ---- the settings page

def drive_finished(person):
    # Makes a drive long enough to count and ends it
    con = db.connect()
    now = db.now()
    cur = con.execute(
        "INSERT INTO Routes (userId, startingLat, startingLong, endLat, endLong, secondsTaken,"
        " distanceMiles, topSpeed, startTime, endTime, finished, lastMoving)"
        " VALUES (?, 1, 1, 2, 2, 600, 3, 30, ?, ?, 0, ?)", (person.id, now, now, now))
    con.commit()
    tracking.finish_route(con, cur.lastrowid)
    con.commit()


def test_settings_are_saved_and_checked(make_person):
    ann = make_person("Ann")
    settings = ann.json("/api/settings")
    assert all(settings[name] is False for name in ("pauseSharing",))
    assert all(settings[name] is True for name in (
        "arrivalNotifications", "lowBatteryNotifications",
        "completedDriveNotifications", "severeWeatherNotifications"))
    assert ann.post("/api/settings", {"setting": "pauseSharing", "value": True}).status_code == 200
    assert ann.json("/api/settings")["pauseSharing"] is True
    assert ann.post("/api/settings", {"setting": "passwordHash", "value": True}).status_code == 400


def test_low_battery_setting(circle_of):
    owner, member, circle_id = circle_of()
    member.post("/api/settings", {"setting": "lowBatteryNotifications", "value": False})
    owner.post("/api/location", {"lat": 40, "lng": -90, "battery": 50})
    owner.post("/api/location", {"lat": 40, "lng": -90, "battery": 10})
    assert member.messages() == []


def test_completed_drive_setting(circle_of):
    owner, member, circle_id = circle_of()
    drive_finished(owner)
    assert any("finished a drive" in m for m in member.messages())

    member.delete("/api/notifications")
    member.post("/api/settings", {"setting": "completedDriveNotifications", "value": False})
    drive_finished(owner)
    assert member.messages() == []


def test_paused_people_do_not_announce_drives_or_show_on_the_map(circle_of):
    owner, member, circle_id = circle_of()
    owner.post("/api/location", {"lat": 40.0, "lng": -90.0, "battery": 80, "speed": 20})
    owner.post("/api/settings", {"setting": "pauseSharing", "value": True})
    owner.post("/api/location", {"lat": 41.0, "lng": -91.0, "battery": 70})
    drive_finished(owner)
    assert member.messages() == []

    # The map keeps the spot they were last seen, marked paused, and hides the rest
    seen = [p for p in member.json("/api/circles/%d" % circle_id)["members"] if p["firstName"] == "Owner"][0]
    assert seen["paused"] is True
    assert (seen["lat"], seen["lng"]) == (40.0, -90.0)
    assert seen["battery"] is None and seen["speed"] is None


def test_severe_weather_setting(circle_of, monkeypatch):
    asked = []
    monkeypatch.setattr(tracking, "check_weather_later", lambda *args: asked.append(args))
    owner, member, circle_id = circle_of()
    owner.move(10)
    assert len(asked) == 1
    owner.post("/api/settings", {"setting": "severeWeatherNotifications", "value": False})
    owner.move(20)
    assert len(asked) == 1


def test_weather_alerts_are_notified_once(make_person):
    ann = make_person("Ann")
    con = db.connect()
    for _ in range(2):
        tracking.notify(con, [ann.id], "weather", "Storm warning", key="alert-1")
    con.commit()
    assert ann.messages() == ["Storm warning"]
