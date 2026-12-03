"""
What the LLM steps take and return (app/services/llm.py, ADR 0006).

Intake (the Understand step, #91) turns the latest chat message into an
intent plus what it says about the Brief, a change or a question; compose
picks one candidate per Slot and writes the copy.
"""

from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(max_length=4000)


Intent = Literal["brief_info", "confirm", "change_plan", "ask_place", "ask_city", "small_talk", "off_topic", "unsafe"]
ChangeKind = Literal["cheaper", "pricier", "earlier", "later", "swap", "remove", "add", "other"]


class IntakePatch(BaseModel):
    """What this message says about the Plan, in the Brief's terms (#87); None means "not mentioned"."""

    model_config = ConfigDict(extra="forbid")
    interests: List[str] = Field(default_factory=list)  # keys from app/data/interests.yaml
    budget_amount: Optional[int] = Field(None, ge=0, le=1_000_000)  # in the city's currency
    budget_basis: Optional[Literal["per_person", "total"]] = None
    party_size: Optional[int] = Field(None, ge=1, le=50)
    date: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    mode: Optional[Literal["day", "night", "full_day"]] = None
    start_time: Optional[str] = Field(None, pattern=r"^\d{2}:\d{2}$")
    area: Optional[str] = Field(None, max_length=100)
    must_include: List[str] = Field(default_factory=list)  # tastes outside the Interests, as the user put them


class ChangeRequest(BaseModel):
    """A change to a Plan already shown (#102): which Stops (1-based, empty = let code decide) and what kind."""

    model_config = ConfigDict(extra="forbid")
    stops: List[int] = Field(default_factory=list)
    kind: ChangeKind
    detail: Optional[str] = Field(None, max_length=200)


class PlaceRef(BaseModel):
    """Which place a question is about, as the user referred to it; code resolves it (#169)."""

    model_config = ConfigDict(extra="forbid")
    stop: Optional[int] = None  # 1-based Stop number; -1 for "the last one"
    name: Optional[str] = Field(None, max_length=100)


class LLMMeta(BaseModel):
    """Which provider answered and what it cost in quota, for the planner trace (#105)."""

    provider: str  # "gemini", "groq" or "rules"
    model: Optional[str] = None
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0
    fallbacks: List[str] = Field(default_factory=list)  # e.g. ["gemini:quota", "groq:timeout"]


class IntakeResult(BaseModel):
    """The Understand step (#91): what the user means by their latest message. Structured only, no free text to show."""

    intent: Intent
    patch: IntakePatch = Field(default_factory=IntakePatch)
    change: Optional[ChangeRequest] = None
    place_ref: Optional[PlaceRef] = None
    question: Optional[str] = Field(None, max_length=300)  # the user's question, for ask_place / ask_city
    meta: LLMMeta


class SkeletonSlot(BaseModel):
    slot_id: str = Field(pattern=r"^s\d+$")
    kind: str  # breakfast, lunch, dinner, activity, nightlife
    start: str  # "09:00"
    interest: Optional[str] = None


class Candidate(BaseModel):
    key: str = Field(pattern=r"^s\d+c\d+$")  # what compose picks; mapped to a place ID in code
    name: str
    category: Optional[str] = None
    area: Optional[str] = None
    snippet: Optional[str] = None  # a line of guide text, with its source shown separately
    score: float = 0


class ComposedStop(BaseModel):
    slot_id: str
    candidate_key: str
    title: str = Field(max_length=120)
    description: str = Field(max_length=600)


class ComposeResult(BaseModel):
    intro: str = Field(max_length=600)
    stops: List[ComposedStop]
    meta: LLMMeta

    def by_slot(self) -> Dict[str, ComposedStop]:
        return {stop.slot_id: stop for stop in self.stops}
