"""Chat abuse limits (#116): message length, messages per chat and per day, and off-topic strikes."""

from datetime import datetime, timedelta, timezone

import app.schemas.brief as brief_module
from app.core.config import settings
from app.models.chat import Chat, ChatMessage
from app.schemas.llm import IntakeResult, LLMMeta
from app.services import intake as intake_module
from app.services.chat_limits import _reset_time
from app.services.llm import FakeLLMClient
from tests.test_chats import CHATS, fixed_today, new_chat, send  # noqa: F401  (fixed_today is an autouse fixture)


def post(client, headers, chat_id, **body):
    return client.post(f"{CHATS}/{chat_id}/messages", json=body, headers=headers)


def seed_messages(db, chat_id, count, when=None):
    for i in range(count):
        db.add(ChatMessage(chat_id=chat_id, role="user", content=f"message {i}", created_at=when or datetime.utcnow()))
    db.commit()


def test_a_typed_message_is_at_most_500_characters(client, auth_headers):
    chat = new_chat(client, auth_headers)
    assert post(client, auth_headers, chat["id"], content="a" * 501).status_code == 422
    assert post(client, auth_headers, chat["id"], content="a" * 500).status_code == 200


def test_a_full_chat_says_to_start_over(client, auth_headers, db_session, monkeypatch):
    monkeypatch.setattr(settings, "MESSAGES_PER_CHAT", 3)
    chat = new_chat(client, auth_headers)
    seed_messages(db_session, chat["id"], 3)

    resp = post(client, auth_headers, chat["id"], content="hello")

    assert resp.status_code == 429
    body = resp.json()
    assert body["code"] == "chat_full" and body["retryable"] is False
    assert "Start over" in body["message"]
    # a new chat is fine
    assert post(client, auth_headers, new_chat(client, auth_headers)["id"], content="hello").status_code == 200


def test_the_daily_limit_counts_every_chat_and_says_when_to_come_back(client, auth_headers, db_session, monkeypatch):
    monkeypatch.setattr(settings, "MESSAGES_PER_USER_PER_DAY", 4)
    now = datetime(2026, 12, 3, 8, 0)  # the fixed "now" of these tests, UTC
    first = new_chat(client, auth_headers)
    seed_messages(db_session, first["id"], 2, when=now)
    seed_messages(db_session, first["id"], 5, when=now - timedelta(days=1))  # yesterday's don't count
    second = new_chat(client, auth_headers)
    seed_messages(db_session, second["id"], 2, when=now)

    resp = post(client, auth_headers, second["id"], content="hello")

    assert resp.status_code == 429
    assert resp.json()["code"] == "daily_message_limit"
    assert resp.json()["message"] == "You've sent 4 messages today, the daily limit. You can send more after 02:00 tomorrow."


def test_limits_are_per_user(client, auth_headers, db_session, monkeypatch):
    monkeypatch.setattr(settings, "MESSAGES_PER_USER_PER_DAY", 2)
    chat = new_chat(client, auth_headers)
    seed_messages(db_session, chat["id"], 2, when=datetime(2026, 12, 3, 7, 0))
    guest = {"Authorization": f"Bearer {client.post('/api/v1/auth/guest').json()['access_token']}"}

    assert post(client, auth_headers, chat["id"], content="hello").status_code == 429
    assert post(client, guest, new_chat(client, guest)["id"], content="hello").status_code == 200


def test_reset_time_is_on_the_city_clock():
    assert _reset_time(datetime(2026, 12, 3, 8, 0, tzinfo=timezone.utc), "cape-town") == "02:00 tomorrow"
    # 01:00 in Cape Town is still the previous UTC day: the reset is later today
    assert _reset_time(datetime(2026, 12, 2, 23, 0, tzinfo=timezone.utc), "cape-town") == "02:00 today"
    assert brief_module.utc_now().tzinfo is not None


def test_after_two_off_topic_messages_the_llm_is_skipped_until_back_on_topic(client, auth_headers, db_session, monkeypatch):
    off = lambda: IntakeResult(intent="off_topic", meta=LLMMeta(provider="fake"))  # noqa: E731
    fake = FakeLLMClient("fake", intake=[off(), off(), off(), off()])
    monkeypatch.setattr(intake_module, "default_llm", fake)
    chat = new_chat(client, auth_headers)

    for text in ("write me a poem about cats", "what's the capital of france"):
        stream = send(client, auth_headers, chat["id"], content=text)
        assert "fallback" in dict(stream)
    assert len(fake.calls) == 2

    # the third goes to the rules only: still a canned redirect, and no LLM call
    stream = send(client, auth_headers, chat["id"], content="tell me a joke about dogs")
    assert "fallback" in dict(stream) or "message" in dict(stream)
    assert len(fake.calls) == 2

    # on topic again (the rules are sure of a budget): planning carries on
    stream = send(client, auth_headers, chat["id"], content="R500 for a day out")
    assert dict(stream)["brief"]["brief"]["budget_amount"] == 500
    strikes = [m.meta for m in db_session.query(ChatMessage).filter_by(chat_id=chat["id"], role="user").order_by(ChatMessage.id)]
    assert strikes[-1] in (None, {})
    assert db_session.get(Chat, chat["id"]).state == "collecting"
