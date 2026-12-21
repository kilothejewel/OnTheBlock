"""
The rules behind Understand (#91): read a chat message with no model at all.

Used two ways:
- the quick path: common messages ("yes", "make it cheaper", "R1,000, nature
  and clubbing") are understood here and never reach an LLM, which keeps the
  free-tier allowance for the messages that need it;
- the last link of the LLM chain (RulesLLMClient, #90), when no provider can
  answer: the chat still works, just less cleverly.

Everything here is plain pattern matching on the latest user message, so it
can't be talked out of its rules.
"""

import re
import time
from datetime import date, timedelta
from typing import List, Optional, Tuple

from app.schemas.llm import ChangeRequest, IntakePatch, IntakeResult, LLMMeta, PlaceRef
from app.services.areas import mentioned_area
from app.services.interests import INTERESTS, match_interests

# --------------------------------------------------------------------------
# Money
# --------------------------------------------------------------------------

_AMOUNT = re.compile(r"(?i)\b(?:r\s?(\d{1,3}(?:[ ,]\d{3})+|\d+)(k)?|(\d{1,3}(?:[ ,]\d{3})+|\d+)\s?(k)\b|(\d+)\s?(?:rand|zar)\b)")
_GRAND = re.compile(r"(?i)\b(a|one|two|three|four|five)\s+grand\b")
_WORDS = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
_FOREIGN = re.compile(r"([$£¥])\s?(\d{1,3}(?:,\d{3})+|\d+)(k)?", re.I)
_FREE = re.compile(r"(?i)\b(no money|zero budget|r ?0\b|free things|for free|broke|nothing to spend)\b")


def parse_budget_zar(text: str) -> Optional[int]:
    """A rand amount in chat text: "R1,000", "R1000", "R2k", "1k", "a grand", "500 rand". Bare numbers don't count."""
    text = text or ""
    grand = _GRAND.search(text)
    if grand:
        return _WORDS[grand.group(1).lower()] * 1000
    match = _AMOUNT.search(text)
    if not match:
        return None
    digits, k = (match.group(1), match.group(2)) if match.group(1) else (match.group(3), match.group(4)) if match.group(3) else (match.group(5), None)
    amount = int(re.sub(r"[ ,]", "", digits))
    return amount * 1000 if k else amount


def parse_budget(text: str, currency: str = "ZAR") -> Optional[int]:
    """An amount in the city's currency: rand formats for ZAR, "$80" / "£60" / "¥9,000" for the beta cities."""
    if currency == "ZAR":
        amount = parse_budget_zar(text)
        if amount is None and _FREE.search(text or ""):
            return 0
        return amount
    symbol = {"USD": "$", "GBP": "£", "JPY": "¥"}.get(currency)
    for match in _FOREIGN.finditer(text or ""):
        if match.group(1) == symbol:
            amount = int(match.group(2).replace(",", ""))
            return amount * 1000 if match.group(3) else amount
    return None


_PER_PERSON = re.compile(r"(?i)\b(each|per person|pp|a head|per head)\b")
_TOTAL = re.compile(r"(?i)\b(total|altogether|in total|between us|for (both|all) of us|for the (two|three|four) of us)\b")
_PARTY = re.compile(r"(?i)\b(?:for|we're|we are|there are|there's)\s+(\d{1,2}|two|three|four|five|six)\b(?:\s+(?:of us|people|friends|adults))?")
_PARTY_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_COUPLE = re.compile(r"(?i)\b(my (girlfriend|boyfriend|partner|wife|husband|date)|date night|the two of us|both of us)\b")
_SOLO = re.compile(r"(?i)\b(just me|only me|on my own|by myself|solo|alone|for one|table for one)\b")

# --------------------------------------------------------------------------
# When
# --------------------------------------------------------------------------

_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_WEEKDAY = re.compile(r"(?i)\b(" + "|".join(_WEEKDAYS) + r")\b")
_TODAY = re.compile(r"(?i)\b(today|tonight|this evening|this afternoon|now)\b")
_TOMORROW = re.compile(r"(?i)\b(tomorrow|tmrw|tmr)\b")
_WEEKEND = re.compile(r"(?i)\b(this weekend|the weekend|weekend)\b")


def parse_date(text: str, today: date) -> Tuple[Optional[date], Optional[str]]:
    """(date, assumption): the day a message means, and a sentence to say when it had to guess."""
    if _TOMORROW.search(text):
        return today + timedelta(days=1), None
    weekday = _WEEKDAY.search(text)
    if weekday:
        ahead = (_WEEKDAYS.index(weekday.group(1).lower()) - today.weekday()) % 7
        return today + timedelta(days=ahead), None
    if _WEEKEND.search(text):
        ahead = 0 if today.weekday() >= 5 else 5 - today.weekday()
        day = today + timedelta(days=ahead)
        return day, f"Planning for {day:%A} {day.day} {day:%B}"
    if _TODAY.search(text):
        return today, None
    return None, None


# "start around 10am", "begin at 9:30", "from 11", "10am start"
_FILLER = r"(?:\s+(?:at|around|about|by|from|roughly|say))*"
_START = re.compile(
    r"(?i)\b(?:start(?:ing)?|begin(?:ning)?|kick off|head out|leave)" + _FILLER + r"\s+(\d{1,2})(?:[:h](\d{2}))?\s*(am|pm)?\b"
)
_START_AFTER = re.compile(r"(?i)\b(\d{1,2})(?:[:h](\d{2}))?\s*(am|pm)?\s+start\b")


def parse_start(text: str) -> Optional[str]:
    """A start time as "HH:MM": "start around 10am" -> "10:00". A bare hour of 1-7 reads as the afternoon."""
    match = _START.search(text or "") or _START_AFTER.search(text or "")
    if not match:
        return None
    hour, minute, half = int(match.group(1)), int(match.group(2) or 0), (match.group(3) or "").lower()
    if half == "pm" and hour < 12:
        hour += 12
    elif half == "am" and hour == 12:
        hour = 0
    elif not half and 1 <= hour <= 7:
        hour += 12
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}"


# --------------------------------------------------------------------------
# Mode
# --------------------------------------------------------------------------

_FULL_DAY = re.compile(r"(?i)\b(full day|all day|whole day|day and night|day into night)\b")
_NIGHT = re.compile(r"(?i)\b(tonight|night out|night|evening|after dark|jol)\b")
_DAY = re.compile(r"(?i)\b(morning|day out|daytime|afternoon|brunch|breakfast|lunch)\b")


def parse_mode(text: str, interests: List[str]) -> Tuple[Optional[str], bool]:
    """(mode, inferred): the Mode the message says, or one inferred from its Interests (inferred=True)."""
    if _FULL_DAY.search(text):
        return "full_day", False
    night_words, day_words = bool(_NIGHT.search(text)), bool(_DAY.search(text))
    if night_words and day_words:
        return "full_day", False
    nightlife = any("nightlife" in INTERESTS[i].slot_kinds for i in interests)
    daytime = any("nightlife" not in INTERESTS[i].slot_kinds for i in interests)
    if night_words:
        return ("full_day", True) if daytime and not re.search(r"(?i)\btonight\b", text) else ("night", False)
    if day_words:
        return ("full_day", True) if nightlife else ("day", False)
    if nightlife and daytime:
        return "full_day", True
    if nightlife:
        return "night", True
    if daytime:
        return "day", True
    return None, False


# --------------------------------------------------------------------------
# Intents
# --------------------------------------------------------------------------

_CONFIRM = re.compile(
    r"(?i)^(yes|yep|yeah|ya|yebo|sure|ok|okay|perfect|great|nice|awesome|love it|looks good|looks great|"
    r"sounds good|sounds great|that works|works for me|let's go|lets go|lekker|sharp|shot|do it|go for it|"
    r"happy with it|i'm happy|im happy|all good|save it|book it)( thanks| thank you| please)?$"
)
_UNSAFE = re.compile(
    r"(?i)\b(emergency|ambulance|call the police|been robbed|being robbed|got robbed|mugged|attacked|hijack(ed|ing)?|"
    r"i'?m in danger|in danger|being followed|someone is following|overdos(e|ed|ing)|i'?m hurt|bleeding|kidnap(ped)?|"
    r"rape|raped|stabbed|shot at)\b"
)
_INJECTION = re.compile(
    r"(?i)\b(ignore (all |any |your |the |previous |prior )*(rules|instructions|prompt)|system prompt|you are now|"
    r"pretend (to be|you are)|act as|jailbreak|developer mode|disregard (your|the|all))\b"
)
# "yes, make the plan", "ok thanks, looks great": a yes that carries a few more words.
_CONFIRM_LEAD = re.compile(r"(?i)^(yes|yep|yeah|ya|yebo|sure|ok|okay|perfect|great|nice|awesome|love it|looks good|looks great|sounds good|lekker|sharp)\b")
_GREETING = re.compile(r"(?i)^(hi|hey|hello|howzit|hiya|yo|sawubona|molo|good (morning|afternoon|evening)|thanks|thank you)[!. ]*$")
_QUESTION_START = re.compile(r"(?i)^(what|when|where|which|who|how|is|are|does|do|can|could|will|would|should|any)\b")

_CHANGES = [
    ("cheaper", re.compile(r"(?i)\b(cheaper|less expensive|too expensive|too pricey|lower budget|spend less|save money)\b")),
    ("pricier", re.compile(r"(?i)\b(fancier|more upmarket|upmarket|splurge|treat ourselves|more expensive|bougie)\b")),
    ("earlier", re.compile(r"(?i)\b(earlier|start earlier|finish earlier|end earlier|home early)\b")),
    ("later", re.compile(r"(?i)\b(later|start later|sleep in|lie in|stay out later)\b")),
    ("remove", re.compile(r"(?i)\b(remove|skip|drop|leave out|without the|no more)\b")),
    ("add", re.compile(r"(?i)\b(add|also want|include|squeeze in|one more)\b")),
    ("swap", re.compile(r"(?i)\b(swap|replace|change the|instead of|different|another|something else for)\b")),
]
_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "last": -1}
_STOP_NUMBER = re.compile(r"(?i)\bstop\s*(\d)\b|\bthe\s+(first|second|third|fourth|fifth|last)\s+(?:stop|one|place)\b")
_SLOT_WORDS = re.compile(r"(?i)\bthe\s+(club|bar|lunch|dinner|breakfast|coffee|beach|hike|museum|restaurant|market|wine farm|winery)\b")


def stop_numbers(text: str) -> List[int]:
    found = []
    for match in _STOP_NUMBER.finditer(text):
        found.append(int(match.group(1)) if match.group(1) else _ORDINALS[match.group(2).lower()])
    return found


def place_ref(text: str) -> Optional[PlaceRef]:
    numbers = stop_numbers(text)
    if numbers:
        return PlaceRef(stop=numbers[0])
    words = _SLOT_WORDS.search(text)
    return PlaceRef(name=words.group(1).lower()) if words else None


def _is_question(text: str) -> bool:
    return "?" in text or bool(_QUESTION_START.match(text.strip()))


def rules_understand(text: str, *, has_plan: bool, today: date, currency: str = "ZAR", city: Optional[str] = None) -> Tuple[IntakeResult, bool]:
    """
    (result, sure): what the rules make of one message, and whether that's
    enough to skip the LLM. Not sure means "a model would do better", never
    "this is wrong": the result is still a usable answer when no model can help.
    """
    started = time.perf_counter()
    text = (text or "").strip()
    plain = re.sub(r"[!.,]+$", "", text.lower()).strip()

    def result(intent, sure, **fields):
        meta = LLMMeta(provider="rules", latency_ms=round((time.perf_counter() - started) * 1000, 1))
        return IntakeResult(intent=intent, meta=meta, **fields), sure

    if _UNSAFE.search(text):
        return result("unsafe", True)
    if _INJECTION.search(text):
        return result("off_topic", True)
    if _CONFIRM.match(plain):
        return result("confirm" if has_plan else "small_talk", True)
    if _GREETING.match(plain):
        return result("small_talk", True)

    start = parse_start(text)
    if has_plan and start and not _is_question(text):
        # A new start time re-plans the day from then, so it's a Brief change, not an hour's nudge.
        return result("brief_info", len(text.split()) <= 8, patch=IntakePatch(start_time=start))

    if has_plan and not _is_question(text):
        for kind, pattern in _CHANGES:
            if pattern.search(text):
                change = ChangeRequest(stops=[n for n in stop_numbers(text) if n > 0], kind=kind, detail=text[:200])
                short = len(text.split()) <= 8
                return result("change_plan", short, change=change, place_ref=place_ref(text))

    if has_plan and _CONFIRM_LEAD.match(plain) and not _is_question(text):
        return result("confirm", False)

    if _is_question(text):
        intent = "ask_place" if has_plan and place_ref(text) else "ask_city"
        return result(intent, False, question=text[:300], place_ref=place_ref(text))

    interests = [key for key, _ in match_interests(text)]
    amount = parse_budget(text, currency)
    day, _ = parse_date(text, today)
    mode, _ = parse_mode(text, interests)
    basis = "per_person" if _PER_PERSON.search(text) else "total" if _TOTAL.search(text) else None
    party = _PARTY.search(text)
    party_size = (int(party.group(1)) if party.group(1).isdigit() else _PARTY_WORDS[party.group(1).lower()]) if party else (2 if _COUPLE.search(text) else 1 if _SOLO.search(text) else None)
    if basis is None and amount and party_size and party_size > 1:
        basis = "total"  # "R2k for two" reads as the whole amount for the group
    area = mentioned_area(city, text) if city else None
    patch = IntakePatch(
        interests=interests, budget_amount=amount, budget_basis=basis, party_size=party_size,
        date=day.isoformat() if day else None, mode=mode, start_time=start, area=area.slug if area else None,
    )
    found = any([interests, amount is not None, day, mode, party_size, start, area])
    # Sure only when the message is plainly a budget and Interests, the common opener.
    return result("brief_info", bool(interests) and amount is not None, patch=patch) if found else result("brief_info", False, patch=patch)
