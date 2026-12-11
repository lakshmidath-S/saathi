"""Stuck detector identifying prolonged lack of URL/DOM progress (D-007, L4)."""

from __future__ import annotations

import hashlib
import time
from typing import Callable


class StuckDetector:
    """Detects when page URL and DOM signature remain unchanged past stall_seconds."""

    def __init__(
        self,
        *,
        stall_seconds: float = 90.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._stall_seconds = max(0.0, float(stall_seconds))
        self._clock = clock
        self._last_signature: tuple[str, str] | None = None
        self._last_change_at: float | None = None
        self.stuck: bool = False

    def observe(
        self,
        *,
        url: str,
        dom_fingerprint: str,
        paused: bool = False,
    ) -> bool:
        """Record current (url, dom_fingerprint); return True once stall_seconds pass without progress."""
        now = self._clock()
        sig = (url or "", dom_fingerprint or "")
        if paused:
            # Human handoff waits do not count as agent stalling.
            self._last_change_at = now
            self._last_signature = sig
            return False

        if self._last_signature is None or sig != self._last_signature:
            self._last_signature = sig
            self._last_change_at = now
            return False

        if self._last_change_at is not None and (now - self._last_change_at) >= self._stall_seconds:
            self.stuck = True
            return True
        return False

    @staticmethod
    def fingerprint_state(url: str, title: str, text_or_shot: str | None) -> str:
        raw = f"{url}\n{title}\n{text_or_shot or ''}".encode("utf-8", errors="replace")
        return hashlib.sha256(raw).hexdigest()
