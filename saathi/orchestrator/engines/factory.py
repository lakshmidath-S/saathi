"""Explicit Agent and Browser factory for BrowserUseEngine (B-01, B-04, B-09, B-12, D-010)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Callable

# B-12 / D-010: disable telemetry strictly before importing browser_use.
os.environ["ANONYMIZED_TELEMETRY"] = "false"

from browser_use import Agent, Browser, ChatOpenAI  # noqa: E402
from saathi.models import TaskState, WorkerRole  # noqa: E402
from saathi.orchestrator.engines.base import RuntimeContext  # noqa: E402
from saathi.orchestrator.engines.handoffs import (  # noqa: E402
    HANDOFF_SYSTEM_INSTRUCTIONS,
    build_handoff_tools,
)


@dataclass
class AgentBuildSpec:
    """Result returned by an agent_factory for BrowserUseEngine."""

    agent: Any
    browser: Any
    page: Any = None
    cleanup: Callable[[], Any] | None = None


def _ollama_openai_base_url(host_url: str) -> str:
    clean = host_url.strip().rstrip("/")
    return clean if clean.endswith("/v1") else f"{clean}/v1"


def select_reasoning_llm(orchestrator: Any) -> ChatOpenAI:
    """Build explicit ChatOpenAI from configured reasoning worker or env fallback (B-09, D-015)."""
    workers = orchestrator.router.list_workers() if getattr(orchestrator, "router", None) else []
    reasoning = next((w for w in workers if w.role == WorkerRole.REASONING and w.enabled), None)
    if reasoning is None and workers:
        reasoning = next((w for w in workers if w.role == WorkerRole.REASONING), workers[0])

    if reasoning is not None and reasoning.host_url and reasoning.model:
        base_url = _ollama_openai_base_url(reasoning.host_url)
        model_name = reasoning.model
    else:
        base_url = (os.environ.get("SPIKE_LLM_BASE_URL") or "").strip()
        model_name = (os.environ.get("SPIKE_LLM_MODEL") or "").strip()
        if not base_url or not model_name:
            raise ValueError(
                "No reasoning worker (host_url/model) or SPIKE_LLM_BASE_URL/SPIKE_LLM_MODEL configured."
            )

    api_key = (os.environ.get("SPIKE_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY") or "ollama").strip()
    return ChatOpenAI(model=model_name, base_url=base_url, api_key=api_key)


def build_agent_bundle(
    orchestrator: Any,
    state: TaskState,
    *,
    ctx: RuntimeContext | None = None,
    llm: Any = None,
    browser: Any = None,
    tools: Any = None,
    extend_system_message: str | None = None,
    sensitive_data: dict[str, str | dict[str, str]] | None = None,
    judge: bool = True,
) -> AgentBuildSpec:
    """Build explicit Browser('chromium'|cdp) + ChatOpenAI + Agent (B-01, B-04, D-006, D-010, D-014)."""
    os.environ["ANONYMIZED_TELEMETRY"] = "false"
    resolved_llm = llm if llm is not None else select_reasoning_llm(orchestrator)
    resolved_browser = browser if browser is not None else Browser("chromium", headless=True, keep_alive=False)
    resolved_tools = tools
    if resolved_tools is None and ctx is not None:
        resolved_tools, _ = build_handoff_tools(orchestrator, ctx)
    system_notes = "\n\n".join(
        part for part in (HANDOFF_SYSTEM_INSTRUCTIONS, (extend_system_message or "").strip()) if part
    )
    task_text = (
        f"{state.goal}\nStart URL: {state.start_url}"
        if state.start_url and state.start_url not in state.goal
        else state.goal
    )
    agent = Agent(
        task=task_text,
        llm=resolved_llm,
        browser=resolved_browser,
        tools=resolved_tools,
        sensitive_data=sensitive_data,
        extend_system_message=system_notes or None,
        judge=judge,
    )
    return AgentBuildSpec(agent=agent, browser=resolved_browser)
