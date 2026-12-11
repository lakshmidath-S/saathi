"""Verifier registry selecting deterministic L3 checks from task goal and URL (D-007)."""

from __future__ import annotations

import re
from typing import Any

from saathi.orchestrator.engines.completion import VerifierResult
from saathi.orchestrator.engines.verifiers.media import verify_media_playing
from saathi.orchestrator.engines.verifiers.page import PagePredicate, verify_page_predicate
from saathi.orchestrator.engines.verifiers.receipt import verify_receipt

_MEDIA_RE = re.compile(r"\b(?:youtube|play\s+(?:a|the)?\s*(?:song|video|music|audio)|video\b)\b", re.IGNORECASE)
_RECEIPT_RE = re.compile(
    r"\b(?:apply|submit|certificate|application|receipt|acknowledgement|income\s+certificate|pan\b|verify\s+pan)\b",
    re.IGNORECASE,
)
_URL_PREDICATE_RE = re.compile(r"\b(?:open|navigate|visit|go\s+to)\s+(https?://\S+)", re.IGNORECASE)


def select_verifier_kind(goal: str, start_url: str = "") -> str | None:
    """Pick the appropriate verifier family from task goal and start URL, or None."""
    g = (goal or "").strip()
    u = (start_url or "").strip().lower()
    if "youtube.com" in u or _MEDIA_RE.search(g):
        return "media"
    if "/sim-portal" in u or "onlineservices.proteantech.in" in u or _RECEIPT_RE.search(g):
        return "receipt"
    if _URL_PREDICATE_RE.search(g):
        return "page"
    return None


async def verify_task_outcome(
    page: Any,
    goal: str,
    start_url: str = "",
    *,
    media_observe_seconds: float = 3.0,
) -> VerifierResult | None:
    """Run the matched L3 verifier on Playwright page, or return None if unverified."""
    kind = select_verifier_kind(goal, start_url)
    if kind == "media":
        return await verify_media_playing(page, observe_seconds=media_observe_seconds)
    if kind == "receipt":
        return await verify_receipt(page, goal=goal)
    if kind == "page":
        match = _URL_PREDICATE_RE.search(goal or "")
        url_frag = match.group(1).rstrip(".,;:") if match else ""
        return await verify_page_predicate(page, PagePredicate(url_contains=url_frag or None))
    return None


__all__ = [
    "PagePredicate",
    "select_verifier_kind",
    "verify_media_playing",
    "verify_page_predicate",
    "verify_receipt",
    "verify_task_outcome",
]
