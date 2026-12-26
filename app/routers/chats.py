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
import time
from typing import Any, AsyncIterator, Dict, List, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.core.cities import CITIES
from app.core.config import settings
from app.core.database import get_db
from app.core.rate_limit import limiter
from app.core.security import get_actor
from app.models.chat import BriefVersion, Chat, ChatMessage, PlanVersion, UnansweredQuestion
from app.models.place_note import PlaceNote
from app.models.place import Place
from app.models.user import User
from app.schemas.brief import Brief, readable_errors, today_in
from app.schemas.chat import ChatList, ChatOut, PlanVersionOut, StoredStop
from app.schemas.chat_events import (
    AnswerEvent, BriefEvent, ChatCreate, ChatEventStream, ChipOut, ErrorEvent, FallbackEvent, MessageEvent, MessageIn, RevertIn,
    StatusEvent,
)
from app.schemas.llm import Turn
from app.services.answer import PlaceInPlan, evidence_for, links_for, resolve_place
from app.services.answer import answer as answer_question
from app.services.history import save_plan
from app.services.chat_history import BadCursor, list_chats
from app.services.capacity import AT_CAPACITY, give_back_plan_capacity, take_plan_capacity
from app.services.chat_limits import refusal, rules_only
from app.services.conversation import ChipAnswer, ReviewAction, Typed, after_plan, merge, missing, next_step
from app.services.guests import take_guest_plan
from app.services.llm import RulesLLMClient, request_country
from app.services.places import places_service
from app.services.plan_quota import give_back_plan, take_plan
from app.services.costs import Cost
from app.services.fallback import as_meta, emergency, loggable, off_topic
from app.services.planner import NoPlaces, demo_pool, make_plan
from app.services.refine import CantChange, refine, revert
from app.services.retrieval import LiveChecks, PlaceCandidate
from app.services.trace import Trace

log = logging.getLogger(__name__)

router = APIRouter(prefix="/chats", tags=["chats"])

HEARTBEAT_SECONDS = 10
HISTORY_TURNS = 12

NO_PLAN_YET = "Once we've made your plan, ask me anything about its places."
CITY_QUESTIONS = "For now I can answer questions about those places."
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
    """Start a chat in a live or beta city (a hidden or unknown one is a 422). No Google or LLM calls."""
    chat = Chat(user_id=actor.id, city=body.city, state="collecting")
    db.add(chat)
    db.flush()
    db.add(BriefVersion(chat_id=chat.id, version=1, data={"city": body.city}))
    db.commit()
    db.refresh(chat)
    return get_chat(chat.id, db, actor)


@router.get("", response_model=ChatList)
def list_my_chats(
    cursor: Optional[str] = Query(None, max_length=200),
    limit: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
    actor: User = Depends(get_actor),
) -> ChatList:
    """History (#173): your chats, newest activity first, with their latest Plan. Guests get `expires_at`."""
    try:
        return ChatList(**list_chats(db, actor, cursor, limit))
    except BadCursor as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))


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


def _progress(step) -> bool:
    """Whether a message moved the chat on: it added to the Brief, or planned, changed, answered or confirmed."""
    patch = step.brief_patch.model_dump(exclude_none=True) if step.brief_patch is not None else {}
    added = any(value not in ([], {}, "") for value in patch.values())
    return added or step.kind in ("plan", "change", "answer", "confirm", "emergency")


class _Turn:
    """One message's work, emitting events as it goes."""

    def __init__(self, db: Session, chat: Chat, actor: User, request: Request, emit):
        self.db, self.chat, self.actor, self.request, self.emit = db, chat, actor, request, emit
        self.demo = not places_service.live
        self.pool = "guests" if actor.is_guest else "users"
        self.trace: Optional[Trace] = None  # set while a Plan is made or changed (#105)
        self.intake_ms = 0.0
        self.used_llm = False

    def _trace(self, city: str, kind: str) -> Trace:
        self.trace = Trace(self.chat.id, city, kind=kind)
        self.trace.data["latency_ms"]["intake"] = self.intake_ms
        self.trace.data["intake_used_llm"] = self.used_llm
        return self.trace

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
        quiet = rules_only(db, chat)  # off topic a few times in a row: no LLM until back on topic (#116)
        typed = body.chip is None and body.action is None
        user_row = ChatMessage(chat_id=chat.id, role="user", content=shown[:2000], kind="text" if typed else "chip")
        db.add(user_row)
        db.commit()

        brief_row = _latest_brief(db, chat)
        brief = dict(brief_row.data)
        versions = db.query(PlanVersion).filter_by(chat_id=chat.id).order_by(PlanVersion.created_at.desc()).all()
        plan_stops = len(versions[0].data.get("stops", [])) if versions else 0

        if isinstance(message, Typed):
            await self.emit(StatusEvent(demo=self.demo, text="Understanding…"))
        started = time.perf_counter()
        step = await next_step(chat.state, brief, message, plan_stops=plan_stops, changes_made=max(0, len(versions) - 1),
                               is_guest=self.actor.is_guest, history=history,
                               country=request_country(dict(self.request.headers)), pool=self.pool,
                               llm=RulesLLMClient() if quiet else None)
        self.intake_ms = round((time.perf_counter() - started) * 1000, 1)
        self.used_llm = step.used_llm

        if step.brief_patch is not None and step.brief_patch.model_fields_set:
            brief = merge(brief, step.brief_patch)
            brief_row = BriefVersion(chat_id=chat.id, version=brief_row.version + 1, data=brief)
            db.add(brief_row)
            await self.emit(BriefEvent(demo=self.demo, brief=brief, missing=missing(brief)))

        if step.kind == "redirect" or (quiet and not _progress(step)):
            user_row.meta = {"off_topic": True}  # still off topic: the rules keep reading the next one
        previous_state = chat.state
        chat.state = step.state
        db.commit()

        if step.kind == "plan" or (step.kind == "change" and not versions):
            await self.plan(brief, brief_row.version, back_to=previous_state)
        elif step.kind == "change":
            await self.change(step.change, brief, brief_row, versions[0])
        elif step.kind == "answer":
            await self.answer(step, brief, versions)
            await self.message(step.reminder)
        elif step.kind == "emergency":
            await self.fallback(emergency())  # fixed words, never an LLM's (#170 level 5)
        elif step.kind == "confirm" and not self.actor.is_guest and versions:
            save_plan(db, self.actor, versions[0].id)  # History (#101); saving again returns the same Trip
            await self.message(step.say, step.chips, step.account_required)
        elif step.kind == "redirect":
            await self.fallback(off_topic())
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

        if not take_plan_capacity(self.pool):  # everyone's Plans today (#115); a saved Plan can still be read
            chat.state = back_to
            await self.error("at_capacity", AT_CAPACITY)
            return
        quota = take_plan(db, actor)
        allowed = quota.allowed
        if allowed and actor.is_guest and take_guest_plan(self.request.client.host if self.request.client else None):
            give_back_plan(db, actor, quota.day)  # this network's guests have had their Plans today
            allowed = False
        if not allowed:
            give_back_plan_capacity(self.pool)
            chat.state = back_to
            code = "account_required" if actor.is_guest else "plan_limit"
            text = ("Guests can make a few Plans a day. Create a free account to keep planning." if actor.is_guest
                    else f"You've made {quota.limit} Plans today, your daily limit. You can make more tomorrow.")
            await self.error(code, text)
            return

        trace = self._trace(brief.city, "plan")
        live = LiveChecks(db, pool=self.pool)
        try:
            await make_plan(db, chat.id, brief, brief_version, emit=self.emit, live=live,
                            demo=self.demo, country=request_country(dict(self.request.headers)), pool=self.pool, trace=trace)
        except NoPlaces:
            give_back_plan(db, actor, quota.day)
            give_back_plan_capacity(self.pool)
            chat.state = back_to if back_to != "planning" else "collecting"
            await self.error("no_places", NO_PLACES.format(city=CITIES[brief.city].name))
            trace.finish(db, "no_places")
            return
        except Exception:
            give_back_plan(db, actor, quota.day)
            give_back_plan_capacity(self.pool)
            raise
        trace.finish(db, "ok")
        review = after_plan(chat.state)
        chat.state = review.state
        await self.message(review.say, review.chips)

    async def change(self, change, brief_data: Dict[str, Any], brief_row: BriefVersion, latest: PlanVersion) -> None:
        """Change only what was asked (#102), then back to the review question."""
        db, chat = self.db, self.chat
        trace = self._trace(chat.city, "change")
        try:
            brief = Brief.model_validate(brief_data)
            result = await refine(db, chat.id, brief, latest, brief_row.version, change, emit=self.emit,
                                  live=LiveChecks(db, pool=self.pool), demo=self.demo,
                                  country=request_country(dict(self.request.headers)), pool=self.pool, trace=trace)
        except CantChange as exc:
            chat.state = "reviewing"
            await self.message(str(exc), after_plan("reviewing").chips)
            trace.finish(db, "cant_change")
            return
        except ValidationError as exc:
            chat.state = "reviewing"
            await self.error("brief_invalid", " ".join(readable_errors(exc)) or "I couldn't make that change.")
            trace.finish(db, "brief_invalid")
            return
        trace.finish(db, "ok")
        if result.brief_patch is not None:
            data = merge(brief_data, result.brief_patch)
            db.add(BriefVersion(chat_id=chat.id, version=brief_row.version + 1, data=data))
            await self.emit(BriefEvent(demo=self.demo, brief=data, missing=missing(data)))
        await self.message(result.summary)
        review = after_plan(chat.state)
        chat.state = review.state
        await self.message(review.say, review.chips)

    def _plan_places(self, brief: Brief, version: PlanVersion) -> List[PlaceInPlan]:
        pool = {p.name: p for p in demo_pool(brief)} if self.demo else {}
        out = []
        for i, raw in enumerate(version.data.get("stops", [])):
            stop = StoredStop.model_validate(raw)
            row = self.db.get(Place, stop.catalogue_place_id) if stop.catalogue_place_id else None
            place = PlaceCandidate.of(row) if row else pool.get(stop.title)
            cost = Cost(stop.cost_min, stop.cost_max, stop.cost_basis or "unknown")
            notes = [n.text for n in self.db.query(PlaceNote).filter_by(place_id=row.id).order_by(PlaceNote.id.desc()).limit(5)] if row else []
            out.append(PlaceInPlan(index=i, name=place.name if place else stop.title, place=place, cost=cost,
                                   slot_kind=stop.slot_kind, start_time=stop.start_time, notes=notes))
        return out

    def _live_allowed(self) -> bool:
        cap = settings.ANSWER_LIVE_CHECKS_PER_CHAT_GUEST if self.actor.is_guest else settings.ANSWER_LIVE_CHECKS_PER_CHAT_USER
        used = sum(1 for m in self.db.query(ChatMessage).filter_by(chat_id=self.chat.id, kind="answer").all()
                   if (m.meta or {}).get("live"))
        return used < cap

    async def answer(self, step, brief_data: Dict[str, Any], versions: List[PlanVersion]) -> None:
        """A question about a place in the Plan (#169): from the evidence we hold, checked, or an honest "don't know"."""
        if not versions:
            await self.message(NO_PLAN_YET)
            return
        try:
            brief = Brief.model_validate(brief_data)
        except ValidationError:  # an older or partial Brief: answers only need the city
            brief = Brief.model_validate({"city": self.chat.city, "date": today_in(self.chat.city)})
        stops = self._plan_places(brief, versions[0])
        item = resolve_place(stops, step.place_ref, step.question or "")
        if item is None:
            names = ", ".join(s.name for s in stops)
            await self.message(f"Which place do you mean? Your plan has {names}. {CITY_QUESTIONS}" if stops else NO_PLAN_YET)
            return

        live = None
        if not self.demo and item.place is not None and item.place.google_place_id and self._live_allowed():
            live = await LiveChecks(self.db, pool=self.pool, limit=1).check(item.place)
        city = CITIES[brief.city]
        maps = (live.maps_url if live is not None and live.confirmed else None) or (
            f"https://www.google.com/maps/search/?api=1&query={quote(item.name + ', ' + city.name)}"
            + (f"&query_place_id={item.place.google_place_id}" if item.place and item.place.google_place_id else ""))
        evidence = evidence_for(item, brief, live)
        answered = await answer_question(
            step.question or "", item, evidence, other_names=[s.name for s in stops if s.index != item.index],
            links=links_for(item, live, maps), brief=brief, country=request_country(dict(self.request.headers)), pool=self.pool,
        )
        sources = [{"label": e.label, "url": e.url} for e in answered.evidence]
        meta = {"place": item.name, "answerable": answered.answerable, "evidence_ids": [e.id for e in answered.evidence],
                "sources": sources, "live": live is not None, "rejected": answered.rejected}
        if answered.fallback is not None:
            self.db.add(UnansweredQuestion(
                chat_id=self.chat.id, place_id=item.place.place_id if item.place and item.place.place_id > 0 else None,
                place_name=item.name, question=loggable(step.question or ""), reason=answered.fallback.reason,
                level=answered.fallback.level))
            await self.fallback(answered.fallback, place=item.name, sources=sources, extra=meta)
            return
        self.db.add(ChatMessage(chat_id=self.chat.id, role="assistant", content=answered.text[:2000], kind="answer", meta=meta))
        await self.emit(AnswerEvent(demo=self.demo, text=answered.text, place=item.name, answerable=True,
                                    sources=sources, links=answered.links))

    async def fallback(self, fb, place: Optional[str] = None, sources=(), extra: Optional[dict] = None) -> None:
        """A rung of the fallback ladder (#170), stored as a "fallback" message with its level and actions."""
        self.db.add(ChatMessage(chat_id=self.chat.id, role="assistant", content=fb.text[:2000], kind="fallback",
                                meta={**(extra or {}), **as_meta(fb, place)}))
        await self.emit(FallbackEvent(demo=self.demo, level=fb.level, text=fb.text, place=place,
                                      actions=fb.actions, sources=list(sources)))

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
    refused = refusal(db, chat, actor)
    if refused is not None:
        code, text = refused
        return JSONResponse(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            content={"code": code, "message": text, "retryable": False, "detail": text})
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
            if turn.trace is not None:
                turn.trace.finish(db, "cancelled")
            raise
        except Exception:
            log.exception("chat turn failed", extra={"chat_id": chat.id})
            db.rollback()
            chat.state = state_before if state_before not in ("planning", "refining") else "collecting"
            await turn.error("server_error", BUSY, retryable=True)
            db.commit()
            if turn.trace is not None:
                turn.trace.finish(db, "error")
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

