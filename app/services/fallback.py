"""
The fallback ladder (#170): an honest, kind reply for every edge case, never a guess or an error.

    1 Answer        the evidence covers it (an `answer` event, #169)
    2 Partial       "Here's what I know: … I couldn't confirm …" + Website / Maps
    3 Can't say     "I don't have that, so I won't guess" + Website · Call · Open in Maps · Ask something else
    4 Off-topic     a friendly redirect to planning
    5 Emergency     fixed words, never from an LLM: SAPS 10111, or 112 from a mobile phone
    6 System trouble  the models are busy or down: questions get level 3 with links, plus
                    "I'm a bit slow right now" and Retry

Levels 2 and 3 log the question (redacted) in `unanswered_questions` for the
admin portal ("Questions we couldn't answer"); every fallback is stored as a
chat message of kind "fallback" with its level and actions.
"""

from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Sequence

from app.services.conversation import EMERGENCY, OFF_TOPIC
from app.services.llm import redact

# Provider failures that mean "system trouble" (not just a missing key in local development).
TROUBLE = ("rate_limited", "quota", "timeout", "server_error", "unreachable", "quota_error", "refused", "invalid_output")

SLOW = "I'm a bit slow right now."
ASK_ELSE = {"kind": "ask_else", "label": "Ask something else"}


@dataclass
class Fallback:
    level: int
    text: str
    actions: List[dict] = field(default_factory=list)  # {"kind", "label", "url"?}
    reason: str = ""


def system_trouble(fallbacks: Iterable[str]) -> bool:
    """True when a model was tried and failed (busy, out of free quota, down), so the rules client answered."""
    return any(f.split(":", 1)[-1] in TROUBLE for f in fallbacks)


def _place_actions(links: Sequence[dict]) -> List[dict]:
    actions = []
    for link in links:
        url = link.get("url") or ""
        if url.startswith("tel:"):
            actions.append({"kind": "call", "label": link.get("label") or "Call", "url": url})
        elif "google.com/maps" in url or link.get("label") == "Google Maps":
            actions.append({"kind": "maps", "label": "Open in Maps", "url": url})
        elif url:
            actions.append({"kind": "website", "label": "Website", "url": url})
    return actions


def partial(known: str, missing: Sequence[str], links: Sequence[dict]) -> Fallback:
    gaps = " and ".join(missing) if missing else "the rest"
    text = f"Here's what I know: {known} I couldn't confirm {gaps}, so check with them directly."
    return Fallback(2, text, _place_actions(links) + [ASK_ELSE], reason="partial")


def cant_say(place: str, links: Sequence[dict], *, reason: str = "no_evidence", slow: bool = False) -> Fallback:
    lead = f"{SLOW} " if slow else ""
    tail = " You can check here:" if links else ""
    text = f"{lead}I don't have that for {place}, so I won't guess.{tail}"
    actions = _place_actions(links) + [ASK_ELSE]
    if slow:
        actions.append({"kind": "retry", "label": "Retry"})
    return Fallback(6 if slow else 3, text, actions, reason="system_trouble" if slow else reason)


def off_topic() -> Fallback:
    return Fallback(4, OFF_TOPIC, [{"kind": "plan", "label": "Plan something"}], reason="off_topic")


def emergency() -> Fallback:
    """Fixed words and phone numbers; no model ever writes or rewrites these."""
    return Fallback(5, EMERGENCY, [
        {"kind": "call", "label": "Call SAPS 10111", "url": "tel:10111"},
        {"kind": "call", "label": "Call 112 from a mobile", "url": "tel:112"},
    ], reason="emergency")


def loggable(question: str) -> str:
    """The question as the admin portal may see it: no emails or phone numbers, at most 300 characters."""
    return " ".join(redact(question).split())[:300]


def missing_topics(question: str, covered: Iterable[str]) -> List[str]:
    """What a question asked that the cited evidence didn't cover, in words for the reply."""
    from app.services.llm import ANSWER_TOPICS, CANT_KNOW

    q = question.lower()
    words = {"hours": "the opening hours", "cost": "the prices", "area": "the area", "rating": "the reviews",
             "contact": "their contact details"}
    asked = [t for t, ws in ANSWER_TOPICS.items() if any(w in q for w in ws)]
    out = [words[t] for t in asked if t not in set(covered)]
    hit = next((w for w in CANT_KNOW if w in q), None)
    if hit:
        out.append("the rest of what you asked")
    return out


def as_meta(fb: Fallback, place: Optional[str] = None) -> dict:
    return {"level": fb.level, "actions": fb.actions, "reason": fb.reason, "place": place}
