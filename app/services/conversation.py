"""
The conversation (#168): what the chat does next, decided by code.

    step = await next_step(chat_state, brief, message, plan_stops=4, ...)
    step.kind     # ask, plan, change, review, confirm, answer, emergency, ...
    step.state    # the chat's state after this step
    step.say      # the bot's fixed words for this step (no LLM writes these)
    step.chips    # buttons to show under them

States:

    collecting --(Brief complete)--> planning --(Plan shown)--> reviewing
    reviewing --(a change)--> refining --(new Plan shown)--> reviewing
    reviewing --(looks good)--> confirmed
    any state --(a question)--> the same state, with a reminder after the answer

The chat API (#100) runs what a step asks for (the planner, the change,
the answer) and calls `after_plan` once a Plan or a change is on screen.

Chip taps arrive as structured messages (`ChipAnswer`, `ReviewAction`) and
never reach an LLM. Typed text goes through Understand (#91), whose rules
already catch "yes", "looks good" and short change requests without a model.
"""

from dataclasses import dataclass, field
from datetime import date, time, timedelta
from typing import Any, Dict, List, Literal, Optional, Sequence, Union

from app.core.cities import CITIES
from app.core.config import settings
from app.schemas.brief import BriefPatch, InterestWeight, today_in
from app.schemas.llm import ChangeRequest, PlaceRef, Turn
from app.services.intake import Understanding, understand
from app.services.intake_rules import parse_mode

State = Literal["collecting", "planning", "reviewing", "refining", "confirmed"]
STATES = ("collecting", "planning", "reviewing", "refining", "confirmed")

# --------------------------------------------------------------------------
# Messages in
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ChipAnswer:
    """A tapped answer to a Brief question: field is budget_amount, date, mode or interests."""

    field: Literal["budget_amount", "date", "mode", "interests"]
    value: Any


@dataclass(frozen=True)
class ReviewAction:
    """A tapped review chip; `stop` is set when the user picked which Stop to swap."""

    action: Literal["looks_good", "cheaper", "change_budget", "start_later", "swap_stop", "something_else"]
    stop: Optional[int] = None


@dataclass(frozen=True)
class Typed:
    text: str


Message = Union[ChipAnswer, ReviewAction, Typed]

# --------------------------------------------------------------------------
# Steps out
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Chip:
    label: str
    payload: Dict[str, Any]  # sent back as a ChipAnswer or ReviewAction


@dataclass
class Step:
    kind: Literal["ask", "plan", "change", "review", "confirm", "answer", "emergency", "redirect", "greet", "limit", "wait"]
    state: State
    say: str = ""
    chips: List[Chip] = field(default_factory=list)
    brief_patch: Optional[BriefPatch] = None
    change: Optional[ChangeRequest] = None
    question: Optional[str] = None
    place_ref: Optional[PlaceRef] = None
    assumptions: List[str] = field(default_factory=list)
    reminder: str = ""  # said after the answer, for a question asked mid-conversation
    account_required: bool = False  # a guest confirmed: the web opens the sign-in sheet (#126)
    used_llm: bool = False


# --------------------------------------------------------------------------
# Words (fixed copy: the LLM never writes these)
# --------------------------------------------------------------------------

ASK_BUDGET = "What's your budget per person?"
ASK_WHEN = "When are you going?"
ASK_MODE = "Day, night, or both?"
ASK_INTERESTS = "What are you into? Pick as many as you like, or tell me in your own words."
REVIEW = "Happy with this plan, or want to change something?"
REMINDER_REVIEW = "Back to your plan: happy with it?"
CONFIRMED = "Saved to History. Ask me anything about these places."
CONFIRMED_GUEST = "Great choice! Create a free account to keep this plan in History."
WHICH_STOP = "Which stop should I swap?"
WHAT_CHANGE = "Tell me what you'd like to change."
LIMIT = "That's as many changes as I can make in one chat. Start a new plan to keep going."
EMERGENCY = (
    "If you're in danger, call SAPS on 10111, or 112 from a mobile phone. "
    "If you can, get to a safe, busy place. I'm here when you're ready to plan again."
)
OFF_TOPIC = "I'm best at planning days and nights out. Want me to find you somewhere to go?"
GREET = "Hi! Let's plan something good."
NOTHING_YET = "There's no plan yet. Let's make one first."

REVIEW_CHIPS = [
    Chip("Looks good", {"action": "looks_good"}),
    Chip("Make it cheaper", {"action": "cheaper"}),
    Chip("Change budget", {"action": "change_budget"}),
    Chip("Start later", {"action": "start_later"}),
    Chip("Swap a stop", {"action": "swap_stop"}),
    Chip("Something else", {"action": "something_else"}),
]
BUDGET_AMOUNTS = {"ZAR": [300, 500, 1000, 2000], "USD": [50, 100, 200], "GBP": [40, 80, 150], "JPY": [5000, 10000, 20000]}
SYMBOLS = {"ZAR": "R", "USD": "$", "GBP": "£", "JPY": "¥"}
INTEREST_CHIPS = ["nature", "beach", "food", "coffee", "wine", "markets", "art", "history", "live_music", "clubbing", "bars", "family"]


def _money(amount: int, currency: str) -> str:
    return f"{SYMBOLS.get(currency, '')}{amount:,}"


def _budget_chips(currency: str) -> List[Chip]:
    chips = [Chip(_money(a, currency), {"field": "budget_amount", "value": a}) for a in BUDGET_AMOUNTS.get(currency, BUDGET_AMOUNTS["ZAR"])]
    return chips + [Chip("Custom", {"field": "budget_amount", "value": None})]


def _when_chips(today: date) -> List[Chip]:
    saturday = today + timedelta(days=(5 - today.weekday()) % 7)
    chips = [Chip("Today", {"field": "date", "value": today.isoformat()}),
             Chip("Tomorrow", {"field": "date", "value": (today + timedelta(days=1)).isoformat()})]
    if saturday > today + timedelta(days=1):
        chips.append(Chip("Saturday", {"field": "date", "value": saturday.isoformat()}))
    return chips + [Chip("Pick a date", {"field": "date", "value": None})]


MODE_CHIPS = [Chip("Day", {"field": "mode", "value": "day"}), Chip("Night", {"field": "mode", "value": "night"}),
              Chip("Full day", {"field": "mode", "value": "full_day"})]


def _interest_chips() -> List[Chip]:
    from app.services.interests import INTERESTS

    return [Chip(key.replace("_", " ").capitalize(), {"field": "interests", "value": [key]}) for key in INTEREST_CHIPS if key in INTERESTS]


# --------------------------------------------------------------------------
# Collecting the Brief
# --------------------------------------------------------------------------


def merge(brief: Dict[str, Any], patch: Optional[BriefPatch]) -> Dict[str, Any]:
    """The Brief draft with the patch applied (Interests added, not replaced). Validation happens when planning."""
    if patch is None:
        return dict(brief)
    out = dict(brief)
    for name in patch.model_fields_set:
        value = getattr(patch, name)
        if name == "interests":
            have = {i["interest"] if isinstance(i, dict) else i.interest: i for i in out.get("interests", [])}
            for item in value or []:
                have[item.interest] = item.model_dump()
            out["interests"] = [i if isinstance(i, dict) else i.model_dump() for i in have.values()]
        elif value is not None:
            # Dates and times as ISO strings: the draft is stored as JSON (a time used to crash the turn).
            out[name] = value.isoformat(timespec="minutes") if isinstance(value, time) else value.isoformat() if isinstance(value, date) else value
    return out


def missing(brief: Dict[str, Any]) -> Optional[str]:
    """The next Brief field to ask about, or None when there's enough to plan."""
    if brief.get("budget_amount") is None:
        return "budget_amount"
    if not brief.get("interests"):
        return "interests"
    if not brief.get("date"):
        return "date"
    if not brief.get("mode"):
        return "mode"
    return None


def _ask(field_name: str, brief: Dict[str, Any], state: State = "collecting", **extra) -> Step:
    city = CITIES.get(brief.get("city") or "cape-town")
    currency = city.currency if city else "ZAR"
    today = today_in(city.slug) if city else date.today()
    words, chips = {
        "budget_amount": (ASK_BUDGET, _budget_chips(currency)),
        "interests": (ASK_INTERESTS, _interest_chips()),
        "date": (ASK_WHEN, _when_chips(today)),
        "mode": (ASK_MODE, MODE_CHIPS),
    }[field_name]
    return Step("ask", state, say=words, chips=chips, **extra)


def _collect(brief: Dict[str, Any], patch: Optional[BriefPatch], **extra) -> Step:
    """After a Brief answer: the next question, or planning when nothing is missing."""
    draft = merge(brief, patch)
    if not draft.get("mode") and draft.get("interests"):
        # Interests decide day or night when the user didn't say (nature + clubbing = full day).
        inferred, _ = parse_mode("", [i["interest"] for i in draft["interests"]])
        if inferred:
            patch = BriefPatch.model_validate((patch.model_dump(exclude_unset=True) if patch else {}) | {"mode": inferred})
            draft["mode"] = inferred
    nxt = missing(draft)
    if nxt:
        return _ask(nxt, draft, brief_patch=patch, **extra)
    return Step("plan", "planning", brief_patch=patch, **extra)


def _chip_patch(answer: ChipAnswer) -> Optional[BriefPatch]:
    if answer.value is None:
        return None  # "Custom" / "Pick a date": the web asks for the value, then sends it
    if answer.field == "interests":
        return BriefPatch(interests=[InterestWeight(interest=i, weight=1.0) for i in answer.value])
    return BriefPatch.model_validate({answer.field: answer.value})


# --------------------------------------------------------------------------
# The step function
# --------------------------------------------------------------------------


def after_plan(state: State) -> Step:
    """Once a Plan or a changed Plan is on screen: ask if they're happy."""
    return Step("review", "reviewing", say=REVIEW, chips=list(REVIEW_CHIPS))


def _review_change(kind: str, changes_made: int, stops: Sequence[int] = (), detail: Optional[str] = None,
                   brief_patch: Optional[BriefPatch] = None) -> Step:
    if changes_made >= settings.CHANGES_PER_CHAT:
        return Step("limit", "reviewing", say=LIMIT)
    return Step("change", "refining", change=ChangeRequest(stops=list(stops), kind=kind, detail=detail), brief_patch=brief_patch)


def _on_review_action(action: ReviewAction, state: State, plan_stops: int, changes_made: int, is_guest: bool,
                      brief: Dict[str, Any]) -> Step:
    if state not in ("reviewing", "confirmed"):
        return Step("wait", state, say=NOTHING_YET if state == "collecting" else "")
    if action.action == "looks_good":
        return Step("confirm", "confirmed", say=CONFIRMED_GUEST if is_guest else CONFIRMED, account_required=is_guest)
    if action.action == "cheaper":
        return _review_change("cheaper", changes_made)
    if action.action == "change_budget":  # the amount chips come back as a Brief chip, which re-plans
        return _ask("budget_amount", brief, state="reviewing")
    if action.action == "start_later":
        return _review_change("later", changes_made)
    if action.action == "swap_stop":
        if action.stop is None:
            chips = [Chip(f"Stop {n}", {"action": "swap_stop", "stop": n}) for n in range(1, plan_stops + 1)]
            return Step("ask", "reviewing", say=WHICH_STOP, chips=chips)
        return _review_change("swap", changes_made, stops=[action.stop])
    return Step("ask", "reviewing", say=WHAT_CHANGE)  # something_else: they type it next


def _reminder(state: State, brief: Dict[str, Any]) -> str:
    if state == "reviewing":
        return REMINDER_REVIEW
    if state == "collecting":
        nxt = missing(brief)
        return _ask(nxt, brief).say if nxt else ""
    return ""


async def next_step(
    state: State,
    brief: Dict[str, Any],
    message: Message,
    *,
    plan_stops: int = 0,
    changes_made: int = 0,
    is_guest: bool = False,
    history: Sequence[Turn] = (),
    country: Optional[str] = None,
    pool: str = "users",
    llm=None,
) -> Step:
    """
    What the chat does with one message. `brief` is the Brief draft so far
    (dict, at least the city), `plan_stops` how many Stops the shown Plan has,
    `changes_made` how many changes this chat has had.
    """
    if state not in STATES:
        raise ValueError(f"unknown chat state {state!r}")
    if state in ("planning", "refining"):
        return Step("wait", state)  # the planner is running; the web disables input meanwhile

    if isinstance(message, ChipAnswer):
        if state != "collecting":
            # A Brief chip after a Plan exists: change the Brief and re-plan.
            return _review_change("other", changes_made, detail=f"{message.field} changed", brief_patch=_chip_patch(message))
        patch = _chip_patch(message)
        if patch is None:
            return _ask(message.field, brief)
        return _collect(brief, patch)

    if isinstance(message, ReviewAction):
        return _on_review_action(message, state, plan_stops, changes_made, is_guest, brief)

    turns = list(history) + [Turn(role="user", text=message.text)]
    understood: Understanding = await understand(
        turns, brief, has_plan=state in ("reviewing", "confirmed"), country=country, pool=pool, llm=llm,
    )
    extra = {"used_llm": understood.used_llm}

    if understood.intent == "unsafe":
        return Step("emergency", state, say=EMERGENCY, **extra)
    if understood.intent in ("ask_place", "ask_city"):
        return Step("answer", state, question=understood.question, place_ref=understood.place_ref,
                    reminder=_reminder(state, brief), **extra)
    if understood.intent == "off_topic":
        return Step("redirect", state, say=OFF_TOPIC, reminder=_reminder(state, brief), **extra)
    if understood.intent == "small_talk":
        return Step("greet", state, say=GREET if state == "collecting" else "", reminder=_reminder(state, brief), **extra)

    if state == "collecting":
        return _collect(brief, understood.patch, assumptions=understood.assumptions, **extra)

    if understood.intent == "confirm":
        if state == "confirmed":
            return Step("greet", state, **extra)
        return Step("confirm", "confirmed", say=CONFIRMED_GUEST if is_guest else CONFIRMED, account_required=is_guest, **extra)
    if understood.intent == "change_plan" and understood.change:
        step = _review_change(understood.change.kind, changes_made, stops=understood.change.stops, detail=understood.change.detail)
        step.place_ref, step.used_llm = understood.place_ref, understood.used_llm
        return step
    # brief_info after a Plan: "actually R500", "add wine" — a change to the Brief.
    if understood.patch.model_fields_set:
        step = _review_change("other", changes_made, detail=message.text[:200], brief_patch=understood.patch)
        step.assumptions, step.used_llm = understood.assumptions, understood.used_llm
        return step
    return Step("ask", state, say=WHAT_CHANGE if state == "reviewing" else "", **extra)
