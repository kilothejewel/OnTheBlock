"""The daily Plan cap, circuit breakers and the admin status endpoint (#115)."""

import httpx
import pytest

from app.core.config import settings
from app.models.user import User
from app.schemas.llm import IntakeResult, LLMMeta, Turn
from app.services import breaker as breaker_module
from app.services.breaker import CLOSED, HALF_OPEN, OPEN, Breaker
from app.services.llm import FakeLLMClient, LLMChain, RulesLLMClient
from app.services.places import GooglePlacesService, PlacesError
from tests.test_chats import fill_brief, fixed_today, guest_headers, new_chat  # noqa: F401  (fixed_today is autouse)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


# --- the breaker itself ---------------------------------------------------

def test_a_breaker_opens_after_five_failures_within_a_minute():
    clock = Clock()
    b = Breaker("x", failures=5, window=60, cooldown=60, clock=clock)
    for _ in range(4):
        b.failure()
        clock.now += 10
    assert b.state == CLOSED and b.allow()
    b.failure()
    assert b.state == OPEN and not b.allow()


def test_failures_older_than_the_window_dont_count():
    clock = Clock()
    b = Breaker("x", failures=5, window=60, cooldown=60, clock=clock)
    for _ in range(4):
        b.failure()
    clock.now += 61
    b.failure()
    assert b.state == CLOSED


def test_after_the_cooldown_one_trial_call_goes_through_and_its_result_decides():
    clock = Clock()
    b = Breaker("x", failures=1, window=60, cooldown=60, clock=clock)
    b.failure()
    clock.now += 60
    assert b.state == HALF_OPEN
    assert b.allow() and not b.allow()  # one trial at a time
    b.failure()
    assert b.state == OPEN  # the trial failed: open again for a full cooldown
    clock.now += 60
    assert b.allow()
    b.success()
    assert b.state == CLOSED and b.allow() and b.allow()


# --- breakers on the providers --------------------------------------------

async def test_an_llm_providers_breaker_sends_calls_to_the_next_provider_without_calling_it():
    broken = FakeLLMClient("flaky", intake=["server_error"] * 5)
    chain = LLMChain([broken, RulesLLMClient()], quota=type("Allow", (), {"take": lambda self, *a, **k: True})())
    history = [Turn(role="user", text="R500 day out")]
    for _ in range(5):
        await chain.extract_brief(history, {"city": "cape-town"})
    assert breaker_module.breaker("llm.flaky").state == OPEN

    result = await chain.extract_brief(history, {"city": "cape-town"})

    assert len(broken.calls) == 5  # not called while open
    assert result.meta.provider == "rules" and "flaky:breaker_open" in result.meta.fallbacks


async def test_a_successful_call_closes_a_half_open_llm_breaker(monkeypatch):
    ok = IntakeResult(intent="small_talk", meta=LLMMeta(provider="fake"))
    provider = FakeLLMClient("wobbly", intake=[ok])
    b = breaker_module.breaker("llm.wobbly")
    clock = Clock()
    b.clock, b.failures, b.cooldown = clock, 1, 60
    b.failure()
    clock.now += 60
    chain = LLMChain([provider, RulesLLMClient()], quota=type("Allow", (), {"take": lambda self, *a, **k: True})())

    result = await chain.extract_brief([Turn(role="user", text="hi")], {"city": "cape-town"})

    assert result.meta.provider == "wobbly" and b.state == CLOSED


async def test_googles_breaker_stops_calls_after_repeated_outages(outbound_http):
    outbound_http.respond_with(lambda request: httpx.Response(503, text="down"))
    service = GooglePlacesService()
    service.api_key = "real-key"
    for _ in range(5):
        with pytest.raises(PlacesError):
            await service._request("GET", "places/ChIJabc")
    assert len(outbound_http.requests) == 5

    with pytest.raises(PlacesError, match="circuit breaker"):
        await service._request("GET", "places/ChIJabc")
    assert len(outbound_http.requests) == 5


async def test_a_404_about_one_place_is_not_an_outage(outbound_http):
    outbound_http.respond_with(lambda request: httpx.Response(404, text="no such place"))
    service = GooglePlacesService()
    service.api_key = "real-key"
    for _ in range(6):
        with pytest.raises(PlacesError):
            await service._request("GET", "places/ChIJabc")
    assert breaker_module.breaker("google").state == CLOSED


# --- the daily Plan cap ----------------------------------------------------

def test_past_the_daily_cap_a_new_plan_is_refused_and_saved_plans_still_read(client, auth_headers, monkeypatch):
    monkeypatch.setattr(settings, "DAILY_PLAN_CAP", 1)
    first = fill_brief(client, auth_headers, new_chat(client, auth_headers)["id"])
    assert any(name == "plan.done" for name, _ in first)

    second = fill_brief(client, auth_headers, new_chat(client, auth_headers)["id"])

    names = [name for name, _ in second]
    assert "plan.stop" not in names  # never a Demo Plan instead
    error = dict(second)["error"]
    assert error["code"] == "at_capacity" and error["retryable"] is False
    assert error["message"] == "We're at capacity today. Please try again tomorrow."
    assert client.get("/api/v1/itineraries/", headers=auth_headers).status_code == 200


def test_the_cap_counts_everyone_and_a_refusal_costs_no_personal_plan(client, auth_headers, monkeypatch, db_session):
    from app.services.plan_quota import _table as plan_table

    monkeypatch.setattr(settings, "DAILY_PLAN_CAP", 1)
    guest = guest_headers(client)
    assert any(name == "plan.done" for name, _ in fill_brief(client, guest, new_chat(client, guest)["id"]))

    refused = fill_brief(client, auth_headers, new_chat(client, auth_headers)["id"])

    assert dict(refused)["error"]["code"] == "at_capacity"
    account = db_session.query(User).filter_by(email="tester@example.com").one()
    used = [row.used for row in db_session.execute(plan_table.select().where(plan_table.c.user_id == account.id))]
    assert sum(used) == 0  # the refused Plan didn't use one of the account's own Plans


def test_a_plan_that_fails_gives_its_capacity_back(client, auth_headers, monkeypatch):
    from app.routers import chats as chats_router
    from app.services.capacity import plans_today
    from app.services.planner import NoPlaces

    async def no_places(*args, **kwargs):
        raise NoPlaces("nothing")

    with monkeypatch.context() as m:
        m.setattr(chats_router, "make_plan", no_places)
        stream = fill_brief(client, auth_headers, new_chat(client, auth_headers)["id"])
    assert dict(stream)["error"]["code"] == "no_places"
    assert plans_today()["used"] == 0


# --- the admin endpoint ----------------------------------------------------

STATUS = "/api/v1/admin/status"


def test_admin_status_is_for_admins_only(client, auth_headers, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_EMAILS", ["boss@example.com"])
    assert client.get(STATUS).status_code in (401, 403)
    assert client.get(STATUS, headers=guest_headers(client)).status_code == 401
    assert client.get(STATUS, headers=auth_headers).status_code == 403


def test_admin_status_shows_plans_quota_and_breakers(client, auth_headers, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_EMAILS", ["Tester@Example.com"])
    fill_brief(client, auth_headers, new_chat(client, auth_headers)["id"])
    breaker_module.breaker("google").failure()

    body = client.get(STATUS, headers=auth_headers).json()

    assert body["plans"]["used"] == 1 and body["plans"]["cap"] == settings.DAILY_PLAN_CAP
    assert any(row["resource"] == "plans" for row in body["quota"])
    assert body["breakers"]["google"] == {"state": "closed", "recent_failures": 1, "open_for_seconds": None}
