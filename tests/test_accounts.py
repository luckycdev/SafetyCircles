from conftest import ORIGIN, Person, register_data, site


def test_register_and_use_session(make_person):
    ann = make_person("Ann")
    assert ann.get("/api/user").status_code == 200


def test_pages_need_login(client=None):
    visitor = site.app.test_client()
    assert visitor.get("/api/user").status_code == 401
    assert visitor.get("/api/circles/1").status_code == 401
    assert "Log in" in visitor.get("/").get_data(as_text=True)


def test_register_checks_input():
    visitor = site.app.test_client()
    def attempt(**changes):
        data = {**register_data("new@example.org"), **changes}
        return visitor.post("/api/register", json=data, headers=ORIGIN).status_code

    assert attempt(password="short") == 400
    assert attempt(password="x" * 129) == 400
    assert attempt(email="not-an-email") == 400
    assert attempt(phoneNumber="abc") == 400
    assert attempt(firstName="") == 400
    assert attempt(lastName="x" * 51) == 400
    assert attempt() == 200


def test_duplicate_email_and_phone(make_person):
    ann = make_person("Ann")
    visitor = site.app.test_client()
    taken = register_data(ann.email)
    assert visitor.post("/api/register", json=taken, headers=ORIGIN).status_code == 409

    phone = ann.json("/api/account")["phoneNumber"]
    other = register_data("other@example.org", phone=phone)
    assert visitor.post("/api/register", json=other, headers=ORIGIN).status_code == 409


def test_login_and_wrong_password(make_person):
    ann = make_person("Ann")
    visitor = Person(ann.email, "Ann")
    wrong = visitor.post("/api/login", {"email": ann.email, "password": "nope"})
    unknown = visitor.post("/api/login", {"email": "nobody@example.org", "password": "nope"})
    assert wrong.status_code == unknown.status_code == 401
    # Same message either way, so you can't tell which emails have accounts
    assert wrong.get_json() == unknown.get_json()
    assert visitor.post("/api/login", {"email": ann.email.upper(), "password": ann.password}).status_code == 200
    assert visitor.get("/api/user").status_code == 200


def test_too_many_wrong_passwords_lock_out(make_person):
    ann = make_person("Ann")
    visitor = Person(ann.email, "Ann")
    codes = [visitor.post("/api/login", {"email": ann.email, "password": "bad"}).status_code for _ in range(10)]
    assert 429 in codes
    # Even the right password waits
    assert visitor.post("/api/login", {"email": ann.email, "password": ann.password}).status_code == 429


def test_sign_ups_are_limited_per_address():
    visitor = site.app.test_client()
    codes = [visitor.post("/api/register", json=register_data("u%d@example.org" % i), headers=ORIGIN).status_code
             for i in range(8)]
    assert codes.count(200) == site.MAX_NEW_ACCOUNTS
    assert 429 in codes


def test_logout(make_person):
    ann = make_person("Ann")
    assert ann.post("/api/logout").status_code == 200
    assert ann.get("/api/user").status_code == 401


def test_other_websites_cannot_post(make_person):
    ann = make_person("Ann")
    blocked = ann.client.post("/api/circles", json={"name": "Hacked"}, headers={"Origin": "http://evil.example"})
    assert blocked.status_code == 403
    assert ann.json("/api/manage")["circles"] == []


def test_changing_email_needs_the_password(make_person):
    ann = make_person("Ann")
    account = ann.json("/api/account")
    change = {**account, "email": "new@example.org"}
    assert ann.post("/api/account", change).status_code == 403
    assert ann.post("/api/account", {**change, "password": "wrong"}).status_code == 403
    assert ann.post("/api/account", {**change, "password": ann.password}).status_code == 200
    assert ann.json("/api/account")["email"] == "new@example.org"
    # Other details don't need it
    assert ann.post("/api/account", {**change, "firstName": "Anna"}).status_code == 200


def test_cannot_take_someone_elses_email_or_phone(make_person):
    ann, bob = make_person("Ann"), make_person("Bob")
    mine = ann.json("/api/account")
    assert ann.post("/api/account", {**mine, "email": bob.email, "password": ann.password}).status_code == 409
    assert ann.post("/api/account", {**mine, "phoneNumber": bob.json("/api/account")["phoneNumber"]}).status_code == 409


def test_changing_password_signs_out_other_devices(make_person):
    ann = make_person("Ann")
    other_device = Person(ann.email, "Ann")
    other_device.post("/api/login", {"email": ann.email, "password": ann.password})
    assert other_device.get("/api/user").status_code == 200

    assert ann.post("/api/password", {"current": "wrongpassword", "new": "anotherpass22"}).status_code == 403
    assert ann.post("/api/password", {"current": ann.password, "new": "short"}).status_code == 400
    assert ann.post("/api/password", {"current": ann.password, "new": "anotherpass22"}).status_code == 200

    assert ann.get("/api/user").status_code == 200
    assert other_device.get("/api/user").status_code == 401
    fresh = Person(ann.email, "Ann")
    assert fresh.post("/api/login", {"email": ann.email, "password": ann.password}).status_code == 401
    assert fresh.post("/api/login", {"email": ann.email, "password": "anotherpass22"}).status_code == 200


def test_passwords_are_hashed(make_person):
    ann = make_person("Ann")
    import db
    row = db.connect().execute("SELECT passwordHash FROM User WHERE email = ?", (ann.email,)).fetchone()
    assert row[0] != ann.password and ann.password not in row[0]


def test_safety_headers_and_errors(make_person):
    ann = make_person("Ann")
    headers = ann.get("/").headers
    assert "script-src 'self'" in headers["Content-Security-Policy"]
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert ann.get("/api/user").headers["Cache-Control"] == "no-store"

    missing = ann.get("/api/does-not-exist")
    assert missing.status_code == 404 and missing.is_json


def test_only_page_files_are_served(make_person):
    ann = make_person("Ann")
    for path in ("/app.py", "/db.py", "/schema.sql", "/.env", "/secret_key", "/../backend/app.py", "/data/safetycircles.db"):
        assert ann.get(path).status_code == 404
    assert ann.get("/index.js").status_code == 200


def test_huge_requests_are_refused(make_person):
    ann = make_person("Ann")
    big = ann.client.post("/api/circles", data="x" * 100000, content_type="application/json", headers=ORIGIN)
    assert big.status_code == 413


def test_text_with_markup_stays_text(make_person):
    ann = make_person("Ann")
    name = '"><img src=x onerror=alert(1)>'
    ann.post("/api/circles", {"name": name})
    # The server keeps it as plain text. The page escapes it when showing it.
    assert ann.json("/api/manage")["circles"][0]["name"] == name


def test_origin_check_only_compares_the_site_name(make_person):
    ann = make_person("Ann")
    same_host = {"Origin": "https://localhost"}      # https in the browser, http at the app
    other_host = {"Origin": "https://evil.example"}
    assert ann.client.post("/api/circles", json={"name": "A"}, headers=same_host).status_code == 200
    assert ann.client.post("/api/circles", json={"name": "B"}, headers=other_host).status_code == 403
    # Behind nginx the name comes from the Host header
    proxied = {"Origin": "https://safetycircles.example.org"}
    visitor = site.app.test_client()
    ok = visitor.post("/api/register", json=register_data("proxied@example.org"), headers=proxied,
                      environ_overrides={"HTTP_HOST": "safetycircles.example.org"})
    assert ok.status_code == 200


def test_favicon_does_not_need_login():
    assert site.app.test_client().get("/favicon.ico").status_code == 204
