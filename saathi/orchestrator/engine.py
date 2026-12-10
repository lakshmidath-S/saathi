"""Workflow orchestrator connecting Chat, Vault, Policy, Worker Router, and Playwright."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Any

import httpx
from fastapi import WebSocket
from playwright.async_api import Error as PlaywrightError, Page, async_playwright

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
    HandoffType,
    PageSignals,
    StepLog,
    TaskInput,
    TaskResult,
    TaskStartRequest,
    TaskState,
    TaskStatus,
    WorkerRole,
)
from saathi.policy import PolicyEngine
from saathi.browser.dom_extractor import capture_vision_controls, is_login_field, vision_candidates
from saathi.browser.live_view import LiveView
from saathi.portals import is_pan_status_goal, is_practice_portal, resolve_portal
from saathi.sim_portal.pan import run_pan_check
from saathi.vault.interface import VaultProvider
from saathi.workers.router import WorkerRouter


VisionCache = dict[tuple[tuple[int, bytes], ...], dict[int, str]]


@dataclass
class _RuntimeContext:
    state: TaskState
    live_view: LiveView = field(default_factory=LiveView)
    stop_event: asyncio.Event = field(default_factory=asyncio.Event)
    handoff_event: asyncio.Event = field(default_factory=asyncio.Event)
    handoff_reply: HandoffResponse | None = None
    handoff_url: str = ""
    receipt_completes_goal: bool = False
    outcome_kind: str = "other"
    instructions: list[str] = field(default_factory=list)
    instruction_version: int = 0
    reviewed_version: int = -1
    page: Page | None = None
    input_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    asyncio_task: asyncio.Task | None = None


class TaskOrchestrator:
    """Manages task execution, human handoffs, master stop, and live WebSocket updates."""

    def __init__(
        self,
        vault: VaultProvider,
        router: WorkerRouter,
        policy: PolicyEngine,
        base_server_url: str = "http://127.0.0.1:8000",
    ) -> None:
        self.vault = vault
        self.router = router
        self.policy = policy
        self.base_server_url = base_server_url.rstrip("/")
        self._tasks: dict[str, _RuntimeContext] = {}
        self._active_task_id: str | None = None
        self._sockets: dict[str, set[WebSocket]] = {}

    def get_task(self, task_id: str) -> TaskState:
        if task_id not in self._tasks:
            raise KeyError(f"Task '{task_id}' not found")
        return self._tasks[task_id].state

    def get_active_task(self) -> TaskState | None:
        if self._active_task_id and self._active_task_id in self._tasks:
            return self._tasks[self._active_task_id].state
        return None

    def get_live_view(self, task_id: str) -> LiveView:
        return self._tasks[task_id].live_view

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
        if ctx.state.status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.STOPPED):
            if ctx.state.result is None:
                status = ctx.state.status
                outcome = {TaskStatus.STOPPED: "stopped", TaskStatus.FAILED: "failed"}.get(status, "completed")
                message = ctx.state.messages[-1].text if ctx.state.messages else status.value
                ctx.state.result = TaskResult(outcome=outcome, status_text=message, reference=ctx.state.confirmation_reference)
            # Keep a final still for the transcript after the video connection ends.
            if ctx.state.screenshot_b64 is None:
                if ctx.page and not ctx.stop_event.is_set():
                    ctx.state.screenshot_b64 = await capture_screenshot_b64(ctx.page, timeout=1200)
                if ctx.state.screenshot_b64 is None and ctx.live_view.latest_frame:
                    ctx.state.screenshot_b64 = base64.b64encode(ctx.live_view.latest_frame).decode("ascii")
            if ctx.state.status == TaskStatus.COMPLETED:
                ctx.state.plan_step = len(ctx.state.plan)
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
            can_steer=req.mode == ExecutionMode.WORKERS and not (is_practice_portal(start_url) and is_pan_status_goal(req.goal)),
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
        text = text.strip()
        if not text:
            raise ValueError("Enter an instruction first.")
        async with ctx.input_lock:
            if ctx.state.status not in {TaskStatus.RUNNING, TaskStatus.AWAITING_HANDOFF}:
                raise ValueError("This task has ended. Start a new task to use this instruction.")
            self._append_message(ctx, "user", text)
            if ctx.state.can_steer:
                ctx.instructions.append(text)
                ctx.instruction_version += 1
                pending = ctx.state.pending_handoff
                if pending:
                    pending.resolved = pending.superseded = True
                    pending.target_box = None
                    ctx.handoff_event.set()
                self._append_message(ctx, "saathi", "Updating the plan from the current page. Review the revised finish line before I continue.")
            else:
                self._append_message(ctx, "saathi", "Note recorded for this guided workflow.")
        await self._broadcast(task_id)
        return ctx.state

    @staticmethod
    def _pending_handoff(ctx: _RuntimeContext, handoff_id: str) -> HandoffRequest:
        pending = ctx.state.pending_handoff
        if (ctx.stop_event.is_set() or ctx.state.status != TaskStatus.AWAITING_HANDOFF
                or not pending or pending.id != handoff_id or pending.resolved):
            raise ValueError("This handoff is no longer active.")
        return pending

    async def apply_manual_input(self, task_id: str, event: TaskInput) -> None:
        ctx = self._tasks.get(task_id)
        if not ctx:
            raise KeyError(f"Task '{task_id}' not found")
        async with ctx.input_lock:
            pending = self._pending_handoff(ctx, event.handoff_id)
            if pending.type in {HandoffType.PLAN_REVIEW, HandoffType.CLARIFICATION}:
                raise ValueError("Review the finish line before interacting with the portal.")
            page = ctx.page
            if not page or page.is_closed():
                raise ValueError("The task browser is closed.")
            try:
                if event.type == "click":
                    await page.mouse.click(event.x, event.y)
                elif event.type == "wheel":
                    await page.mouse.move(event.x, event.y)
                    await page.mouse.wheel(event.delta_x, event.delta_y)
                elif len(event.key) == 1 and (event.key == "+" or not event.key.isascii()):
                    await page.keyboard.insert_text(event.key)
                else:
                    await page.keyboard.press(event.key)
            except PlaywrightError:
                raise ValueError("The browser could not apply that input. Check Task view before trying again.") from None
            first_input = not pending.manual_input_received
            pending.manual_input_received = True
            pending.target_box = None
        if first_input:
            await self._broadcast(task_id)

    async def submit_handoff(self, task_id: str, reply: HandoffResponse) -> TaskState:
        ctx = self._tasks.get(task_id)
        if not ctx:
            raise KeyError(f"Task '{task_id}' not found")
        async with ctx.input_lock:
            pending = self._pending_handoff(ctx, reply.handoff_id)
            if pending.type == HandoffType.CLARIFICATION and reply.approved and not (reply.value or "").strip():
                raise ValueError("Answer the question before resuming.")
            if pending.type == HandoffType.PLAN_REVIEW and reply.value and not ctx.state.can_steer:
                raise ValueError("This guided workflow has a fixed finish line.")
            if reply.approved and ctx.page:
                if pending.type == HandoffType.LOGIN:
                    controls = await get_interactive_elements(ctx.page)
                    if any(is_login_field(e) for e in controls):
                        raise ValueError("Complete the password step in Task view before resuming.")
                elif pending.type in {HandoffType.OTP, HandoffType.MISSING_INFO} and not (reply.value or "").strip():
                    if not pending.manual_input_received:
                        raise ValueError("Enter the requested value or complete the field in Task view.")
                    if ctx.page.url == ctx.handoff_url:
                        controls = await get_interactive_elements(ctx.page)
                        if pending.type == HandoffType.MISSING_INFO:
                            index = (pending.proposed_action or {}).get("index")
                            original = next((e for e in ctx.state.dom_elements if e.index == index), None)
                            if original and any(
                                (e.tag, e.id, e.name, e.label) == (original.tag, original.id, original.name, original.label)
                                and not e.value for e in controls
                            ):
                                raise ValueError("Complete the requested field in Task view before resuming.")
                        elif pending.field_key != "practice_otp":
                            if any(self._find_otp_input([e]) and not e.value for e in controls):
                                raise ValueError("Complete the OTP field in Task view before resuming.")
            self._pending_handoff(ctx, reply.handoff_id)
            ctx.handoff_reply = reply
            pending.resolved = True
            pending.approved = reply.approved
            pending.user_value = "***" if reply.value else None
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

    async def _target_box(self, ctx: _RuntimeContext, handoff: HandoffRequest):
        if not ctx.page or ctx.page.url != ctx.handoff_url or handoff.manual_input_received:
            return None
        controls = ctx.state.dom_elements
        index = (handoff.proposed_action or {}).get("index")
        control = next((e for e in controls if e.index == index), None)
        if not control and handoff.type == HandoffType.OTP and handoff.field_key != "practice_otp":
            control = self._find_otp_input(controls)
        if not control and handoff.type == HandoffType.LOGIN:
            control = next((e for e in controls if is_login_field(e)), None)
        if control and control.frame_index < len(ctx.page.frames):
            target = ctx.page.frames[control.frame_index].locator(f'[data-agent-index="{control.index}"]')
        elif handoff.type == HandoffType.CAPTCHA:
            target = ctx.page.locator('iframe[title*="captcha" i]:visible,iframe[src*="turnstile" i]:visible').first
        else:
            return None
        try:
            return await target.bounding_box(timeout=200)
        except PlaywrightError:
            return None

    async def _wait_for_handoff(self, ctx: _RuntimeContext, handoff: HandoffRequest) -> HandoffResponse | None:
        ctx.handoff_url = ctx.page.url if ctx.page else ""
        version = ctx.instruction_version
        handoff.target_box = await self._target_box(ctx, handoff)
        if version != ctx.instruction_version:
            return None
        ctx.state.status = TaskStatus.AWAITING_HANDOFF
        ctx.state.active_worker = None
        ctx.state.pending_handoff = handoff
        ctx.handoff_reply = None
        ctx.handoff_event.clear()
        self._append_message(ctx, "saathi", handoff.description, handoff=handoff)
        await self._broadcast(ctx.state.id)

        # Pixels have a separate stream. Only navigation changes the URL bar.
        while not ctx.handoff_event.is_set():
            try:
                await asyncio.wait_for(ctx.handoff_event.wait(), timeout=1)
            except asyncio.TimeoutError:
                if ctx.page and ctx.page.is_closed():
                    raise RuntimeError("The task browser closed during the handoff.")
                box = await self._target_box(ctx, handoff)
                if ctx.handoff_event.is_set():
                    continue
                if ctx.page and (ctx.page.url != ctx.state.current_url or box != handoff.target_box):
                    handoff.target_box = box
                    ctx.state.current_url = ctx.page.url
                    with contextlib.suppress(PlaywrightError):
                        ctx.state.page_title = await ctx.page.title()
                    await self._broadcast(ctx.state.id)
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
        if signals.confirmation_text and signals.confirmation_reference:
            ctx.state.confirmation_reference = signals.confirmation_reference
        return elements, signals

    async def _finish_on_receipt(self, ctx: _RuntimeContext, signals: PageSignals) -> bool:
        if not ctx.receipt_completes_goal:
            return False
        result = signals.confirmation_text
        if signals.confirmation_reference and result:
            result = f"Verified submission on portal. Reference Number: {signals.confirmation_reference}"
        if not result:
            return False
        ctx.state.status = TaskStatus.COMPLETED
        ctx.state.result = TaskResult(outcome="submitted", status_text=signals.confirmation_text or result,
                                      reference=signals.confirmation_reference)
        ctx.state.active_worker = None
        self._append_message(ctx, "saathi", result)
        await self._broadcast(ctx.state.id)
        return True

    @staticmethod
    def _worker_page_text(elements: list[DOMElement], signals: PageSignals) -> str:
        text = f"{format_elements_for_llm(elements)}\nPage heading/status cues: {signals.result_context or '(none)'}"
        if signals.confirmation_text:
            text += "\nThe portal displays a submission confirmation."
        return text

    async def _visual_labels(
        self, ctx: _RuntimeContext, page: Page, elements: list[DOMElement],
        candidates: list[DOMElement], vision_cache: VisionCache,
    ) -> list[DOMElement]:
        if not candidates or not any(w.enabled and w.role == WorkerRole.VISION for w in self.router.list_workers()):
            return elements
        images = await capture_vision_controls(page, candidates)
        if not images:
            return elements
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
        if not labels:
            return elements
        controls = [e.model_copy(update={"label": labels[e.index]}) if e.index in labels else e for e in elements]
        ctx.state.dom_elements = controls
        return controls

    async def _create_plan(
        self, ctx: _RuntimeContext, page: Page, elements: list[DOMElement],
        signals: PageSignals, vision_cache: VisionCache,
    ) -> None:
        version = ctx.instruction_version
        if ctx.state.mode == ExecutionMode.UI_DEMO:
            goal = ctx.state.goal.lower()
            stop_before_submit = re.search(r"(?:do not|don't|never) submit|without submitting|before submi", goal)
            draft = bool(stop_before_submit or (re.search(r"\b(prepare|draft)\b", goal) and not re.search(r"\bsubmit\b", goal)))
            ctx.outcome_kind = "draft" if draft else "submission"
            ctx.receipt_completes_goal = not draft
            ctx.state.finish_line = ("The filled application reaches the review page before submission."
                                     if draft else "The portal confirms submission of the application.")
            ctx.state.plan = [ctx.state.finish_line]
            return
        candidates = vision_candidates(elements)
        labeled = sum(bool(e.label.strip()) for e in elements if not e.disabled)
        if candidates and len(candidates) >= labeled:
            elements = await self._visual_labels(ctx, page, elements, candidates, vision_cache)
        ctx.state.active_worker = WorkerRole.REASONING
        await self._broadcast(ctx.state.id)
        plan = await self.router.plan_task(ctx.state.goal, self._worker_page_text(elements, signals),
                                           instructions=list(ctx.instructions), previous_finish_line=ctx.state.finish_line)
        if ctx.instruction_version != version:
            return
        previous_line = ctx.state.finish_line
        previous_steps = ctx.state.plan
        ctx.state.plan = plan.milestones
        ctx.state.plan_step = 0
        ctx.state.finish_line = plan.finish_line
        ctx.outcome_kind = plan.outcome_kind
        if previous_line and previous_line != plan.finish_line:
            self._append_message(ctx, "saathi", f"Previous finish line\n{previous_line}\n\nUpdated finish line\n{plan.finish_line}")
        if previous_line and previous_steps != plan.milestones:
            self._append_message(ctx, "saathi", "Updated remaining steps\n" + "\n".join(
                f"{i}. {step}" for i, step in enumerate(plan.milestones, 1)
            ))
        ctx.receipt_completes_goal = plan.receipt_completes_goal
        ctx.state.active_worker = None
        await self._broadcast(ctx.state.id)

    async def _review_plan(self, ctx: _RuntimeContext) -> bool:
        version = ctx.instruction_version
        reply = await self._wait_for_handoff(ctx, HandoffRequest(
            id=uuid.uuid4().hex[:8], type=HandoffType.PLAN_REVIEW, title="Review the finish line",
            description=f"Proposed finish line\n{ctx.state.finish_line}",
        ))
        if version != ctx.instruction_version or not reply:
            return False
        if not reply.approved:
            ctx.state.status = TaskStatus.STOPPED
            self._append_message(ctx, "saathi", "Stopped at your request before continuing with this plan.")
            await self._broadcast(ctx.state.id)
            return False
        correction = (reply.value or "").strip()
        if correction and correction != ctx.state.finish_line:
            ctx.instructions.append(f"Use this corrected finish line: {correction}")
            ctx.instruction_version += 1
            self._append_message(ctx, "user", correction)
            return False
        ctx.reviewed_version = version
        return True

    async def _plan(
        self,
        ctx: _RuntimeContext,
        page: Page,
        elements: list[DOMElement],
        signals: PageSignals,
        history: list[str],
        vision_cache: VisionCache,
    ) -> tuple[WorkerRole, dict[str, Any], list[DOMElement]]:
        profile_keys, doc_keys = self.vault.get_llm_context()

        async def decide(controls: list[DOMElement]):
            ctx.state.active_worker = WorkerRole.REASONING
            await self._broadcast(ctx.state.id)
            return await self.router.decide_next_action(
                goal=ctx.state.goal,
                state_text=self._worker_page_text(controls, signals),
                elements=controls, history=history, profile_keys=profile_keys,
                doc_keys=doc_keys, mode=ctx.state.mode,
                plan=ctx.state.plan, plan_step=ctx.state.plan_step,
                finish_line=ctx.state.finish_line, instructions=list(ctx.instructions),
            )

        role, action = await decide(elements)
        candidates = vision_candidates(elements)
        ids = {el.index for el in candidates}
        target_index = action.get("index")
        stuck = action.get("tool") == "finish" and action.get("success") is False
        if ctx.state.mode == ExecutionMode.WORKERS and candidates and (target_index in ids or stuck or action.get("tool") == "ask_user"):
            candidates.sort(key=lambda e: e.index != target_index)
            enriched = await self._visual_labels(ctx, page, elements, candidates, vision_cache)
            if enriched is not elements:
                elements = enriched
                role, action = await decide(elements)
        if (ctx.state.mode == ExecutionMode.WORKERS and action.get("tool") != "ask_user" and action.get("index") in ids
                and not any(e.index == action["index"] and e.label for e in elements)):
            raise ValueError("Cannot identify the selected portal control.")
        ctx.state.active_worker = None
        return role, action, elements

    async def _run_loop(self, ctx: _RuntimeContext) -> None:
        history: list[str] = []
        approved_sensitive: set[str] = set()
        resolved_otp_urls: set[str] = set()
        resolved_captcha_urls: set[str] = set()
        attempts = set()
        vision_cache = {}
        milestone_turns = 0
        milestone_allowance = 0

        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                try:
                    page = await browser.new_page(viewport={"width": 1200, "height": 820})
                    ctx.page = page
                    await ctx.live_view.attach(page)
                    await page.goto(ctx.state.start_url, wait_until="domcontentloaded", timeout=15000)

                    if is_practice_portal(ctx.state.start_url) and is_pan_status_goal(ctx.state.goal):
                        ctx.state.plan = ["Fill the practice PAN record", "Verify the practice code and read the PAN status"]
                        ctx.state.finish_line = "The simulator displays the PAN status for its practice record."
                        if not await self._review_plan(ctx):
                            return
                        async def show_step(message: str) -> None:
                            ctx.state.current_step += 1
                            ctx.state.plan_step = 1
                            self._append_message(ctx, "saathi", message)
                            await self._refresh_page_snapshot(ctx, page)
                            await self._broadcast(ctx.state.id)

                        status, result = await run_pan_check(page, show_step, lambda handoff: self._wait_for_handoff(ctx, handoff))
                        ctx.state.status = status
                        if status == TaskStatus.COMPLETED:
                            ctx.state.result = TaskResult(outcome="status_checked", status_text=result)
                        await show_step(result)
                        return

                    if is_practice_portal(ctx.state.start_url) and ctx.state.mode == ExecutionMode.UI_DEMO:
                        raise ValueError("Guided practice supports Verify PAN Status. Open the portal to use another service, or choose worker mode.")

                    while not ctx.stop_event.is_set():
                        version = ctx.instruction_version
                        elements, signals = await self._refresh_page_snapshot(ctx, page)
                        if version != ctx.instruction_version:
                            continue
                        if ctx.reviewed_version != version:
                            try:
                                await self._create_plan(ctx, page, elements, signals, vision_cache)
                            except (ValueError, RuntimeError, httpx.HTTPError):
                                if version != ctx.instruction_version:
                                    continue
                                raise
                            if version == ctx.instruction_version:
                                await self._review_plan(ctx)
                                if ctx.state.status == TaskStatus.STOPPED:
                                    return
                            milestone_turns = milestone_allowance = 0
                            approved_sensitive.clear()
                            continue
                        if ctx.outcome_kind == "draft" and signals.application_review:
                            ctx.state.status = TaskStatus.COMPLETED
                            ctx.state.result = TaskResult(outcome="draft_prepared",
                                status_text="The application reached the portal's review page before submission.",
                                next_action="Check the final Task view. Start a separate submission task if you want to file.")
                            self._append_message(ctx, "saathi", ctx.state.result.status_text)
                            await self._broadcast(ctx.state.id)
                            return
                        if await self._finish_on_receipt(ctx, signals):
                            return

                        # 2. Deterministic OTP / CAPTCHA interruption check
                        interruption = self.policy.check_page_interruptions(
                            signals, resolved_otp_urls, resolved_captcha_urls
                        )
                        if interruption:
                            reply = await self._wait_for_handoff(ctx, interruption)
                            if version != ctx.instruction_version:
                                continue
                            if reply is None or ctx.stop_event.is_set():
                                break
                            if not reply.approved:
                                ctx.state.status = TaskStatus.STOPPED
                                self._append_message(ctx, "user", f"Declined: {interruption.title}")
                                await self._broadcast(ctx.state.id)
                                return
                            if interruption.type == HandoffType.OTP:
                                # Manual input may have submitted the OTP or navigated away.
                                if not (reply.value or "").strip() or page.url != signals.url:
                                    history.append("User completed the OTP handoff in Task view.")
                                    continue
                                elements = await get_interactive_elements(page)
                                if version != ctx.instruction_version:
                                    continue
                                otp_input = self._find_otp_input(elements)
                                if otp_input is not None:
                                    async with ctx.input_lock:
                                        if version != ctx.instruction_version:
                                            continue
                                        await execute_action(page, {"tool": "type_text", "index": otp_input.index,
                                                                     "text": reply.value.strip()}, elements, self.vault)
                                    resolved_otp_urls.add(signals.url)
                                    history.append("OTP entered via user handoff -> ok")
                                    self._append_message(ctx, "user", "Provided OTP code and resumed workflow.")
                                elif not interruption.manual_input_received:
                                    raise ValueError("Could not identify the OTP field on this page.")
                                continue
                            if interruption.type == HandoffType.LOGIN:
                                history.append("User completed the password step in Task view.")
                                continue
                            if interruption.type == HandoffType.CAPTCHA:
                                resolved_captcha_urls.add(signals.url)
                                history.append("CAPTCHA handled by user -> ok")
                                self._append_message(ctx, "user", "Confirmed CAPTCHA resolved.")
                                continue

                        # Bound a stalled milestone even if a changing page defeats
                        # exact cycle detection. Larger forms can take more actions.
                        milestone_allowance = max(milestone_allowance, 6 + 2 * sum(not e.disabled for e in elements))
                        if milestone_turns > milestone_allowance:
                            raise RuntimeError("The worker could not verify the current milestone after repeated attempts.")
                        milestone_turns += 1
                        ctx.state.current_step += 1
                        step = ctx.state.current_step
                        observed_elements = elements
                        try:
                            worker_role, action, elements = await self._plan(
                                ctx, page, elements, signals, history, vision_cache
                            )
                        except (ValueError, RuntimeError, httpx.HTTPError):
                            if version != ctx.instruction_version:
                                continue
                            raise

                        if ctx.stop_event.is_set():
                            break
                        if version != ctx.instruction_version:
                            continue

                        # A worker may take several seconds. Re-observe before applying
                        # its proposal to a page that may already have advanced.
                        live_elements = await get_interactive_elements(page)
                        live = await inspect_page_signals(page, live_elements, ctx.state.goal)
                        if version != ctx.instruction_version:
                            continue
                        if live != signals or live_elements != observed_elements:
                            history.append("The portal changed while planning. Read the new page.")
                            continue

                        if action.get("tool") == "finish":
                            success = action.get("success")
                            if not isinstance(success, bool):
                                raise ValueError("The worker returned an invalid finish status.")
                            msg = str(action.get("result") or "Workflow ended.")
                            if success and ctx.outcome_kind == "submission" and not signals.confirmation_text:
                                success, msg = False, "The portal has not shown a submission receipt or acknowledgment."
                            if success and ctx.outcome_kind == "draft" and not signals.application_review:
                                success, msg = False, "The portal has not shown an identifiable application review page."
                            if success:
                                outcome = "status_checked" if ctx.outcome_kind == "lookup" else "completed"
                                if ctx.outcome_kind == "lookup" and signals.status_text:
                                    msg = signals.status_text
                                if ctx.outcome_kind == "submission":
                                    outcome = "submitted"
                                if signals.approval_text:
                                    outcome, msg = "approved", signals.approval_text
                                ctx.state.result = TaskResult(outcome=outcome, status_text=msg, reference=signals.confirmation_reference)
                            ctx.state.status = TaskStatus.COMPLETED if success else TaskStatus.FAILED
                            self._append_message(ctx, "saathi", msg, worker_role=worker_role)
                            await self._broadcast(ctx.state.id)
                            return

                        if action.get("tool") == "complete_step":
                            if ctx.state.plan_step >= len(ctx.state.plan) - 1:
                                raise ValueError("The final milestone requires a verified task result.")
                            result = str(action["result"])
                            history.append(f"Milestone {ctx.state.plan_step + 1} reached: {result}")
                            self._append_message(ctx, "saathi", result, worker_role=worker_role)
                            ctx.state.plan_step += 1
                            milestone_turns = milestone_allowance = 0
                            await self._broadcast(ctx.state.id)
                            continue

                        if milestone_turns > milestone_allowance:
                            raise RuntimeError("The worker could not verify the current milestone after repeated attempts.")

                        # A second attempt at the same action in the same observed
                        # state can resubmit a form or cycle back through a workflow.
                        fingerprint = hashlib.sha256(json.dumps([
                            signals.model_dump(exclude=set() if action.get("tool") == "scroll" else {"scroll_y"}),
                            [e.model_dump() for e in observed_elements], action,
                        ], sort_keys=True).encode()).digest()
                        if fingerprint in attempts:
                            raise RuntimeError("The worker repeated an action on an unchanged page. Stopped to avoid repeating it.")
                        if action.get("tool") == "ask_user":
                            question = action["question"]
                            target = next((e for e in elements if e.index == action.get("index")), None)
                            clarification = HandoffRequest(id=uuid.uuid4().hex[:8], type=HandoffType.CLARIFICATION,
                                title="Which option should I use?", description=question, proposed_action=action,
                                target_label=target.label if target else None)
                            reply = await self._wait_for_handoff(ctx, clarification)
                            if version != ctx.instruction_version:
                                continue
                            if not reply or ctx.stop_event.is_set():
                                break
                            if not reply.approved:
                                ctx.state.status = TaskStatus.STOPPED
                                self._append_message(ctx, "user", "Stopped at the clarification request.")
                                await self._broadcast(ctx.state.id)
                                return
                            answer = (reply.value or "").strip()
                            ctx.instructions.append(f"Answer to '{question}': {answer}")
                            self._append_message(ctx, "user", answer)
                            attempts.add(fingerprint)
                            continue

                        # 4. Deterministic Policy Evaluation
                        decision = self.policy.evaluate_action(action, elements, self.vault, approved_sensitive)
                        if not decision.allowed and decision.handoff:
                            handoff = decision.handoff
                            if ctx.outcome_kind in {"draft", "lookup"} and handoff.type == HandoffType.FINAL_SUBMIT:
                                raise ValueError("Final submission is outside the confirmed finish line.")
                            reply = await self._wait_for_handoff(ctx, handoff)
                            if version != ctx.instruction_version:
                                continue
                            if reply is None or ctx.stop_event.is_set():
                                break

                            if not reply.approved:
                                ctx.state.status = TaskStatus.STOPPED
                                self._append_message(ctx, "user", f"Declined: {handoff.title}")
                                await self._broadcast(ctx.state.id)
                                return

                            current_elements = await get_interactive_elements(page)
                            current = await inspect_page_signals(page, current_elements, ctx.state.goal)
                            if version != ctx.instruction_version:
                                continue
                            if (current.model_dump(exclude={"scroll_y"}) != signals.model_dump(exclude={"scroll_y"})
                                    or current_elements != observed_elements):
                                history.append("The page changed during approval. Recheck the target.")
                                continue

                            if handoff.type == HandoffType.MISSING_INFO and handoff.field_key:
                                val = (reply.value or "").strip()
                                if not val:
                                    history.append(f"Missing info for {handoff.field_key} left blank")
                                    continue
                                if reply.save_to_vault:
                                    self.vault.set_field(handoff.field_key, val)
                                    action = handoff.proposed_action or action
                                else:
                                    action = {"tool": "type_text", "index": action["index"], "text": val}
                                self._append_message(ctx, "user", f"Provided '{handoff.field_key}' via handoff.")
                            else:
                                if handoff.type == HandoffType.SENSITIVE_FIELD and handoff.field_key:
                                    approved_sensitive.add(handoff.field_key)
                                action = handoff.proposed_action or action
                                self._append_message(ctx, "user", f"Approved: {handoff.title}")

                        # 5. Execute locally in Playwright
                        logged_action = {k: v for k, v in action.items() if k != "text"}
                        try:
                            async with ctx.input_lock:
                                if version != ctx.instruction_version:
                                    continue
                                attempts.add(fingerprint)
                                outcome = await execute_action(page, action, elements, self.vault)
                            history.append(f"{logged_action} -> {outcome}")
                            ctx.state.step_logs.append(
                                StepLog(step=step, worker_role=worker_role, action=logged_action, outcome=outcome)
                            )
                            self._append_message(ctx, "saathi", f"Step {step}: {outcome}", worker_role=worker_role)
                        except Exception as exc:
                            err_msg = f"error: {exc}"
                            history.append(f"{logged_action} -> browser action failed")
                            ctx.state.step_logs.append(
                                StepLog(step=step, worker_role=worker_role, action=logged_action, outcome=err_msg)
                            )
                            self._append_message(ctx, "system", f"Step {step} action error: {exc}")

                        if ctx.state.mode == ExecutionMode.UI_DEMO:
                            await asyncio.sleep(0.35)

                finally:
                    ctx.page = None
                    with contextlib.suppress(Exception):
                        await browser.close()

        except asyncio.CancelledError:
            if ctx.state.status != TaskStatus.STOPPED:
                ctx.state.status = TaskStatus.STOPPED
                await self._broadcast(ctx.state.id)
            raise
        except Exception as exc:
            ctx.state.status = TaskStatus.FAILED
            ctx.state.error = str(exc)
            ctx.state.active_worker = None
            ctx.state.pending_handoff = None
            self._append_message(ctx, "system", f"Orchestrator error: {exc}")
            await self._broadcast(ctx.state.id)
        finally:
            await ctx.live_view.close()

    @staticmethod
    def _find_otp_input(elements: list[DOMElement]) -> DOMElement | None:
        for el in elements:
            hint = f"{el.label} {el.name or ''} {el.id or ''} {el.placeholder or ''}".lower()
            if el.tag == "input" and "otp" in hint:
                return el
        return None
