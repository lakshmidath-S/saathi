"""Independent model worker router (1 controller + 2 AI worker machines).

Architecture:
- Controller PC: UI, Vault, Policy Engine, Playwright, and Orchestrator.
- Worker 1 (`reasoning`): Task planning, form field mapping, tool selection.
- Worker 2 (`vision`): Visual fallback for unlabeled controls & document scan OCR.

Privacy invariant:
Workers only ever receive `profile_keys` and `doc_keys` (names, never raw PII values).
"""

from __future__ import annotations

import json
import time
from typing import Any

import httpx

from saathi.models import DOMElement, ExecutionMode, WorkerNode, WorkerRole, WorkerStatus

REASONING_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "click",
            "description": "Click an interactive element by index (navigation, Next/Continue, checkboxes — NOT final submission).",
            "parameters": {
                "type": "object",
                "properties": {"index": {"type": "integer"}},
                "required": ["index"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fill_field",
            "description": "Fill an input field from the local vault using a profile key name.",
            "parameters": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "profile_key": {"type": "string"},
                },
                "required": ["index", "profile_key"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "type_text",
            "description": "Type non-sensitive freeform text when no vault profile key applies.",
            "parameters": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "text": {"type": "string"},
                },
                "required": ["index", "text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "upload_document",
            "description": "Upload a supporting document from the local vault into a file input.",
            "parameters": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "doc_key": {"type": "string"},
                },
                "required": ["index", "doc_key"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "select_option",
            "description": "Choose an option from a <select> dropdown by visible label.",
            "parameters": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "value": {"type": "string"},
                },
                "required": ["index", "value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "scroll",
            "description": "Scroll the page up or down.",
            "parameters": {
                "type": "object",
                "properties": {"direction": {"type": "string", "enum": ["up", "down"]}},
                "required": ["direction"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "submit_form",
            "description": "Click a button that FINALLY submits the government application. Always pauses for user approval.",
            "parameters": {
                "type": "object",
                "properties": {"index": {"type": "integer"}},
                "required": ["index"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish",
            "description": "Call only when confirmation/receipt is visible or the agent is stuck.",
            "parameters": {
                "type": "object",
                "properties": {
                    "success": {"type": "boolean"},
                    "result": {"type": "string"},
                },
                "required": ["success", "result"],
            },
        },
    },
]

SYSTEM_PROMPT = """You are Saathi's reasoning planner controlling a browser for an administrative task.

Available vault profile keys (use fill_field; you only see key names, never values):
{profile_keys}

Available vault document keys (use upload_document for file inputs):
{doc_keys}

Rules:
- Fill empty required fields one at a time using fill_field or upload_document.
- Skip fields marked [filled] unless replacing an error.
- Use submit_form (never plain click) for final submission buttons.
- Pick exactly one tool call per turn.
"""


class WorkerRouter:
    """Dispatches specialized AI tasks to the dedicated Reasoning and Vision machines."""

    def __init__(self, workers: list[WorkerNode]) -> None:
        self._workers: dict[WorkerRole, WorkerNode] = {w.role: w for w in workers}

    def list_workers(self) -> list[WorkerNode]:
        return list(self._workers.values())

    def update_worker(self, worker_id: str, host_url: str | None = None, model: str | None = None, enabled: bool | None = None) -> WorkerNode:
        for worker in self._workers.values():
            if worker.id == worker_id:
                if host_url is not None:
                    worker.host_url = host_url.rstrip("/")
                if model is not None:
                    worker.model = model.strip()
                if enabled is not None:
                    worker.enabled = enabled
                return worker
        raise KeyError(f"Unknown worker '{worker_id}'")

    def get_worker(self, role: WorkerRole) -> WorkerNode:
        return self._workers[role]

    async def ping_all(self) -> list[WorkerNode]:
        async with httpx.AsyncClient(timeout=3.0) as client:
            for worker in self._workers.values():
                await self._ping_one(client, worker)
        return self.list_workers()

    async def _ping_one(self, client: httpx.AsyncClient, worker: WorkerNode) -> None:
        if not worker.enabled:
            worker.status = WorkerStatus.OFFLINE
            worker.last_error = "Disabled"
            worker.latency_ms = None
            return
        start = time.perf_counter()
        try:
            resp = await client.get(f"{worker.host_url.rstrip('/')}/api/tags")
            resp.raise_for_status()
            worker.status = WorkerStatus.ONLINE
            worker.latency_ms = int((time.perf_counter() - start) * 1000)
            worker.last_error = None
        except Exception as exc:
            worker.status = WorkerStatus.OFFLINE
            worker.latency_ms = None
            worker.last_error = str(exc)

    async def decide_next_action(
        self,
        goal: str,
        state_text: str,
        elements: list[DOMElement],
        history: list[str],
        profile_keys: list[str],
        doc_keys: list[str],
        mode: ExecutionMode,
        confirmation_ref: str | None = None,
    ) -> tuple[WorkerRole, dict[str, Any]]:
        """Choose the next browser action using Machine 1 (or UI Demo mode)."""
        if mode == ExecutionMode.UI_DEMO:
            return WorkerRole.REASONING, self._demo_decide(elements, profile_keys, doc_keys, confirmation_ref)

        worker = self.get_worker(WorkerRole.REASONING)
        if not worker.enabled:
            raise RuntimeError("Reasoning worker (Machine 1) is disabled.")

        prompt = SYSTEM_PROMPT.format(
            profile_keys=", ".join(profile_keys) or "(none)",
            doc_keys=", ".join(doc_keys) or "(none)",
        )
        history_block = "\n".join(f"- {h}" for h in history[-8:]) if history else "(none yet)"

        payload = {
            "model": worker.model,
            "stream": False,
            "tools": REASONING_TOOLS,
            "messages": [
                {"role": "system", "content": prompt},
                {
                    "role": "user",
                    "content": (
                        f"Goal: {goal}\n\n"
                        f"Recent history:\n{history_block}\n\n"
                        f"Visible interactive elements:\n{state_text}"
                    ),
                },
            ],
        }

        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(f"{worker.host_url.rstrip('/')}/api/chat", json=payload)
            resp.raise_for_status()
            data = resp.json()

            tool_calls = data.get("message", {}).get("tool_calls") or []
            if not tool_calls:
                retry_messages = [
                    *payload["messages"],
                    data.get("message") or {"role": "assistant", "content": ""},
                    {
                        "role": "user",
                        "content": "You must respond with exactly one tool call from the provided tools (call finish if stuck).",
                    },
                ]
                retry_resp = await client.post(
                    f"{worker.host_url.rstrip('/')}/api/chat",
                    json={**payload, "messages": retry_messages},
                )
                retry_resp.raise_for_status()
                data = retry_resp.json()
                tool_calls = data.get("message", {}).get("tool_calls") or []

        if not tool_calls:
            raise RuntimeError(f"Reasoning worker '{worker.model}' returned no tool call.")

        fn = tool_calls[0]["function"]
        args = fn.get("arguments", {})
        if isinstance(args, str):
            args = json.loads(args)
        return WorkerRole.REASONING, {"tool": fn["name"], **args}

    async def vision_fallback(self, screenshot_b64: str, goal: str, elements: list[DOMElement]) -> dict[str, Any]:
        """Hook for Machine 2 (Vision worker) when DOM extraction lacks labels."""
        worker = self.get_worker(WorkerRole.VISION)
        if not worker.enabled:
            raise RuntimeError("Vision worker (Machine 2) is disabled.")

        payload = {
            "model": worker.model,
            "stream": False,
            "messages": [
                {
                    "role": "user",
                    "content": (
                        f"Identify unlabeled interactive controls for goal: {goal}. "
                        f"DOM currently found {len(elements)} elements. Return concise JSON."
                    ),
                    "images": [screenshot_b64],
                }
            ],
        }
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(f"{worker.host_url.rstrip('/')}/api/chat", json=payload)
            resp.raise_for_status()
            return resp.json().get("message", {})

    @staticmethod
    def _demo_decide(
        elements: list[DOMElement],
        profile_keys: list[str],
        doc_keys: list[str],
        confirmation_ref: str | None,
    ) -> dict[str, Any]:
        """Deterministic DOM walker used strictly in explicit UI Test Mode."""
        if confirmation_ref:
            return {"tool": "finish", "success": True, "result": f"Application verified with reference {confirmation_ref}."}

        # 1. Fill empty text/date/number/tel/email inputs by matching name/id/label to profile_keys
        for el in elements:
            if el.tag == "input" and el.type not in ("submit", "button", "checkbox", "file", "hidden"):
                if el.value:
                    continue
                hint = f"{el.name or ''} {el.id or ''} {el.label}".lower()
                for key in profile_keys:
                    if key in hint or key.replace("_", " ") in hint:
                        return {"tool": "fill_field", "index": el.index, "profile_key": key}

        # 2. Fill empty select elements if a known default applies
        for el in elements:
            if el.tag == "select" and not el.value:
                hint = f"{el.name or ''} {el.label}".lower()
                if "occupation" in hint:
                    return {"tool": "select_option", "index": el.index, "value": "Salaried"}

        # 3. Upload documents if file inputs are empty
        for el in elements:
            if el.tag == "input" and el.type == "file" and not el.value:
                hint = f"{el.name or ''} {el.id or ''} {el.label}".lower()
                for dk in doc_keys:
                    if dk in hint or dk.replace("_", " ") in hint:
                        return {"tool": "upload_document", "index": el.index, "doc_key": dk}

        # 4. Check unchecked declaration checkboxes
        for el in elements:
            if el.tag == "input" and el.type == "checkbox" and el.value != "checked":
                return {"tool": "click", "index": el.index}

        # 5. Advance Next/Continue or trigger Final Submit
        for el in elements:
            if el.tag in ("button", "a", "input"):
                lbl = el.label.lower()
                if "submit" in lbl:
                    return {"tool": "submit_form", "index": el.index}
                if any(word in lbl for word in ("next", "continue", "proceed", "start application")):
                    return {"tool": "click", "index": el.index}

        return {"tool": "finish", "success": False, "result": "No further actionable form controls detected."}
