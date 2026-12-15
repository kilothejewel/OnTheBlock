"""
Circuit breakers for Google and each LLM provider (#115).

A breaker counts a provider's failures. FAILURES of them within WINDOW
seconds open it: for COOLDOWN seconds the provider isn't called at all (the
caller degrades: Google's Stops are unconfirmed, the LLM chain moves to its
next provider). After the cooldown it is half open: one call goes through; a
success closes it, a failure opens it again.

Breakers live in the process (each worker has its own): they guard against a
provider that is down right now, and the quota guard (app/services/quota.py)
keeps the shared daily and monthly counts.
"""

import threading
import time
from collections import deque
from typing import Callable, Deque, Dict, Optional

from app.core.config import settings

CLOSED, OPEN, HALF_OPEN = "closed", "open", "half_open"


class Breaker:
    def __init__(self, name: str, failures: Optional[int] = None, window: Optional[float] = None,
                 cooldown: Optional[float] = None, clock: Callable[[], float] = time.monotonic):
        self.name = name
        self.failures = failures or settings.BREAKER_FAILURES
        self.window = window or settings.BREAKER_WINDOW_SECONDS
        self.cooldown = cooldown or settings.BREAKER_COOLDOWN_SECONDS
        self.clock = clock
        self._failed_at: Deque[float] = deque()
        self._opened_at: Optional[float] = None
        self._trial = False  # a half-open call is in flight
        self._lock = threading.Lock()

    @property
    def state(self) -> str:
        if self._opened_at is None:
            return CLOSED
        return HALF_OPEN if self.clock() - self._opened_at >= self.cooldown else OPEN

    def allow(self) -> bool:
        """May the provider be called now? Half open lets one trial call through at a time."""
        with self._lock:
            state = self.state
            if state == CLOSED:
                return True
            if state == HALF_OPEN and not self._trial:
                self._trial = True
                return True
            return False

    def success(self) -> None:
        with self._lock:
            self._failed_at.clear()
            self._opened_at = None
            self._trial = False

    def failure(self) -> None:
        with self._lock:
            now = self.clock()
            if self._opened_at is not None:  # the half-open trial failed: open again
                self._opened_at, self._trial = now, False
                return
            self._failed_at.append(now)
            while self._failed_at and now - self._failed_at[0] > self.window:
                self._failed_at.popleft()
            if len(self._failed_at) >= self.failures:
                self._opened_at = now
                self._failed_at.clear()

    def report(self) -> Dict[str, object]:
        state = self.state
        return {"state": state, "recent_failures": len(self._failed_at),
                "open_for_seconds": None if state != OPEN else round(self.cooldown - (self.clock() - self._opened_at), 1)}


_breakers: Dict[str, Breaker] = {}


def breaker(name: str) -> Breaker:
    """The breaker for a provider, e.g. "google" or "llm.gemini"."""
    if name not in _breakers:
        _breakers[name] = Breaker(name)
    return _breakers[name]


def report() -> Dict[str, Dict[str, object]]:
    return {name: b.report() for name, b in sorted(_breakers.items())}


def reset() -> None:
    """Forget every breaker (tests)."""
    _breakers.clear()
