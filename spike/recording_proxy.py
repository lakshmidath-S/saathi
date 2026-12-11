"""OpenAI-compatible recording proxy (P-4 / T1.1) and mock upstream for offline tests.

Logs per-request metadata (size, message roles, image presence, canary hits) to JSONL
without writing full request bodies or API keys by default (I-8).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

_HOP_BY_HOP_HEADERS = frozenset(
    {
        "host",
        "content-length",
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
    }
)
_IMAGE_PART_TYPES = frozenset({"image_url", "image", "input_image"})


def normalize_canaries(canaries: Mapping[str, str] | Sequence[str] | None) -> dict[str, str]:
    """Normalize canary definitions into {label: secret_value} without exposing values as keys."""
    if not canaries:
        return {}
    if isinstance(canaries, Mapping):
        return {str(k): str(v) for k, v in canaries.items() if str(v)}
    return {f"canary_{idx}": str(val) for idx, val in enumerate(canaries) if str(val)}


def parse_canaries_env(raw: str | None) -> dict[str, str]:
    """Parse comma-separated `label=value` or bare canary strings from env."""
    if not raw or not raw.strip():
        return {}
    out: dict[str, str] = {}
    for idx, item in enumerate(raw.split(",")):
        entry = item.strip()
        if not entry:
            continue
        if "=" in entry:
            label, val = entry.split("=", 1)
            if val:
                out[label.strip() or f"canary_{idx}"] = val
        else:
            out[f"canary_{idx}"] = entry
    return out


def join_upstream_url(upstream_base: str, request_path: str, query: str = "") -> str:
    """Join proxy request path onto upstream_base without duplicating a trailing /v1."""
    base = upstream_base.rstrip("/")
    path = request_path if request_path.startswith("/") else f"/{request_path}"
    base_path = urlsplit(base).path.rstrip("/")
    if base_path.endswith("/v1") and (path == "/v1" or path.startswith("/v1/")):
        path = path[3:] or ""
    url = f"{base}{path}"
    return f"{url}?{query}" if query else url


def _count_images_in_content(content: Any) -> int:
    if not isinstance(content, list):
        return 0
    count = 0
    for part in content:
        if not isinstance(part, dict):
            continue
        if part.get("type") in _IMAGE_PART_TYPES or "image_url" in part:
            count += 1
    return count


def inspect_request_payload(raw_bytes: bytes, canaries: Mapping[str, str]) -> dict[str, Any]:
    """Extract request metadata (size, roles, images, canary labels) without returning secrets."""
    raw_text = raw_bytes.decode("utf-8", errors="replace")
    canary_matches = [label for label, value in canaries.items() if value and value in raw_text]

    roles: list[str] = []
    image_count = 0
    model: str | None = None
    stream = False

    try:
        data = json.loads(raw_text) if raw_text.strip() else {}
    except ValueError:
        data = {}

    if isinstance(data, dict):
        raw_model = data.get("model")
        model = str(raw_model) if raw_model is not None else None
        stream = bool(data.get("stream", False))

        messages = data.get("messages")
        if isinstance(messages, list):
            for msg in messages:
                if not isinstance(msg, dict):
                    continue
                roles.append(str(msg.get("role") or "unknown"))
                image_count += _count_images_in_content(msg.get("content"))

        # OpenAI Responses API shape (if used via official OpenAI / gateway)
        if not messages and ("input" in data or "instructions" in data):
            if data.get("instructions"):
                roles.append("instructions")
            inp = data.get("input")
            if isinstance(inp, str):
                roles.append("user")
            elif isinstance(inp, list):
                for item in inp:
                    if isinstance(item, dict):
                        roles.append(str(item.get("role") or item.get("type") or "unknown"))
                        image_count += _count_images_in_content(item.get("content"))

    return {
        "model": model,
        "stream": stream,
        "size_bytes": len(raw_bytes),
        "message_count": len(roles),
        "message_roles": roles,
        "has_images": image_count > 0,
        "image_count": image_count,
        "canary_hit": bool(canary_matches),
        "canary_matches": canary_matches,
    }


@dataclass
class ProxyConfig:
    upstream_url: str
    log_path: Path = Path("spike/proxy_requests.jsonl")
    canaries: dict[str, str] = field(default_factory=dict)
    include_bodies: bool = False
    timeout_s: float = 120.0
    records: list[dict[str, Any]] = field(default_factory=list)


def create_proxy_app(config: ProxyConfig) -> FastAPI:
    """Create a FastAPI app that proxies OpenAI-compatible HTTP requests and logs metadata."""
    app = FastAPI(title="Saathi Spike Recording Proxy")
    seq_lock = threading.Lock()
    seq_counter = {"n": 0}
    config.log_path.parent.mkdir(parents=True, exist_ok=True)

    def _record(entry: dict[str, Any]) -> None:
        with seq_lock:
            seq_counter["n"] += 1
            entry["seq"] = seq_counter["n"]
            config.records.append(entry)
            with config.log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    @app.api_route("/{full_path:path}", methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"])
    async def forward(request: Request, full_path: str) -> Response:
        body = await request.body()
        meta = inspect_request_payload(body, config.canaries)
        target_url = join_upstream_url(config.upstream_url, f"/{full_path}", request.url.query)
        headers = {k: v for k, v in request.headers.items() if k.lower() not in _HOP_BY_HOP_HEADERS}
        started = time.perf_counter()

        async with httpx.AsyncClient(timeout=config.timeout_s) as client:
            if meta["stream"]:
                req = client.build_request(request.method, target_url, headers=headers, content=body)
                upstream_resp = await client.send(req, stream=True)
                chunks: list[bytes] = []

                async def iter_stream():
                    try:
                        async for chunk in upstream_resp.aiter_raw():
                            chunks.append(chunk)
                            yield chunk
                    finally:
                        resp_bytes = b"".join(chunks)
                        await upstream_resp.aclose()
                        _record(
                            {
                                "timestamp": datetime.now(timezone.utc).isoformat(),
                                "method": request.method,
                                "path": f"/{full_path}",
                                **meta,
                                "response_status": upstream_resp.status_code,
                                "response_size_bytes": len(resp_bytes),
                                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                            }
                        )

                resp_headers = {
                    k: v
                    for k, v in upstream_resp.headers.items()
                    if k.lower() not in _HOP_BY_HOP_HEADERS and k.lower() != "content-encoding"
                }
                return StreamingResponse(
                    iter_stream(),
                    status_code=upstream_resp.status_code,
                    headers=resp_headers,
                    media_type=upstream_resp.headers.get("content-type"),
                )

            upstream_resp = await client.request(request.method, target_url, headers=headers, content=body)
            resp_bytes = upstream_resp.content
            entry: dict[str, Any] = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "method": request.method,
                "path": f"/{full_path}",
                **meta,
                "response_status": upstream_resp.status_code,
                "response_size_bytes": len(resp_bytes),
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
            }
            if config.include_bodies:
                entry["request_body_preview"] = body.decode("utf-8", errors="replace")[:4000]
            _record(entry)
            resp_headers = {
                k: v
                for k, v in upstream_resp.headers.items()
                if k.lower() not in _HOP_BY_HOP_HEADERS and k.lower() != "content-encoding"
            }
            return Response(
                content=resp_bytes,
                status_code=upstream_resp.status_code,
                headers=resp_headers,
                media_type=upstream_resp.headers.get("content-type"),
            )

    return app


def create_mock_upstream_app(target_url: str = "about:blank", *, take_screenshot: bool = True) -> FastAPI:
    """Tiny offline OpenAI Chat Completions mock server for T1.1 plumbing verification."""
    app = FastAPI(title="Saathi Spike Mock OpenAI Upstream")

    def _completion(message: dict[str, Any], model: str) -> dict[str, Any]:
        return {
            "id": "chatcmpl-mock-1",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "message": message,
                    "finish_reason": "tool_calls" if "tool_calls" in message else "stop",
                }
            ],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
        }

    @app.get("/v1/models")
    async def list_models() -> JSONResponse:
        return JSONResponse({"object": "list", "data": [{"id": "mock-model", "object": "model"}]})

    @app.post("/v1/chat/completions")
    async def chat_completions(request: Request) -> JSONResponse:
        data = await request.json()
        model = str(data.get("model") or "mock-model")
        messages = data.get("messages") or []
        tools = data.get("tools") or []
        tool_names = [t.get("function", {}).get("name") for t in tools if isinstance(t, dict)]
        flat_text = json.dumps(messages)

        # Judge calls (`judge_cached` asks for plain JSON; `judge_run` uses output tool `final_result`)
        if "judge of the run above" in flat_text or "You judge one run of a browser agent" in flat_text:
            verdict = {
                "success": True,
                "failure_reason": None,
                "description": "Mock upstream observed agent navigation and finish.",
                "prompt_injection_detected": False,
                "bot_block_or_captcha_detected": False,
                "gotchas": [],
            }
            if "final_result" in tool_names:
                return JSONResponse(
                    _completion(
                        {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_judge_1",
                                    "type": "function",
                                    "function": {"name": "final_result", "arguments": json.dumps(verdict)},
                                }
                            ],
                        },
                        model,
                    )
                )
            return JSONResponse(_completion({"role": "assistant", "content": json.dumps(verdict)}, model))

        has_tool_result = any(isinstance(m, dict) and m.get("role") == "tool" for m in messages)
        if not has_tool_result and "python" in tool_names:
            code_lines = [f"goto_url({json.dumps(target_url)})", "info = page_info()"]
            if take_screenshot:
                code_lines.append("screenshot()")
            code_lines.append("print('TITLE:', info.get('title'))")
            return JSONResponse(
                _completion(
                    {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_py_1",
                                "type": "function",
                                "function": {
                                    "name": "python",
                                    "arguments": json.dumps({"code": "\n".join(code_lines)}),
                                },
                            }
                        ],
                    },
                    model,
                )
            )

        finish_args = {"result": f"Mock upstream finished visiting {target_url}", "success": True}
        if "finish" in tool_names:
            return JSONResponse(
                _completion(
                    {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_finish_1",
                                "type": "function",
                                "function": {"name": "finish", "arguments": json.dumps(finish_args)},
                            }
                        ],
                    },
                    model,
                )
            )
        return JSONResponse(_completion({"role": "assistant", "content": finish_args["result"]}, model))

    return app


def format_log_summary(log_path: Path) -> str:
    """Format a safe human-readable summary table of logged proxy requests."""
    if not log_path.exists():
        return f"No proxy log found at {log_path}"
    rows = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    lines = [
        "| seq | method | path | model | size_bytes | roles | has_images | canary_matches | status | latency_ms |",
        "|---:|---|---|---|---:|---|---|---|---:|---:|",
    ]
    for r in rows:
        roles = ",".join(r.get("message_roles") or [])
        canaries = ",".join(r.get("canary_matches") or []) or "none"
        lines.append(
            f"| {r.get('seq')} | {r.get('method')} | {r.get('path')} | {r.get('model')} | "
            f"{r.get('size_bytes')} | {roles} | {r.get('has_images')} ({r.get('image_count')}) | "
            f"{canaries} | {r.get('response_status')} | {r.get('latency_ms')} |"
        )
    return "\n".join(lines)


class _RunningServer:
    """Run a FastAPI app on a background thread for in-process spike scripts."""

    def __init__(self, app: FastAPI, host: str = "127.0.0.1", port: int = 0) -> None:
        self.app = app
        self.host = host
        self.requested_port = port
        self.port: int = port
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> str:
        import socket

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind((self.host, self.requested_port))
        self.port = sock.getsockname()[1]
        sock.close()

        cfg = uvicorn.Config(self.app, host=self.host, port=self.port, log_level="warning")
        self._server = uvicorn.Server(cfg)
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()

        deadline = time.monotonic() + 10.0
        while not self._server.started and time.monotonic() < deadline:
            time.sleep(0.05)
        if not self._server.started:
            raise RuntimeError(f"Server on {self.host}:{self.port} failed to start within 10s")
        return f"http://{self.host}:{self.port}"

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=5.0)


def start_background_proxy(config: ProxyConfig, *, host: str = "127.0.0.1", port: int = 0) -> tuple[_RunningServer, str]:
    """Start the recording proxy in a daemon thread and return (server_handle, base_v1_url)."""
    srv = _RunningServer(create_proxy_app(config), host=host, port=port)
    base = srv.start()
    return srv, f"{base}/v1"


def main() -> int:
    parser = argparse.ArgumentParser(description="OpenAI-compatible recording proxy for browser-use probes")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--upstream", default=os.environ.get("SPIKE_LLM_BASE_URL", ""))
    parser.add_argument("--log", type=Path, default=Path("spike/proxy_requests.jsonl"))
    parser.add_argument("--canary", action="append", default=[], help="Canary token or label=value to detect")
    parser.add_argument("--include-bodies", action="store_true", help="Include truncated request bodies in log (unsafe with secrets)")
    parser.add_argument("--mock-upstream", action="store_true", help="Run built-in mock OpenAI upstream on an ephemeral port")
    parser.add_argument("--mock-target-url", default="about:blank")
    parser.add_argument("--summary", type=Path, default=None, help="Print summary table for an existing JSONL log and exit")
    args = parser.parse_args()

    if args.summary is not None:
        print(format_log_summary(args.summary))
        return 0

    mock_srv: _RunningServer | None = None
    upstream = args.upstream
    if args.mock_upstream:
        mock_srv = _RunningServer(create_mock_upstream_app(target_url=args.mock_target_url))
        upstream = f"{mock_srv.start()}/v1"
    if not upstream:
        raise SystemExit("Provide --upstream or set SPIKE_LLM_BASE_URL (or pass --mock-upstream).")

    canaries = parse_canaries_env(os.environ.get("SPIKE_CANARIES"))
    for idx, c in enumerate(args.canary):
        if "=" in c:
            k, v = c.split("=", 1)
            canaries[k] = v
        else:
            canaries[f"cli_canary_{idx}"] = c

    cfg = ProxyConfig(
        upstream_url=upstream,
        log_path=args.log,
        canaries=canaries,
        include_bodies=args.include_bodies,
    )
    app = create_proxy_app(cfg)
    try:
        uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    finally:
        if mock_srv is not None:
            mock_srv.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
