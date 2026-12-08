def codes(person):
    return person.json("/api/manage")["circles"]


def test_create_rename_delete(make_person):
    ann = make_person("Ann")
    circle_id = ann.post("/api/circles", {"name": "Friends"}).get_json()["circleId"]
    assert ann.post("/api/circles", {"name": " "}).status_code == 400
    assert ann.post("/api/circles", {"name": "x" * 51}).status_code == 400
    assert ann.post("/api/circles/%d/rename" % circle_id, {"name": "Pals"}).status_code == 200
    assert codes(ann)[0]["name"] == "Pals"
    assert ann.delete("/api/circles/%d" % circle_id).status_code == 200
    assert codes(ann) == []


def test_join_with_code_needs_owner_approval(make_person):
    ann, bob = make_person("Ann"), make_person("Bob")
    circle_id = ann.post("/api/circles", {"name": "Family"}).get_json()["circleId"]
    code = codes(ann)[0]["code"]

    assert bob.post("/api/circles/join", {"code": "WRONG1"}).status_code == 404
    assert bob.post("/api/circles/join", {"code": code.lower()}).get_json()["requested"] is True
    assert codes(bob) == []
    assert any("wants to join" in m for m in ann.messages())

    asking = codes(ann)[0]["requests"][0]["userId"]
    ann.post("/api/circles/%d/requests/%d" % (circle_id, asking), {"accept": True})
    assert len(codes(bob)) == 1
    assert bob.post("/api/circles/join", {"code": code}).status_code == 409


def test_owner_can_turn_a_request_down(make_person):
    ann, bob = make_person("Ann"), make_person("Bob")
    circle_id = ann.post("/api/circles", {"name": "Family"}).get_json()["circleId"]
    bob.post("/api/circles/join", {"code": codes(ann)[0]["code"]})
    asking = codes(ann)[0]["requests"][0]["userId"]
    ann.post("/api/circles/%d/requests/%d" % (circle_id, asking), {"accept": False})
    assert codes(bob) == [] and codes(ann)[0]["requests"] == []


def test_only_the_owner_manages(circle_of, make_person):
    owner, member, circle_id = circle_of()
    stranger = make_person("Stranger")
    url = "/api/circles/%d" % circle_id
    assert member.post(url + "/rename", {"name": "Mine now"}).status_code in (403, 404)
    assert member.post(url + "/code").status_code in (403, 404)
    assert member.delete(url).status_code in (403, 404)
    assert member.delete(url + "/members/%d" % owner.id).status_code in (403, 404)
    assert stranger.get(url).status_code == 404
    assert stranger.post(url + "/invite", {"who": "x@example.org"}).status_code == 404


def test_owner_removes_a_member(circle_of):
    owner, member, circle_id = circle_of()
    assert owner.delete("/api/circles/%d/members/%d" % (circle_id, member.id)).status_code == 200
    assert codes(member) == []
    assert any("removed" in m for m in member.messages())


def test_member_leaves_and_owner_cannot(circle_of):
    owner, member, circle_id = circle_of()
    assert owner.post("/api/circles/%d/leave" % circle_id).status_code != 200
    assert member.post("/api/circles/%d/leave" % circle_id).status_code == 200
    assert codes(member) == []


def test_invite_by_email_and_phone(circle_of, make_person):
    owner, member, circle_id = circle_of()
    bob, cara = make_person("Bob"), make_person("Cara")
    url = "/api/circles/%d/invite" % circle_id

    # Any member can invite, and the answer never says if the account exists
    real = member.post(url, {"who": bob.email}).get_json()
    fake = member.post(url, {"who": "nobody@example.org"}).get_json()
    assert real == fake
    member.post(url, {"who": cara.json("/api/account")["phoneNumber"]})

    for person in (bob, cara):
        invites = person.json("/api/manage")["invites"]
        assert len(invites) == 1
        assert person.post("/api/invites/%d" % circle_id, {"accept": True}).status_code == 200
        assert len(codes(person)) == 1

    assert member.post(url, {"who": "not valid"}).status_code == 400


def test_decline_invite(circle_of, make_person):
    owner, member, circle_id = circle_of()
    bob = make_person("Bob")
    owner.post("/api/circles/%d/invite" % circle_id, {"who": bob.email})
    bob.post("/api/invites/%d" % circle_id, {"accept": False})
    assert codes(bob) == [] and bob.json("/api/manage")["invites"] == []


def test_new_code_replaces_old(circle_of, make_person):
    owner, member, circle_id = circle_of()
    old = codes(owner)[0]["code"]
    owner.post("/api/circles/%d/code" % circle_id)
    assert codes(owner)[0]["code"] != old
    assert make_person("Late").post("/api/circles/join", {"code": old}).status_code == 404


def test_deleting_a_circle_removes_its_places(circle_of):
    owner, member, circle_id = circle_of()
    owner.post("/api/places", {"name": "Home", "circleId": circle_id, "radius": 100, "lat": 40, "lng": -90})
    owner.delete("/api/circles/%d" % circle_id)
    assert owner.json("/api/places") == []
    assert member.json("/api/places") == []
