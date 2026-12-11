"""CompletionReferee pure verdict evaluation implementing D-007 / D-008 / D-009."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from saathi.models import CompletionVerdict, PageSignals, TaskStatus


class VerifierResult(BaseModel):
    """Structured output returned by a L3 Saathi deterministic verifier."""

    kind: str = "none"
    passed: bool | None = None
    reason: str = ""
    evidence: dict[str, Any] = Field(default_factory=dict)


def receipt_confirmation_message(signals: PageSignals) -> str | None:
    """Reuse legacy receipt confirmation formatting across legacy and L3 verifiers (S-02)."""
    if signals.confirmation_reference:
        return f"Verified submission on portal. Reference Number: {signals.confirmation_reference}"
    return signals.confirmation_text


def _extract_l1(history: Any) -> tuple[bool, bool | None, str | None, str | None, list[str]]:
    if history is None:
        return False, None, None, None, []
    agent_done = bool(history.is_done()) if hasattr(history, "is_done") else False
    l1_success = history.is_successful() if hasattr(history, "is_successful") else None
    final_text = history.final_result() if hasattr(history, "final_result") else None
    status_str = getattr(history, "status", None)
    errors = list(history.errors()) if hasattr(history, "errors") else []
    return agent_done, l1_success, final_text, status_str, errors


def _extract_judge_success(judgement: Any, history: Any) -> tuple[bool | None, str]:
    judge_obj = judgement if judgement is not None else getattr(history, "judgement", None)
    if judge_obj is None:
        return None, ""
    success = getattr(judge_obj, "success", None)
    desc = str(getattr(judge_obj, "failure_reason", None) or getattr(judge_obj, "description", "") or "")
    return (success if isinstance(success, bool) else None), desc


def evaluate_completion(
    history: Any,
    judgement: Any,
    verifier_result: VerifierResult | None,
    stuck: bool,
    timed_out: bool,
) -> CompletionVerdict:
    """Combine L1 agent, L2 judge, L3 verifier, and L4 stuck/timeout per D-008."""
    agent_done, l1_success, final_text, status_str, errors = _extract_l1(history)
    judge_ok, judge_note = _extract_judge_success(judgement, history)
    v_passed = verifier_result.passed if verifier_result is not None else None
    v_name = verifier_result.kind if (verifier_result is not None and v_passed is not None) else None
    v_reason = (verifier_result.reason if verifier_result is not None else "").strip()

    effective_timeout = bool(timed_out or status_str == "timeout")
    if effective_timeout or stuck:
        why = []
        if effective_timeout:
            why.append("Agent timed out before completion.")
        if stuck:
            why.append("Agent stuck without page progress.")
        if v_passed is False and v_reason:
            why.append(f"Verifier failed ({v_reason}).")
        return CompletionVerdict(
            agent_done=agent_done,
            agent_success=l1_success,
            judge=judge_ok,
            verifier=v_passed,
            verifier_name=v_name,
            verified=False,
            verdict=TaskStatus.FAILED,
            reason=" ".join(why),
        )

    # Disagreements between L1/L2 and authoritative L3 are always resolved in favor of L3 (D-008).
    if v_passed is False:
        disagreement = " (disagrees with L1/L2 success claim)" if (l1_success is True or judge_ok is True) else ""
        return CompletionVerdict(
            agent_done=agent_done,
            agent_success=l1_success,
            judge=judge_ok,
            verifier=False,
            verifier_name=v_name,
            verified=False,
            verdict=TaskStatus.FAILED,
            reason=f"Verifier failed{disagreement}: {v_reason or 'verification predicate not satisfied.'}",
        )

    if v_passed is True:
        notes = [v_reason] if v_reason else [f"Verified by {v_name or 'verifier'}."]
        if l1_success is False or not agent_done:
            notes.append("(disagrees with L1 failure/incomplete; resolved in favor of L3)")
        if judge_ok is False:
            notes.append(f"(judge disagreed: {judge_note or 'false'})")
        return CompletionVerdict(
            agent_done=agent_done,
            agent_success=l1_success,
            judge=judge_ok,
            verifier=True,
            verifier_name=v_name,
            verified=True,
            verdict=TaskStatus.COMPLETED,
            reason=" ".join(notes),
        )

    # No L3 verifier applies (v_passed is None)
    l1_failed = (
        status_str in ("error", "failed")
        or not agent_done
        or l1_success is False
        or (l1_success is None and bool(errors))
    )
    if l1_failed:
        err = errors[-1] if errors else (final_text or "Agent reported failure or stopped incomplete.")
        return CompletionVerdict(
            agent_done=agent_done,
            agent_success=l1_success,
            judge=judge_ok,
            verifier=None,
            verifier_name=None,
            verified=False,
            verdict=TaskStatus.FAILED,
            reason=str(err),
        )

    # L1 succeeded with no L3 verifier -> COMPLETED but flagged unverified (D-008, D-009).
    reason_parts = ["Completed (unverified: no automated verifier matched this task)."]
    if judge_ok is False:
        reason_parts.append(f"Judge flagged concern: {judge_note or 'unverified failure verdict'}.")
    elif judge_ok is True and judge_note:
        reason_parts.append(f"Judge: {judge_note}")
    return CompletionVerdict(
        agent_done=agent_done,
        agent_success=l1_success,
        judge=judge_ok,
        verifier=None,
        verifier_name=None,
        verified=False,
        verdict=TaskStatus.COMPLETED,
        reason=" ".join(reason_parts),
    )
