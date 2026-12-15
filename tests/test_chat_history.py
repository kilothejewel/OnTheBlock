"""History of chats (#173): GET /chats lists your own chats with their latest Plan."""

from datetime import datetime, timedelta

from app.models.chat import Chat
from app.models.user import User
from tests.test_chats import CHATS, fill_brief, fixed_today, guest_headers, new_chat, send  # noqa: F401  (fixed_today is autouse)


def history(client, headers, **params):
    resp = client.get(CHATS, params=params, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_a_planned_chat_is_listed_with_a_summary_of_its_plan(client, auth_headers):
    chat = new_chat(client, auth_headers)
    send(client, auth_headers, chat["id"], content="A day out with nature and food")
    fill_brief(client, auth_headers, chat["id"])

    page = history(client, auth_headers)

    assert page["next_cursor"] is None and page["expires_at"] is None  # an account keeps its history
    [item] = page["items"]
    assert (item["id"], item["city"], item["title"]) == (chat["id"], "cape-town", "A day out with nature and food")
    plan = item["plan"]
    assert plan["date"] == "2026-12-05" and plan["mode"] == "day" and plan["budget_amount"] == 1000
    assert set(plan["interests"]) >= {"nature", "food"}
    assert plan["stops"] >= 2 and plan["cover_kind"] and len(plan["stop_titles"]) >= 2
    assert plan["cover_place_id"] is None  # Demo Stops carry no Google ID


def test_chips_alone_leave_the_title_empty_and_an_empty_chat_is_not_listed(client, auth_headers):
    new_chat(client, auth_headers)  # nothing said: not listed
    chat = new_chat(client, auth_headers)
    fill_brief(client, auth_headers, chat["id"])

    [item] = history(client, auth_headers)["items"]
    assert item["id"] == chat["id"] and item["title"] == ""


def test_guests_see_their_own_with_when_they_expire(client, db_session):
    guest = guest_headers(client)
    chat = new_chat(client, guest)
    send(client, guest, chat["id"], content="Coffee and a walk")

    page = history(client, guest)

    assert [i["id"] for i in page["items"]] == [chat["id"]]
    expires = datetime.fromisoformat(page["expires_at"])
    assert timedelta(days=29) < expires - datetime.utcnow() <= timedelta(days=30, minutes=1)


def test_someone_elses_chats_are_never_listed_or_opened(client, auth_headers):
    mine = new_chat(client, auth_headers)
    send(client, auth_headers, mine["id"], content="Mine")
    guest = guest_headers(client)

    assert history(client, guest)["items"] == []
    assert client.get(f"{CHATS}/{mine['id']}", headers=guest).status_code == 404


def test_pages_follow_the_cursor_newest_first(client, auth_headers, db_session):
    ids = []
    for n in range(5):
        chat = new_chat(client, auth_headers)
        send(client, auth_headers, chat["id"], content=f"Chat {n}")
        ids.append(chat["id"])
    # spread the activity out so the order is certain
    for n, chat_id in enumerate(ids):
        db_session.get(Chat, chat_id).updated_at = datetime(2026, 12, 1, 12, n)
    db_session.commit()

    first = history(client, auth_headers, limit=2)
    second = history(client, auth_headers, limit=2, cursor=first["next_cursor"])
    third = history(client, auth_headers, limit=2, cursor=second["next_cursor"])

    seen = [i["id"] for page in (first, second, third) for i in page["items"]]
    assert seen == ids[::-1]
    assert third["next_cursor"] is None


def test_a_bad_cursor_is_a_422(client, auth_headers):
    assert client.get(CHATS, params={"cursor": "not-a-cursor"}, headers=auth_headers).status_code == 422


def test_no_token_is_refused(client):
    assert client.get(CHATS).status_code == 401


def test_the_guest_banner_date_follows_their_last_visit(client, db_session):
    guest = guest_headers(client)
    chat = new_chat(client, guest)
    send(client, guest, chat["id"], content="Hello")
    user = db_session.query(User).filter_by(is_guest=True).one()
    assert history(client, guest)["expires_at"].startswith(
        (user.last_seen_at + timedelta(days=30)).date().isoformat()
    )
