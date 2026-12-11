"""Workflow orchestrator connecting Chat, Vault, Policy, Worker Router, and Playwright."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import uuid
from typing import Any

import httpx
from fastapi import WebSocket
from playwright.async_api import Page, async_playwright

from saathi.browser import (
    capture_screenshot_b64,
    execute_action,
    format_elements_for_llm,
    get_interactive_elements,
    inspect_page_signals,
)
from saathi.models import (
    ChatMessage,
    DOMElement,
    ExecutionMode,
    HandoffRequest,
    HandoffResponse,
    PageSignals,
    TaskStartRequest,
    TaskState,
    TaskStatus,
    WorkerRole,
)
from saathi.orchestrator.engines import RuntimeContext, create_engine
from saathi.policy import PolicyEngine
from saathi.browser.dom_extractor import capture_vision_controls, vision_candidates
from saathi.portals import is_pan_status_goal, is_practice_portal, resolve_portal
from saathi.vault.interface import VaultProvider
from saathi.workers.router import WorkerRouter

_RuntimeContext = RuntimeContext


class TaskOrchestrator:
    """Manages task execution, human handoffs, master stop, and live WebSocket updates."""

    def __init__(
        self,
        vault: VaultProvider,
        router: WorkerRouter,
        policy: PolicyEngine,
        base_server_url: str = "http://127.0.0.1:8000",
        engine_name: str | None = None,
    ) -> None:
        self.vault = vault
        self.router = router
        self.policy = policy
        self.base_server_url = base_server_url.rstrip("/")
        self._tasks: dict[str, _RuntimeContext] = {}
        self._active_task_id: str | None = None
        self._sockets: dict[str, set[WebSocket]] = {}
        self.engine_name, self._engine = create_engine(self, engine_name=engine_name)

    def get_task(self, task_id: str) -> TaskState:
        if task_id not in self._tasks:
            raise KeyError(f"Task '{task_id}' not found")
        return self._tasks[task_id].state

    def get_active_task(self) -> TaskState | None:
        if self._active_task_id and self._active_task_id in self._tasks:
            return self._tasks[self._active_task_id].state
        return None

    async def register_socket(self, task_id: str, ws: WebSocket) -> None:
        await ws.accept()
        self._sockets.setdefault(task_id, set()).add(ws)
        if task_id in self._tasks:
            await ws.send_json(self._tasks[task_id].state.model_dump(mode="json"))

    def unregister_socket(self, task_id: str, ws: WebSocket) -> None:
        if task_id in self._sockets:
            self._sockets[task_id].discard(ws)

    async def _broadcast(self, task_id: str) -> None:
        ctx = self._tasks.get(task_id)
        if not ctx:
            return
        ctx.state.revision += 1
        payload = ctx.state.model_dump(mode="json")
        dead: list[WebSocket] = []
        for ws in list(self._sockets.get(task_id, set())):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._sockets.get(task_id, set()).discard(ws)

    def _append_message(
        self,
        ctx: _RuntimeContext,
        sender: str,
        text: str,
        worker_role: WorkerRole | None = None,
        handoff: HandoffRequest | None = None,
    ) -> None:
        ctx.state.messages.append(
            ChatMessage(
                id=str(uuid.uuid4())[:8],
                sender=sender,  # type: ignore[arg-type]
                text=text,
                worker_role=worker_role,
                handoff=handoff,
            )
        )

    async def start_task(self, req: TaskStartRequest) -> TaskState:
        start_url = resolve_portal(req.start_url, self.base_server_url)
        if self._active_task_id and self._active_task_id in self._tasks:
            prev = self._tasks[self._active_task_id]
            if prev.state.status in (TaskStatus.RUNNING, TaskStatus.AWAITING_HANDOFF):
                await self.stop_task(self._active_task_id, reason="Replaced by new task request.")

        task_id = str(uuid.uuid4())[:8]
        state = TaskState(
            id=task_id,
            goal=req.goal.strip(),
            start_url=start_url,
            mode=req.mode,
            status=TaskStatus.RUNNING,
            current_url=start_url,
        )
        ctx = _RuntimeContext(state=state)
        self._append_message(ctx, "user", req.goal.strip())
        self._append_message(
            ctx,
            "saathi",
            "Starting guided PAN verification using the simulator’s practice record."
            if is_practice_portal(start_url) and is_pan_status_goal(req.goal)
            else f"Starting workflow in {req.mode.value} mode at {start_url}.",
        )

        self._tasks[task_id] = ctx
        self._active_task_id = task_id
        ctx.asyncio_task = asyncio.create_task(self._run_loop(ctx))
        await self._broadcast(task_id)
        return state

    async def send_chat_followup(self, task_id: str, text: str) -> TaskState:
        ctx = self._tasks.get(task_id)
        if not ctx:
            raise KeyError(f"Task '{task_id}' not found")
        self._append_message(ctx, "user", text.strip())
        self._append_message(
            ctx,
            "saathi",
            "Note recorded. Use any active handoff card to supply missing fields/OTP, or start a new task when ready.",
        )
        await self._broadcast(task_id)
        return ctx.state

    async def submit_handoff(self, task_id: str, reply: HandoffResponse) -> TaskState:
        ctx = self._tasks.get(task_id)
        if not ctx:
            raise KeyError(f"Task '{task_id}' not found")
        if not ctx.state.pending_handoff or ctx.state.pending_handoff.id != reply.handoff_id or ctx.state.pending_handoff.resolved:
            raise ValueError("No matching pending handoff.")

        ctx.handoff_reply = reply
        ctx.state.pending_handoff.resolved = True
        ctx.state.pending_handoff.approved = reply.approved
        ctx.state.pending_handoff.user_value = "***" if reply.value else None
        ctx.handoff_event.set()
        await self._broadcast(task_id)
        return ctx.state

    async def stop_task(self, task_id: str, reason: str = "Master Stop triggered by user.") -> TaskState:
        ctx = self._tasks.get(task_id)
        if not ctx:
            raise KeyError(f"Task '{task_id}' not found")

        ctx.stop_event.set()
        ctx.handoff_event.set()
        if ctx.state.status in (TaskStatus.RUNNING, TaskStatus.AWAITING_HANDOFF, TaskStatus.IDLE):
            ctx.state.status = TaskStatus.STOPPED
            ctx.state.active_worker = None
            ctx.state.pending_handoff = None
            self._append_message(ctx, "system", reason)

        if ctx.state.status == TaskStatus.STOPPED and ctx.asyncio_task and not ctx.asyncio_task.done():
            ctx.asyncio_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await ctx.asyncio_task

        await self._broadcast(task_id)
        return ctx.state

    async def _wait_for_handoff(self, ctx: _RuntimeContext, handoff: HandoffRequest) -> HandoffResponse | None:
        ctx.state.status = TaskStatus.AWAITING_HANDOFF
        ctx.state.active_worker = None
        ctx.state.pending_handoff = handoff
        ctx.handoff_reply = None
        ctx.handoff_event.clear()
        self._append_message(ctx, "saathi", handoff.description, handoff=handoff)
        await self._broadcast(ctx.state.id)

        await ctx.handoff_event.wait()
        if ctx.stop_event.is_set():
            return None

        reply = ctx.handoff_reply
        ctx.state.pending_handoff = None
        ctx.state.status = TaskStatus.RUNNING
        await self._broadcast(ctx.state.id)
        return reply

    async def _refresh_page_snapshot(self, ctx: _RuntimeContext, page: Page) -> tuple[list[DOMElement], PageSignals]:
        elements = await get_interactive_elements(page)
        signals = await inspect_page_signals(page, elements, ctx.state.goal)
        ctx.state.dom_elements = elements
        ctx.state.current_url = signals.url
        ctx.state.page_title = signals.title
        ctx.state.screenshot_b64 = await capture_screenshot_b64(page)
        if signals.confirmation_reference:
            ctx.state.confirmation_reference = signals.confirmation_reference
        return elements, signals

    async def _finish_on_receipt(self, ctx: _RuntimeContext, signals: PageSignals) -> bool:
        result = signals.confirmation_text
        if signals.confirmation_reference:
            result = f"Verified submission on portal. Reference Number: {signals.confirmation_reference}"
        if not result:
            return False
        ctx.state.status = TaskStatus.COMPLETED
        ctx.state.active_worker = None
        self._append_message(ctx, "saathi", result)
        await self._broadcast(ctx.state.id)
        return True

    async def _plan(
        self,
        ctx: _RuntimeContext,
        page: Page,
        elements: list[DOMElement],
        signals: PageSignals,
        history: list[str],
        vision_cache: dict,
    ) -> tuple[WorkerRole, dict[str, Any], list[DOMElement]]:
        profile_keys, doc_keys = self.vault.get_llm_context()

        async def decide(controls: list[DOMElement]):
            ctx.state.active_worker = WorkerRole.REASONING
            await self._broadcast(ctx.state.id)
            return await self.router.decide_next_action(
                goal=ctx.state.goal,
                state_text=f"{format_elements_for_llm(controls)}\nPage heading/status cues: {signals.result_context or '(none)'}",
                elements=controls, history=history, profile_keys=profile_keys,
                doc_keys=doc_keys, mode=ctx.state.mode,
            )

        role, action = await decide(elements)
        candidates = vision_candidates(elements)
        ids = {el.index for el in candidates}
        target_index = action.get("index")
        stuck = action.get("tool") == "finish" and action.get("success") is False
        if (
            ctx.state.mode == ExecutionMode.WORKERS and candidates and (target_index in ids or stuck)
            and any(w.enabled and w.role == WorkerRole.VISION for w in self.router.list_workers())
        ):
            candidates.sort(key=lambda e: e.index != target_index)
            images = await capture_vision_controls(page, candidates)
            if images:
                key = tuple((i, hashlib.sha256(image.encode()).digest()) for i, image in images)
                if key not in vision_cache:
                    ctx.state.active_worker = WorkerRole.VISION
                    await self._broadcast(ctx.state.id)
                    try:
                        vision_cache[key] = await self.router.vision_fallback(images)
                    except (RuntimeError, ValueError, httpx.HTTPError):
                        vision_cache[key] = {}
                        self._append_message(ctx, "system", "Vision could not identify the control on this page.")
                labels = vision_cache[key]
                if labels:
                    elements = [e.model_copy(update={"label": labels[e.index]}) if e.index in labels else e for e in elements]
                    ctx.state.dom_elements = elements
                    role, action = await decide(elements)
        if (ctx.state.mode == ExecutionMode.WORKERS and action.get("index") in ids
                and not any(e.index == action["index"] and e.label for e in elements)):
            raise ValueError("Cannot identify the selected portal control.")
        ctx.state.active_worker = None
        return role, action, elements

    async def _run_loop(self, ctx: _RuntimeContext) -> None:
        await self._engine.run(ctx)

    @staticmethod
    def _find_otp_input(elements: list[DOMElement]) -> DOMElement | None:
        for el in elements:
            hint = f"{el.label} {el.name or ''} {el.id or ''} {el.placeholder or ''}".lower()
            if el.tag == "input" and "otp" in hint:
                return el
        return None
