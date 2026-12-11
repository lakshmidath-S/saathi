"""Engine factory and selection by SAATHI_ENGINE (D-001, D-018, I-4)."""

from __future__ import annotations

import os
from typing import Any

from saathi.orchestrator.engines.base import RuntimeContext, TaskEngine
from saathi.orchestrator.engines.browser_use_engine import BrowserUseEngine
from saathi.orchestrator.engines.legacy import LegacyEngine

DEFAULT_ENGINE = "legacy"
SUPPORTED_ENGINES = ("legacy", "browser_use")


def resolve_engine_name(engine_name: str | None = None) -> str:
    """Return configured engine name, defaulting strictly to 'legacy' (D-018, I-4)."""
    raw = engine_name if engine_name is not None else os.environ.get("SAATHI_ENGINE", "")
    normalized = raw.strip().lower()
    return normalized or DEFAULT_ENGINE


def create_engine(orchestrator: Any, *, engine_name: str | None = None) -> tuple[str, TaskEngine]:
    """Instantiate the selected TaskEngine without changing default 'legacy' behavior."""
    name = resolve_engine_name(engine_name)
    if name == "legacy":
        return name, LegacyEngine(orchestrator)
    if name == "browser_use":
        return name, BrowserUseEngine(orchestrator)
    raise ValueError(f"Unsupported SAATHI_ENGINE={name!r}; supported engines: {', '.join(SUPPORTED_ENGINES)}")


__all__ = [
    "BrowserUseEngine",
    "DEFAULT_ENGINE",
    "LegacyEngine",
    "RuntimeContext",
    "SUPPORTED_ENGINES",
    "TaskEngine",
    "create_engine",
    "resolve_engine_name",
]
