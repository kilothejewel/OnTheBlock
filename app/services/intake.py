"""
Understand (#91): what the user means by the message they just typed.

    understood = await understand(history, brief, has_plan=False)
    understood.intent        # brief_info, confirm, change_plan, ask_place, ...
    understood.patch         # a BriefPatch (#87), ready for apply_patch
    understood.assumptions   # sentences the reply states: "Budget is per person"

Only typed text comes here: chip taps fill the Brief in code (#168). The
rules (app/services/intake_rules.py) read the message first; when they're
sure ("yes", "make it cheaper", "R1,000, nature and clubbing", an
emergency), no LLM is called. Otherwise the LLM chain (#90) answers in a
fixed schema, falling back to the same rules when no provider can.

What comes back is structure only: there is no free text from a model that
the chat shows as-is, so a message can't make the bot say or do anything
outside the schema. Code checks every field again here.
"""

import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, Sequence

from pydantic import ValidationError

from app.core.cities import CITIES
from app.schemas.brief import BriefPatch, InterestWeight, today_in
from app.schemas.llm import ChangeRequest, IntakePatch, IntakeResult, LLMMeta, PlaceRef, Turn
from app.services.intake_rules import parse_date, parse_mode, rules_understand
from app.services.llm import llm as default_llm

log = logging.getLogger(__name__)

# Below this many units of the city's currency, a Plan sticks to free and very cheap things.
SHOESTRING = {"ZAR": 100, "USD": 10, "GBP": 8, "JPY": 1000}

MODE_WORDS = {
    "day": "Planning a day out",
    "night": "Planning a night out",
    "full_day": "Planning a full day, from morning into the night",
}


@dataclass
class Understanding:
    intent: str
    patch: BriefPatch
    change: Optional[ChangeRequest] = None
    place_ref: Optional[PlaceRef] = None
    question: Optional[str] = None
    assumptions: List[str] = field(default_factory=list)
    used_llm: bool = False
    meta: Optional[LLMMeta] = None


def to_brief_patch(patch: IntakePatch, city_slug: Optional[str] = None) -> BriefPatch:
    """
    The Understand patch in the Brief's own terms. Each field is checked on its
    own, so one bad value (a 40-person party, an unknown Area) drops that field,
    not the whole message.
    """
    fields: Dict[str, Any] = {}
    if patch.interests:
        fields["interests"] = [InterestWeight(interest=i, weight=1.0) for i in dict.fromkeys(patch.interests)]
    for name in ("budget_amount", "budget_basis", "party_size", "date", "mode", "start_time"):
        value = getattr(patch, name)
        if value is not None:
            fields[name] = value
    if patch.must_include:
        fields["must_include"] = patch.must_include
    if patch.area and city_slug:
        from app.services.areas import areas_for

        wanted = patch.area.strip().lower()
        match = next((a.slug for a in areas_for(city_slug) if wanted in (a.slug, a.name.lower())), None)
        if match:
            fields["area"] = match

    kept: Dict[str, Any] = {}
    for name, value in fields.items():
        try:
            BriefPatch.model_validate({name: value})
            kept[name] = value
        except ValidationError:
            log.info("understand dropped a field that didn't validate", extra={"field": name})
    return BriefPatch.model_validate(kept)


def _stated(text: str) -> set:
    """Brief fields the message says outright (not inferred)."""
    from app.services.intake_rules import _PER_PERSON, _TOTAL

    return {"budget_basis"} if (_PER_PERSON.search(text) or _TOTAL.search(text)) else set()


def _assumptions(text: str, patch: BriefPatch, brief: Dict[str, Any], today: date, currency: str) -> List[str]:
    """What the reply should say it assumed, so the user can correct it."""
    said: List[str] = []
    if "date" in patch.model_fields_set:
        _, guess = parse_date(text, today)
        if guess:
            said.append(guess)
    if "mode" in patch.model_fields_set and patch.mode:
        _, inferred = parse_mode(text, [i.interest for i in patch.interests or []])
        if inferred:
            said.append(MODE_WORDS[patch.mode])
    if patch.budget_amount is not None:
        if patch.budget_basis is None and not brief.get("budget_basis"):
            said.append("Budget is per person")
        elif patch.budget_basis == "total" and patch.party_size and "budget_basis" not in _stated(text):
            said.append(f"Budget is the total for {patch.party_size} people")
        if patch.budget_amount < SHOESTRING.get(currency, 0):
            said.append("Keeping it to free and very cheap things")
    return said


async def understand(
    history: Sequence[Turn],
    brief: Optional[Dict[str, Any]] = None,
    *,
    has_plan: bool = False,
    country: Optional[str] = None,
    pool: str = "users",
    llm=None,
) -> Understanding:
    """
    Read the latest user message in `history`. `brief` is what's known so far
    (a dict of Brief fields, at least the city); `has_plan` says a Plan is on
    screen, which makes "cheaper" a change rather than a budget.
    """
    brief = brief or {}
    city_slug = brief.get("city") or "cape-town"
    city = CITIES.get(city_slug)
    currency = city.currency if city else "ZAR"
    today = today_in(city_slug) if city else date.today()
    latest = next((t.text for t in reversed(history) if t.role == "user"), "")

    result, sure = rules_understand(latest, has_plan=has_plan, today=today, currency=currency, city=city_slug if city else None)
    used_llm = False
    if not sure:
        chain = llm or default_llm
        result = await chain.extract_brief(history, brief, country=country, pool=pool, today=today.isoformat(), has_plan=has_plan)
        used_llm = result.meta.provider != "rules"

    result = _checked(result, has_plan)
    patch = to_brief_patch(result.patch, city_slug)
    return Understanding(
        intent=result.intent,
        patch=patch,
        change=result.change if result.intent == "change_plan" else None,
        place_ref=result.place_ref if result.intent in ("ask_place", "change_plan") else None,
        question=result.question if result.intent in ("ask_place", "ask_city") else None,
        assumptions=_assumptions(latest, patch, brief, today, currency) if result.intent == "brief_info" else [],
        used_llm=used_llm,
        meta=result.meta,
    )


def _checked(result: IntakeResult, has_plan: bool) -> IntakeResult:
    """Intents that can't apply right now become the nearest one that can."""
    if not has_plan and result.intent in ("confirm", "change_plan"):
        # Nothing to confirm or change yet: treat what they said as part of the Brief.
        return result.model_copy(update={"intent": "brief_info", "change": None})
    if not has_plan and result.intent == "ask_place":
        return result.model_copy(update={"intent": "ask_city", "place_ref": None})
    return result
