import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from saathi.config import default_workers
from saathi.models import ExecutionMode
from saathi.workers.router import WorkerRouter


class ReasoningRouterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.router = WorkerRouter(default_workers())
        create = self.enterContext(patch("saathi.workers.router.httpx.AsyncClient"))
        self.post = AsyncMock()
        create.return_value.__aenter__.return_value.post = self.post

    def respond(self, message):
        self.post.return_value = httpx.Response(
            200, request=httpx.Request("POST", "http://localhost/api/chat"),
            json={"message": message},
        )

    async def test_correction_changes_finish_line_and_disables_receipt_completion(self):
        self.respond({"content": json.dumps({
            "finish_line": "The completed application is ready for review.",
            "outcome_kind": "draft",
            "receipt_completes_goal": True,
            "milestones": ["The review page displays the completed draft."],
        })})
        instructions = ["Use my mailing address.", "Leave it as a draft."]
        plan = await self.router.plan_task(
            "Submit the application.", "[1] Review",
            instructions=instructions, previous_finish_line="The portal confirms submission.",
        )
        self.assertEqual(plan.outcome_kind, "draft")
        self.assertFalse(plan.receipt_completes_goal)
        payload = self.post.await_args.kwargs["json"]
        inputs = json.loads(payload["messages"][1]["content"])
        self.assertEqual(inputs["user_instructions_in_order"], instructions)
        self.assertEqual(inputs["previous_finish_line"], "The portal confirms submission.")
        self.assertNotIn("tools", payload)
        self.assertIn("finish_line", payload["format"]["required"])

    async def test_clarification_without_element_keeps_current_instructions(self):
        question = "Which address should the form use?"
        self.respond({"tool_calls": [{"function": {"name": "ask_user", "arguments": {"question": question}}}]})
        _, action = await self.router.decide_next_action(
            "Submit the form.", "Address type", [], [], [], [], ExecutionMode.WORKERS,
            plan=["Fill the address", "Ready for review"], instructions=["Prepare a draft only."],
            finish_line="The filled form is ready for review.",
        )
        self.assertEqual(action, {"tool": "ask_user", "question": question})
        message = self.post.await_args.kwargs["json"]["messages"][-1]["content"]
        self.assertIn("Prepare a draft only.", message)
        self.assertIn("The filled form is ready for review.", message)

    async def test_clarification_rejects_an_unknown_control(self):
        self.respond({"tool_calls": [{"function": {
            "name": "ask_user", "arguments": {"question": "Which address?", "index": 100},
        }}]})
        with self.assertRaisesRegex(ValueError, "missing or disabled"):
            await self.router.decide_next_action("Prepare the form.", "", [], [], [], [], ExecutionMode.WORKERS)
