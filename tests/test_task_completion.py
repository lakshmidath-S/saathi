"""Regression coverage for the worker loop's terminal observations."""

import unittest
from unittest.mock import AsyncMock, MagicMock, Mock, patch

from saathi.models import DOMElement, ExecutionMode, TaskState, TaskStatus, WorkerRole
from saathi.orchestrator import engine
from saathi.policy import PolicyEngine


class TaskCompletionTests(unittest.IsolatedAsyncioTestCase):
    async def run_workflow(self, *, max_steps, message_after_click):
        state = TaskState(
            id="completion-test", goal="Apply for a certificate",
            start_url="https://portal.test/", mode=ExecutionMode.WORKERS,
            status=TaskStatus.RUNNING, max_steps=max_steps,
        )
        ctx = engine._RuntimeContext(state=state)
        router = Mock()
        router.decide_next_action = AsyncMock(return_value=(
            WorkerRole.REASONING, {"tool": "click", "index": 0},
        ))
        vault = Mock()
        vault.get_llm_context.return_value = ([], [])
        orchestrator = engine.TaskOrchestrator(vault, router, PolicyEngine())
        orchestrator._tasks[state.id] = ctx

        # Keep using the real page-signal parser and policy. Only the browser
        # and model I/O are replaced, so completion needs visible portal text.
        execute = AsyncMock(return_value="Clicked Continue")
        def visible_page(_script):
            text = message_after_click if execute.await_count else "Application details"
            return {"body": text, "results": [text], "scroll": 0}

        frame = Mock(evaluate=AsyncMock(side_effect=visible_page))
        page = Mock(
            url=state.start_url, main_frame=frame, frames=[frame],
            goto=AsyncMock(), title=AsyncMock(return_value="Certificates"),
        )
        browser = Mock(new_page=AsyncMock(return_value=page), close=AsyncMock())
        playwright = MagicMock()
        playwright.__aenter__.return_value.chromium.launch = AsyncMock(return_value=browser)
        controls = [DOMElement(index=0, tag="button", label="Continue")]
        with (
            patch.object(engine, "async_playwright", return_value=playwright),
            patch.object(engine, "get_interactive_elements", AsyncMock(return_value=controls)),
            patch.object(engine, "capture_screenshot_b64", AsyncMock(return_value=None)),
            patch.object(engine, "execute_action", execute),
        ):
            await orchestrator._run_loop(ctx)

        browser.close.assert_awaited_once()
        return state, router.decide_next_action, execute

    async def test_submission_on_last_step_completes_without_another_model_call(self):
        state, decide, execute = await self.run_workflow(
            max_steps=1, message_after_click="Your application was successfully submitted.",
        )
        self.assertEqual(state.status, TaskStatus.COMPLETED)
        self.assertEqual(state.current_step, 1)
        self.assertIn("successfully submitted", state.messages[-1].text)
        self.assertIsNone(state.active_worker)
        decide.assert_awaited_once()
        execute.assert_awaited_once()

    async def test_repeated_click_on_unchanged_page_executes_once(self):
        state, decide, execute = await self.run_workflow(
            max_steps=25, message_after_click="Application details",
        )
        self.assertEqual(state.status, TaskStatus.FAILED)
        self.assertIn("unchanged page", state.error)
        self.assertEqual(decide.await_count, 2)
        execute.assert_awaited_once()
