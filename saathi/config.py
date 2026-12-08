"""Configuration and 3-machine worker registry persistence."""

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
    """Default 1-machine-per-model topology for 3 LAN machines."""
    return [
        WorkerNode(
            id="machine-1",
            name="Machine 1 · Reasoning",
            role=WorkerRole.REASONING,
            host_url="http://localhost:11434",
            model="qwen3:14b",
            enabled=True,
        ),
        WorkerNode(
            id="machine-2",
            name="Machine 2 · Vision",
            role=WorkerRole.VISION,
            host_url="http://localhost:11434",
            model="qwen2.5vl:7b",
            enabled=True,
        ),
        WorkerNode(
            id="machine-3",
            name="Machine 3 · Document",
            role=WorkerRole.DOCUMENT,
            host_url="http://localhost:11434",
            model="qwen2.5:7b",
            enabled=True,
        ),
    ]


def load_workers() -> list[WorkerNode]:
    """Load worker machine config from local override or repository default."""
    for path in (WORKERS_CONFIG_PATH, DEFAULT_WORKERS_PATH):
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            return [WorkerNode(**item) for item in raw]
    workers = default_workers()
    save_workers(workers, path=DEFAULT_WORKERS_PATH)
    return workers


def save_workers(workers: Iterable[WorkerNode], path: Path = WORKERS_CONFIG_PATH) -> None:
    payload = [w.model_dump(mode="json", exclude={"status", "latency_ms", "last_error"}) for w in workers]
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
