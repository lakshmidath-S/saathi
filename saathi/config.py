"""Configuration and worker registry persistence (1 controller + 2 model machines)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from saathi.models import WorkerNode, WorkerRole

ROOT_DIR = Path(__file__).resolve().parent.parent
WORKERS_CONFIG_PATH = ROOT_DIR / "workers.local.json"
DEFAULT_WORKERS_PATH = ROOT_DIR / "workers.json"

DEFAULT_SIM_PORTAL_PATH = "/sim-portal"


def default_workers() -> list[WorkerNode]:
    """Default 1-machine-per-model topology for the 2 dedicated AI worker machines."""
    return [
        WorkerNode(
            id="machine-1",
            name="Worker 1 · Reasoning",
            role=WorkerRole.REASONING,
            host_url="http://localhost:11434",
            model="qwen3:14b",
            enabled=True,
        ),
        WorkerNode(
            id="machine-2",
            name="Worker 2 · Vision & Docs",
            role=WorkerRole.VISION,
            host_url="http://localhost:11434",
            model="qwen3-vl:8b",
            enabled=True,
        ),
    ]


def load_workers() -> list[WorkerNode]:
    """Load worker machine config from local override or repository default."""
    valid_roles = {r.value for r in WorkerRole}
    for path in (WORKERS_CONFIG_PATH, DEFAULT_WORKERS_PATH):
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            workers = [WorkerNode(**item) for item in raw if item.get("role") in valid_roles]
            if workers:
                return workers
    workers = default_workers()
    save_workers(workers, path=DEFAULT_WORKERS_PATH)
    return workers


def save_workers(workers: Iterable[WorkerNode], path: Path = WORKERS_CONFIG_PATH) -> None:
    payload = [w.model_dump(mode="json", exclude={"status", "latency_ms", "last_error"}) for w in workers]
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
