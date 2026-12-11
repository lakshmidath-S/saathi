"""Unit tests for request_handoff tool and BrowserUseEngine handoff lifecycle (B-07, S-11b, S-14, D-006)."""

from __future__ import annotations

import asyncio
import os
import unittest
from dataclasses import dataclass
from unittest.mock import AsyncMock, patch

from saathi.models import (
    ExecutionMode,
    HandoffResponse,
    HandoffType,
    TaskStartRequest,
    TaskState,
    TaskStatus,
    WorkerNode,
    WorkerRole,
)
from saathi.orchestrator import TaskOrchestrator
from saathi.orchestrator.engines import BrowserUseEngine, RuntimeContext
from saathi.orchestrator.engines.factory import AgentBuildSpec, build_agent_bundle
from saathi.orchestrator.engines.handoffs import (
    HANDOFF_SYSTEM_INSTRUCTIONS,
    build_handoff_tools,
    parse_handoff_kind,
)
from saathi.policy import PolicyEngine
from saathi.vault import ReferenceVault
from saathi.workers import WorkerRouter


@dataclass
class _OkHistory:
    status: str = "completed"
    steps: int = 2
    _result: str = "ok"

    def is_done(self) -> bool:
        return True

    def is_successful(self) -> bool:
        return True

    def final_result(self) -> str:
        return self._result

    def errors(self) -> list[str]:
        return []


class HandoffToolTests(unittest.IsolatedAsyncioTestCase):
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

    def test_tool_registration_and_prompt_extension(self) -> None:
        orch = self._make_orchestrator()
        state = TaskState(
            id="h-reg",
            goal="Submit income form",
            start_url="http://127.0.0.1:8000/sim-portal",
            mode=ExecutionMode.WORKERS,
        )
        ctx = RuntimeContext(state=state)
        tools, _ = build_handoff_tools(orch, ctx)

        self.assertEqual(len(tools.functions), 1)
        self.assertEqual(tools.functions[0].name, "request_handoff")
        self.assertFalse(tools.functions[0].takes_ctx)

        self.assertEqual(parse_handoff_kind("otp"), HandoffType.OTP)
        self.assertEqual(parse_handoff_kind("Final Submit"), HandoffType.FINAL_SUBMIT)
        self.assertEqual(parse_handoff_kind("unknown_kind"), HandoffType.APPROVAL)

        bundle = build_agent_bundle(orch, state, ctx=ctx, judge=False)
        self.assertIsNotNone(bundle.agent.tools)
        self.assertIn("request_handoff", bundle.agent.extend_system_message or "")
        self.assertIn("otp", HANDOFF_SYSTEM_INSTRUCTIONS)

    async def test_request_handoff_transitions_running_awaiting_running_completed(self) -> None:
        orch = self._make_orchestrator()
        fake_browser = AsyncMock()
        entered_handoff = asyncio.Event()
        seen_statuses: list[TaskStatus] = []
        observed_reply: list[str] = []

        def _make_spec(_orch: TaskOrchestrator, state: TaskState) -> AgentBuildSpec:
            ctx = orch._tasks[state.id]
            tools, _ = build_handoff_tools(orch, ctx)
            fn = tools.functions[0].function

            class _FakeHandoffAgent:
                async def run(self, **_kwargs):
                    seen_statuses.append(state.status)

                    async def _call_tool() -> str:
                        await asyncio.sleep(0)
                        return await fn("otp", "Enter the 6-digit OTP shown to user")

                    tool_task = asyncio.create_task(_call_tool())
                    while state.status != TaskStatus.AWAITING_HANDOFF:
                        await asyncio.sleep(0.01)
                    seen_statuses.append(state.status)
                    entered_handoff.set()

                    reply_text = await tool_task
                    observed_reply.append(reply_text)
                    seen_statuses.append(state.status)
                    return _OkHistory(_result=f"Finished with {reply_text}")

            return AgentBuildSpec(agent=_FakeHandoffAgent(), browser=fake_browser)

        orch._engine = BrowserUseEngine(orch, agent_factory=_make_spec)
        state = await orch.start_task(
            TaskStartRequest(goal="Fill OTP", start_url="http://127.0.0.1:8000/sim-portal/step3")
        )
        await asyncio.wait_for(entered_handoff.wait(), timeout=2.0)

        self.assertEqual(state.status, TaskStatus.AWAITING_HANDOFF)
        self.assertIsNotNone(state.pending_handoff)
        assert state.pending_handoff is not None
        self.assertEqual(state.pending_handoff.type, HandoffType.OTP)
        handoff_id = state.pending_handoff.id

        await orch.submit_handoff(
            state.id,
            HandoffResponse(handoff_id=handoff_id, approved=True, value="482910"),
        )
        await orch._tasks[state.id].asyncio_task

        self.assertEqual(
            seen_statuses,
            [TaskStatus.RUNNING, TaskStatus.AWAITING_HANDOFF, TaskStatus.RUNNING],
        )
        self.assertEqual(observed_reply, ["User approved otp. Provided value: 482910"])
        self.assertIsNone(state.pending_handoff)
        self.assertEqual(state.status, TaskStatus.COMPLETED)
        fake_browser.stop.assert_awaited_once()

    async def test_request_handoff_decline_returns_clear_message(self) -> None:
        orch = self._make_orchestrator()
        fake_browser = AsyncMock()
        entered = asyncio.Event()
        replies: list[str] = []

        def _make_spec(_orch: TaskOrchestrator, state: TaskState) -> AgentBuildSpec:
            ctx = orch._tasks[state.id]
            tools, _ = build_handoff_tools(orch, ctx)
            fn = tools.functions[0].function

            class _DeclinedAgent:
                async def run(self, **_kwargs):
                    call = asyncio.create_task(fn("final_submit", "Approve final submit?"))
                    while state.status != TaskStatus.AWAITING_HANDOFF:
                        await asyncio.sleep(0.01)
                    entered.set()
                    replies.append(await call)
                    return _OkHistory(_result="Stopped after decline")

            return AgentBuildSpec(agent=_DeclinedAgent(), browser=fake_browser)

        orch._engine = BrowserUseEngine(orch, agent_factory=_make_spec)
        state = await orch.start_task(
            TaskStartRequest(goal="Final submit", start_url="http://127.0.0.1:8000/sim-portal/step3")
        )
        await asyncio.wait_for(entered.wait(), timeout=2.0)
        assert state.pending_handoff is not None
        await orch.submit_handoff(
            state.id,
            HandoffResponse(handoff_id=state.pending_handoff.id, approved=False),
        )
        await orch._tasks[state.id].asyncio_task
        self.assertTrue(replies and "User declined final_submit" in replies[0])
        self.assertIsNone(state.pending_handoff)

    async def test_master_stop_during_handoff_ends_cleanly_in_stopped(self) -> None:
        orch = self._make_orchestrator()
        fake_browser = AsyncMock()
        entered_handoff = asyncio.Event()

        def _make_spec(_orch: TaskOrchestrator, state: TaskState) -> AgentBuildSpec:
            ctx = orch._tasks[state.id]
            tools, _ = build_handoff_tools(orch, ctx)
            fn = tools.functions[0].function

            class _StoppedDuringHandoffAgent:
                async def run(self, **_kwargs):
                    task = asyncio.create_task(fn("captcha", "Solve CAPTCHA"))
                    while state.status != TaskStatus.AWAITING_HANDOFF:
                        await asyncio.sleep(0.01)
                    entered_handoff.set()
                    return await task

            return AgentBuildSpec(agent=_StoppedDuringHandoffAgent(), browser=fake_browser)

        orch._engine = BrowserUseEngine(orch, agent_factory=_make_spec)
        state = await orch.start_task(
            TaskStartRequest(goal="Captcha check", start_url="http://127.0.0.1:8000/sim-portal")
        )
        await asyncio.wait_for(entered_handoff.wait(), timeout=2.0)
        self.assertEqual(state.status, TaskStatus.AWAITING_HANDOFF)

        stopped = await orch.stop_task(state.id)
        self.assertEqual(stopped.status, TaskStatus.STOPPED)
        self.assertIsNone(stopped.pending_handoff)
        fake_browser.stop.assert_awaited_once()
