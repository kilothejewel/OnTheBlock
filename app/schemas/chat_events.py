"""
What the chat API takes and streams (#100).

`POST /chats/{id}/messages` takes typed text, a chip answer or a review
action, and answers with Server-Sent Events. Each event's `data` is one of
the models below, as JSON; its `type` is also the SSE event name.

Display fields on a Stop (name, Area, Maps link, and the live rating when
the Stop was confirmed) are for showing only: `plan_versions` stores IDs and
our own fields (schemas/chat.py, ADR 0002).
"""

from typing import Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, model_validator

from app.core.cities import PlannableCity

from app.schemas.chat import MAX_MESSAGE_CHARS


class ChatCreate(BaseModel):
    city: PlannableCity = Field(description="A live or beta city's slug; a hidden or unknown city gets a 422")


class ChipIn(BaseModel):
    field: Literal["budget_amount", "date", "mode", "interests"]
    value: Any = None


class ActionIn(BaseModel):
    action: Literal["looks_good", "cheaper", "change_budget", "start_later", "swap_stop", "something_else"]
    stop: Optional[int] = Field(None, ge=1)


class MessageIn(BaseModel):
    """Exactly one of: what they typed, a chip they tapped about the Brief, or a review button."""

    content: Optional[str] = Field(None, min_length=1, max_length=MAX_MESSAGE_CHARS)
    chip: Optional[ChipIn] = None
    action: Optional[ActionIn] = None

    @model_validator(mode="after")
    def _one(self):
        if sum(x is not None for x in (self.content, self.chip, self.action)) != 1:
            raise ValueError("send exactly one of content, chip or action")
        return self


class ChipOut(BaseModel):
    label: str
    payload: Dict[str, Any]


class LegOut(BaseModel):
    mode: Literal["walk", "drive", "e_hailing"]
    minutes: int
    cost_min: Optional[int] = None
    cost_max: Optional[int] = None


class SourceOut(BaseModel):
    title: str
    url: str
    licence: str


class StopOut(BaseModel):
    index: int  # 1-based, as the user refers to Stops
    slot_kind: str
    start_time: str  # "HH:MM" on the city's clock
    end_time: str
    name: str
    area: Optional[str] = None
    maps_url: Optional[str] = None
    title: str
    why: str
    tip: Optional[str] = None
    cost_min: Optional[int] = None
    cost_max: Optional[int] = None
    cost_basis: str
    badges: List[str] = []
    rating: Optional[float] = None  # live, only when confirmed; never stored
    user_rating_count: Optional[int] = None
    sources: List[SourceOut] = []
    travel_to_next: Optional[LegOut] = None


class _Event(BaseModel):
    demo: bool = False


class StatusEvent(_Event):
    type: Literal["status"] = "status"
    text: str


class BriefEvent(_Event):
    type: Literal["brief"] = "brief"
    brief: Dict[str, Any]
    missing: Optional[str] = None  # the next thing the bot will ask about


class MessageEvent(_Event):
    type: Literal["message"] = "message"
    text: str
    chips: List[ChipOut] = []
    account_required: bool = False  # a guest confirmed: open the sign-up sheet (#126)


class StopEvent(_Event):
    type: Literal["plan.stop"] = "plan.stop"
    stop: StopOut


class PlanDoneEvent(_Event):
    type: Literal["plan.done"] = "plan.done"
    plan_version_id: str
    title: str
    total_min: Optional[int] = None
    total_max: Optional[int] = None
    currency: str
    notes: List[str] = []
    trace_id: Optional[str] = None  # the planner trace (#105), for an admin's debug view


class PlanChangeEvent(_Event):
    """Before a changed Plan's Stops: what changed, and the version Undo goes back to (#102)."""

    type: Literal["plan.change"] = "plan.change"
    summary: str
    previous_version_id: str


class AnswerSource(BaseModel):
    label: str  # "Our places list", "Google Maps (today)", "Cost estimate", ...
    url: Optional[str] = None


class LinkOut(BaseModel):
    label: str
    url: str


class AnswerEvent(_Event):
    type: Literal["answer"] = "answer"
    text: str
    place: Optional[str] = None  # which Stop it's about
    answerable: bool = True
    sources: List[AnswerSource] = []  # what the answer rests on (#169)
    links: List[LinkOut] = []  # the place's website, phone, Maps: for what we can't answer


class ActionOut(BaseModel):
    kind: Literal["website", "call", "maps", "ask_else", "retry", "plan"]
    label: str
    url: Optional[str] = None


class FallbackEvent(_Event):
    """The fallback ladder (#170): 2 partial, 3 can't say, 4 off-topic, 5 emergency, 6 system trouble."""

    type: Literal["fallback"] = "fallback"
    level: int = Field(ge=2, le=6)
    text: str
    place: Optional[str] = None
    actions: List[ActionOut] = []
    sources: List[AnswerSource] = []  # for a partial answer: what the known part rests on


class ErrorEvent(_Event):
    type: Literal["error"] = "error"
    code: str
    message: str
    retryable: bool = False


ChatEvent = Union[StatusEvent, BriefEvent, MessageEvent, StopEvent, PlanChangeEvent, PlanDoneEvent, AnswerEvent, FallbackEvent,
                  ErrorEvent]


class RevertIn(BaseModel):
    version_id: str


class ChatEventStream(BaseModel):
    """Documents the stream in the OpenAPI schema (and so the TypeScript client): one of these per SSE event."""

    event: ChatEvent = Field(discriminator="type")
