"""Legacy orchestrator execution engine (verbatim _run_loop extraction, D-001, I-4)."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
from typing import Any

from saathi.models import ExecutionMode, HandoffType, StepLog, TaskStatus
from saathi.orchestrator.engines.base import RuntimeContext
from saathi.portals import is_pan_status_goal, is_practice_portal
from saathi.sim_portal.pan import run_pan_check


class LegacyEngine:
    """Runs Saathi's existing Ollama + Playwright policy loop unchanged (S-01..S-15, I-4)."""

    def __init__(self, orchestrator: Any) -> None:
        self._orch = orchestrator

    async def run(self, ctx: RuntimeContext) -> None:
        from saathi.orchestrator import engine as _engine_mod

        history: list[str] = []
        approved_sensitive: set[str] = set()
        resolved_otp_urls: set[str] = set()
        resolved_captcha_urls: set[str] = set()
        attempts = set()
        vision_cache = {}

        try:
            async with _engine_mod.async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                try:
                    page = await browser.new_page(viewport={"width": 1200, "height": 820})
                    await page.goto(ctx.state.start_url, wait_until="domcontentloaded", timeout=15000)

                    if is_practice_portal(ctx.state.start_url) and is_pan_status_goal(ctx.state.goal):
                        async def show_step(message: str) -> None:
                            ctx.state.current_step += 1
                            self._orch._append_message(ctx, "saathi", message)
                            await self._orch._refresh_page_snapshot(ctx, page)
                            await self._orch._broadcast(ctx.state.id)

                        status, result = await run_pan_check(
                            page, show_step, lambda handoff: self._orch._wait_for_handoff(ctx, handoff)
                        )
                        ctx.state.status = status
                        await show_step(result)
                        return

                    if is_practice_portal(ctx.state.start_url) and ctx.state.mode == ExecutionMode.UI_DEMO:
                        raise ValueError("Guided practice supports Verify PAN Status. Open the portal to use another service, or choose worker mode.")

                    while not ctx.stop_event.is_set():
                        elements, signals = await self._orch._refresh_page_snapshot(ctx, page)
                        if await self._orch._finish_on_receipt(ctx, signals):
                            return
                        if ctx.state.current_step >= ctx.state.max_steps:
                            break
                        ctx.state.current_step += 1
                        step = ctx.state.current_step

                        # 2. Deterministic OTP / CAPTCHA interruption check
                        interruption = self._orch.policy.check_page_interruptions(
                            signals, resolved_otp_urls, resolved_captcha_urls
                        )
                        if interruption:
                            reply = await self._orch._wait_for_handoff(ctx, interruption)
                            if reply is None or ctx.stop_event.is_set():
                                break
                            if not reply.approved:
                                ctx.state.status = TaskStatus.STOPPED
                                self._orch._append_message(ctx, "user", f"Declined: {interruption.title}")
                                await self._orch._broadcast(ctx.state.id)
                                return
                            if interruption.type == HandoffType.OTP:
                                if not (reply.value or "").strip():
                                    raise ValueError("An OTP is required to continue.")
                                otp_input = self._orch._find_otp_input(elements)
                                if otp_input is not None:
                                    await _engine_mod.execute_action(
                                        page,
                                        {"tool": "type_text", "index": otp_input.index, "text": reply.value.strip()},
                                        elements,
                                        self._orch.vault,
                                    )
                                    resolved_otp_urls.add(signals.url)
                                    history.append("OTP entered via user handoff -> ok")
                                    self._orch._append_message(ctx, "user", "Provided OTP code and resumed workflow.")
                                else:
                                    raise ValueError("Could not identify the OTP field on this page.")
                                continue
                            if interruption.type == HandoffType.CAPTCHA:
                                resolved_captcha_urls.add(signals.url)
                                history.append("CAPTCHA handled by user -> ok")
                                self._orch._append_message(ctx, "user", "Confirmed CAPTCHA resolved.")
                                continue

                        observed_elements = elements
                        worker_role, action, elements = await self._orch._plan(
                            ctx, page, elements, signals, history, vision_cache
                        )

                        if ctx.stop_event.is_set():
                            break

                        # A worker may take several seconds. Re-observe before applying
                        # its proposal to a page that may already have advanced.
                        live_elements = await _engine_mod.get_interactive_elements(page)
                        live = await _engine_mod.inspect_page_signals(page, live_elements, ctx.state.goal)
                        if live != signals or live_elements != observed_elements:
                            history.append("The portal changed while planning. Read the new page.")
                            continue

                        if action.get("tool") == "finish":
                            success = action.get("success")
                            if not isinstance(success, bool):
                                raise ValueError("The worker returned an invalid finish status.")
                            msg = str(action.get("result") or "Workflow ended.")
                            ctx.state.status = TaskStatus.COMPLETED if success else TaskStatus.FAILED
                            self._orch._append_message(ctx, "saathi", msg, worker_role=worker_role)
                            await self._orch._broadcast(ctx.state.id)
                            return

                        # A second attempt at the same action in the same observed
                        # state can resubmit a form or cycle back through a workflow.
                        fingerprint = hashlib.sha256(json.dumps([
                            signals.model_dump(exclude=set() if action.get("tool") == "scroll" else {"scroll_y"}),
                            [e.model_dump() for e in observed_elements], action,
                        ], sort_keys=True).encode()).digest()
                        if fingerprint in attempts:
                            raise RuntimeError("The worker repeated an action on an unchanged page. Stopped to avoid repeating it.")
                        attempts.add(fingerprint)

                        # 4. Deterministic Policy Evaluation
                        decision = self._orch.policy.evaluate_action(action, elements, self._orch.vault, approved_sensitive)
                        if not decision.allowed and decision.handoff:
                            handoff = decision.handoff
                            reply = await self._orch._wait_for_handoff(ctx, handoff)
                            if reply is None or ctx.stop_event.is_set():
                                break

                            if not reply.approved:
                                ctx.state.status = TaskStatus.STOPPED
                                self._orch._append_message(ctx, "user", f"Declined: {handoff.title}")
                                await self._orch._broadcast(ctx.state.id)
                                return

                            current_elements = await _engine_mod.get_interactive_elements(page)
                            current = await _engine_mod.inspect_page_signals(page, current_elements, ctx.state.goal)
                            if current != signals or current_elements != observed_elements:
                                history.append("The page changed during approval. Recheck the target.")
                                continue

                            if handoff.type == HandoffType.MISSING_INFO and handoff.field_key:
                                val = (reply.value or "").strip()
                                if not val:
                                    history.append(f"Missing info for {handoff.field_key} left blank")
                                    continue
                                if reply.save_to_vault:
                                    self._orch.vault.set_field(handoff.field_key, val)
                                    action = handoff.proposed_action or action
                                else:
                                    action = {"tool": "type_text", "index": action["index"], "text": val}
                                self._orch._append_message(ctx, "user", f"Provided '{handoff.field_key}' via handoff.")
                            else:
                                if handoff.type == HandoffType.SENSITIVE_FIELD and handoff.field_key:
                                    approved_sensitive.add(handoff.field_key)
                                action = handoff.proposed_action or action
                                self._orch._append_message(ctx, "user", f"Approved: {handoff.title}")

                        # 5. Execute locally in Playwright
                        logged_action = {k: v for k, v in action.items() if k != "text"}
                        try:
                            outcome = await _engine_mod.execute_action(page, action, elements, self._orch.vault)
                            history.append(f"{logged_action} -> {outcome}")
                            ctx.state.step_logs.append(
                                StepLog(step=step, worker_role=worker_role, action=logged_action, outcome=outcome)
                            )
                            self._orch._append_message(ctx, "saathi", f"Step {step}: {outcome}", worker_role=worker_role)
                        except Exception as exc:
                            err_msg = f"error: {exc}"
                            history.append(f"{logged_action} -> browser action failed")
                            ctx.state.step_logs.append(
                                StepLog(step=step, worker_role=worker_role, action=logged_action, outcome=err_msg)
                            )
                            self._orch._append_message(ctx, "system", f"Step {step} action error: {exc}")

                        if ctx.state.mode == ExecutionMode.UI_DEMO:
                            await asyncio.sleep(0.35)

                    if not ctx.stop_event.is_set() and ctx.state.status == TaskStatus.RUNNING:
                        ctx.state.status = TaskStatus.FAILED
                        self._orch._append_message(ctx, "system", "Reached maximum step limit without portal confirmation.")
                        await self._orch._broadcast(ctx.state.id)
                finally:
                    with contextlib.suppress(Exception):
                        await browser.close()

        except asyncio.CancelledError:
            if ctx.state.status != TaskStatus.STOPPED:
                ctx.state.status = TaskStatus.STOPPED
                await self._orch._broadcast(ctx.state.id)
            raise
        except Exception as exc:
            ctx.state.status = TaskStatus.FAILED
            ctx.state.error = str(exc)
            ctx.state.active_worker = None
            self._orch._append_message(ctx, "system", f"Orchestrator error: {exc}")
            await self._orch._broadcast(ctx.state.id)
