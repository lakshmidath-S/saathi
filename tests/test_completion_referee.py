"""Table-driven unit tests for CompletionReferee (D-007, D-008, D-009, S-02)."""

from __future__ import annotations

import unittest
from dataclasses import dataclass

from saathi.models import PageSignals, TaskStatus
from saathi.orchestrator.engines.completion import (
    VerifierResult,
    evaluate_completion,
    receipt_confirmation_message,
)


@dataclass
class _HistoryStub:
    done: bool = True
    successful: bool | None = True
    status: str = "completed"
    result: str | None = "Agent answer"
    errs: list[str] | None = None

    def is_done(self) -> bool:
        return self.done

    def is_successful(self) -> bool | None:
        return self.successful

    def final_result(self) -> str | None:
        return self.result

    def errors(self) -> list[str]:
        return list(self.errs or [])


@dataclass
class _JudgeStub:
    success: bool
    description: str = ""
    failure_reason: str | None = None


class CompletionRefereeTests(unittest.TestCase):
    def test_d008_verdict_table_including_disagreements(self) -> None:
        cases = [
            # (name, history, judge, verifier, stuck, timed_out, expected_verdict, expected_verified)
            (
                "all_layers_pass",
                _HistoryStub(done=True, successful=True),
                _JudgeStub(success=True, description="ok"),
                VerifierResult(kind="receipt", passed=True, reason="Ref 123"),
                False,
                False,
                TaskStatus.COMPLETED,
                True,
            ),
            (
                "l3_pass_overrides_l2_failure",
                _HistoryStub(done=True, successful=True),
                _JudgeStub(success=False, failure_reason="judge doubted"),
                VerifierResult(kind="media", passed=True, reason="Video advancing"),
                False,
                False,
                TaskStatus.COMPLETED,
                True,
            ),
            (
                "l3_pass_overrides_l1_failure",
                _HistoryStub(done=True, successful=False, result="uncertain"),
                _JudgeStub(success=False, failure_reason="uncertain"),
                VerifierResult(kind="receipt", passed=True, reason="Receipt visible"),
                False,
                False,
                TaskStatus.COMPLETED,
                True,
            ),
            (
                "l3_fail_overrides_l1_and_l2_success",
                _HistoryStub(done=True, successful=True),
                _JudgeStub(success=True, description="looks fine"),
                VerifierResult(kind="media", passed=False, reason="Video is paused"),
                False,
                False,
                TaskStatus.FAILED,
                False,
            ),
            (
                "l3_fail_with_no_judge",
                _HistoryStub(done=True, successful=True),
                None,
                VerifierResult(kind="page", passed=False, reason="Missing heading"),
                False,
                False,
                TaskStatus.FAILED,
                False,
            ),
            (
                "no_verifier_l1_success_completed_unverified",
                _HistoryStub(done=True, successful=True),
                _JudgeStub(success=True, description="clean"),
                None,
                False,
                False,
                TaskStatus.COMPLETED,
                False,
            ),
            (
                "no_verifier_l1_success_l2_false_still_completed_unverified",
                _HistoryStub(done=True, successful=True),
                _JudgeStub(success=False, failure_reason="missed edge"),
                None,
                False,
                False,
                TaskStatus.COMPLETED,
                False,
            ),
            (
                "no_verifier_l1_failure",
                _HistoryStub(done=True, successful=False, result="Blocked"),
                _JudgeStub(success=False),
                None,
                False,
                False,
                TaskStatus.FAILED,
                False,
            ),
            (
                "not_done_fails",
                _HistoryStub(done=False, successful=None, errs=["step cap"]),
                None,
                None,
                False,
                False,
                TaskStatus.FAILED,
                False,
            ),
            (
                "stuck_fails_even_when_l1_and_l3_pass",
                _HistoryStub(done=True, successful=True),
                _JudgeStub(success=True),
                VerifierResult(kind="page", passed=True, reason="ok"),
                True,
                False,
                TaskStatus.FAILED,
                False,
            ),
            (
                "timed_out_arg_fails",
                _HistoryStub(done=True, successful=True),
                _JudgeStub(success=True),
                VerifierResult(kind="receipt", passed=True, reason="ok"),
                False,
                True,
                TaskStatus.FAILED,
                False,
            ),
            (
                "history_timeout_status_fails",
                _HistoryStub(done=False, successful=None, status="timeout"),
                None,
                None,
                False,
                False,
                TaskStatus.FAILED,
                False,
            ),
        ]

        for name, hist, judge, ver, stuck, timed_out, exp_status, exp_verified in cases:
            with self.subTest(case=name):
                out = evaluate_completion(hist, judge, ver, stuck, timed_out)
                self.assertEqual(out.verdict, exp_status)
                self.assertEqual(out.verified, exp_verified)
                if exp_status == TaskStatus.COMPLETED and not exp_verified:
                    self.assertIn("unverified", out.reason.lower())

    def test_receipt_confirmation_message_reuses_reference_or_text(self) -> None:
        self.assertEqual(
            receipt_confirmation_message(
                PageSignals(confirmation_reference="REF-9", confirmation_text="Submitted")
            ),
            "Verified submission on portal. Reference Number: REF-9",
        )
        self.assertEqual(
            receipt_confirmation_message(PageSignals(confirmation_text="Submitted cleanly")),
            "Submitted cleanly",
        )
        self.assertIsNone(receipt_confirmation_message(PageSignals()))
