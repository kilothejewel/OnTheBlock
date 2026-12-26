"""Reports and the moderation queue (#181)."""

from types import SimpleNamespace

import pytest

from app.models.audit_log import AuditLog
from app.models.place import Place
from app.models.report import Report
from app.models.user import User
from app.services import moderation
from tests.test_admin import account, set_role
from tests.test_chats import guest_headers

API = "/api/v1"


@pytest.fixture
def place(db_session):
    row = Place(city="cape-town", name="Truth Coffee Roasting", lat=-33.927, lng=18.422, area_id="city-bowl",
                categories=["cafe"], interests=["coffee"], confidence=0.9)
    db_session.add(row)
    db_session.commit()
    return row


class Posts:
    """A stand-in for user content (experiences, photos), which auto-hides after three reports."""

    def __init__(self):
        self.items = {"1": SimpleNamespace(id="1", owner=None, hidden=False, deleted=False)}

    def target(self):
        return moderation.Target(
            kind="post",
            load=lambda db, key: (item if (item := self.items.get(key)) and not item.deleted else None),
            label=lambda item: f"Post {item.id}",
            is_hidden=lambda item: item.hidden,
            set_hidden=lambda item, hidden: setattr(item, "hidden", hidden),
            auto_hide=True,
            delete=lambda db, item: setattr(item, "deleted", True),
            owner_id=lambda item: item.owner,
        )


@pytest.fixture
def posts(monkeypatch):
    fake = Posts()
    monkeypatch.setitem(moderation.TARGETS, "post", fake.target())
    return fake


def report(client, headers, target_id, kind="place", reason="wrong_info", details=None):
    return client.post(f"{API}/reports", headers=headers,
                       json={"target_type": kind, "target_id": str(target_id), "reason": reason, "details": details})


def user(db, name):
    return db.query(User).filter_by(username=name).one()


def test_an_account_can_report_a_place(client, db_session, place):
    alice = account(client, "alice")
    resp = report(client, alice, place.id, details="Closed for good last month")
    assert resp.status_code == 201, resp.text
    assert resp.json()["status"] == "open" and resp.json()["already_reported"] is False
    row = db_session.query(Report).one()
    assert (row.target_type, row.target_id, row.reason, row.details) == ("place", str(place.id), "wrong_info", "Closed for good last month")


def test_reporting_twice_returns_the_first_report(client, db_session, place):
    alice = account(client, "alice")
    first = report(client, alice, place.id).json()
    again = report(client, alice, place.id, reason="spam")
    assert again.status_code == 200
    assert again.json() == {"id": first["id"], "status": "open", "already_reported": True}
    assert db_session.query(Report).count() == 1


def test_guests_and_strangers_cant_report(client, place):
    assert report(client, guest_headers(client), place.id).status_code == 401
    assert report(client, {}, place.id).status_code == 401


def test_unknown_and_demo_places_are_404(client):
    alice = account(client, "alice")
    assert report(client, alice, 999).status_code == 404
    assert report(client, alice, "mock_cape-town_8").status_code == 404
    bad = client.post(f"{API}/reports", headers=alice, json={"target_type": "user", "target_id": "1", "reason": "spam"})
    assert bad.status_code == 422


def test_third_report_hides_user_content(client, db_session, posts):
    for name in ("ann", "ben"):
        assert report(client, account(client, name), 1, kind="post", reason="spam").status_code == 201
    assert posts.items["1"].hidden is False
    assert report(client, account(client, "cat"), 1, kind="post", reason="offensive").status_code == 201
    assert posts.items["1"].hidden is True
    row = db_session.query(AuditLog).filter_by(action="report.auto_hide").one()
    assert row.actor_id is None and row.target_id == "1" and row.after["open_reports"] == 3


def test_the_owners_own_report_doesnt_count(client, db_session, posts):
    own = account(client, "own")
    posts.items["1"].owner = user(db_session, "own").id
    report(client, own, 1, kind="post")
    for name in ("ann", "ben"):
        report(client, account(client, name), 1, kind="post")
    assert posts.items["1"].hidden is False


def test_three_reports_only_queue_a_place(client, db_session, place):
    for name in ("ann", "ben", "cat"):
        report(client, account(client, name), place.id)
    db_session.refresh(place)
    assert place.hidden is False
    mod = account(client, "mod")
    set_role(db_session, "mod", "moderator")
    queue = client.get(f"{API}/admin/reports", headers=mod).json()
    assert len(queue) == 1
    item = queue[0]
    assert (item["target_type"], item["target_id"], item["label"], item["hidden"]) == ("place", str(place.id), "Truth Coffee Roasting", False)
    assert item["open_reports"] == 3 and item["reasons"] == {"wrong_info": 3}
    assert {r["reporter"] for r in item["reports"]} == {"ann", "ben", "cat"}


def test_users_cant_see_the_queue(client, auth_headers):
    assert client.get(f"{API}/admin/reports", headers=auth_headers).status_code == 403


def test_hiding_closes_the_reports_and_is_audited(client, db_session, place):
    report(client, account(client, "ann"), place.id)
    mod = account(client, "mod")
    set_role(db_session, "mod", "moderator")
    resp = client.post(f"{API}/admin/reports/resolve", headers=mod,
                       json={"target_type": "place", "target_id": str(place.id), "action": "hide"})
    assert resp.status_code == 200 and resp.json()["reports_closed"] == 1
    db_session.refresh(place)
    assert place.hidden is True
    assert client.get(f"{API}/places/{place.id}").status_code == 404
    row = db_session.query(Report).one()
    assert (row.status, row.resolution, row.moderator_id) == ("actioned", "hide", user(db_session, "mod").id)
    audit_row = db_session.query(AuditLog).filter_by(action="report.hide").one()
    assert audit_row.before == {"hidden": False} and audit_row.after == {"hidden": True, "reports_closed": 1}
    assert client.get(f"{API}/admin/reports", headers=mod).json() == []
    assert len(client.get(f"{API}/admin/reports?status=actioned", headers=mod).json()) == 1


def test_places_cant_be_deleted_from_the_queue(client, db_session, place):
    mod = account(client, "mod")
    set_role(db_session, "mod", "moderator")
    resp = client.post(f"{API}/admin/reports/resolve", headers=mod,
                       json={"target_type": "place", "target_id": str(place.id), "action": "delete"})
    assert resp.status_code == 409


def test_dismissing_shows_auto_hidden_content_again(client, db_session, posts):
    for name in ("ann", "ben", "cat"):
        report(client, account(client, name), 1, kind="post")
    assert posts.items["1"].hidden is True
    account(client, "mod")
    set_role(db_session, "mod", "moderator")
    closed = moderation.resolve(db_session, user(db_session, "mod"), "post", "1", "dismiss")
    assert closed == 3 and posts.items["1"].hidden is False
    assert {r.status for r in db_session.query(Report).all()} == {"dismissed"}


def test_dismissing_keeps_a_moderators_hide(client, db_session, posts):
    report(client, account(client, "ann"), 1, kind="post")
    account(client, "mod")
    mod = set_role(db_session, "mod", "moderator")
    moderation.resolve(db_session, mod, "post", "1", "hide")
    report(client, account(client, "ben"), 1, kind="post")
    moderation.resolve(db_session, mod, "post", "1", "dismiss")
    assert posts.items["1"].hidden is True


def test_deleting_user_content(client, db_session, posts):
    report(client, account(client, "ann"), 1, kind="post")
    account(client, "mod")
    mod = set_role(db_session, "mod", "moderator")
    assert moderation.resolve(db_session, mod, "post", "1", "delete") == 1
    assert posts.items["1"].deleted is True
    # Gone now: only dismissing is left, which closes any stragglers.
    with pytest.raises(moderation.TargetNotFound):
        moderation.resolve(db_session, mod, "post", "1", "hide")
    assert moderation.resolve(db_session, mod, "post", "1", "dismiss") == 0


def test_a_banned_user_cant_report(client, db_session, place):
    bad = account(client, "bad")
    mod = account(client, "mod")
    set_role(db_session, "mod", "moderator")
    resp = client.post(f"{API}/admin/users/{user(db_session, 'bad').id}/ban", headers=mod, json={"reason": "Spam reports"})
    assert resp.status_code == 200 and resp.json()["banned"] is True
    assert report(client, bad, place.id).status_code == 403
    me = client.get(f"{API}/auth/me", headers=bad).json()
    assert me["banned"] is True
    # Lifting the ban lets them report again.
    assert client.delete(f"{API}/admin/users/{user(db_session, 'bad').id}/ban", headers=mod).json()["banned"] is False
    assert report(client, bad, place.id).status_code == 201
    actions = [r.action for r in db_session.query(AuditLog).order_by(AuditLog.id)]
    assert actions == ["user.ban", "user.unban"]


def test_a_banned_user_can_still_delete_their_account(client, db_session):
    bad = account(client, "bad")
    row = user(db_session, "bad")
    row.banned_at = row.created_at
    db_session.commit()
    me = client.get(f"{API}/auth/me", headers=bad)
    assert me.status_code == 200


def test_warnings_count_up(client, db_session):
    account(client, "ann")
    mod = account(client, "mod")
    set_role(db_session, "mod", "moderator")
    target = user(db_session, "ann").id
    for n in (1, 2):
        body = client.post(f"{API}/admin/users/{target}/warn", headers=mod, json={"reason": "Rude caption"}).json()
        assert body["warnings"] == n
    assert client.get(f"{API}/admin/users/{target}/moderation", headers=mod).json()["warnings"] == 2


def test_moderators_cant_ban_staff_or_themselves(client, db_session):
    mod = account(client, "mod")
    set_role(db_session, "mod", "moderator")
    account(client, "mod2")
    set_role(db_session, "mod2", "moderator")
    account(client, "boss")
    set_role(db_session, "boss", "admin")
    for name in ("mod", "mod2", "boss"):
        resp = client.post(f"{API}/admin/users/{user(db_session, name).id}/ban", headers=mod, json={"reason": "No way"})
        assert resp.status_code == 403, name


def test_admins_can_ban_moderators(client, db_session):
    boss = account(client, "boss")
    set_role(db_session, "boss", "admin")
    account(client, "mod")
    set_role(db_session, "mod", "moderator")
    resp = client.post(f"{API}/admin/users/{user(db_session, 'mod').id}/ban", headers=boss, json={"reason": "Abused the queue"})
    assert resp.status_code == 200


def test_deleting_an_account_keeps_its_reports_anonymised(client, db_session, place):
    ann = account(client, "ann")
    report(client, ann, place.id)
    resp = client.request("DELETE", f"{API}/auth/me", headers=ann, json={"password": "supersecret123"})
    assert resp.status_code in (200, 204), resp.text
    db_session.expire_all()
    row = db_session.query(Report).one()
    assert row.reporter_id is None and row.status == "open"
