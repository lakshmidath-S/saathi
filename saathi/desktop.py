"""Native desktop application shell (Windows WebView2 via pywebview).

Launches Saathi as a standalone desktop window with an internal localhost-only
FastAPI orchestrator and clean shutdown of active browser sessions on close.
"""

from __future__ import annotations

import socket
import threading
import time

import httpx
import uvicorn
import webview

from saathi.api.server import app, orchestrator


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_backend(base_url: str, timeout_s: float = 10.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            resp = httpx.get(f"{base_url}/api/health", timeout=0.5)
            if resp.status_code == 200:
                return
        except Exception:
            time.sleep(0.1)
    raise RuntimeError("Saathi internal backend failed to start in time.")


def launch_desktop_app() -> None:
    port = _pick_free_port()
    base_url = f"http://127.0.0.1:{port}"
    orchestrator.base_server_url = base_url

    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
        )
    )
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()

    _wait_for_backend(base_url)

    window = webview.create_window(
        title="Saathi — Personal Administrative Assistant",
        url=base_url,
        width=1380,
        height=860,
        min_size=(1024, 680),
        background_color="#020617",
    )

    def _on_closed() -> None:
        active = orchestrator.get_active_task()
        if active is not None:
            try:
                httpx.post(f"{base_url}/api/tasks/{active.id}/stop", timeout=2.0)
            except Exception:
                pass
        server.should_exit = True

    window.events.closed += _on_closed
    try:
        webview.start()
    finally:
        server.should_exit = True
        server_thread.join(timeout=5.0)
