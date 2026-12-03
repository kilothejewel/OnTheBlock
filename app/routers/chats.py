"""
The chat planner API (#100).

    POST /chats                      {city} → the new chat
    GET  /chats/{id}                 messages, the current Brief, state and Plan versions
    POST /chats/{id}/messages        {content | chip | action} → text/event-stream

Every route takes an account or a guest (get_actor, #125) and only ever
shows the caller's own chats: anyone else's chat id is a 404.

One message runs one turn: the conversation (#168) decides what happens,
and the planner (#92–#99) runs when it says so. Events stream as they come
(status, brief, message, plan.stop, plan.done, answer, error), with a
keep-alive comment every 10 s; if the client goes away, the work stops.
"""

import asyncio
import logging
from typing import Any, AsyncIterator, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.core.cities import CITIES
from app.core.database import get_db
from app.core.rate_limit import limiter
from app.core.security import get_actor
from app.models.chat import BriefVersion, Chat, ChatMessage, PlanVersion
from app.models.user import User
from app.schemas.brief import Brief, readable_errors
from app.schemas.chat import ChatOut, PlanVersionOut
from app.schemas.chat_events import (
    AnswerEvent, BriefEvent, ChatCreate, ChatEventStream, ChipOut, ErrorEvent, MessageEvent, MessageIn, RevertIn, StatusEvent,
)
from app.schemas.llm import Turn
from app.services.conversation import ChipAnswer, ReviewAction, Typed, after_plan, merge, missing, next_step
from app.services.guests import take_guest_plan
from app.services.llm import request_country
from app.services.places import places_service
from app.services.plan_quota import give_back_plan, take_plan
from app.services.planner import NoPlaces, make_plan
from app.services.refine import CantChange, refine, revert
from app.services.retrieval import LiveChecks

log = logging.getLogger(__name__)

router = APIRouter(prefix="/chats", tags=["chats"])

HEARTBEAT_SECONDS = 10
HISTORY_TURNS = 12

NOT_YET = "I can't answer questions about places just yet. That's coming soon."
NO_PLACES = "I couldn't find enough places for that in {city} right now. Try other interests or another area."
BUSY = "Something went wrong on our side. Please try again."


class ChatDetail(ChatOut):
    state: str
    brief: Dict[str, Any] = {}


def _own_chat(db: Session, chat_id: str, actor: User) -> Chat:
    chat = db.get(Chat, chat_id)
    if chat is None or chat.user_id != actor.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat not found")
    return chat


def _latest_brief(db: Session, chat: Chat) -> BriefVersion:
    return db.query(BriefVersion).filter_by(chat_id=chat.id).order_by(BriefVersion.version.desc()).first()


@router.post("", response_model=ChatDetail, status_code=status.HTTP_201_CREATED)
def create_chat(body: ChatCreate, db: Session = Depends(get_db), actor: User = Depends(get_actor)) -> ChatDetail:
    """Start a chat in a city. No Google or LLM calls."""
    if body.city not in CITIES:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Unknown city {body.city!r}")
    chat = Chat(user_id=actor.id, city=body.city, state="collecting")
    db.add(chat)
    db.flush()
    db.add(BriefVersion(chat_id=chat.id, version=1, data={"city": body.city}))
    db.commit()
    db.refresh(chat)
    return get_chat(chat.id, db, actor)


@router.get("/{chat_id}", response_model=ChatDetail)
def get_chat(chat_id: str, db: Session = Depends(get_db), actor: User = Depends(get_actor)) -> ChatDetail:
    chat = _own_chat(db, chat_id, actor)
    brief = _latest_brief(db, chat)
    detail = ChatOut.model_validate(chat).model_dump()
    return ChatDetail(**detail, state=chat.state, brief=brief.data if brief else {"city": chat.city})


@router.post("/{chat_id}/revert", response_model=PlanVersionOut, status_code=status.HTTP_201_CREATED)
def revert_plan(chat_id: str, body: RevertIn, db: Session = Depends(get_db), actor: User = Depends(get_actor)) -> PlanVersionOut:
    """Undo (#102): an earlier Plan version of this chat becomes the latest again, exactly as it was."""
    chat = _own_chat(db, chat_id, actor)
    if chat.state in ("planning", "refining"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Wait for the plan to finish first.")
    try:
        version = revert(db, chat.id, body.version_id)
    except LookupError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan version not found")
    db.add(ChatMessage(chat_id=chat.id, role="assistant", content="Undone: back to your previous plan."))
    chat.state = "reviewing"
    db.commit()
    db.refresh(version)
    return PlanVersionOut.model_validate(version)


def _message(body: MessageIn):
    if body.chip is not None:
        return ChipAnswer(body.chip.field, body.chip.value), f"{body.chip.field}: {body.chip.value}"
    if body.action is not None:
        label = body.action.action.replace("_", " ") + (f" {body.action.stop}" if body.action.stop else "")
        return ReviewAction(body.action.action, body.action.stop), label
    return Typed(body.content), body.content


class _Turn:
    """One message's work, emitting events as it goes."""

    def __init__(self, db: Session, chat: Chat, actor: User, request: Request, emit):
        self.db, self.chat, self.actor, self.request, self.emit = db, chat, actor, request, emit
        self.demo = not places_service.live
        self.pool = "guests" if actor.is_guest else "users"

    def _say(self, text: str) -> None:
        if text:
            self.db.add(ChatMessage(chat_id=self.chat.id, role="assistant", content=text[:2000]))

    async def message(self, text: str, chips=(), account_required: bool = False) -> None:
        if not text:
            return
        self._say(text)
        await self.emit(MessageEvent(demo=self.demo, text=text, account_required=account_required,
                                     chips=[ChipOut(label=c.label, payload=c.payload) for c in chips]))

    async def run(self, body: MessageIn) -> None:
        db, chat = self.db, self.chat
        message, shown = _message(body)
        history = [Turn(role=m.role, text=m.content) for m in
                   db.query(ChatMessage).filter_by(chat_id=chat.id).order_by(ChatMessage.id.desc()).limit(HISTORY_TURNS)][::-1]
        db.add(ChatMessage(chat_id=chat.id, role="user", content=shown[:2000]))
        db.commit()

        brief_row = _latest_brief(db, chat)
        brief = dict(brief_row.data)
        versions = db.query(PlanVersion).filter_by(chat_id=chat.id).order_by(PlanVersion.created_at.desc()).all()
        plan_stops = len(versions[0].data.get("stops", [])) if versions else 0

        if isinstance(message, Typed):
            await self.emit(StatusEvent(demo=self.demo, text="Understanding…"))
        step = await next_step(chat.state, brief, message, plan_stops=plan_stops, changes_made=max(0, len(versions) - 1),
                               is_guest=self.actor.is_guest, history=history,
                               country=request_country(dict(self.request.headers)), pool=self.pool)

        if step.brief_patch is not None and step.brief_patch.model_fields_set:
            brief = merge(brief, step.brief_patch)
            brief_row = BriefVersion(chat_id=chat.id, version=brief_row.version + 1, data=brief)
            db.add(brief_row)
            await self.emit(BriefEvent(demo=self.demo, brief=brief, missing=missing(brief)))

        previous_state = chat.state
        chat.state = step.state
        db.commit()

        if step.kind == "plan" or (step.kind == "change" and not versions):
            await self.plan(brief, brief_row.version, back_to=previous_state)
        elif step.kind == "change":
            await self.change(step.change, brief, brief_row, versions[0])
        elif step.kind == "answer":
            await self.emit(AnswerEvent(demo=self.demo, text=NOT_YET))
            self._say(NOT_YET)
            await self.message(step.reminder)
        else:
            for line in step.assumptions:
                await self.message(line)
            await self.message(step.say, step.chips, step.account_required)
            await self.message(step.reminder)
        db.commit()

    async def plan(self, brief_data: Dict[str, Any], brief_version: int, back_to: str) -> None:
        db, chat, actor = self.db, self.chat, self.actor
        try:
            brief = Brief.model_validate(brief_data)
        except ValidationError as exc:
            chat.state = back_to
            await self.error("brief_invalid", " ".join(readable_errors(exc)) or "That plan needs a bit more detail.")
            return

        quota = take_plan(db, actor)
        allowed = quota.allowed
        if allowed and actor.is_guest and take_guest_plan(self.request.client.host if self.request.client else None):
            give_back_plan(db, actor, quota.day)  # this network's guests have had their Plans today
            allowed = False
        if not allowed:
            chat.state = back_to
            code = "account_required" if actor.is_guest else "plan_limit"
            text = ("Guests can make a few Plans a day. Create a free account to keep planning." if actor.is_guest
                    else f"You've made {quota.limit} Plans today, your daily limit. You can make more tomorrow.")
            await self.error(code, text)
            return

        try:
            await make_plan(db, chat.id, brief, brief_version, emit=self.emit, live=LiveChecks(db, pool=self.pool),
                            demo=self.demo, country=request_country(dict(self.request.headers)), pool=self.pool)
        except NoPlaces:
            give_back_plan(db, actor, quota.day)
            chat.state = back_to if back_to != "planning" else "collecting"
            await self.error("no_places", NO_PLACES.format(city=CITIES[brief.city].name))
            return
        except Exception:
            give_back_plan(db, actor, quota.day)
            raise
        review = after_plan(chat.state)
        chat.state = review.state
        await self.message(review.say, review.chips)

    async def change(self, change, brief_data: Dict[str, Any], brief_row: BriefVersion, latest: PlanVersion) -> None:
        """Change only what was asked (#102), then back to the review question."""
        db, chat = self.db, self.chat
        try:
            brief = Brief.model_validate(brief_data)
            result = await refine(db, chat.id, brief, latest, brief_row.version, change, emit=self.emit,
                                  live=LiveChecks(db, pool=self.pool), demo=self.demo,
                                  country=request_country(dict(self.request.headers)), pool=self.pool)
        except CantChange as exc:
            chat.state = "reviewing"
            await self.message(str(exc), after_plan("reviewing").chips)
            return
        except ValidationError as exc:
            chat.state = "reviewing"
            await self.error("brief_invalid", " ".join(readable_errors(exc)) or "I couldn't make that change.")
            return
        if result.brief_patch is not None:
            data = merge(brief_data, result.brief_patch)
            db.add(BriefVersion(chat_id=chat.id, version=brief_row.version + 1, data=data))
            await self.emit(BriefEvent(demo=self.demo, brief=data, missing=missing(data)))
        await self.message(result.summary)
        review = after_plan(chat.state)
        chat.state = review.state
        await self.message(review.say, review.chips)

    async def error(self, code: str, text: str, retryable: bool = False) -> None:
        self._say(text)
        await self.emit(ErrorEvent(demo=self.demo, code=code, message=text, retryable=retryable))


def _sse(event: BaseModel) -> str:
    return f"event: {event.type}\ndata: {event.model_dump_json()}\n\n"


@router.post(
    "/{chat_id}/messages",
    response_class=StreamingResponse,
    responses={200: {"model": ChatEventStream, "description": "Server-Sent Events: each event's data is one ChatEventStream.event"}},
)
@limiter.limit("10/minute")
async def send_message(chat_id: str, body: MessageIn, request: Request, db: Session = Depends(get_db),
                       actor: User = Depends(get_actor)) -> StreamingResponse:
    chat = _own_chat(db, chat_id, actor)
    queue: asyncio.Queue = asyncio.Queue()

    async def emit(event: BaseModel) -> None:
        await queue.put(event)

    async def work() -> None:
        turn = _Turn(db, chat, actor, request, emit)
        state_before = chat.state
        try:
            await turn.run(body)
        except asyncio.CancelledError:
            db.rollback()
            chat.state = state_before if state_before not in ("planning", "refining") else "collecting"
            db.commit()
            raise
        except Exception:
            log.exception("chat turn failed", extra={"chat_id": chat.id})
            db.rollback()
            chat.state = state_before if state_before not in ("planning", "refining") else "collecting"
            await turn.error("server_error", BUSY, retryable=True)
            db.commit()
        finally:
            await queue.put(None)

    async def stream() -> AsyncIterator[str]:
        task = asyncio.create_task(work())
        try:
            while True:
                try:
                    event: Optional[BaseModel] = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECONDS)
                except asyncio.TimeoutError:
                    if await request.is_disconnected():
                        break
                    yield ": keep-alive\n\n"
                    continue
                if event is None:
                    break
                yield _sse(event)
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(stream(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive",
    })

