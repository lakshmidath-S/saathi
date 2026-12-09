import asyncio
import unittest
from unittest.mock import AsyncMock, Mock

from pydantic import ValidationError

from saathi.models import (
    ExecutionMode, HandoffRequest, HandoffResponse, HandoffType, TaskInput, TaskState, TaskStatus,
)
from saathi.orchestrator.engine import TaskOrchestrator, _RuntimeContext


class ManualInputTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine = TaskOrchestrator(Mock(), Mock(), Mock())
        self.page = Mock(mouse=AsyncMock(), keyboard=AsyncMock())
        self.page.is_closed.return_value = False
        self.state = TaskState(
            id="task", goal="Apply", start_url="https://portal.test", mode=ExecutionMode.WORKERS,
            status=TaskStatus.AWAITING_HANDOFF,
            pending_handoff=HandoffRequest(id="gate", type=HandoffType.CAPTCHA, title="Solve", description="Solve"),
        )
        self.engine._tasks["task"] = _RuntimeContext(state=self.state, page=self.page)

    async def test_wheel_targets_cursor_and_stale_gate_rejects_input(self):
        event = TaskInput(type="wheel", handoff_id="gate", x=600, y=410, delta_y=80)
        await self.engine.apply_manual_input("task", event)
        self.page.mouse.move.assert_awaited_once_with(600, 410)
        self.page.mouse.wheel.assert_awaited_once_with(0, 80)
        self.assertTrue(self.state.pending_handoff.manual_input_received)
        with self.assertRaises(ValueError):
            await self.engine.apply_manual_input("task", event.model_copy(update={"handoff_id": "old"}))
        self.state.status = TaskStatus.RUNNING
        with self.assertRaises(ValueError):
            await self.engine.apply_manual_input("task", event)
        self.page.mouse.wheel.assert_awaited_once()

    async def test_resume_waits_for_inflight_input_then_closes_gate(self):
        started, finish = asyncio.Event(), asyncio.Event()

        async def delayed_click(*args):
            started.set()
            await finish.wait()

        self.page.mouse.click.side_effect = delayed_click
        event = TaskInput(type="click", handoff_id="gate", x=10, y=20)
        clicking = asyncio.create_task(self.engine.apply_manual_input("task", event))
        await started.wait()
        resume = asyncio.create_task(self.engine.submit_handoff("task", HandoffResponse(handoff_id="gate")))
        await asyncio.sleep(0)
        self.assertFalse(resume.done())
        finish.set()
        await asyncio.gather(clicking, resume)
        with self.assertRaises(ValueError):
            await self.engine.apply_manual_input("task", event)
        self.page.mouse.click.assert_awaited_once()

    def test_pointer_outside_viewport_is_rejected(self):
        for x, y in [(-1, 0), (1200, 0), (0, 820)]:
            with self.subTest(x=x, y=y), self.assertRaises(ValidationError):
                TaskInput(type="click", handoff_id="gate", x=x, y=y)
