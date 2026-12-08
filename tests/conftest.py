import itertools
import os
import sys
import tempfile
from pathlib import Path

import pytest

# The app reads its settings when it is imported, so point it at a throwaway
# folder first. The tests never touch the real database.
os.environ["SAFETYCIRCLES_DATA_DIR"] = tempfile.mkdtemp()
for name in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER", "DEBUG", "COOKIE_SECURE"):
    os.environ[name] = ""

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import app as site  # noqa: E402
import db  # noqa: E402
import sms  # noqa: E402
import tracking  # noqa: E402

ORIGIN = {"Origin": "http://localhost"}
counter = itertools.count(1)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    # Every test starts with empty tables and no texts or web lookups
    con = db.connect()
    for table in ("PlaceVisits", "RoutePoints", "Routes", "Notifications", "Alerts", "Places",
                  "CircleRequests", "CircleMembers", "Circle", "User"):
        con.execute("DELETE FROM " + table)
    con.commit()
    con.close()

    site.FAILED_LOGINS.clear()
    site.NEW_ACCOUNTS.clear()

    texts = []
    monkeypatch.setattr(sms, "send_later", lambda numbers, message: texts.append((list(numbers), message)))
    monkeypatch.setattr(tracking, "check_weather_later", lambda *args: None)
    monkeypatch.setattr(tracking, "fill_addresses_later", lambda *args: None)
    return texts


@pytest.fixture
def texts(fresh):
    return fresh


class Person:
    # A logged in browser. Its methods send JSON the way the real page does.
    def __init__(self, email, first):
        self.client = site.app.test_client()
        self.email = email
        self.first = first
        self.password = "longpassword1"

    def get(self, url):
        return self.client.get(url)

    def post(self, url, data=None):
        return self.client.post(url, json=data or {}, headers=ORIGIN)

    def put(self, url, data=None):
        return self.client.put(url, json=data or {}, headers=ORIGIN)

    def delete(self, url):
        return self.client.delete(url, headers=ORIGIN)

    def json(self, url):
        return self.client.get(url).get_json()

    @property
    def id(self):
        return self.json("/api/user")["userId"]

    def move(self, meters_north, base=(40.0, -90.0)):
        # Reports a location a number of meters north of a base point
        return self.post("/api/location", {"lat": base[0] + meters_north / 111195.0, "lng": base[1]})

    def messages(self):
        return [n["message"] for n in self.json("/api/notifications")["items"]]


def register_data(email, first="Test", phone=None, password="longpassword1"):
    n = next(counter)
    return {"firstName": first, "lastName": "Person", "email": email,
            "phoneNumber": phone or "+1555000%04d" % n, "password": password}


@pytest.fixture
def make_person():
    def make(first="Ann"):
        email = "%s%d@example.org" % (first.lower(), next(counter))
        person = Person(email, first)
        response = person.post("/api/register", register_data(email, first))
        assert response.status_code == 200, response.get_json()
        return person
    return make


@pytest.fixture
def circle_of(make_person):
    # An owner and a joined member in one circle: returns (owner, member, circleId)
    def make():
        owner, member = make_person("Owner"), make_person("Member")
        circle_id = owner.post("/api/circles", {"name": "Family"}).get_json()["circleId"]
        code = owner.json("/api/manage")["circles"][0]["code"]
        member.post("/api/circles/join", {"code": code})
        asking = owner.json("/api/manage")["circles"][0]["requests"][0]["userId"]
        owner.post("/api/circles/%d/requests/%d" % (circle_id, asking), {"accept": True})
        # Start with no notifications, so tests only see what they cause
        owner.delete("/api/notifications")
        member.delete("/api/notifications")
        return owner, member, circle_id
    return make
