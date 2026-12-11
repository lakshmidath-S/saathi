"""Workflow orchestrator connecting Chat, Vault, Policy, Worker Router, and Playwright."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import uuid
from dataclasses import dataclass, field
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
    HandoffType,
    PageSignals,
    StepLog,
    TaskStartRequest,
    TaskState,
    TaskStatus,
    WorkerRole,
)
from saathi.policy import PolicyEngine
from saathi.browser.dom_extractor import capture_vision_controls, vision_candidates
from saathi.portals import is_pan_status_goal, is_practice_portal, resolve_portal
from saathi.sim_portal.pan import run_pan_check
from saathi.vault.interface import VaultProvider
from saathi.workers.router import WorkerRouter


@dataclass
class _RuntimeContext:
    state: TaskState
    stop_event: asyncio.Event = field(default_factory=asyncio.Event)
    handoff_event: asyncio.Event = field(default_factory=asyncio.Event)
    handoff_reply: HandoffResponse | None = None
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

    async def shutdown(self) -> None:
        if self._active_task_id and self._active_task_id in self._tasks:
            prev = self._tasks[self._active_task_id]
            if prev.state.status in (TaskStatus.RUNNING, TaskStatus.AWAITING_HANDOFF):
                await self.stop_task(self._active_task_id, reason="Controller shutting down.")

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
        history: list[str] = []
        approved_sensitive: set[tuple[str, str, str]] = set()
        resolved_otp_urls: set[str] = set()
        resolved_captcha_urls: set[str] = set()
        attempts = set()
        vision_cache = {}

        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                try:
                    page = await browser.new_page(viewport={"width": 1200, "height": 820})
                    await page.goto(ctx.state.start_url, wait_until="domcontentloaded", timeout=15000)

                    if is_practice_portal(ctx.state.start_url) and is_pan_status_goal(ctx.state.goal):
                        async def show_step(message: str) -> None:
                            ctx.state.current_step += 1
                            self._append_message(ctx, "saathi", message)
                            await self._refresh_page_snapshot(ctx, page)
                            await self._broadcast(ctx.state.id)

                        status, result = await run_pan_check(page, show_step, lambda handoff: self._wait_for_handoff(ctx, handoff))
                        ctx.state.status = status
                        await show_step(result)
                        return

                    if is_practice_portal(ctx.state.start_url) and ctx.state.mode == ExecutionMode.UI_DEMO:
                        raise ValueError("Guided practice supports Verify PAN Status. Open the portal to use another service, or choose worker mode.")

                    while not ctx.stop_event.is_set():
                        elements, signals = await self._refresh_page_snapshot(ctx, page)
                        if await self._finish_on_receipt(ctx, signals):
                            return
                        if ctx.state.current_step >= ctx.state.max_steps:
                            break
                        ctx.state.current_step += 1
                        step = ctx.state.current_step

                        # 2. Deterministic OTP / CAPTCHA interruption check
                        interruption = self.policy.check_page_interruptions(
                            signals, resolved_otp_urls, resolved_captcha_urls
                        )
                        if interruption:
                            reply = await self._wait_for_handoff(ctx, interruption)
                            if reply is None or ctx.stop_event.is_set():
                                break
                            if not reply.approved:
                                ctx.state.status = TaskStatus.STOPPED
                                self._append_message(ctx, "user", f"Declined: {interruption.title}")
                                await self._broadcast(ctx.state.id)
                                return
                            if interruption.type == HandoffType.OTP:
                                if not (reply.value or "").strip():
                                    raise ValueError("An OTP is required to continue.")
                                otp_input = self._find_otp_input(elements)
                                if otp_input is not None:
                                    await execute_action(
                                        page,
                                        {"tool": "type_text", "index": otp_input.index, "text": reply.value.strip()},
                                        elements,
                                        self.vault,
                                    )
                                    resolved_otp_urls.add(signals.url)
                                    history.append("OTP entered via user handoff -> ok")
                                    self._append_message(ctx, "user", "Provided OTP code and resumed workflow.")
                                else:
                                    raise ValueError("Could not identify the OTP field on this page.")
                                continue
                            if interruption.type == HandoffType.CAPTCHA:
                                resolved_captcha_urls.add(signals.url)
                                history.append("CAPTCHA handled by user -> ok")
                                self._append_message(ctx, "user", "Confirmed CAPTCHA resolved.")
                                continue

                        observed_elements = elements
                        worker_role, action, elements = await self._plan(
                            ctx, page, elements, signals, history, vision_cache
                        )

                        if ctx.stop_event.is_set():
                            break

                        # A worker may take several seconds. Re-observe before applying
                        # its proposal to a page that may already have advanced.
                        live_elements = await get_interactive_elements(page)
                        live = await inspect_page_signals(page, live_elements, ctx.state.goal)
                        if live != signals or live_elements != observed_elements:
                            history.append("The portal changed while planning. Read the new page.")
                            continue

                        if action.get("tool") == "finish":
                            success = action.get("success")
                            if not isinstance(success, bool):
                                raise ValueError("The worker returned an invalid finish status.")
                            msg = str(action.get("result") or "Workflow ended.")
                            ctx.state.status = TaskStatus.COMPLETED if success else TaskStatus.FAILED
                            self._append_message(ctx, "saathi", msg, worker_role=worker_role)
                            await self._broadcast(ctx.state.id)
                            return

                        # A second attempt at the same action in the same observed
                        # state can resubmit a form or cycle back through a workflow.
                        fingerprint = hashlib.sha256(json.dumps([
                            signals.model_dump(exclude=set() if action.get("tool") == "scroll" else {"scroll_y"}),
                            [e.model_dump() for e in observed_elements], action,
                        ], sort_keys=True).encode()).digest()
                        if fingerprint in attempts:
                            raise RuntimeError("The worker repeated an action on an unchanged page. Stopped to avoid repeating it.")

                        # 4. Deterministic Policy Evaluation
                        decision = self.policy.evaluate_action(
                            action,
                            elements,
                            self.vault,
                            approved_sensitive,
                            current_url=signals.url,
                        )
                        if not decision.allowed and decision.handoff:
                            handoff = decision.handoff
                            reply = await self._wait_for_handoff(ctx, handoff)
                            if reply is None or ctx.stop_event.is_set():
                                break

                            if not reply.approved:
                                ctx.state.status = TaskStatus.STOPPED
                                self._append_message(ctx, "user", f"Declined: {handoff.title}")
                                await self._broadcast(ctx.state.id)
                                return

                            current_elements = await get_interactive_elements(page)
                            current = await inspect_page_signals(page, current_elements, ctx.state.goal)
                            if current != signals or current_elements != observed_elements:
                                history.append("The page changed during approval. Recheck the target.")
                                continue

                            if handoff.type == HandoffType.MISSING_DOCUMENT:
                                chosen_doc_id = (reply.doc_id or "").strip()
                                if not chosen_doc_id or not self.vault.has_document(chosen_doc_id):
                                    history.append("Selected document was unavailable or expired; choose a valid file.")
                                    self._append_message(
                                        ctx,
                                        "system",
                                        "That session document is unavailable or expired. Please select or upload a file.",
                                    )
                                    continue
                                if reply.save_role and handoff.doc_role and hasattr(self.vault, "set_document_role"):
                                    self.vault.set_document_role(chosen_doc_id, handoff.doc_role)
                                action = {
                                    "tool": "upload_document",
                                    "index": action["index"],
                                    "doc_key": handoff.doc_role or handoff.field_key or chosen_doc_id,
                                    "doc_id": chosen_doc_id,
                                }
                                self._append_message(ctx, "user", f"Selected document '{chosen_doc_id}' for upload.")
                            elif handoff.type == HandoffType.MISSING_INFO and handoff.field_key:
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
                                if handoff.type == HandoffType.APPROVAL and handoff.selected_doc_id:
                                    if not self.vault.has_document(handoff.selected_doc_id):
                                        history.append("Approved document expired before upload; reselect a file.")
                                        self._append_message(
                                            ctx,
                                            "system",
                                            "That session document expired before upload. Please choose another file.",
                                        )
                                        continue
                                if handoff.type == HandoffType.SENSITIVE_FIELD and handoff.field_key:
                                    target = self.policy._find_element(action.get("index"), elements)
                                    approved_sensitive.add(
                                        self.policy.sensitive_binding(handoff.field_key, target, signals.url)
                                    )
                                action = handoff.proposed_action or action
                                self._append_message(ctx, "user", f"Approved: {handoff.title}")

                        # 5. Execute locally in Playwright
                        attempts.add(fingerprint)
                        logged_action = {k: v for k, v in action.items() if k != "text"}
                        try:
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

                    if not ctx.stop_event.is_set() and ctx.state.status == TaskStatus.RUNNING:
                        ctx.state.status = TaskStatus.FAILED
                        self._append_message(ctx, "system", "Reached maximum step limit without portal confirmation.")
                        await self._broadcast(ctx.state.id)
                finally:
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
            self._append_message(ctx, "system", f"Orchestrator error: {exc}")
            await self._broadcast(ctx.state.id)

    @staticmethod
    def _find_otp_input(elements: list[DOMElement]) -> DOMElement | None:
        for el in elements:
            hint = f"{el.label} {el.name or ''} {el.id or ''} {el.placeholder or ''}".lower()
            if el.tag == "input" and "otp" in hint:
                return el
        return None
