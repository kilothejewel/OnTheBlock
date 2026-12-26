"""
Answers about the places in a Plan (#169): only from facts we hold, and said so when we can't.

    place = resolve_place(stops, names, place_ref, question)      # which Stop they mean
    pack = evidence_for(place, stop, brief, live)                 # what we know, each fact with its source
    result = await answer(question, place, pack, llm=llm)         # the LLM answers from the pack, then code checks it

The evidence pack: our catalogue row (name, kind of place, Area, website),
the cost model's estimate for the Stop (#96), the Area's flags (#35), and the
live Google check when one is allowed (#93: hours, rating, status, phone,
website; used for this answer only, never stored), our team's notes on the
place (#182), plus guide text once #123 lands. Each item has an id and a source label for the reply.

The verifier (code) rejects an answer that cites nothing it was given, or
states a number, time or amount that isn't in the evidence it cites, or names
another place in the Plan. A rejected answer becomes the honest fallback:
"I don't know that about X", with the place's website, phone or Maps link
when we have them (the fallback ladder is #170).
"""

import logging
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import List, Optional, Sequence

from app.core.cities import get_city
from app.schemas.brief import Brief
from app.schemas.llm import AnswerResult, Evidence, LLMMeta, PlaceRef
from app.services.areas import areas_for
from app.services.costs import Cost
from app.services.fallback import Fallback, cant_say, missing_topics, partial, system_trouble
from app.services.llm import llm as default_llm
from app.services.retrieval import LiveDetails, PlaceCandidate

log = logging.getLogger(__name__)

NUMBER = re.compile(r"R\s?\d[\d\s,]*|\d{1,2}[:h]\d{2}|\d+(?:[.,]\d+)?")
SYMBOLS = {"ZAR": "R", "USD": "$", "GBP": "£", "JPY": "¥"}


@dataclass
class PlaceInPlan:
    index: int  # 0-based Stop index
    name: str
    place: Optional[PlaceCandidate]
    cost: Optional[Cost] = None
    slot_kind: str = ""
    start_time: str = ""
    notes: List[str] = field(default_factory=list)  # our team's curated notes on the place (#182)


@dataclass
class Answered:
    text: str
    answerable: bool
    evidence: List[Evidence] = field(default_factory=list)  # the items it rests on, for the source chips
    links: List[dict] = field(default_factory=list)  # {"label", "url"}: website, phone, Maps
    rejected: Optional[str] = None  # why the verifier refused the model's draft
    meta: Optional[LLMMeta] = None
    fallback: Optional[Fallback] = None  # levels 2, 3 and 6 of the ladder (#170); None for a full answer


def _fold(text: str) -> str:
    return " ".join("".join(c.lower() if c.isalnum() else " " for c in text).split())


def resolve_place(stops: Sequence[PlaceInPlan], ref: Optional[PlaceRef], question: str) -> Optional[PlaceInPlan]:
    """The Stop a question is about: by number, by name (fuzzy), by a name in the question, or the only Stop."""
    if not stops:
        return None
    if ref is not None and ref.stop:
        n = ref.stop - 1 if ref.stop > 0 else len(stops) + ref.stop
        if 0 <= n < len(stops):
            return stops[n]
    wanted = _fold(ref.name) if ref is not None and ref.name else ""
    if wanted:
        best = max(stops, key=lambda s: SequenceMatcher(None, _fold(s.name), wanted).ratio())
        if wanted in _fold(best.name) or SequenceMatcher(None, _fold(best.name), wanted).ratio() >= 0.6:
            return best
    q = _fold(question)
    named = [s for s in stops if _fold(s.name) and (_fold(s.name) in q or any(len(w) > 4 and w in q for w in _fold(s.name).split()))]
    if len(named) == 1:
        return named[0]
    return stops[0] if len(stops) == 1 else None


def _hours_text(live: LiveDetails) -> Optional[str]:
    hours = live.opening_hours or {}
    lines = hours.get("weekdayDescriptions") or []
    if lines:
        return "Opening hours: " + "; ".join(lines)
    return None


def evidence_for(item: PlaceInPlan, brief: Brief, live: Optional[LiveDetails] = None) -> List[Evidence]:
    """What we know about one place, each fact with an id and its source."""
    city = get_city(brief.city)
    out: List[Evidence] = []

    def add(topic: str, label: str, text: str, url: Optional[str] = None) -> None:
        out.append(Evidence(id=f"e{len(out) + 1}", topic=topic, label=label, text=text[:800], url=url))

    place = item.place
    if place is not None:
        kinds = ", ".join(c.replace("_", " ") for c in place.categories[:3]) or "place"
        area = next((a for a in areas_for(city.slug) if a.slug == place.area_id), None)
        where = f" in {area.name}" if area else ""
        add("about", "Our places list", f"{item.name} is a {kinds}{where}, {city.name}.")
        if area is not None:
            walk = "fine to walk around by day" if area.walk_friendly else "better to get around by car or e-hailing"
            night = "we'd suggest it after dark" if area.night_safe else "we'd take an e-hailing ride rather than walk after dark"
            add("area", "Our Area notes", f"{area.name} is {walk}, and {night}.")
        if place.website:
            add("contact", "Our places list", f"Website: {place.website}", place.website)
    for note in item.notes:
        add("note", "Our team's notes", note)
    if item.cost is not None and item.cost.known:
        symbol = SYMBOLS.get(city.currency, "")
        amount = "free" if item.cost.max == 0 else (
            f"{symbol}{item.cost.min:,}" if item.cost.min == item.cost.max else f"{symbol}{item.cost.min:,}–{symbol}{item.cost.max:,}")
        add("cost", "Cost estimate", f"Expect about {amount} per person at {item.name} (our estimate, not the venue's price list).")
    if item.start_time:  # when they'll be there, not when it's open: so not hours evidence
        add("about", "Your plan", f"Your plan has you at {item.name} from {item.start_time}.")
    if live is not None and live.confirmed:
        hours = _hours_text(live)
        if hours:
            add("hours", "Google Maps (today)", hours, live.maps_url)
        if live.rating is not None and live.user_rating_count:
            add("rating", "Google Maps (today)", f"Rated {live.rating:.1f} from {live.user_rating_count:,} Google reviews.", live.maps_url)
        if live.business_status and live.business_status != "OPERATIONAL":
            add("hours", "Google Maps (today)", f"Google lists it as {live.business_status.replace('_', ' ').lower()}.", live.maps_url)
        if live.phone:
            add("contact", "Google Maps (today)", f"Phone: {live.phone}")
        if live.website and not (place and place.website):
            add("contact", "Google Maps (today)", f"Website: {live.website}", live.website)
    return out


def _numbers(text: str) -> List[str]:
    return [re.sub(r"[\s,R]", "", m).replace("h", ":") for m in NUMBER.findall(text)]


def verify(result: AnswerResult, evidence: Sequence[Evidence], other_names: Sequence[str]) -> Optional[str]:
    """Why the answer can't be shown, or None when everything it states is in the evidence it cites."""
    offered = {e.id: e for e in evidence}
    cited = [offered[i] for i in result.evidence_ids if i in offered]
    if result.answerable and not cited:
        return "answerable but cites no evidence"
    facts = " ".join(e.text for e in cited)
    known = set(_numbers(facts))
    for number in _numbers(result.answer):
        if number and number not in known and number not in facts.replace(",", ""):
            return f"states {number!r}, which isn't in the cited evidence"
    answer = _fold(result.answer)
    for name in other_names:
        if _fold(name) and _fold(name) in answer and _fold(name) not in _fold(facts):
            return f"names {name!r}, another place"
    return None


def links_for(item: PlaceInPlan, live: Optional[LiveDetails], maps_url: Optional[str]) -> List[dict]:
    links = []
    website = (item.place.website if item.place else None) or (live.website if live and live.confirmed else None)
    if website:
        links.append({"label": "Website", "url": website})
    if live is not None and live.confirmed and live.phone:
        links.append({"label": f"Call {live.phone}", "url": "tel:" + re.sub(r"[^\d+]", "", live.phone)})
    if maps_url:
        links.append({"label": "Google Maps", "url": maps_url})
    return links


async def answer(question: str, item: PlaceInPlan, evidence: Sequence[Evidence], *, other_names: Sequence[str] = (),
                 links: Sequence[dict] = (), llm=default_llm, brief: Optional[Brief] = None, country: Optional[str] = None,
                 pool: str = "users") -> Answered:
    result = await llm.answer(question, item.name, evidence, brief=brief.model_dump(mode="json") if brief else None,
                              country=country, pool=pool)
    slow = system_trouble(result.meta.fallbacks)
    problem = verify(result, evidence, other_names)
    if problem:
        log.info("answer rejected by the verifier", extra={"reason": problem, "provider": result.meta.provider})
        fb = cant_say(item.name, links, reason="rejected", slow=slow)
        return Answered(text=fb.text, answerable=False, links=list(links), rejected=problem, meta=result.meta, fallback=fb)
    cited = [e for e in evidence if e.id in result.evidence_ids]
    if not result.answerable or not cited:
        fb = cant_say(item.name, links, slow=slow)
        return Answered(text=fb.text, answerable=False, evidence=cited, links=list(links), meta=result.meta, fallback=fb)
    covered = {e.topic for e in cited}
    # A team note (#182) was written to answer a question like this one, so it counts as the whole answer.
    gaps = [] if "note" in covered else missing_topics(question, covered)
    if gaps:
        fb = partial(result.answer, gaps, links)
        return Answered(text=fb.text, answerable=True, evidence=cited, links=list(links), meta=result.meta, fallback=fb)
    return Answered(text=result.answer, answerable=True, evidence=cited, links=list(links), meta=result.meta)
