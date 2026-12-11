"""TaskEngine protocol and shared runtime context for orchestrator engines (D-001, D-018)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from saathi.models import HandoffResponse, TaskState


@dataclass
class RuntimeContext:
    """Mutable execution state and synchronization primitives for one running task."""

    state: TaskState
    stop_event: asyncio.Event = field(default_factory=asyncio.Event)
    handoff_event: asyncio.Event = field(default_factory=asyncio.Event)
    handoff_reply: HandoffResponse | None = None
    asyncio_task: asyncio.Task | None = None


@runtime_checkable
class TaskEngine(Protocol):
    """Protocol implemented by orchestrator execution engines (D-001)."""

    async def run(self, ctx: RuntimeContext) -> None: ...
