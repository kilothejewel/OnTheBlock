"""
The planner trace (#105): one structured record per Plan generation or change.

    trace = Trace(chat_id, city, kind="plan")
    with trace.step("retrieve"):
        ...
    trace.finish(db, "ok")              # one plan_traces row (30 days) + one "plan trace" log line

What goes in: the Brief's planning fields (never a user's name, email or
id), the Slots, how many catalogue rows were considered, candidates per
Slot, the chosen place IDs with their score parts, validator issues and
repairs, latency per step, each LLM step's provider / model / tokens /
fallbacks, Google calls by quota resource (and how many the quota guard or
the per-Plan cap refused), confirmed Stops and the outcome. No money
figures: everything runs on free tiers, so the trace counts quota (#121).

`finish` is idempotent: whatever path a generation takes (a Plan, "no
places", a change that can't be met, an error, a dropped connection),
exactly one record is written.
"""

import logging
import time
import uuid
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models.chat import PlanTrace

log = logging.getLogger(__name__)

KEEP_FOR = timedelta(days=30)
BRIEF_FIELDS = ("city", "date", "mode", "area", "interests", "budget_amount", "budget_basis", "party_size", "start_time",
                "end_time", "transport", "pace")


class Trace:
    def __init__(self, chat_id: Optional[str], city: str, kind: str = "plan"):
        self.id = uuid.uuid4().hex
        self.chat_id, self.city, self.kind = chat_id, city, kind
        self.started = time.perf_counter()
        self.data: Dict[str, Any] = {
            "trace_id": self.id, "chat_id": chat_id, "city": city, "kind": kind, "brief": {}, "slots": [],
            "catalogue_rows_considered": 0, "candidates_per_slot": [], "chosen_ids": [], "score_parts_of_chosen": [],
            "validator_issues": [], "repairs": {"swaps": 0, "dropped": []}, "latency_ms": {}, "llm": {},
            "google_calls": {"details_enterprise": 0, "refused_by_quota": 0, "over_plan_cap": 0}, "confirmed_stops": 0,
            "stops": 0, "demo": False, "outcome": None,
        }
        self.written = False

    @contextmanager
    def step(self, name: str):
        started = time.perf_counter()
        try:
            yield
        finally:
            ms = round((time.perf_counter() - started) * 1000, 1)
            self.data["latency_ms"][name] = round(self.data["latency_ms"].get(name, 0) + ms, 1)

    def brief(self, brief) -> None:
        dumped = brief.model_dump(mode="json") if hasattr(brief, "model_dump") else dict(brief)
        self.data["brief"] = {k: v for k, v in dumped.items() if k in BRIEF_FIELDS and v is not None}

    def slots(self, slots) -> None:
        self.data["slots"] = [{"kind": s.kind, "interest": s.interest, "start": f"{s.start:%H:%M}", "end": f"{s.end:%H:%M}",
                               "required": s.required} for s in slots]

    def candidates(self, candidates: Dict[int, List[Any]]) -> None:
        self.data["candidates_per_slot"] = [len(candidates.get(i, [])) for i in range(len(self.data["slots"]) or len(candidates))]
        self.data["catalogue_rows_considered"] = len({c.place_id for cs in candidates.values() for c in cs})

    def llm(self, step: str, meta) -> None:
        if meta is None:
            return
        self.data["llm"][step] = {"provider": meta.provider, "model": meta.model, "tokens_in": meta.input_tokens,
                                  "tokens_out": meta.output_tokens, "latency_ms": meta.latency_ms, "fallbacks": list(meta.fallbacks)}

    def live(self, checks) -> None:
        if checks is None:
            return
        calls = self.data["google_calls"]
        calls["details_enterprise"] += getattr(checks, "calls", 0)
        calls["refused_by_quota"] += getattr(checks, "refused", 0)
        calls["over_plan_cap"] += getattr(checks, "capped", 0)

    def plan(self, validated) -> None:
        plan = validated.plan
        self.data["chosen_ids"] = [s.place.place_id for s in plan.stops]
        self.data["score_parts_of_chosen"] = [{"place_id": s.place.place_id, "score": s.scored.score, "parts": asdict(s.scored.parts)}
                                             for s in plan.stops]
        self.data["validator_issues"] = [{"code": i.code, "stop": i.stop} for i in validated.issues]
        self.data["repairs"] = {"swaps": validated.swaps, "dropped": list(validated.dropped)}
        self.data["stops"] = len(plan.stops)
        self.data["confirmed_stops"] = sum(1 for s in plan.stops if s.live is not None and s.live.confirmed)

    def finish(self, db: Optional[Session], outcome: str, **extra) -> None:
        """Write the one record for this generation. Later calls do nothing."""
        if self.written:
            return
        self.written = True
        total = round((time.perf_counter() - self.started) * 1000, 1)
        self.data["latency_ms"]["total"] = total
        self.data["outcome"] = outcome
        self.data.update(extra)
        log.info("plan trace", extra={"trace": self.data})
        if db is None:
            return
        try:
            db.add(PlanTrace(id=self.id, chat_id=self.chat_id, city=self.city, kind=self.kind, outcome=outcome,
                             total_ms=int(total), data=self.data))
            purge_old(db)
            db.commit()
        except Exception:  # a trace must never break a Plan
            db.rollback()
            log.exception("couldn't store the plan trace", extra={"trace_id": self.id})


def purge_old(db: Session, now: Optional[datetime] = None, limit: int = 200) -> int:
    """Delete traces older than 30 days, a batch at a time (called as new traces are written)."""
    cutoff = (now or datetime.utcnow()) - KEEP_FOR
    old = [row.id for row in db.query(PlanTrace.id).filter(PlanTrace.created_at < cutoff).limit(limit)]
    if old:
        db.query(PlanTrace).filter(PlanTrace.id.in_(old)).delete(synchronize_session=False)
    return len(old)
