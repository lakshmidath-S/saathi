"""FastAPI application exposing Saathi's REST, WebSocket, and simulated portal routes."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from saathi.config import ROOT_DIR, load_workers, save_workers
from saathi.models import HandoffResponse, TaskInput, TaskStartRequest
from saathi.orchestrator import TaskOrchestrator
from saathi.policy import PolicyEngine
from saathi.portals import LOCAL_URL, PRACTICE_URL, default_portal
from saathi.sim_portal import router as sim_portal_router
from saathi.vault import ReferenceVault
from saathi.workers import WorkerRouter

app = FastAPI(title="Saathi Control Plane", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

vault = ReferenceVault()
worker_router = WorkerRouter(load_workers())
policy_engine = PolicyEngine()
orchestrator = TaskOrchestrator(vault=vault, router=worker_router, policy=policy_engine)

app.include_router(sim_portal_router)


class WorkerUpdateRequest(BaseModel):
    host_url: str | None = None
    model: str | None = None
    enabled: bool | None = None


class VaultFieldUpdateRequest(BaseModel):
    value: str


class ChatMessageRequest(BaseModel):
    text: str


@app.get("/api/health")
async def health() -> dict:
    return {"status": "ok", "service": "saathi"}


@app.get("/api/portals")
async def get_portals():
    return {"default_url": default_portal(), "practice_url": PRACTICE_URL, "local_url": LOCAL_URL}


@app.get("/api/workers")
async def list_workers(ping: bool = False):
    if ping:
        return await worker_router.ping_all()
    return worker_router.list_workers()


@app.post("/api/workers/ping")
async def ping_workers():
    return await worker_router.ping_all()


@app.put("/api/workers/{worker_id}")
async def update_worker(worker_id: str, body: WorkerUpdateRequest):
    try:
        updated = worker_router.update_worker(
            worker_id,
            host_url=body.host_url,
            model=body.model,
            enabled=body.enabled,
        )
        save_workers(worker_router.list_workers())
        return updated
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/vault")
async def get_vault(reveal: bool = False):
    return vault.get_snapshot(include_raw=reveal)


@app.put("/api/vault/fields/{key}")
async def update_vault_field(key: str, body: VaultFieldUpdateRequest):
    vault.set_field(key, body.value)
    return vault.get_snapshot(include_raw=False)


@app.get("/api/tasks/active")
async def get_active_task():
    task = orchestrator.get_active_task()
    return task


@app.post("/api/tasks")
async def start_task(req: TaskStartRequest):
    try:
        return await orchestrator.start_task(req)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/tasks/{task_id}")
async def get_task(task_id: str):
    try:
        return orchestrator.get_task(task_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/tasks/{task_id}/messages")
async def send_message(task_id: str, body: ChatMessageRequest):
    try:
        return await orchestrator.send_chat_followup(task_id, body.text)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/tasks/{task_id}/handoff")
async def resolve_handoff(task_id: str, reply: HandoffResponse):
    try:
        return await orchestrator.submit_handoff(task_id, reply)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/tasks/{task_id}/stop")
async def master_stop(task_id: str):
    try:
        return await orchestrator.stop_task(task_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/tasks/{task_id}/input", status_code=204, response_class=Response)
async def manual_input(task_id: str, body: TaskInput) -> Response:
    try:
        await orchestrator.apply_manual_input(task_id, body)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return Response(status_code=204)


@app.websocket("/ws/tasks/{task_id}")
async def task_ws(websocket: WebSocket, task_id: str):
    try:
        orchestrator.get_task(task_id)
    except KeyError:
        await websocket.close(code=1008)
        return
    try:
        await orchestrator.register_socket(task_id, websocket)
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        orchestrator.unregister_socket(task_id, websocket)


@app.websocket("/ws/tasks/{task_id}/screen")
async def task_screen(websocket: WebSocket, task_id: str):
    try:
        view = orchestrator.get_live_view(task_id)
    except KeyError:
        await websocket.close(code=1008)
        return
    await view.serve(websocket)


# Serve built React frontend if present
_FRONTEND_DIST = Path(ROOT_DIR) / "frontend" / "dist"
if _FRONTEND_DIST.exists():
    assets_dir = _FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        candidate = _FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(_FRONTEND_DIST / "index.html"))
