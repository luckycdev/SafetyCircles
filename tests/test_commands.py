import sys

import commands
import db
from conftest import site

OLD_ARGV = list(sys.argv)


def run(*args):
    commands.run(list(args), site.app, site.valid_email)


def test_createuser_and_login(capsys, monkeypatch):
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "longpassword1")
    run("createuser", "--first", "Ann", "--last", "Lee", "--email", "Ann@Example.org", "--phone", "5551230000")
    assert "Created" in capsys.readouterr().out

    visitor = site.app.test_client()
    ok = visitor.post("/api/login", json={"email": "ann@example.org", "password": "longpassword1"},
                      headers={"Origin": "http://localhost"})
    assert ok.status_code == 200


def test_createuser_refuses_bad_or_duplicate_details(monkeypatch):
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "longpassword1")
    args = ["createuser", "--first", "Ann", "--last", "Lee", "--email", "ann@example.org", "--phone", "5551230000"]
    run(*args)
    for change in (["--email", "nope"], ["--phone", "12"], ["--phone", "5559990000"]):
        try:
            run(*args, *change)
        except SystemExit as stop:
            assert stop.code
        else:
            raise AssertionError("it should have refused " + str(change))


def test_hyphenated_names_work_too(capsys, monkeypatch):
    run("list-users")
    assert "0 accounts" in capsys.readouterr().out


def test_listusers_and_setpassword(make_person, capsys, monkeypatch):
    ann = make_person("Ann")
    run("listusers")
    assert ann.email in capsys.readouterr().out

    monkeypatch.setattr("getpass.getpass", lambda prompt="": "brandnewpass1")
    run("setpassword", ann.email)
    # The old login stops working and the new password works
    assert ann.get("/api/user").status_code == 401
    fresh = site.app.test_client()
    body = {"email": ann.email, "password": "brandnewpass1"}
    assert fresh.post("/api/login", json=body, headers={"Origin": "http://localhost"}).status_code == 200


def test_deleteuser_removes_everything_and_hands_over_circles(circle_of, capsys):
    owner, member, circle_id = circle_of()
    owner.post("/api/places", {"name": "Home", "circleId": circle_id, "radius": 100, "lat": 40, "lng": -90})
    owner.post("/api/alerts", {"circleId": circle_id})
    owner_email = owner.email

    run("deleteuser", owner_email, "--yes")

    assert db.connect().execute("SELECT COUNT(*) FROM User WHERE email = ?", (owner_email,)).fetchone()[0] == 0
    # The member is still there and now owns the circle
    circles = member.json("/api/manage")["circles"]
    assert len(circles) == 1 and circles[0]["isOwner"] is True
    con = db.connect()
    for table in ("Places", "Alerts"):
        assert con.execute("SELECT COUNT(*) FROM " + table).fetchone()[0] == 0


def test_deleting_the_only_member_deletes_the_circle(make_person):
    ann = make_person("Ann")
    ann.post("/api/circles", {"name": "Solo"})
    run("deleteuser", ann.email, "--yes")
    assert db.connect().execute("SELECT COUNT(*) FROM Circle").fetchone()[0] == 0


def test_deleteuser_asks_first(make_person, monkeypatch):
    ann = make_person("Ann")
    monkeypatch.setattr("builtins.input", lambda prompt="": "no")
    try:
        run("deleteuser", ann.email)
    except SystemExit:
        pass
    assert ann.get("/api/user").status_code == 200


def test_unknown_email(capsys):
    try:
        run("deleteuser", "nobody@example.org", "--yes")
    except SystemExit as stop:
        assert "No account" in str(stop.code)


def test_backup(tmp_path):
    target = tmp_path / "copy.db"
    run("backup", str(target))
    assert target.exists() and target.stat().st_size > 0
