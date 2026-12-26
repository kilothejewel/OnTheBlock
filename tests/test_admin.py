"""Admin roles, the role guard and the audit log (#176)."""

import re

import pytest
from fastapi.routing import APIRoute

from app import admin as admin_cli
from app.core.config import settings
from app.models.audit_log import AuditLog
from app.models.user import User
from app.routers.admin import router as admin_router
from tests.test_chats import guest_headers

API = "/api/v1"

# A valid request for every admin route, so a 403 can't hide behind a 422.
# A body may depend on the target's id.
SAMPLE_BODIES = {
    "/admin/users/{user_id}/role": {"role": "moderator"},
    "/admin/users/{user_id}/warn": {"reason": "Spam in captions"},
    "/admin/users/{user_id}/ban": {"reason": "Repeated spam"},
    "/admin/reports/resolve": lambda target_id: {"target_type": "place", "target_id": str(target_id), "action": "dismiss"},
    "/admin/questions/{question_id}/note": {"text": "Yes, there's a play area by the entrance."},
    "/admin/places/{place_id}/notes": {"text": "Cash only at the coffee cart."},
}


def curation_rows(client, db, target_id):
    """A place, a question about it and a note on it, all with id target_id, for the #182 routes."""
    from app.models.chat import Chat, UnansweredQuestion
    from app.models.place import Place
    from app.models.place_note import PlaceNote

    chat_id = client.post(f"{API}/chats", json={"city": "cape-town"}, headers=guest_headers(client)).json()["id"]
    db.add(Place(id=target_id, city="cape-town", name="Truth Coffee", lat=-33.9, lng=18.4, area_id="city-bowl",
                 categories=["cafe"], interests=[], confidence=0.9))
    db.flush()
    db.add(UnansweredQuestion(id=target_id, chat_id=chat_id, place_id=target_id, place_name="Truth Coffee",
                              question="Is it kid friendly?", reason="no_evidence", level=3))
    db.add(PlaceNote(id=target_id, place_id=target_id, text="Busy on Saturdays."))
    db.commit()
    assert db.get(Chat, chat_id)
ADMIN_ROUTES = [
    (method, route.path)
    for route in admin_router.routes
    if isinstance(route, APIRoute)
    for method in sorted(route.methods)
]
WRITE_ROUTES = [(m, p) for m, p in ADMIN_ROUTES if m != "GET"]


def call(client, method, path, headers=None, target_id=1):
    url = API + re.sub(r"\{[^}]+\}", str(target_id), path)
    body = SAMPLE_BODIES.get(path)
    if method == "DELETE":
        body = None
    return client.request(method, url, headers=headers or {}, json=body(target_id) if callable(body) else body)


def account(client, name):
    resp = client.post(f"{API}/auth/register", json={"email": f"{name}@example.com", "username": name, "password": "supersecret123"})
    assert resp.status_code == 201, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def set_role(db, name, role):
    user = db.query(User).filter_by(username=name).one()
    user.role = role
    db.commit()
    return user


def test_the_admin_router_has_routes():
    assert ("GET", "/admin/status") in ADMIN_ROUTES and WRITE_ROUTES


@pytest.mark.parametrize("method,path", ADMIN_ROUTES)
def test_users_and_guests_get_403_on_every_admin_route(client, auth_headers, method, path):
    assert call(client, method, path, auth_headers).status_code == 403
    assert call(client, method, path, guest_headers(client)).status_code == 403
    assert call(client, method, path).status_code == 401


@pytest.mark.parametrize("method,path", WRITE_ROUTES)
def test_every_admin_write_leaves_an_audit_row(client, db_session, method, path):
    admin = account(client, "boss")
    set_role(db_session, "boss", "admin")
    account(client, "other")
    target = db_session.query(User).filter_by(username="other").one()
    if (method, path) == ("DELETE", "/admin/users/{user_id}/ban"):
        target.banned_at = target.created_at  # lifting a ban needs one to lift
        db_session.commit()
    if "/questions/" in path or "/notes" in path:
        curation_rows(client, db_session, target.id)

    resp = call(client, method, path, admin, target_id=target.id)

    assert resp.status_code < 300, resp.text
    rows = db_session.query(AuditLog).all()
    assert len(rows) == 1
    assert rows[0].actor_id == db_session.query(User).filter_by(username="boss").one().id
    assert rows[0].target_id == str(target.id)


def test_moderators_read_status_and_demand_but_not_users_or_audit(client, db_session):
    mod = account(client, "mod")
    set_role(db_session, "mod", "moderator")
    assert client.get(f"{API}/admin/status", headers=mod).status_code == 200
    assert client.get(f"{API}/admin/city-requests", headers=mod).status_code == 200
    assert client.get(f"{API}/admin/users", headers=mod).status_code == 403
    assert client.get(f"{API}/admin/audit", headers=mod).status_code == 403


def test_an_admin_changes_a_role_and_the_audit_log_shows_it(client, db_session):
    admin = account(client, "boss")
    set_role(db_session, "boss", "admin")
    account(client, "cam")
    cam = db_session.query(User).filter_by(username="cam").one()

    found = client.get(f"{API}/admin/users", params={"q": "CAM"}, headers=admin).json()
    assert [u["username"] for u in found] == ["cam"] and found[0]["role"] == "user"

    changed = client.patch(f"{API}/admin/users/{cam.id}/role", json={"role": "moderator"}, headers=admin)
    assert changed.json()["role"] == "moderator"

    (entry,) = client.get(f"{API}/admin/audit", headers=admin).json()
    assert entry["actor"] == "boss" and entry["action"] == "user.role"
    assert entry["before"] == {"role": "user"} and entry["after"] == {"role": "moderator"}


def test_setting_the_same_role_writes_nothing(client, db_session):
    admin = account(client, "boss")
    set_role(db_session, "boss", "admin")
    account(client, "cam")
    cam = db_session.query(User).filter_by(username="cam").one()
    assert client.patch(f"{API}/admin/users/{cam.id}/role", json={"role": "user"}, headers=admin).status_code == 200
    assert db_session.query(AuditLog).count() == 0


def test_admins_cannot_change_their_own_role_or_a_guests(client, db_session):
    admin = account(client, "boss")
    boss = set_role(db_session, "boss", "admin")
    assert client.patch(f"{API}/admin/users/{boss.id}/role", json={"role": "user"}, headers=admin).status_code == 409
    client.get(f"{API}/auth/me", headers=guest_headers(client))
    guest = db_session.query(User).filter_by(is_guest=True).first()
    assert client.patch(f"{API}/admin/users/{guest.id}/role", json={"role": "admin"}, headers=admin).status_code == 404
    assert client.patch(f"{API}/admin/users/{boss.id}/role", json={"role": "owner"}, headers=admin).status_code == 422


def test_an_email_in_admin_emails_is_an_admin(client, auth_headers, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_EMAILS", ["Tester@Example.com"])
    assert client.get(f"{API}/admin/users", headers=auth_headers).status_code == 200
    assert client.get(f"{API}/auth/me", headers=auth_headers).json()["role"] == "admin"


def test_me_shows_the_role(client, auth_headers, db_session):
    assert client.get(f"{API}/auth/me", headers=auth_headers).json()["role"] == "user"
    assert client.get(f"{API}/auth/me", headers=guest_headers(client)).json()["role"] == "user"
    set_role(db_session, "tester", "moderator")
    assert client.get(f"{API}/auth/me", headers=auth_headers).json()["role"] == "moderator"


def test_the_grant_command_sets_a_role_and_audits_it(client, auth_headers, db_session):
    assert admin_cli.grant("TESTER@example.com", "moderator", db=db_session) == "tester: user -> moderator"
    assert admin_cli.grant("tester@example.com", "moderator", db=db_session) == "tester is already moderator"
    (row,) = db_session.query(AuditLog).all()
    assert row.actor_id is None and row.after == {"role": "moderator"}
    with pytest.raises(LookupError):
        admin_cli.grant("nobody@example.com", "admin", db=db_session)
    with pytest.raises(ValueError):
        admin_cli.grant("tester@example.com", "owner", db=db_session)


def test_the_grant_command_checks_its_arguments(capsys):
    assert admin_cli.main(["grant", "x@example.com"]) == 2
    assert "usage" in capsys.readouterr().err


def test_deleting_an_admin_keeps_their_audit_rows(client, db_session):
    admin = account(client, "boss")
    set_role(db_session, "boss", "admin")
    account(client, "cam")
    cam = db_session.query(User).filter_by(username="cam").one()
    client.patch(f"{API}/admin/users/{cam.id}/role", json={"role": "moderator"}, headers=admin)

    resp = client.request("DELETE", f"{API}/auth/me", headers=admin, json={"password": "supersecret123"})

    assert resp.status_code == 204
    db_session.expire_all()
    (row,) = db_session.query(AuditLog).all()
    assert row.actor_id is None


# --- the dashboard (#177) ----------------------------------------------------

def test_the_dashboard_counts_match_the_database(client, db_session):
    from datetime import datetime, timedelta

    from app.models.chat import PlanTrace
    from app.services.admin_stats import stats

    now = datetime(2026, 12, 15, 12, 0)
    def trace(n, kind="plan", outcome="ok", days_ago=0, fallbacks=()):
        db_session.add(PlanTrace(
            id=f"t{n}", city="cape-town", kind=kind, outcome=outcome, total_ms=5,
            data={"llm": {"compose": {"provider": "groq", "fallbacks": list(fallbacks)}}},
            created_at=now - timedelta(days=days_ago),
        ))
    trace(1)
    trace(2, fallbacks=["gemini:timeout"])
    trace(3, days_ago=3)  # this month, not today
    trace(4, days_ago=20)  # last month
    trace(5, outcome="error")
    trace(6, kind="change")
    account(client, "newbie")
    client.post(f"{API}/auth/guest")
    db_session.query(User).update({User.created_at: now - timedelta(hours=1), User.last_seen_at: now})
    db_session.commit()

    body = stats(db_session, now=now)

    assert body["plans"]["today"] == 2 and body["plans"]["month"] == 3
    assert body["errors"] == {"today": 1, "week": 1}
    assert body["llm"]["runs"] == 5 and body["llm"]["fell_back"] == 1 and body["llm"]["fallback_rate"] == 0.2
    assert body["users"] == {"accounts": 1, "new_today": 1, "new_week": 1, "guests_active_today": 1, "guests_new_today": 1}


def test_moderators_see_the_dashboard(client, db_session):
    mod = account(client, "mod")
    set_role(db_session, "mod", "moderator")
    body = client.get(f"{API}/admin/stats", headers=mod).json()
    assert {"plans", "errors", "llm", "users", "quota"} <= set(body)
