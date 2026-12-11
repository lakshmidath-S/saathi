"""Receipt verifier reusing Saathi's deterministic page signal inspection (S-02, S-09, D-007)."""

from __future__ import annotations

from typing import Any

from saathi.browser.dom_extractor import get_interactive_elements, inspect_page_signals
from saathi.orchestrator.engines.completion import VerifierResult, receipt_confirmation_message


async def verify_receipt(page: Any, goal: str = "") -> VerifierResult:
    """Verify portal submission receipt using existing inspect_page_signals + _finish_on_receipt logic."""
    elements = await get_interactive_elements(page)
    signals = await inspect_page_signals(page, elements, goal)
    message = receipt_confirmation_message(signals)
    if message:
        return VerifierResult(
            kind="receipt",
            passed=True,
            reason=message,
            evidence={
                "url": signals.url,
                "confirmation_reference": signals.confirmation_reference,
                "confirmation_text": signals.confirmation_text,
            },
        )
    return VerifierResult(
        kind="receipt",
        passed=False,
        reason="No confirmation reference or submission receipt found on the page.",
        evidence={"url": signals.url, "title": signals.title},
    )
