"""Short access tokens and rotating refresh tokens (#50)."""

from datetime import datetime, timedelta

import jwt
import pytest

from app.core.config import settings
from app.core.security import create_access_token
from app.models.refresh_token import RefreshToken
from app.models.user import User
from tests.test_chats import guest_headers

AUTH = "/api/v1/auth"
EXPIRED = {"detail": "Session expired, please sign in again"}


def register(client, name="sam"):
    resp = client.post(f"{AUTH}/register", json={"email": f"{name}@example.com", "username": name, "password": "supersecret123"})
    assert resp.status_code == 201, resp.text
    return resp.json()


def refresh(client, token):
    return client.post(f"{AUTH}/refresh", json={"refresh_token": token})


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_register_and_login_return_both_tokens(client):
    signed_up = register(client)
    logged_in = client.post(f"{AUTH}/login", json={"identifier": "sam", "password": "supersecret123"}).json()
    for body in (signed_up, logged_in):
        assert body["access_token"] and body["refresh_token"] and body["token_type"] == "bearer"
        assert body["expires_in"] == 900
    assert signed_up["refresh_token"] != logged_in["refresh_token"]


def test_only_the_digest_is_stored(client, db_session):
    raw = register(client)["refresh_token"]
    [row] = db_session.query(RefreshToken).all()
    assert row.token_hash != raw and len(row.token_hash) == 64
    assert row.expires_at - row.created_at == timedelta(days=30)


def test_access_tokens_last_15_minutes_and_say_access(client):
    claims = jwt.decode(register(client)["access_token"], settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    assert claims["type"] == "access" and claims["exp"] - claims["iat"] == 15 * 60


def test_refreshing_rotates_and_the_new_pair_works(client):
    first = register(client)
    second = refresh(client, first["refresh_token"])

    assert second.status_code == 200
    pair = second.json()
    assert pair["refresh_token"] != first["refresh_token"]
    assert client.get(f"{AUTH}/me", headers=bearer(pair["access_token"])).json()["username"] == "sam"
    assert refresh(client, pair["refresh_token"]).status_code == 200


def test_two_refreshes_within_the_grace_window_both_work(client, db_session):
    raw = register(client)["refresh_token"]
    assert refresh(client, raw).status_code == 200
    row = db_session.query(RefreshToken).filter(RefreshToken.used_at.is_not(None)).one()
    row.used_at = datetime.utcnow() - timedelta(seconds=settings.REFRESH_REUSE_GRACE_SECONDS - 5)
    db_session.commit()

    again = refresh(client, raw)

    assert again.status_code == 200
    assert refresh(client, again.json()["refresh_token"]).status_code == 200  # still one healthy family


def test_reuse_after_the_grace_window_revokes_the_whole_family(client, db_session):
    raw = register(client)["refresh_token"]
    newest = refresh(client, raw).json()["refresh_token"]
    row = db_session.query(RefreshToken).filter(RefreshToken.used_at.is_not(None)).one()
    row.used_at = datetime.utcnow() - timedelta(seconds=settings.REFRESH_REUSE_GRACE_SECONDS + 5)
    db_session.commit()

    reused = refresh(client, raw)

    assert reused.status_code == 401 and reused.json() == EXPIRED
    assert refresh(client, newest).status_code == 401  # the newest token in that family stops too
    db_session.expire_all()
    assert all(r.revoked_at is not None for r in db_session.query(RefreshToken))


def test_another_sign_in_is_another_family(client, db_session):
    phone = register(client)["refresh_token"]
    laptop = client.post(f"{AUTH}/login", json={"identifier": "sam", "password": "supersecret123"}).json()["refresh_token"]
    refresh(client, phone)
    db_session.query(RefreshToken).filter(RefreshToken.used_at.is_not(None)).update({"used_at": datetime.utcnow() - timedelta(minutes=5)})
    db_session.commit()

    assert refresh(client, phone).status_code == 401  # reuse: the phone's sign-in is revoked
    assert refresh(client, laptop).status_code == 200  # the laptop's is not


@pytest.mark.parametrize("problem", ["unknown", "expired"])
def test_unknown_or_expired_tokens_get_the_same_401(client, db_session, problem):
    raw = register(client)["refresh_token"]
    if problem == "unknown":
        raw = "x" * 43
    else:
        db_session.query(RefreshToken).update({"expires_at": datetime.utcnow() - timedelta(seconds=1)})
        db_session.commit()
    resp = refresh(client, raw)
    assert resp.status_code == 401 and resp.json() == EXPIRED


def test_logout_revokes_the_family_and_is_idempotent(client):
    raw = register(client)["refresh_token"]
    newer = refresh(client, raw).json()["refresh_token"]

    assert client.post(f"{AUTH}/logout", json={"refresh_token": newer}).status_code == 204
    assert client.post(f"{AUTH}/logout", json={"refresh_token": newer}).status_code == 204
    assert client.post(f"{AUTH}/logout", json={"refresh_token": "y" * 43}).status_code == 204
    assert refresh(client, newer).status_code == 401


def test_a_refresh_token_is_not_a_bearer_token(client):
    raw = register(client)["refresh_token"]
    assert client.get(f"{AUTH}/me", headers=bearer(raw)).status_code == 401


def test_only_access_tokens_are_accepted_as_bearer(client, db_session):
    register(client)
    user_id = db_session.query(User).filter_by(username="sam").one().id
    other_type = create_access_token({"sub": str(user_id), "type": "refresh"})
    before_50 = create_access_token({"sub": str(user_id)})  # no type: minted before this change
    assert client.get(f"{AUTH}/me", headers=bearer(other_type)).status_code == 401
    assert client.get(f"{AUTH}/me", headers=bearer(before_50)).status_code == 200


def test_an_expired_access_token_is_refused(client, db_session):
    register(client)
    user_id = db_session.query(User).filter_by(username="sam").one().id
    stale = create_access_token({"sub": str(user_id), "type": "access"}, expires_delta=timedelta(seconds=-1))
    assert client.get(f"{AUTH}/me", headers=bearer(stale)).status_code == 401


def test_guests_get_no_refresh_token_and_signing_up_as_a_guest_does(client):
    guest = client.post(f"{AUTH}/guest").json()
    assert guest["refresh_token"] is None
    signed_up = client.post(f"{AUTH}/register", json={"email": "gee@example.com", "username": "gee", "password": "supersecret123"},
                            headers=guest_headers(client))
    assert signed_up.status_code == 201, signed_up.text
    assert signed_up.json()["refresh_token"]


def test_deleting_the_account_deletes_its_refresh_tokens(client, db_session):
    body = register(client)
    resp = client.request("DELETE", f"{AUTH}/me", json={"password": "supersecret123"}, headers=bearer(body["access_token"]))
    assert resp.status_code == 204
    db_session.expire_all()
    assert db_session.query(RefreshToken).count() == 0
    assert refresh(client, body["refresh_token"]).status_code == 401
