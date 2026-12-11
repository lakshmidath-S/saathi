"""Unit and browser-marked tests for ReadOnlyObserver (B-08b, S-11c, D-003, D-004)."""

from __future__ import annotations

import asyncio
import os
import socket
import unittest
from dataclasses import dataclass
from unittest.mock import AsyncMock, patch

from saathi.models import ExecutionMode, TaskStartRequest, TaskState, TaskStatus
from saathi.orchestrator import TaskOrchestrator
from saathi.orchestrator.engines import BrowserUseEngine, RuntimeContext
from saathi.orchestrator.engines.factory import AgentBuildSpec
from saathi.orchestrator.engines.observer import ReadOnlyObserver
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


class _StrictReadOnlyFakePage:
    """Fake Playwright page that fails if any mutating action is invoked."""

    def __init__(self, url: str, title: str, shot: bytes) -> None:
        self.url = url
        self._title = title
        self._shot = shot
        self.read_calls: list[str] = []

    async def title(self) -> str:
        self.read_calls.append("title")
        return self._title

    async def screenshot(self, **_kwargs) -> bytes:
        self.read_calls.append("screenshot")
        return self._shot

    def __getattr__(self, name: str):  # noqa: ANN204
        raise AssertionError(f"ReadOnlyObserver must never call mutating/unexpected page method {name!r}")


@dataclass
class _OkResult:
    status: str = "completed"
    steps: int = 1

    def is_done(self) -> bool:
        return True

    def is_successful(self) -> bool:
        return True

    def final_result(self) -> str:
        return "ok"

    def errors(self) -> list[str]:
        return []


class ReadOnlyObserverUnitTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        sandbox_patch = patch.dict(os.environ, {"SAATHI_SANDBOXED": "1"}, clear=False)
        sandbox_patch.start()
        self.addCleanup(sandbox_patch.stop)

    def _make_orchestrator(self) -> TaskOrchestrator:
        with patch.dict(os.environ, {"SAATHI_ENGINE": "browser_use"}, clear=False):
            return TaskOrchestrator(ReferenceVault(), WorkerRouter([]), PolicyEngine())

    async def test_observer_updates_state_and_never_acts_on_page(self) -> None:
        orch = self._make_orchestrator()
        state = TaskState(
            id="obs-1",
            goal="Watch",
            start_url="http://127.0.0.1:8000/sim-portal",
            mode=ExecutionMode.WORKERS,
            status=TaskStatus.RUNNING,
        )
        ctx = RuntimeContext(state=state)
        orch._tasks[state.id] = ctx
        orch._broadcast = AsyncMock()  # type: ignore[method-assign]

        page = _StrictReadOnlyFakePage(
            "http://127.0.0.1:8000/sim-portal/step1",
            "Step 1 · Applicant Details",
            b"fake-jpeg-1",
        )
        observer = ReadOnlyObserver(orch, ctx, page, interval_s=0.02)

        changed_first = await observer.sample_once()
        changed_repeat = await observer.sample_once()
        self.assertTrue(changed_first)
        self.assertFalse(changed_repeat)
        self.assertEqual(state.current_url, "http://127.0.0.1:8000/sim-portal/step1")
        self.assertEqual(state.page_title, "Step 1 · Applicant Details")
        self.assertIsNotNone(state.screenshot_b64)
        orch._broadcast.assert_awaited_once_with("obs-1")

        # Simulate page navigation observed in background loop
        page.url = "http://127.0.0.1:8000/sim-portal/step2"
        page._title = "Step 2"
        page._shot = b"fake-jpeg-2"
        observer.start()
        await asyncio.sleep(0.06)
        await observer.stop()

        self.assertEqual(state.current_url, "http://127.0.0.1:8000/sim-portal/step2")
        self.assertEqual(state.page_title, "Step 2")
        self.assertGreaterEqual(orch._broadcast.await_count, 2)
        self.assertTrue(set(page.read_calls) <= {"title", "screenshot"})

    async def test_engine_runs_observer_alongside_agent_and_stops_cleanly(self) -> None:
        orch = self._make_orchestrator()
        page = _StrictReadOnlyFakePage(
            "http://127.0.0.1:8000/sim-portal",
            "Home",
            b"jpeg-a",
        )
        fake_browser = AsyncMock()

        class _StepAgent:
            async def run(self, **_kwargs):
                await asyncio.sleep(0.04)
                page.url = "http://127.0.0.1:8000/sim-portal/step3"
                page._title = "Step 3"
                page._shot = b"jpeg-b"
                return _OkResult()

        orch._engine = BrowserUseEngine(
            orch,
            agent_factory=lambda _o, _s: AgentBuildSpec(
                agent=_StepAgent(),
                browser=fake_browser,
                page=page,
            ),
            observer_interval_s=0.02,
            verifier=AsyncMock(return_value=None),
        )
        state = await orch.start_task(
            TaskStartRequest(goal="Observe page", start_url="http://127.0.0.1:8000/sim-portal")
        )
        await orch._tasks[state.id].asyncio_task

        self.assertEqual(state.status, TaskStatus.COMPLETED)
        self.assertEqual(state.current_url, "http://127.0.0.1:8000/sim-portal/step3")
        self.assertEqual(state.page_title, "Step 3")
        self.assertIsNotNone(state.screenshot_b64)
        fake_browser.stop.assert_awaited_once()


@_browser_mark
@unittest.skipUnless(
    os.environ.get("SAATHI_RUN_BROWSER_TESTS") == "1",
    "Browser tests run inside container with SAATHI_RUN_BROWSER_TESTS=1 (I-7, I-9).",
)
class ReadOnlyObserverBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def test_observer_watches_real_cdp_attached_sim_portal_in_sandbox(self) -> None:
        import threading
        import time
        import uvicorn
        from fastapi import FastAPI
        from playwright.async_api import async_playwright
        from pydantic_ai.messages import ModelResponse, ToolCallPart
        from pydantic_ai.models.function import FunctionModel

        from browser_use import Agent, Browser
        from saathi.sim_portal import router as sim_portal_router

        app = FastAPI()
        app.include_router(sim_portal_router)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            api_port = s.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=api_port, log_level="error")
        )
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        deadline = time.monotonic() + 5.0
        while not server.started and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        sim_url = f"http://127.0.0.1:{api_port}/sim-portal"

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]

        async with async_playwright() as p:
            pw_browser = await p.chromium.launch(
                headless=True, args=[f"--remote-debugging-port={port}", "--no-sandbox"]
            )
            context = await pw_browser.new_context()
            pw_page = await context.new_page()
            await pw_page.goto(sim_url, wait_until="domcontentloaded")
            try:
                turns = 0

                def fn(_msgs, _info):
                    nonlocal turns
                    turns += 1
                    if turns == 1:
                        return ModelResponse(
                            parts=[ToolCallPart("python", {"code": f"goto_url({(sim_url + '/step1')!r}); wait(0.6)"})]
                        )
                    return ModelResponse(parts=[ToolCallPart("finish", {"success": True, "result": "ok"})])

                with patch.dict(
                    os.environ,
                    {"SAATHI_ENGINE": "browser_use", "SAATHI_SANDBOXED": "1"},
                    clear=False,
                ):
                    orch = TaskOrchestrator(ReferenceVault(), WorkerRouter([]), PolicyEngine())

                def _factory(_orch, state):
                    bu_browser = Browser(
                        cdp_url=f"http://127.0.0.1:{port}",
                        allowed_domains=["127.0.0.1"],
                        keep_alive=True,
                    )
                    agent = Agent(task=state.goal, llm=FunctionModel(fn), browser=bu_browser, judge=False)
                    return AgentBuildSpec(agent=agent, browser=bu_browser, page=pw_page)

                orch._engine = BrowserUseEngine(
                    orch,
                    agent_factory=_factory,
                    observer_interval_s=0.25,
                    verifier=AsyncMock(return_value=None),
                )
                state = await orch.start_task(TaskStartRequest(goal="Watch sim-portal", start_url=sim_url))
                with patch.dict(os.environ, {"SAATHI_SANDBOXED": "1"}, clear=False):
                    await orch._tasks[state.id].asyncio_task

                self.assertEqual(state.status, TaskStatus.COMPLETED)
                self.assertEqual(state.current_url, f"{sim_url}/step1")
                self.assertIn("Step 1", state.page_title)
                self.assertTrue(state.screenshot_b64)
            finally:
                await pw_browser.close()
                server.should_exit = True
                thread.join(timeout=3.0)
