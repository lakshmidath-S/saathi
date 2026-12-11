"""Golden contract tests pinning TaskState schema, enums, and REST/WS routes (S-11, S-12, I-5, D-018)."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.routing import WebSocketRoute

from saathi.api.server import app
from saathi.models import (
    CompletionVerdict,
    ExecutionMode,
    HandoffRequest,
    HandoffType,
    TaskState,
    TaskStatus,
)
from saathi.orchestrator import TaskOrchestrator
from saathi.orchestrator.engines import LegacyEngine, TaskEngine
from saathi.policy import PolicyEngine
from saathi.vault import ReferenceVault
from saathi.workers import WorkerRouter


class StateContractTests(unittest.TestCase):
    def test_task_status_and_handoff_type_enums_are_frozen(self) -> None:
        self.assertEqual(
            {s.value for s in TaskStatus},
            {"idle", "running", "awaiting_handoff", "stopped", "completed", "failed"},
        )
        self.assertEqual(
            {h.value for h in HandoffType},
            {
                "approval",
                "sensitive_field",
                "missing_info",
                "otp",
                "captcha",
                "legal_declaration",
                "final_submit",
            },
        )

    def test_task_state_required_ui_fields_and_json_shape(self) -> None:
        state = TaskState(
            id="t1",
            goal="Verify contract",
            start_url="http://127.0.0.1:8000/sim-portal",
            mode=ExecutionMode.WORKERS,
        )
        dumped = state.model_dump(mode="json")
        expected_fields = {
            "id",
            "goal",
            "start_url",
            "mode",
            "status",
            "revision",
            "current_step",
            "max_steps",
            "active_worker",
            "current_url",
            "page_title",
            "screenshot_b64",
            "dom_elements",
            "messages",
            "pending_handoff",
            "step_logs",
            "confirmation_reference",
            "error",
        }
        self.assertTrue(expected_fields.issubset(dumped.keys()))
        self.assertEqual(dumped["status"], "idle")
        self.assertEqual(dumped["revision"], 0)
        self.assertEqual(dumped["current_step"], 0)
        self.assertEqual(dumped["max_steps"], 25)
        self.assertEqual(dumped["dom_elements"], [])
        self.assertEqual(dumped["messages"], [])
        self.assertEqual(dumped["step_logs"], [])
        self.assertIsNone(dumped["pending_handoff"])
        self.assertIsNone(dumped["completion"])

        with_completion = state.model_copy(
            update={
                "status": TaskStatus.COMPLETED,
                "completion": CompletionVerdict(
                    agent_done=True,
                    agent_success=True,
                    judge=True,
                    verifier=None,
                    verified=False,
                    verdict=TaskStatus.COMPLETED,
                    reason="Completed (unverified)",
                ),
            }
        ).model_dump(mode="json")
        self.assertTrue(expected_fields.issubset(with_completion.keys()))
        self.assertEqual(with_completion["status"], "completed")
        self.assertEqual(
            set(with_completion["completion"].keys()),
            {
                "agent_done",
                "agent_success",
                "judge",
                "verifier",
                "verifier_name",
                "verified",
                "verdict",
                "reason",
            },
        )

        handoff = HandoffRequest(
            id="h1",
            type=HandoffType.OTP,
            title="Enter OTP",
            description="OTP needed",
        )
        self.assertTrue(
            {"id", "type", "title", "description", "field_key", "resolved", "approved", "user_value"}
            <= set(handoff.model_dump(mode="json").keys())
        )

    def test_rest_and_websocket_routes_match_contract(self) -> None:
        http_routes = {
            (method, r.path)
            for r in app.routes
            if isinstance(r, APIRoute)
            for method in (r.methods or set())
        }
        ws_paths = {r.path for r in app.routes if isinstance(r, WebSocketRoute)}

        expected_http = {
            ("GET", "/api/health"),
            ("GET", "/api/portals"),
            ("GET", "/api/workers"),
            ("POST", "/api/workers/ping"),
            ("PUT", "/api/workers/{worker_id}"),
            ("GET", "/api/vault"),
            ("PUT", "/api/vault/fields/{key}"),
            ("GET", "/api/tasks/active"),
            ("POST", "/api/tasks"),
            ("GET", "/api/tasks/{task_id}"),
            ("POST", "/api/tasks/{task_id}/messages"),
            ("POST", "/api/tasks/{task_id}/handoff"),
            ("POST", "/api/tasks/{task_id}/stop"),
        }
        self.assertTrue(expected_http.issubset(http_routes))
        self.assertIn("/ws/tasks/{task_id}", ws_paths)

    def test_rest_endpoints_basic_offline_responses(self) -> None:
        client = TestClient(app)
        self.assertEqual(client.get("/api/health").json(), {"status": "ok", "service": "saathi"})
        self.assertEqual(client.get("/api/tasks/missing-id").status_code, 404)
        self.assertEqual(client.post("/api/tasks/missing-id/stop").status_code, 404)
        self.assertEqual(client.post("/api/tasks/missing-id/messages", json={"text": "hi"}).status_code, 404)
        self.assertEqual(client.get("/sim-portal").status_code, 200)

    def test_default_engine_is_legacy(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SAATHI_ENGINE", None)
            orch = TaskOrchestrator(ReferenceVault(), WorkerRouter([]), PolicyEngine())
            self.assertEqual(orch.engine_name, "legacy")
            self.assertIsInstance(orch._engine, LegacyEngine)
            self.assertIsInstance(orch._engine, TaskEngine)

        with patch.dict(os.environ, {"SAATHI_ENGINE": "legacy"}, clear=False):
            orch_explicit = TaskOrchestrator(ReferenceVault(), WorkerRouter([]), PolicyEngine())
            self.assertEqual(orch_explicit.engine_name, "legacy")
            self.assertIsInstance(orch_explicit._engine, LegacyEngine)

        with patch.dict(os.environ, {"SAATHI_ENGINE": "nonexistent_engine"}, clear=False):
            with self.assertRaises(ValueError):
                TaskOrchestrator(ReferenceVault(), WorkerRouter([]), PolicyEngine())
