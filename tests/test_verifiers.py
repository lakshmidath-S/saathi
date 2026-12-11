"""Unit and browser-marked tests for T3.3 verifiers and stuck detection (S-09, S-04, D-007, U-06)."""

from __future__ import annotations

import asyncio
import os
import unittest
from dataclasses import dataclass
from unittest.mock import AsyncMock, Mock, patch

from saathi.models import TaskStartRequest, TaskStatus
from saathi.orchestrator import TaskOrchestrator
from saathi.orchestrator.engines import BrowserUseEngine
from saathi.orchestrator.engines.factory import AgentBuildSpec
from saathi.orchestrator.engines.stuck import StuckDetector
from saathi.orchestrator.engines.verifiers import (
    PagePredicate,
    select_verifier_kind,
    verify_media_playing,
    verify_page_predicate,
    verify_receipt,
    verify_task_outcome,
)
from saathi.policy import PolicyEngine
from saathi.vault import ReferenceVault
from saathi.workers import WorkerRouter

try:
    import pytest  # type: ignore[import-not-found]

    _browser_mark = pytest.mark.browser
except ImportError:

    def _browser_mark(obj):  # noqa: ANN001, ANN202
        obj.__pytest_browser__ = True
        return obj


class VerifierUnitTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        sandbox_patch = patch.dict(os.environ, {"SAATHI_SANDBOXED": "1"}, clear=False)
        sandbox_patch.start()
        self.addCleanup(sandbox_patch.stop)

    async def test_receipt_verifier_reuses_inspect_page_signals(self) -> None:
        def _make_fake_page(body_text: str):
            frame = Mock(evaluate=AsyncMock(return_value={"body": body_text, "results": [body_text], "scroll": 0}))
            return Mock(
                url="http://127.0.0.1:8000/sim-portal/receipt",
                main_frame=frame,
                frames=[frame],
                title=AsyncMock(return_value="Receipt"),
            )

        with patch("saathi.orchestrator.engines.verifiers.receipt.get_interactive_elements", AsyncMock(return_value=[])):
            ok_page = _make_fake_page("Application Reference No: SAATHI-INC-2026-84721")
            res_ok = await verify_receipt(ok_page, "Apply for income certificate")
            self.assertTrue(res_ok.passed)
            self.assertEqual(res_ok.kind, "receipt")
            self.assertEqual(res_ok.evidence.get("confirmation_reference"), "SAATHI-INC-2026-84721")

            bad_page = _make_fake_page("Application form step 1")
            res_bad = await verify_receipt(bad_page, "Apply for income certificate")
            self.assertFalse(res_bad.passed)

    async def test_page_predicate_verifier(self) -> None:
        page = Mock(
            url="https://example.test/status?id=42",
            title=AsyncMock(return_value="Status Dashboard"),
            evaluate=AsyncMock(return_value="Current state: Approved"),
        )
        ok_res = await verify_page_predicate(
            page,
            PagePredicate(url_contains="/status", title_contains="dashboard", text_contains="approved"),
        )
        self.assertTrue(ok_res.passed)

        fail_res = await verify_page_predicate(
            page,
            PagePredicate(url_contains="/receipt", text_contains="missing text"),
        )
        self.assertFalse(fail_res.passed)
        self.assertIn("Missing text".lower(), fail_res.reason.lower())

    async def test_media_verifier_states_with_fake_page(self) -> None:
        def _sample(**overrides):
            base = {
                "url": "https://www.youtube.com/watch?v=demo",
                "title": "Demo Song",
                "videoCount": 1,
                "paused": False,
                "ended": False,
                "muted": False,
                "readyState": 4,
                "currentTime": 1.0,
                "adShowing": False,
                "consentDetected": False,
                "botCheckDetected": False,
            }
            base.update(overrides)
            return base

        # Playing cleanly: t0=1.0 -> t1=4.0
        p_ok = Mock(
            evaluate=AsyncMock(side_effect=[_sample(currentTime=1.0), _sample(currentTime=4.0)]),
            wait_for_timeout=AsyncMock(),
        )
        r_ok = await verify_media_playing(p_ok, observe_seconds=0.1)
        self.assertTrue(r_ok.passed)
        self.assertEqual(r_ok.evidence["delta_s"], 3.0)

        # Paused video
        p_paused = Mock(
            evaluate=AsyncMock(side_effect=[_sample(paused=True, currentTime=0.0), _sample(paused=True, currentTime=0.0)]),
            wait_for_timeout=AsyncMock(),
        )
        self.assertFalse((await verify_media_playing(p_paused, observe_seconds=0.1)).passed)

        # Ad showing
        p_ad = Mock(
            evaluate=AsyncMock(side_effect=[_sample(adShowing=True), _sample(adShowing=True, currentTime=2.5)]),
            wait_for_timeout=AsyncMock(),
        )
        self.assertFalse((await verify_media_playing(p_ad, observe_seconds=0.1)).passed)

        # Bot check
        p_bot = Mock(evaluate=AsyncMock(return_value=_sample(videoCount=0, botCheckDetected=True)))
        self.assertFalse((await verify_media_playing(p_bot, observe_seconds=0.1)).passed)

    async def test_verifier_registry_selection(self) -> None:
        self.assertEqual(select_verifier_kind("Search and play a song on YouTube"), "media")
        self.assertEqual(select_verifier_kind("Fill income certificate form", "http://127.0.0.1:8000/sim-portal"), "receipt")
        self.assertEqual(select_verifier_kind("Visit https://example.test/docs and check"), "page")
        self.assertIsNone(select_verifier_kind("Summarize random notes", "https://example.test"))

        res = await verify_task_outcome(Mock(), "Summarize random notes", "https://example.test")
        self.assertIsNone(res)

    def test_stuck_detector_progression_and_handoff_pause(self) -> None:
        now = 100.0
        detector = StuckDetector(stall_seconds=10.0, clock=lambda: now)

        self.assertFalse(detector.observe(url="http://a", dom_fingerprint="h1"))
        now += 5.0
        self.assertFalse(detector.observe(url="http://a", dom_fingerprint="h1"))
        # Progress resets timer
        now += 4.0
        self.assertFalse(detector.observe(url="http://a", dom_fingerprint="h2"))
        # Long handoff pause must not trip stuck detector
        now += 50.0
        self.assertFalse(detector.observe(url="http://a", dom_fingerprint="h2", paused=True))
        # Resume without progress past threshold -> stuck!
        now += 11.0
        self.assertTrue(detector.observe(url="http://a", dom_fingerprint="h2", paused=False))

    async def test_browser_use_engine_wires_l3_verifier_and_l4_stuck(self) -> None:
        with patch.dict(os.environ, {"SAATHI_ENGINE": "browser_use"}, clear=False):
            orch = TaskOrchestrator(ReferenceVault(), WorkerRouter([]), PolicyEngine())

        @dataclass
        class _L1False:
            status: str = "completed"
            steps: int = 1

            def is_done(self) -> bool:
                return True

            def is_successful(self) -> bool:
                return False

            def final_result(self) -> str:
                return "unsure"

            def errors(self) -> list[str]:
                return []

        fake_page = Mock(
            url="http://127.0.0.1:8000/sim-portal/receipt",
            title=AsyncMock(return_value="Receipt"),
            screenshot=AsyncMock(return_value=b"jpeg"),
        )
        fake_browser = AsyncMock()
        frame = Mock(evaluate=AsyncMock(return_value={"body": "Application Reference No: SAATHI-INC-2026-84721", "results": [], "scroll": 0}))
        fake_page.main_frame = frame
        fake_page.frames = [frame]

        class _QuickAgent:
            async def run(self, **_kwargs):
                return _L1False()

        orch._engine = BrowserUseEngine(
            orch,
            agent_factory=lambda _o, _s: AgentBuildSpec(agent=_QuickAgent(), browser=fake_browser, page=fake_page),
        )
        with patch("saathi.orchestrator.engines.verifiers.receipt.get_interactive_elements", AsyncMock(return_value=[])):
            state = await orch.start_task(
                TaskStartRequest(goal="Submit income certificate", start_url="http://127.0.0.1:8000/sim-portal")
            )
            await orch._tasks[state.id].asyncio_task

        self.assertEqual(state.status, TaskStatus.COMPLETED)
        self.assertTrue(state.completion and state.completion.verified)
        self.assertEqual(state.confirmation_reference, "SAATHI-INC-2026-84721")

        # Now test L4 stuck detector cancels a stalled agent
        class _StalledAgent:
            async def run(self, **_kwargs):
                await asyncio.Event().wait()

        now = 0.0

        def _advancing_clock() -> float:
            nonlocal now
            now += 10.0
            return now

        orch._engine = BrowserUseEngine(
            orch,
            agent_factory=lambda _o, _s: AgentBuildSpec(agent=_StalledAgent(), browser=AsyncMock(), page=fake_page),
            observer_interval_s=0.01,
            stuck_detector=StuckDetector(stall_seconds=15.0, clock=_advancing_clock),
        )
        state2 = await orch.start_task(
            TaskStartRequest(goal="Stall test", start_url="http://127.0.0.1:8000/sim-portal")
        )
        await orch._tasks[state2.id].asyncio_task
        self.assertEqual(state2.status, TaskStatus.FAILED)
        self.assertIn("stuck", (state2.error or "").lower())


@_browser_mark
@unittest.skipUnless(
    os.environ.get("SAATHI_RUN_BROWSER_TESTS") == "1",
    "Browser tests run inside container with SAATHI_RUN_BROWSER_TESTS=1 (I-7, I-9).",
)
class VerifierBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def test_media_and_receipt_verifiers_against_real_chromium_fixtures(self) -> None:
        from playwright.async_api import async_playwright

        playing_html = """<!doctype html><html><body>
        <canvas id="c" width="64" height="64"></canvas>
        <video id="v" autoplay muted playsinline></video>
        <script>
          const c = document.getElementById('c');
          const ctx = c.getContext('2d');
          let f = 0;
          setInterval(() => { ctx.fillStyle = f++ % 2 ? '#1e40af' : '#10b981'; ctx.fillRect(0,0,64,64); }, 50);
          document.getElementById('v').srcObject = c.captureStream(15);
        </script></body></html>"""

        receipt_html = """<!doctype html><html><head><title>Receipt</title></head><body>
        <h3>Application Submitted Successfully</h3>
        <p>Application Reference No: <code>SAATHI-INC-2026-84721</code></p>
        </body></html>"""

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
            try:
                page = await browser.new_page()
                await page.set_content(playing_html)
                await page.wait_for_timeout(300)
                media_res = await verify_media_playing(page, observe_seconds=0.8)
                self.assertTrue(media_res.passed, media_res)

                await page.evaluate("document.querySelector('video').pause()")
                paused_res = await verify_media_playing(page, observe_seconds=0.5)
                self.assertFalse(paused_res.passed, paused_res)

                await page.set_content(receipt_html)
                rec_res = await verify_receipt(page, "Submit income certificate")
                self.assertTrue(rec_res.passed, rec_res)
                self.assertEqual(rec_res.evidence.get("confirmation_reference"), "SAATHI-INC-2026-84721")
            finally:
                await browser.close()
