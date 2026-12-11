"""Unit tests for BrowserUseEngine skeleton and factory (fakes only, no browser/network, I-9)."""

from __future__ import annotations

import asyncio
import logging
import os
import unittest
from dataclasses import dataclass
from unittest.mock import AsyncMock, patch

from saathi.models import (
    TaskStartRequest,
    TaskStatus,
    WorkerNode,
    WorkerRole,
)
from saathi.orchestrator import TaskOrchestrator
from saathi.orchestrator.engines import BrowserUseEngine, TaskEngine
from saathi.orchestrator.engines.factory import (
    AgentBuildSpec,
    build_agent_bundle,
    select_reasoning_llm,
)
from saathi.policy import PolicyEngine
from saathi.vault import ReferenceVault
from saathi.workers import WorkerRouter


@dataclass
class _FakeHistory:
    status: str = "completed"
    _done: bool = True
    _successful: bool | None = True
    _result: str | None = "Done cleanly"
    _errors: list[str] | None = None
    steps: int = 2

    def is_done(self) -> bool:
        return self._done

    def is_successful(self) -> bool | None:
        return self._successful

    def final_result(self) -> str | None:
        return self._result

    def errors(self) -> list[str]:
        return list(self._errors or [])

    def number_of_steps(self) -> int:
        return self.steps


class BrowserUseEngineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        sandbox_patch = patch.dict(os.environ, {"SAATHI_SANDBOXED": "1"}, clear=False)
        sandbox_patch.start()
        self.addCleanup(sandbox_patch.stop)

    def _make_orchestrator(self) -> TaskOrchestrator:
        workers = [
            WorkerNode(
                id="w-reason",
                name="Reasoning",
                role=WorkerRole.REASONING,
                host_url="http://127.0.0.1:11434",
                model="qwen3:14b",
            )
        ]
        with patch.dict(os.environ, {"SAATHI_ENGINE": "browser_use"}, clear=False):
            return TaskOrchestrator(ReferenceVault(), WorkerRouter(workers), PolicyEngine())

    def test_saathi_engine_selection_uses_browser_use_only_when_requested(self) -> None:
        orch = self._make_orchestrator()
        self.assertEqual(orch.engine_name, "browser_use")
        self.assertIsInstance(orch._engine, BrowserUseEngine)
        self.assertIsInstance(orch._engine, TaskEngine)

    def test_factory_builds_explicit_agent_and_browser_offline(self) -> None:
        orch = self._make_orchestrator()
        llm = select_reasoning_llm(orch)
        self.assertEqual(llm.model, "qwen3:14b")
        self.assertEqual(llm.base_url, "http://127.0.0.1:11434/v1")

        from saathi.models import ExecutionMode, TaskState

        state = TaskState(
            id="t-fac",
            goal="Check title",
            start_url="http://127.0.0.1:8000/sim-portal",
            mode=ExecutionMode.WORKERS,
        )
        bundle = build_agent_bundle(orch, state, judge=False)
        self.assertEqual(os.environ.get("ANONYMIZED_TELEMETRY"), "false")
        self.assertEqual(bundle.agent.llm.model, "qwen3:14b")
        self.assertEqual(bundle.agent.llm.base_url, "http://127.0.0.1:11434/v1")
        self.assertEqual(bundle.browser.kind, "chromium")
        self.assertFalse(bundle.agent.judge)

        bundle_explicit = build_agent_bundle(orch, state, llm=llm, judge=False)
        self.assertIs(bundle_explicit.agent.llm, llm)

    async def test_running_to_completed_streams_steps_and_closes_browser(self) -> None:
        orch = self._make_orchestrator()
        fake_browser = AsyncMock()
        seen_kwargs: dict[str, object] = {}

        class _FakeAgent:
            async def run(self, **kwargs):
                seen_kwargs.update(kwargs)
                logger = logging.getLogger("browser_use.agent.loop")
                prev_level = logger.level
                logger.setLevel(logging.INFO)
                try:
                    logger.info("step 1: goto_url('http://127.0.0.1:8000/sim-portal')")
                    logger.info("step 2: fill_input('#full_name', 'Asha')")
                finally:
                    logger.setLevel(prev_level)
                return _FakeHistory(status="completed", _successful=True, _result="Verified receipt", steps=2)

        orch._engine = BrowserUseEngine(
            orch,
            agent_factory=lambda _o, _s: AgentBuildSpec(agent=_FakeAgent(), browser=fake_browser),
            timeout_s=123.0,
        )
        before_handlers = list(logging.getLogger("browser_use").handlers)
        state = await orch.start_task(
            TaskStartRequest(goal="Submit portal", start_url="http://127.0.0.1:8000/sim-portal")
        )
        ctx = orch._tasks[state.id]
        await ctx.asyncio_task

        self.assertEqual(seen_kwargs, {"max_steps": 25, "timeout": 123.0})
        self.assertEqual(state.status, TaskStatus.COMPLETED)
        self.assertEqual(state.current_step, 2)
        self.assertEqual(len(state.step_logs), 2)
        self.assertTrue(any("Step 1: goto_url" in m.text for m in state.messages))
        self.assertTrue(any("Step 2: fill_input" in m.text for m in state.messages))
        self.assertTrue(any("Verified receipt" in m.text for m in state.messages))
        fake_browser.stop.assert_awaited_once()
        self.assertEqual(logging.getLogger("browser_use").handlers, before_handlers)

    async def test_running_to_failed_on_exception_and_timeout_result(self) -> None:
        orch = self._make_orchestrator()
        fake_browser = AsyncMock()

        class _BoomAgent:
            async def run(self, **_kwargs):
                raise RuntimeError("boom in agent")

        orch._engine = BrowserUseEngine(
            orch,
            agent_factory=lambda _o, _s: AgentBuildSpec(agent=_BoomAgent(), browser=fake_browser),
        )
        state = await orch.start_task(
            TaskStartRequest(goal="Fail test", start_url="http://127.0.0.1:8000/sim-portal")
        )
        await orch._tasks[state.id].asyncio_task
        self.assertEqual(state.status, TaskStatus.FAILED)
        self.assertIn("boom in agent", state.error or "")
        fake_browser.stop.assert_awaited_once()

        fake_browser2 = AsyncMock()

        class _TimeoutAgent:
            async def run(self, **_kwargs):
                return _FakeHistory(status="timeout", _done=False, _successful=None, _result=None, steps=1)

        orch._engine = BrowserUseEngine(
            orch,
            agent_factory=lambda _o, _s: AgentBuildSpec(agent=_TimeoutAgent(), browser=fake_browser2),
        )
        state2 = await orch.start_task(
            TaskStartRequest(goal="Timeout test", start_url="http://127.0.0.1:8000/sim-portal")
        )
        await orch._tasks[state2.id].asyncio_task
        self.assertEqual(state2.status, TaskStatus.FAILED)
        self.assertIn("timed out", state2.error or "")
        fake_browser2.stop.assert_awaited_once()

    async def test_master_stop_cancels_agent_task_and_stops_browser(self) -> None:
        orch = self._make_orchestrator()
        fake_browser = AsyncMock()
        started = asyncio.Event()
        cancelled_inside = asyncio.Event()

        class _BlockingAgent:
            async def run(self, **_kwargs):
                started.set()
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    cancelled_inside.set()
                    raise

        orch._engine = BrowserUseEngine(
            orch,
            agent_factory=lambda _o, _s: AgentBuildSpec(agent=_BlockingAgent(), browser=fake_browser),
        )
        before_handlers = list(logging.getLogger("browser_use").handlers)
        state = await orch.start_task(
            TaskStartRequest(goal="Cancel test", start_url="http://127.0.0.1:8000/sim-portal")
        )
        await asyncio.wait_for(started.wait(), timeout=2.0)

        stopped_state = await orch.stop_task(state.id)
        self.assertEqual(stopped_state.status, TaskStatus.STOPPED)
        self.assertTrue(cancelled_inside.is_set())
        fake_browser.stop.assert_awaited_once()
        self.assertEqual(logging.getLogger("browser_use").handlers, before_handlers)
