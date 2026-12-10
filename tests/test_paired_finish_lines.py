"""Same local portal, different approved finish lines. No Ollama server required."""

import asyncio
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from fastapi import FastAPI
import httpx
from playwright.async_api import Browser

from saathi.config import load_workers
from saathi.models import ExecutionMode, HandoffResponse, HandoffType, TaskStartRequest, TaskStatus, WorkerRole
from saathi.orchestrator import engine
from saathi.policy import PolicyEngine
from saathi.sim_portal.routes import router as portal_routes
from saathi.vault.interface import ReferenceVault
from saathi.workers.router import TaskPlan, WorkerRouter


class FixtureWorker(WorkerRouter):
    async def plan_task(self, goal, state_text, *, instructions, previous_finish_line):
        draft = any("prepare" in text.lower() for text in [goal, *instructions])
        finish = "Reach application review." if draft else "Get a portal submission receipt."
        return TaskPlan(finish_line=finish, outcome_kind="draft" if draft else "submission",
                        milestones=[finish], receipt_completes_goal=not draft)

    async def decide_next_action(self, **context):
        action = self._demo_decide(context["elements"], context["profile_keys"], context["doc_keys"], None)
        return WorkerRole.REASONING, action


class PairedFinishLines(unittest.IsolatedAsyncioTestCase):
    async def journey(self, draft, *, steer_at_submit=False):
        app = FastAPI()
        app.include_router(portal_routes)
        portal = httpx.AsyncClient(transport=httpx.ASGITransport(app=app))
        self.addAsyncCleanup(portal.aclose)
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        vault = ReferenceVault(Path(scratch.name))
        vault.set_field("purpose", "Practice")
        live_workers = os.environ.get("SAATHI_PAIRED_WORKERS") == "1"
        worker = WorkerRouter(load_workers()) if live_workers else FixtureWorker([])
        runner = engine.TaskOrchestrator(vault, worker, PolicyEngine())
        handoffs, approved, extra_actions, receipt_posts = [], [], [], []
        finish_path = "/sim-portal/step3" if draft else "/sim-portal/receipt"
        past_finish = False

        async def serve(route):
            req = route.request
            if urlsplit(req.url).netloc != "portal.test":
                await route.abort()
                return
            if req.method == "POST" and urlsplit(req.url).path == "/sim-portal/receipt":
                receipt_posts.append(req.url)
            response = await portal.request(req.method, req.url, content=req.post_data_buffer,
                                            headers={"content-type": req.headers.get("content-type", "")})
            await route.fulfill(status=response.status_code, content_type=response.headers["content-type"],
                                body=response.content)

        new_page, execute, broadcast = Browser.new_page, engine.execute_action, runner._broadcast

        async def open_page(browser, **kwargs):
            page = await new_page(browser, **kwargs)
            await page.route("**/*", serve)
            return page

        async def counted_action(page, action, elements, vault):
            nonlocal past_finish
            if urlsplit(page.url).path == finish_path:
                past_finish = True
            if past_finish:
                extra_actions.append(action["tool"])
            self.assertIn(HandoffType.PLAN_REVIEW, approved)
            if action["tool"] == "submit_form":
                self.assertIn(HandoffType.FINAL_SUBMIT, approved)
            return await execute(page, action, elements, vault)

        async def user_response(task_id):
            nonlocal finish_path
            await broadcast(task_id)
            handoff = runner.get_task(task_id).pending_handoff
            if not handoff or handoff.resolved:
                return
            handoffs.append(handoff.type)
            if steer_at_submit and handoff.type == HandoffType.FINAL_SUBMIT:
                finish_path = "/sim-portal/step3"
                await runner.send_chat_followup(task_id, "Prepare it only. Stop here at review.")
                with self.assertRaises(ValueError):
                    await runner.submit_handoff(task_id, HandoffResponse(handoff_id=handoff.id))
                return
            approved.append(handoff.type)
            value = "482910" if handoff.type == HandoffType.OTP else None
            await runner.submit_handoff(task_id, HandoffResponse(handoff_id=handoff.id, value=value))

        with (patch.object(Browser, "new_page", open_page), patch.object(engine, "execute_action", counted_action),
              patch.object(runner, "_broadcast", user_response)):
            goal = ("Prepare" if draft else "Submit") + " the income certificate application."
            state = await runner.start_task(TaskStartRequest(goal=goal, start_url="http://portal.test/sim-portal",
                                                            mode=ExecutionMode.WORKERS))
            await asyncio.wait_for(runner._tasks[state.id].asyncio_task, 1800 if live_workers else 60)

        if live_workers:
            expected = "draft_prepared" if draft or steer_at_submit else "submitted"
            matched = bool(state.result and state.result.outcome == expected)
            print(f"\n{self._testMethodName}: expected outcome reached {int(matched)}/1, "
                  f"{len(extra_actions)} browser actions after finish, {state.current_step} decisions")
        self.assertEqual(state.status, TaskStatus.COMPLETED, state.error)
        self.assertEqual(extra_actions, [], "Browser actions executed after reaching the requested stopping point")
        self.assertEqual(handoffs[0], HandoffType.PLAN_REVIEW)
        if draft or steer_at_submit:
            self.assertEqual(state.result.outcome, "draft_prepared")
            self.assertEqual(receipt_posts, [])
            self.assertNotIn(HandoffType.FINAL_SUBMIT, approved)
            if draft:
                self.assertNotIn(HandoffType.OTP, handoffs)
            else:
                self.assertEqual(handoffs.count(HandoffType.PLAN_REVIEW), 2)
        else:
            self.assertEqual(len(receipt_posts), 1)
            self.assertIn(HandoffType.FINAL_SUBMIT, approved)
            self.assertEqual(state.result.outcome, "submitted")
            self.assertEqual(state.result.reference, "SAATHI-INC-2026-84721")

    async def test_prepare_stops_at_review(self):
        await self.journey(True)

    async def test_submit_stops_at_verified_receipt(self):
        await self.journey(False)

    async def test_steering_invalidates_pending_final_submission(self):
        await self.journey(False, steer_at_submit=True)
