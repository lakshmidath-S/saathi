"""BrowserUseEngine skeleton running browser_use.Agent behind TaskEngine (D-001, B-02, B-05, B-06)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
from typing import Any, Callable

# B-12 / D-010: must be set before any browser_use import.
os.environ["ANONYMIZED_TELEMETRY"] = "false"

from saathi.models import StepLog, TaskStatus, WorkerRole  # noqa: E402
from saathi.orchestrator.engines.base import RuntimeContext  # noqa: E402
from saathi.orchestrator.engines.factory import AgentBuildSpec, build_agent_bundle  # noqa: E402
from saathi.orchestrator.engines.observer import ReadOnlyObserver  # noqa: E402

_STEP_LOG_RE = re.compile(r"^step\s+(\d+)\s*:\s*(.*)$", re.IGNORECASE)


class _BrowserUseStepLogHandler(logging.Handler):
    """Stream browser_use 'step N: ...' INFO logs into TaskState (B-05, D-004)."""

    def __init__(
        self,
        orchestrator: Any,
        ctx: RuntimeContext,
        loop: asyncio.AbstractEventLoop,
        pending_broadcasts: set[asyncio.Task[Any]],
    ) -> None:
        super().__init__(level=logging.INFO)
        self._orch = orchestrator
        self._ctx = ctx
        self._loop = loop
        self._pending = pending_broadcasts

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = record.getMessage().strip()
        except Exception:
            return
        match = _STEP_LOG_RE.match(msg)
        if not match:
            return

        step_num = int(match.group(1))
        summary = match.group(2).strip() or msg
        self._ctx.state.current_step = max(self._ctx.state.current_step, step_num)
        self._ctx.state.step_logs.append(
            StepLog(
                step=step_num,
                worker_role=WorkerRole.REASONING,
                action={"tool": "python", "summary": summary},
                outcome=summary,
            )
        )
        self._ctx.state.messages = list(self._ctx.state.messages)
        self._orch._append_message(
            self._ctx,
            "saathi",
            f"Step {step_num}: {summary}",
            worker_role=WorkerRole.REASONING,
        )
        self._schedule_broadcast()

    def _schedule_broadcast(self) -> None:
        if self._loop.is_closed():
            return

        def _spawn() -> None:
            task = asyncio.create_task(self._orch._broadcast(self._ctx.state.id))
            self._pending.add(task)
            task.add_done_callback(self._pending.discard)

        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self._loop:
            _spawn()
        else:
            self._loop.call_soon_threadsafe(_spawn)


async def _stop_browser(browser: Any) -> None:
    if browser is None:
        return
    if hasattr(browser, "stop"):
        with contextlib.suppress(Exception):
            await browser.stop()
    elif hasattr(browser, "close"):
        with contextlib.suppress(Exception):
            await browser.close()


class BrowserUseEngine:
    """Executes tasks using browser-use Agent wrapped by Saathi's state/cancel lifecycle."""

    def __init__(
        self,
        orchestrator: Any,
        *,
        agent_factory: Callable[..., AgentBuildSpec] | None = None,
        timeout_s: float = 1700.0,
        observer_interval_s: float = 0.75,
    ) -> None:
        self._orch = orchestrator
        self._agent_factory = agent_factory or build_agent_bundle
        self._timeout_s = timeout_s
        self._observer_interval_s = observer_interval_s

    async def run(self, ctx: RuntimeContext) -> None:
        os.environ["ANONYMIZED_TELEMETRY"] = "false"
        loop = asyncio.get_running_loop()
        pending_broadcasts: set[asyncio.Task[Any]] = set()
        log_handler = _BrowserUseStepLogHandler(self._orch, ctx, loop, pending_broadcasts)
        bu_logger = logging.getLogger("browser_use")
        bu_logger.addHandler(log_handler)

        bundle: AgentBuildSpec | None = None
        observer: ReadOnlyObserver | None = None
        run_task: asyncio.Task[Any] | None = None
        try:
            ctx.state.active_worker = WorkerRole.REASONING
            await self._orch._broadcast(ctx.state.id)

            if self._agent_factory is build_agent_bundle:
                bundle = build_agent_bundle(self._orch, ctx.state, ctx=ctx)
            else:
                bundle = self._agent_factory(self._orch, ctx.state)
            if bundle.page is not None:
                observer = ReadOnlyObserver(
                    self._orch, ctx, bundle.page, interval_s=self._observer_interval_s
                )
                await observer.sample_once()
                observer.start()

            # B-02: pass only documented (max_steps, timeout) kwargs to Agent.run.
            run_task = asyncio.create_task(
                bundle.agent.run(max_steps=ctx.state.max_steps, timeout=self._timeout_s)
            )
            result = await run_task

            if observer is not None:
                await observer.stop()
                await observer.sample_once()

            if pending_broadcasts:
                await asyncio.gather(*list(pending_broadcasts), return_exceptions=True)

            if ctx.stop_event.is_set() or ctx.state.status == TaskStatus.STOPPED:
                return

            self._apply_placeholder_verdict(ctx, result)
            await self._orch._broadcast(ctx.state.id)
        except asyncio.CancelledError:
            if run_task is not None and not run_task.done():
                run_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await run_task
            ctx.state.active_worker = None
            if ctx.state.status != TaskStatus.STOPPED:
                ctx.state.status = TaskStatus.STOPPED
                self._orch._append_message(ctx, "system", "Task stopped.")
                await self._orch._broadcast(ctx.state.id)
            raise
        except Exception as exc:
            ctx.state.status = TaskStatus.FAILED
            ctx.state.error = str(exc)
            ctx.state.active_worker = None
            self._orch._append_message(ctx, "system", f"Orchestrator error: {exc}")
            await self._orch._broadcast(ctx.state.id)
        finally:
            if observer is not None:
                await observer.stop()
            bu_logger.removeHandler(log_handler)
            for t in list(pending_broadcasts):
                if not t.done():
                    t.cancel()
            if pending_broadcasts:
                await asyncio.gather(*list(pending_broadcasts), return_exceptions=True)
            if bundle is not None:
                await _stop_browser(bundle.browser)
                if bundle.cleanup is not None:
                    with contextlib.suppress(Exception):
                        maybe_coro = bundle.cleanup()
                        if asyncio.iscoroutine(maybe_coro):
                            await maybe_coro

    def _apply_placeholder_verdict(self, ctx: RuntimeContext, result: Any) -> None:
        """Temporary T2.2 mapping until T3.2 CompletionReferee (B-03)."""
        ctx.state.active_worker = None
        if result is None:
            ctx.state.status = TaskStatus.FAILED
            ctx.state.error = "Agent returned no result."
            self._orch._append_message(ctx, "system", ctx.state.error)
            return

        status_str = getattr(result, "status", None)
        is_done = bool(result.is_done())
        is_successful = result.is_successful()
        errors = list(result.errors()) if hasattr(result, "errors") else []
        final_text = result.final_result() if hasattr(result, "final_result") else None
        if hasattr(result, "number_of_steps"):
            ctx.state.current_step = max(ctx.state.current_step, int(result.number_of_steps()))
        elif isinstance(getattr(result, "steps", None), int):
            ctx.state.current_step = max(ctx.state.current_step, result.steps)

        timed_out = status_str == "timeout"
        failed_status = status_str in ("timeout", "error", "failed")
        if timed_out or failed_status or not is_done or is_successful is False or (is_successful is None and errors):
            ctx.state.status = TaskStatus.FAILED
            if timed_out:
                err_msg = "Agent timed out before completing the task."
            elif errors:
                err_msg = str(errors[-1])
            elif final_text:
                err_msg = str(final_text)
            else:
                err_msg = "Agent did not complete the task successfully."
            ctx.state.error = err_msg
            self._orch._append_message(ctx, "saathi", err_msg, worker_role=WorkerRole.REASONING)
            return

        ctx.state.status = TaskStatus.COMPLETED
        self._orch._append_message(
            ctx,
            "saathi",
            str(final_text or "Workflow completed."),
            worker_role=WorkerRole.REASONING,
        )
