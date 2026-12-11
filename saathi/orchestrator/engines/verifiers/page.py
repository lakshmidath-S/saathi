"""Generic URL and text predicate verifier (D-007, D-008)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from saathi.orchestrator.engines.completion import VerifierResult


@dataclass(frozen=True)
class PagePredicate:
    url_contains: str | None = None
    url_pattern: str | None = None
    text_contains: str | None = None
    title_contains: str | None = None


async def verify_page_predicate(page: Any, predicate: PagePredicate) -> VerifierResult:
    """Evaluate read-only URL, title, and visible body text predicates against Playwright page."""
    url = str(getattr(page, "url", "") or "")
    try:
        title = str(await page.title() or "")
    except Exception:
        title = ""
    try:
        body_text = str(await page.evaluate("() => document.body?.innerText || ''") or "")
    except Exception:
        body_text = ""

    failures: list[str] = []
    if predicate.url_contains and predicate.url_contains not in url:
        failures.append(f"URL {url!r} missing {predicate.url_contains!r}")
    if predicate.url_pattern and not re.search(predicate.url_pattern, url):
        failures.append(f"URL {url!r} did not match /{predicate.url_pattern}/")
    if predicate.title_contains and predicate.title_contains.lower() not in title.lower():
        failures.append(f"Title {title!r} missing {predicate.title_contains!r}")
    if predicate.text_contains and predicate.text_contains.lower() not in body_text.lower():
        failures.append(f"Page text missing {predicate.text_contains!r}")

    if failures:
        return VerifierResult(
            kind="page",
            passed=False,
            reason="; ".join(failures),
            evidence={"url": url, "title": title},
        )
    return VerifierResult(
        kind="page",
        passed=True,
        reason=f"Page matched expected predicates at {url or 'current page'}.",
        evidence={"url": url, "title": title},
    )
