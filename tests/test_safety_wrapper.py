"""Unit and browser-marked tests for T3.4 safety wrapper (B-04, B-08b, B-10, B-12, B-15, D-010..D-012)."""

from __future__ import annotations

import asyncio
import os
import socket
import threading
import time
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
from saathi.orchestrator.engines.factory import (
    build_agent_bundle,
    build_sandboxed_cdp_bundle,
)
from saathi.orchestrator.engines.safety import (
    SandboxRequiredError,
    derive_allowed_domains,
    handle_route_hold,
    require_sandboxed,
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


class SafetyWrapperUnitTests(unittest.IsolatedAsyncioTestCase):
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

    async def test_engine_and_factory_refuse_to_start_unsandboxed(self) -> None:
        orch = self._make_orchestrator()
        state = TaskState(
            id="unsandboxed-1",
            goal="Test sandbox",
            start_url="http://127.0.0.1:8000/sim-portal",
            mode=ExecutionMode.WORKERS,
        )

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SAATHI_SANDBOXED", None)
            with self.assertRaises(SandboxRequiredError):
                require_sandboxed()
            with self.assertRaises(SandboxRequiredError):
                build_agent_bundle(orch, state, judge=False)

            called = False

            def _never_called(_o, _s):
                nonlocal called
                called = True
                return None

            orch._engine = BrowserUseEngine(orch, agent_factory=_never_called)
            started = await orch.start_task(
                TaskStartRequest(goal="Run unsandboxed", start_url="http://127.0.0.1:8000/sim-portal")
            )
            await orch._tasks[started.id].asyncio_task
            self.assertFalse(called)
            self.assertEqual(started.status, TaskStatus.FAILED)
            self.assertIn("SAATHI_SANDBOXED=1", started.error or "")

    def test_derive_allowed_domains_and_explicit_bundle(self) -> None:
        with patch.dict(
            os.environ,
            {
                "SAATHI_SANDBOXED": "1",
                "SAATHI_APPROVED_DOMAINS": "https://cdn.example.test/assets, *, docs.example.test:8443",
            },
            clear=False,
        ):
            domains = derive_allowed_domains(
                "http://127.0.0.1:8000/sim-portal/step1",
                approved_hosts=["portal.example.test", "127.0.0.1"],
            )
            self.assertEqual(
                domains,
                ["127.0.0.1", "portal.example.test", "cdn.example.test", "docs.example.test"],
            )

            with self.assertRaises(ValueError):
                derive_allowed_domains("")

            orch = self._make_orchestrator()
            state = TaskState(
                id="dom-1",
                goal="Fill form",
                start_url="http://127.0.0.1:8000/sim-portal",
                mode=ExecutionMode.WORKERS,
            )
            bundle = build_agent_bundle(
                orch,
                state,
                approved_hosts=["helper.example.test"],
                sensitive_data={"otp": "482910"},
                judge=True,
            )
            self.assertEqual(
                bundle.allowed_domains,
                ["127.0.0.1", "helper.example.test", "cdn.example.test", "docs.example.test"],
            )
            self.assertEqual(
                bundle.browser.domains.allowed,
                ("127.0.0.1", "helper.example.test", "cdn.example.test", "docs.example.test"),
            )
            self.assertIsNone(bundle.browser.domains.blocked("http://127.0.0.1/sim-portal"))
            self.assertIsNotNone(bundle.browser.domains.blocked("https://evil.example/"))
            self.assertEqual(bundle.agent.sensitive_data, {"otp": "482910"})
            self.assertEqual(os.environ.get("ANONYMIZED_TELEMETRY"), "false")

    async def test_non_get_hold_triggers_final_submit_handoff_continue_and_abort(self) -> None:
        orch = self._make_orchestrator()
        state = TaskState(
            id="hold-1",
            goal="Submit",
            start_url="http://127.0.0.1:8000/sim-portal/step3",
            mode=ExecutionMode.WORKERS,
            status=TaskStatus.RUNNING,
        )
        ctx = RuntimeContext(state=state)
        orch._tasks[state.id] = ctx
        lock = asyncio.Lock()

        @dataclass
        class _FakeReq:
            method: str
            url: str

        class _FakeRoute:
            def __init__(self, method: str, url: str) -> None:
                self.request = _FakeReq(method=method, url=url)
                self.continued = False
                self.aborted = False

            async def continue_(self) -> None:
                self.continued = True

            async def abort(self) -> None:
                self.aborted = True

        # 1. GET requests pass immediately without handoff
        get_route = _FakeRoute("GET", "http://127.0.0.1:8000/sim-portal/step3")
        await handle_route_hold(get_route, orch, ctx, lock)
        self.assertTrue(get_route.continued)
        self.assertIsNone(state.pending_handoff)

        # 2. POST requests pause in AWAITING_HANDOFF (FINAL_SUBMIT) and continue on approval
        post_route = _FakeRoute("POST", "http://127.0.0.1:8000/sim-portal/receipt")
        hold_task = asyncio.create_task(handle_route_hold(post_route, orch, ctx, lock))
        while state.status != TaskStatus.AWAITING_HANDOFF:
            await asyncio.sleep(0.01)

        self.assertFalse(post_route.continued)
        self.assertIsNotNone(state.pending_handoff)
        assert state.pending_handoff is not None
        self.assertEqual(state.pending_handoff.type, HandoffType.FINAL_SUBMIT)
        await orch.submit_handoff(
            state.id,
            HandoffResponse(handoff_id=state.pending_handoff.id, approved=True),
        )
        await hold_task
        self.assertTrue(post_route.continued)
        self.assertFalse(post_route.aborted)
        self.assertEqual(state.status, TaskStatus.RUNNING)

        # 3. Declined POST aborts route instead of continuing
        post_route2 = _FakeRoute("POST", "http://127.0.0.1:8000/sim-portal/receipt")
        hold_task2 = asyncio.create_task(handle_route_hold(post_route2, orch, ctx, lock))
        while state.status != TaskStatus.AWAITING_HANDOFF:
            await asyncio.sleep(0.01)
        assert state.pending_handoff is not None
        await orch.submit_handoff(
            state.id,
            HandoffResponse(handoff_id=state.pending_handoff.id, approved=False),
        )
        await hold_task2
        self.assertFalse(post_route2.continued)
        self.assertTrue(post_route2.aborted)


@_browser_mark
@unittest.skipUnless(
    os.environ.get("SAATHI_RUN_BROWSER_TESTS") == "1",
    "Browser tests run inside container with SAATHI_RUN_BROWSER_TESTS=1 (I-7, I-9).",
)
class SafetyWrapperBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def test_held_sim_portal_post_waits_for_final_submit_handoff_in_sandbox(self) -> None:
        import uvicorn
        from fastapi import FastAPI
        from pydantic_ai.messages import ModelResponse, ToolCallPart
        from pydantic_ai.models.function import FunctionModel

        from saathi.sim_portal import router as sim_portal_router

        app = FastAPI()
        app.include_router(sim_portal_router)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        deadline = time.monotonic() + 5.0
        while not server.started and time.monotonic() < deadline:
            await asyncio.sleep(0.05)

        step3_url = f"http://127.0.0.1:{port}/sim-portal/step3"
        try:
            with patch.dict(
                os.environ,
                {"SAATHI_ENGINE": "browser_use", "SAATHI_SANDBOXED": "1"},
                clear=False,
            ):
                orch = TaskOrchestrator(ReferenceVault(), WorkerRouter([]), PolicyEngine())

                turns = 0

                def fn(_msgs, _info):
                    nonlocal turns
                    turns += 1
                    if turns == 1:
                        code = "\n".join(
                            [
                                "wait_for_element('#otp_code', timeout=5.0)",
                                "fill_input('#otp_code', '482910')",
                                "js(\"document.querySelector('#declaration').checked = true; document.querySelector('#declaration').dispatchEvent(new Event('change', {bubbles:true}));\")",
                                "js(\"document.querySelector('button.btn-submit').click()\")",
                                "wait_for_element('.receipt', timeout=10.0)",
                            ]
                        )
                        return ModelResponse(parts=[ToolCallPart("python", {"code": code})])
                    return ModelResponse(parts=[ToolCallPart("finish", {"success": True, "result": "Submitted"})])

                async def _factory(o, st):
                    return await build_sandboxed_cdp_bundle(
                        o,
                        st,
                        ctx=o._tasks[st.id],
                        llm=FunctionModel(fn),
                        judge=False,
                    )

                orch._engine = BrowserUseEngine(orch, agent_factory=_factory, observer_interval_s=0.25)
                state = await orch.start_task(
                    TaskStartRequest(goal="Submit income certificate on step3", start_url=step3_url)
                )

                # Wait for network-layer route hold to raise FINAL_SUBMIT handoff
                wait_deadline = time.monotonic() + 20.0
                while state.status != TaskStatus.AWAITING_HANDOFF and time.monotonic() < wait_deadline:
                    await asyncio.sleep(0.05)
                self.assertEqual(state.status, TaskStatus.AWAITING_HANDOFF)
                assert state.pending_handoff is not None
                self.assertEqual(state.pending_handoff.type, HandoffType.FINAL_SUBMIT)

                await orch.submit_handoff(
                    state.id,
                    HandoffResponse(handoff_id=state.pending_handoff.id, approved=True),
                )
                await orch._tasks[state.id].asyncio_task

                self.assertEqual(state.status, TaskStatus.COMPLETED)
                self.assertTrue(state.completion and state.completion.verified)
                self.assertEqual(state.confirmation_reference, "SAATHI-INC-2026-84721")
        finally:
            server.should_exit = True
            thread.join(timeout=3.0)
