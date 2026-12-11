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
from saathi.orchestrator.engines.completion import VerifierResult, evaluate_completion  # noqa: E402
from saathi.orchestrator.engines.factory import (  # noqa: E402
    AgentBuildSpec,
    build_agent_bundle,
    build_sandboxed_cdp_bundle,
)
from saathi.orchestrator.engines.observer import ReadOnlyObserver  # noqa: E402
from saathi.orchestrator.engines.safety import require_sandboxed  # noqa: E402
from saathi.orchestrator.engines.stuck import StuckDetector  # noqa: E402
from saathi.orchestrator.engines.verifiers import verify_task_outcome  # noqa: E402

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
        agent_factory: Callable[..., Any] | None = None,
        timeout_s: float = 1700.0,
        observer_interval_s: float = 0.75,
        verifier: Callable[..., Any] | None = None,
        stuck_detector: StuckDetector | None = None,
    ) -> None:
        self._orch = orchestrator
        self._agent_factory = agent_factory or build_sandboxed_cdp_bundle
        self._timeout_s = timeout_s
        self._observer_interval_s = observer_interval_s
        self._verifier = verifier or verify_task_outcome
        self._stuck_detector = stuck_detector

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
        detector = self._stuck_detector or StuckDetector(stall_seconds=120.0)
        stuck_hit = False
        try:
            require_sandboxed()
            ctx.state.active_worker = WorkerRole.REASONING
            await self._orch._broadcast(ctx.state.id)

            if self._agent_factory in (build_agent_bundle, build_sandboxed_cdp_bundle):
                built = self._agent_factory(self._orch, ctx.state, ctx=ctx)
            else:
                built = self._agent_factory(self._orch, ctx.state)
            bundle = await built if asyncio.iscoroutine(built) else built

            def _on_observer_tick(url: str, title: str, screenshot_b64: str | None) -> None:
                nonlocal stuck_hit
                sig = StuckDetector.fingerprint_state(url, title, screenshot_b64)
                paused = ctx.state.status == TaskStatus.AWAITING_HANDOFF
                if detector.observe(url=url, dom_fingerprint=sig, paused=paused):
                    stuck_hit = True
                    if run_task is not None and not run_task.done():
                        run_task.cancel()

            if bundle.page is not None:
                observer = ReadOnlyObserver(
                    self._orch,
                    ctx,
                    bundle.page,
                    interval_s=self._observer_interval_s,
                    on_tick=_on_observer_tick,
                )
                await observer.sample_once()
                observer.start()

            # B-02: pass only documented (max_steps, timeout) kwargs to Agent.run.
            run_task = asyncio.create_task(
                bundle.agent.run(max_steps=ctx.state.max_steps, timeout=self._timeout_s)
            )
            result: Any = None
            try:
                result = await run_task
            except asyncio.CancelledError:
                if not stuck_hit or ctx.stop_event.is_set():
                    raise

            if observer is not None:
                if not stuck_hit:
                    await observer.sample_once()
                await observer.stop()

            if pending_broadcasts:
                await asyncio.gather(*list(pending_broadcasts), return_exceptions=True)

            if ctx.stop_event.is_set() or ctx.state.status == TaskStatus.STOPPED:
                return

            verifier_result: VerifierResult | None = None
            if not stuck_hit and bundle.page is not None:
                verifier_result = await self._verifier(
                    bundle.page, ctx.state.goal, ctx.state.start_url
                )
                if verifier_result is not None:
                    ref = verifier_result.evidence.get("confirmation_reference")
                    if ref:
                        ctx.state.confirmation_reference = str(ref)

            self._apply_referee_verdict(
                ctx,
                result,
                verifier_result=verifier_result,
                stuck=stuck_hit,
            )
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

    def _apply_referee_verdict(
        self,
        ctx: RuntimeContext,
        result: Any,
        *,
        verifier_result: VerifierResult | None = None,
        stuck: bool = False,
        timed_out: bool = False,
    ) -> None:
        """Evaluate completion via D-008 CompletionReferee and record additive completion state."""
        ctx.state.active_worker = None
        if result is not None:
            if hasattr(result, "number_of_steps"):
                ctx.state.current_step = max(ctx.state.current_step, int(result.number_of_steps()))
            elif isinstance(getattr(result, "steps", None), int):
                ctx.state.current_step = max(ctx.state.current_step, result.steps)

        verdict = evaluate_completion(
            result,
            getattr(result, "judgement", None) if result is not None else None,
            verifier_result,
            stuck,
            timed_out,
        )
        ctx.state.completion = verdict
        ctx.state.status = verdict.verdict

        final_text = result.final_result() if (result is not None and hasattr(result, "final_result")) else None
        if verdict.verdict == TaskStatus.FAILED:
            ctx.state.error = verdict.reason or "Agent did not complete the task successfully."
            self._orch._append_message(ctx, "saathi", ctx.state.error, worker_role=WorkerRole.REASONING)
            return

        if verdict.verified:
            msg = f"{final_text} — {verdict.reason}" if final_text else verdict.reason
        else:
            prefix = str(final_text).strip() if final_text else "Workflow finished"
            msg = f"{prefix} [unverified: {verdict.reason}]"
        self._orch._append_message(ctx, "saathi", msg, worker_role=WorkerRole.REASONING)
