"""Per-user rate limits and the daily Plan quota (#43)."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import settings
from app.core.rate_limit import limiter
from app.main import app
from app.services import plan_quota
from app.services import planner as planner_module
from tests.test_chats import CHATS, fill_brief, fixed_today, new_chat  # noqa: F401 (fixed_today: autouse)

MESSAGES = CHATS + "/{chat_id}/messages"


def plan(client, headers):
    """Make one Plan in a new chat; the code of the error it ended with, or "ok"."""
    stream = fill_brief(client, headers, new_chat(client, headers)["id"])
    errors = [data for name, data in stream if name == "error"]
    return errors[0]["code"] if errors else "ok"


def plan_error(client, headers):
    stream = fill_brief(client, headers, new_chat(client, headers)["id"])
    return next(data for name, data in stream if name == "error")


def register(client, name):
    resp = client.post("/api/v1/auth/register", json={"email": f"{name}@example.com", "username": name, "password": "supersecret123"})
    assert resp.status_code == 201, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


class Clock:
    def __init__(self, at):
        self.at = at

    def __call__(self):
        return self.at


@pytest.fixture
def clock(monkeypatch):
    clock = Clock(datetime(2026, 11, 20, 22, 30, tzinfo=timezone.utc))
    monkeypatch.setattr(plan_quota, "utc_now", clock)
    return clock


@pytest.fixture
def rate_limits_on():
    """The suite turns rate limiting off (conftest); these tests need it."""
    limiter.reset()
    limiter.enabled = True
    yield
    limiter.enabled = False
    limiter.reset()


class TestDailyPlanQuota:
    def test_the_sixth_plan_in_a_day_is_refused_with_when_it_resets(self, client, auth_headers, clock):
        for _ in range(settings.PLANS_PER_USER_PER_DAY):
            assert plan(client, auth_headers) == "ok"

        refused = plan_error(client, auth_headers)

        assert refused["code"] == "plan_limit" and refused["retryable"] is False
        assert "5 Plans today" in refused["message"] and "tomorrow" in refused["message"]

    def test_the_next_utc_day_works_again(self, client, auth_headers, clock):
        for _ in range(6):
            plan(client, auth_headers)
        clock.at = datetime(2026, 11, 21, 0, 0, 1, tzinfo=timezone.utc)
        assert plan(client, auth_headers) == "ok"

    def test_each_user_has_their_own_quota(self, client, clock):
        alice, bob = register(client, "alice"), register(client, "bob")
        for _ in range(5):
            plan(client, alice)
        assert plan(client, alice) == "plan_limit"
        assert plan(client, bob) == "ok"

    def test_the_quota_survives_an_api_restart(self, client, auth_headers, clock, db_session):
        for _ in range(5):
            plan(client, auth_headers)
        # A fresh app lifespan against the same database: nothing carried over in memory.
        with TestClient(app) as after_restart:
            assert plan(after_restart, auth_headers) == "plan_limit"
        assert db_session.execute(text("SELECT used FROM plan_quota_usage")).scalar() == 5

    def test_a_plan_that_fails_is_not_counted(self, client, auth_headers, clock, monkeypatch):
        async def nothing(*args, **kwargs):
            raise planner_module.NoPlaces()

        with monkeypatch.context() as broken:
            broken.setattr("app.routers.chats.make_plan", nothing)
            for _ in range(8):
                assert plan(client, auth_headers) == "no_places"
        assert plan(client, auth_headers) == "ok"

    def test_guests_get_their_own_lower_quota(self, db_session, clock):
        from app.models.user import User

        user = User(username="guest", email="guest@example.com", hashed_password="x")
        db_session.add(user)
        db_session.commit()
        user.is_guest = True  # #125 adds the column; the quota already reads it
        results = [plan_quota.take_plan(db_session, user).allowed for _ in range(settings.GUEST_PLANS_PER_DAY + 1)]
        assert results == [True] * settings.GUEST_PLANS_PER_DAY + [False]
        assert settings.GUEST_PLANS_PER_DAY < settings.PLANS_PER_USER_PER_DAY


class TestRateLimitsPerUser:
    def test_two_users_behind_one_ip_each_get_their_own_limit(self, client, rate_limits_on):
        alice, bob = register(client, "alice"), register(client, "bob")
        chat_a, chat_b = new_chat(client, alice)["id"], new_chat(client, bob)["id"]
        hello = {"chip": {"field": "budget_amount", "value": 500}}
        # The chat's message route allows 10 a minute; every TestClient request comes from one IP.
        statuses = [client.post(MESSAGES.format(chat_id=chat_a), json=hello, headers=alice).status_code for _ in range(11)]
        assert statuses == [200] * 10 + [429]
        assert client.post(MESSAGES.format(chat_id=chat_b), json=hello, headers=bob).status_code == 200

    def test_requests_without_a_token_share_their_ips_limit(self, client, rate_limits_on):
        # Signed out, a route's own limit never runs (it's a 401 first); the
        # global 100 a minute applies, per IP. (It only covers routes on the
        # app itself today; see the PR's follow-ups.)
        statuses = [client.get("/").status_code for _ in range(101)]
        assert statuses[:100] == [200] * 100
        assert statuses[100] == 429

    def test_a_forged_token_counts_against_the_ip_not_a_user(self):
        from starlette.requests import Request
        from app.core.rate_limit import user_or_ip

        def request_with(auth):
            return Request({"type": "http", "headers": [(b"authorization", auth.encode())], "client": ("203.0.113.7", 1234)})

        assert user_or_ip(request_with("Bearer not.a.token")) == "ip:203.0.113.7"
        assert user_or_ip(request_with("")) == "ip:203.0.113.7"


@pytest.mark.parametrize("method, path", [
    ("POST", "/api/v1/chats"),
    ("POST", "/api/v1/chats/any-chat/messages"),
    ("GET", "/api/v1/hotspots/recommend?query=cafes&city=cape-town"),
    ("GET", "/api/v1/places/ChIJabc123def456/photo"),
])
def test_requests_with_no_token_never_reach_google_or_an_llm(client, outbound_http, method, path, monkeypatch):
    from app.services.places import places_service

    monkeypatch.setattr(places_service, "api_key", "a-real-looking-key")
    body = {"city": "cape-town"} if path.endswith("/chats") else {"content": "a day out"} if method == "POST" else None

    resp = client.request(method, path, json=body)

    assert resp.status_code == 401
    assert outbound_http.requests == []  # Google, Gemini and Groq calls would all show here


def api_routes():
    """(path, methods, dependency callables) for every API route, including those in included routers.

    FastAPI 0.16x keeps included routers as their own objects instead of copying
    their routes onto app.routes, so walk both.
    """
    from fastapi.routing import APIRoute

    def deps(dependant):
        for dep in dependant.dependencies:
            yield dep.call
            yield from deps(dep)

    for route in app.routes:
        contexts = route.effective_route_contexts() if hasattr(route, "effective_route_contexts") else [route] if isinstance(route, APIRoute) else []
        for ctx in contexts:
            yield ctx.path, set(ctx.methods or ()), set(deps(ctx.dependant))


def test_every_route_that_can_call_google_or_an_llm_needs_a_token():
    """Routes that reach Google or an LLM need an account or a guest session (#43, #125)."""
    from app.core.security import get_actor

    costly = {"/api/v1/chats", "/api/v1/chats/{chat_id}/messages", "/api/v1/hotspots/recommend", "/api/v1/places/{place_id}/photo", "/api/v1/places"}
    found = {path: d for path, _, d in api_routes() if path in costly}
    assert set(found) == costly  # the walk really sees them
    for path, dependencies in found.items():
        assert get_actor in dependencies, path


def test_trips_and_saved_places_are_for_accounts_only():
    from app.core.security import require_account

    account_only = [(path, d) for path, _, d in api_routes() if path.startswith(("/api/v1/itineraries", "/api/v1/hotspots")) and path != "/api/v1/hotspots/recommend"]
    assert len(account_only) >= 6
    for path, dependencies in account_only:
        assert require_account in dependencies, path


def test_every_rate_limited_route_can_carry_the_limit_headers():
    """slowapi adds X-RateLimit-* headers to the route's Response: a route that returns data must take `response`."""
    import inspect

    from app.main import app

    limited = set(limiter._route_limits)
    returns_its_own_response = {"app.routers.chats.send_message"}  # a StreamingResponse
    for route in app.routes:
        endpoint = getattr(route, "endpoint", None)
        name = endpoint and f"{endpoint.__module__}.{endpoint.__name__}"
        if name in limited and name not in returns_its_own_response:
            assert "response" in inspect.signature(endpoint).parameters, name
