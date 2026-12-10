"""Regression coverage for the worker loop's terminal observations."""

import unittest
from unittest.mock import AsyncMock, MagicMock, Mock, patch

from saathi.models import DOMElement, ExecutionMode, HandoffResponse, HandoffType, TaskState, TaskStatus, WorkerRole
from saathi.orchestrator import engine
from saathi.policy import PolicyEngine
from saathi.workers.router import TaskPlan


class TaskCompletionTests(unittest.IsolatedAsyncioTestCase):
    async def run_workflow(self, *, message_after_click, actions=None, milestones=None, receipt_completes=True,
                           control_count=1, receipt_after=1):
        state = TaskState(
            id="completion-test", goal="Apply for a certificate",
            start_url="https://portal.test/", mode=ExecutionMode.WORKERS,
            status=TaskStatus.RUNNING,
        )
        ctx = engine._RuntimeContext(state=state)
        ctx.live_view = Mock(attach=AsyncMock(), close=AsyncMock(), latest_frame=None)
        router = Mock()
        router.plan_task = AsyncMock(return_value=TaskPlan(
            finish_line="The portal shows the application result.", outcome_kind="submission" if receipt_completes else "other",
            milestones=milestones or ["Apply for a certificate"], receipt_completes_goal=receipt_completes,
        ))
        router.decide_next_action = AsyncMock(return_value=(
            WorkerRole.REASONING, {"tool": "click", "index": 0},
        ))
        if actions:
            router.decide_next_action.side_effect = [(WorkerRole.REASONING, action) for action in actions]
        vault = Mock()
        vault.get_llm_context.return_value = ([], [])
        orchestrator = engine.TaskOrchestrator(vault, router, PolicyEngine())
        orchestrator._tasks[state.id] = ctx
        async def review(_ctx, handoff):
            self.assertEqual(handoff.type, HandoffType.PLAN_REVIEW)
            return HandoffResponse(handoff_id=handoff.id, approved=True)
        orchestrator._wait_for_handoff = review

        # Keep using the real page-signal parser and policy. Only the browser
        # and model I/O are replaced, so completion needs visible portal text.
        execute = AsyncMock(return_value="Clicked Continue")
        def visible_page(_script):
            text = message_after_click if execute.await_count >= receipt_after else "Application details"
            return {"body": text, "results": [text], "scroll": 0}

        frame = Mock(evaluate=AsyncMock(side_effect=visible_page))
        page = Mock(
            url=state.start_url, main_frame=frame, frames=[frame],
            goto=AsyncMock(), title=AsyncMock(return_value="Certificates"),
        )
        browser = Mock(new_page=AsyncMock(return_value=page), close=AsyncMock())
        playwright = MagicMock()
        playwright.__aenter__.return_value.chromium.launch = AsyncMock(return_value=browser)
        controls = [DOMElement(index=i, tag="button", label=f"Choose item {i}") for i in range(control_count)]
        with (
            patch.object(engine, "async_playwright", return_value=playwright),
            patch.object(engine, "get_interactive_elements", AsyncMock(return_value=controls)),
            patch.object(engine, "capture_screenshot_b64", AsyncMock(return_value=None)),
            patch.object(engine, "execute_action", execute),
        ):
            await orchestrator._run_loop(ctx)

        browser.close.assert_awaited_once()
        router.plan_task.assert_awaited_once()
        ctx.live_view.close.assert_awaited_once()
        return state, router.decide_next_action, execute

    async def test_submission_completes_without_another_model_call(self):
        state, decide, execute = await self.run_workflow(
            message_after_click="Your application was successfully submitted.",
        )
        self.assertEqual(state.status, TaskStatus.COMPLETED)
        self.assertEqual(state.current_step, 1)
        self.assertIn("successfully submitted", state.messages[-1].text)
        self.assertIsNone(state.active_worker)
        decide.assert_awaited_once()
        execute.assert_awaited_once()

    async def test_repeated_click_on_unchanged_page_executes_once(self):
        state, decide, execute = await self.run_workflow(
            message_after_click="Application details",
        )
        self.assertEqual(state.status, TaskStatus.FAILED)
        self.assertIn("unchanged page", state.error)
        self.assertEqual(decide.await_count, 2)
        execute.assert_awaited_once()

    async def test_receipt_can_be_intermediate_when_goal_requires_more(self):
        state, decide, execute = await self.run_workflow(
            message_after_click="Your application was successfully submitted.",
            receipt_completes=False, milestones=["Submit the form", "Read the result"],
            actions=[
                {"tool": "click", "index": 0},
                {"tool": "complete_step", "result": "Submission confirmed"},
                {"tool": "finish", "success": True, "result": "The portal shows the requested result."},
            ],
        )
        self.assertEqual(state.status, TaskStatus.COMPLETED)
        self.assertEqual([call.kwargs["plan_step"] for call in decide.await_args_list], [0, 0, 1])
        self.assertEqual(state.plan_step, 2)
        execute.assert_awaited_once()

    async def test_plan_can_complete_after_more_than_25_distinct_actions(self):
        actions = [{"tool": "click", "index": i} for i in range(27)]
        state, _, execute = await self.run_workflow(
            actions=actions, control_count=27, receipt_after=27,
            message_after_click="Application submitted successfully",
        )
        self.assertEqual(state.status, TaskStatus.COMPLETED)
        self.assertEqual(execute.await_count, 27)
