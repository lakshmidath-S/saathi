"""FastAPI application exposing Saathi's REST, WebSocket, vault, and simulated portal routes."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from saathi.config import ROOT_DIR, WORKERS_CONFIG_PATH, load_workers, save_workers
from saathi.models import HandoffResponse, TaskStartRequest, VaultFieldType, WorkerNode
from saathi.orchestrator import TaskOrchestrator
from saathi.policy import PolicyEngine
from saathi.portals import LOCAL_URL, PRACTICE_URL, default_portal
from saathi.sim_portal import router as sim_portal_router
from saathi.vault.documents import DeclaredUploadFile, DocumentLimits, DocumentSessionError
from saathi.vault.provider import LocalVaultProvider
from saathi.vault.review import ConfirmBatchRequest, ReviewGroupDecision
from saathi.vault.store import (
    KeyProvider,
    StaleRevisionError,
    VaultStorageError,
    VaultWriteError,
)
from saathi.workers import WorkerRouter


class WorkerUpdateRequest(BaseModel):
    host_url: str | None = None
    model: str | None = None
    enabled: bool | None = None


class VaultFieldUpdateRequest(BaseModel):
    value: str = ""
    expected_revision: int
    clear: bool = False


class ChatMessageRequest(BaseModel):
    text: str


class BatchFileDeclareRequest(BaseModel):
    display_name: str
    declared_size: int
    mime_type: str | None = None


class BatchCreateRequest(BaseModel):
    files: list[BatchFileDeclareRequest]


class BatchExtractRequest(BaseModel):
    retry_failed_only: bool = True


class ReviewDecisionBody(BaseModel):
    group_id: str
    action: str
    option_id: str | None = None
    edited_value: str | None = None
    target_key: str | None = None
    custom_key: str | None = None
    custom_label: str | None = None
    custom_type: VaultFieldType | None = None
    custom_sensitive: bool | None = None
    approve_key_only: bool = False


class BatchConfirmRequestBody(BaseModel):
    review_generation: int
    idempotency_key: str | None = None
    decisions: list[ReviewDecisionBody] = Field(default_factory=list)


class DocumentRoleRequest(BaseModel):
    doc_role: str | None = None


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def create_app(
    *,
    profile_path: Path | None = None,
    key_provider: KeyProvider | None = None,
    workers: list[WorkerNode] | None = None,
    worker_settings_path: Path = WORKERS_CONFIG_PATH,
    limits: DocumentLimits | None = None,
    vault_provider: LocalVaultProvider | None = None,
) -> FastAPI:
    worker_router = WorkerRouter(workers if workers is not None else load_workers())
    vault = vault_provider or LocalVaultProvider(
        router=worker_router,
        profile_path=profile_path,
        key_provider=key_provider,
        limits=limits,
    )
    policy_engine = PolicyEngine()
    orchestrator = TaskOrchestrator(vault=vault, router=worker_router, policy=policy_engine)

    @asynccontextmanager
    async def lifespan(_fastapi_app: FastAPI):
        vault.startup()
        try:
            yield
        finally:
            await orchestrator.shutdown()
            await vault.shutdown()

    fastapi_app = FastAPI(title="Saathi Control Plane", version="0.1.0", lifespan=lifespan)
    fastapi_app.state.vault = vault
    fastapi_app.state.worker_router = worker_router
    fastapi_app.state.policy_engine = policy_engine
    fastapi_app.state.orchestrator = orchestrator

    fastapi_app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    fastapi_app.include_router(sim_portal_router)

    @fastapi_app.get("/api/health")
    async def health() -> dict:
        return {"status": "ok", "service": "saathi"}

    @fastapi_app.get("/api/portals")
    async def get_portals():
        return {"default_url": default_portal(), "practice_url": PRACTICE_URL, "local_url": LOCAL_URL}

    @fastapi_app.get("/api/workers")
    async def list_workers(ping: bool = False):
        if ping:
            return await worker_router.ping_all()
        return worker_router.list_workers()

    @fastapi_app.post("/api/workers/ping")
    async def ping_workers():
        return await worker_router.ping_all()

    @fastapi_app.put("/api/workers/{worker_id}")
    async def update_worker(worker_id: str, body: WorkerUpdateRequest):
        try:
            updated = worker_router.update_worker(
                worker_id,
                host_url=body.host_url,
                model=body.model,
                enabled=body.enabled,
            )
            save_workers(worker_router.list_workers(), path=worker_settings_path)
            return updated
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @fastapi_app.get("/api/vault")
    async def get_vault(response: Response):
        _no_store(response)
        return vault.get_snapshot(include_raw=False)

    @fastapi_app.post("/api/vault/retry")
    async def retry_vault_open(response: Response):
        _no_store(response)
        vault.startup()
        return vault.get_snapshot(include_raw=False)

    @fastapi_app.get("/api/vault/fields/{key}")
    async def get_vault_field(key: str, response: Response):
        _no_store(response)
        try:
            return vault.get_field_detail(key)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except VaultStorageError as exc:
            return JSONResponse(
                status_code=503,
                content={"code": exc.code, "detail": str(exc)},
                headers={"Cache-Control": "no-store"},
            )

    @fastapi_app.put("/api/vault/fields/{key}")
    async def update_vault_field(key: str, body: VaultFieldUpdateRequest, response: Response):
        _no_store(response)
        try:
            return vault.update_field_manual(
                key,
                body.value,
                expected_revision=body.expected_revision,
                clear=body.clear,
            )
        except StaleRevisionError as exc:
            current_rev = vault.store.revision if vault.store.is_open else 0
            return JSONResponse(
                status_code=409,
                content={"code": exc.code, "detail": str(exc), "current_revision": current_rev},
                headers={"Cache-Control": "no-store"},
            )
        except VaultWriteError as exc:
            return JSONResponse(
                status_code=500,
                content={"code": exc.code, "detail": str(exc)},
                headers={"Cache-Control": "no-store"},
            )
        except VaultStorageError as exc:
            return JSONResponse(
                status_code=503,
                content={"code": exc.code, "detail": str(exc)},
                headers={"Cache-Control": "no-store"},
            )
        except KeyError as exc:
            return JSONResponse(
                status_code=404,
                content={"code": "unknown_field", "detail": str(exc)},
                headers={"Cache-Control": "no-store"},
            )
        except ValueError as exc:
            return JSONResponse(
                status_code=422,
                content={"code": "invalid_field_value", "detail": str(exc)},
                headers={"Cache-Control": "no-store"},
            )

    @fastapi_app.post("/api/vault/batches")
    async def create_vault_batch(body: BatchCreateRequest, response: Response):
        _no_store(response)
        try:
            batch, docs = vault.documents.register_batch(
                [
                    DeclaredUploadFile(
                        display_name=f.display_name,
                        declared_size=f.declared_size,
                        reported_mime=f.mime_type,
                    )
                    for f in body.files
                ]
            )
            return {
                "batch_id": batch.batch_id,
                "session_id": batch.session_id,
                "files": [
                    {
                        "doc_id": d.doc_id,
                        "order_index": d.order_index,
                        "display_name": d.display_name,
                        "declared_size": d.declared_size,
                        "status": d.status,
                    }
                    for d in docs
                ],
            }
        except DocumentSessionError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"code": exc.code, "detail": str(exc)},
                headers={"Cache-Control": "no-store"},
            )

    @fastapi_app.put("/api/vault/batches/{batch_id}/files/{file_id}")
    async def upload_vault_batch_file(batch_id: str, file_id: str, request: Request, response: Response):
        _no_store(response)
        content_type = request.headers.get("content-type")
        try:
            doc = await vault.documents.accept_upload_stream(
                batch_id,
                file_id,
                request.stream(),
                mime_type=content_type,
            )
            return {
                "batch_id": batch_id,
                "doc_id": doc.doc_id,
                "display_name": doc.display_name,
                "mime_type": doc.mime_type,
                "size_bytes": doc.size_bytes,
                "page_count": doc.page_count,
                "status": doc.status,
                "error_code": doc.error_code,
                "error_message": doc.error_message,
            }
        except DocumentSessionError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"code": exc.code, "detail": str(exc)},
                headers={"Cache-Control": "no-store"},
            )

    @fastapi_app.post("/api/vault/batches/{batch_id}/extract")
    async def start_vault_batch_extraction(
        batch_id: str,
        response: Response,
        body: BatchExtractRequest | None = None,
    ):
        _no_store(response)
        retry_failed_only = body.retry_failed_only if body is not None else True
        try:
            await vault.reviews.start_extraction(batch_id, retry_failed_only=retry_failed_only)
            return vault.reviews.get_batch_status_payload(batch_id)
        except DocumentSessionError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"code": exc.code, "detail": str(exc)},
                headers={"Cache-Control": "no-store"},
            )

    @fastapi_app.get("/api/vault/batches/{batch_id}")
    async def get_vault_batch(batch_id: str, response: Response):
        _no_store(response)
        try:
            return vault.reviews.get_batch_status_payload(batch_id)
        except DocumentSessionError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"code": exc.code, "detail": str(exc)},
                headers={"Cache-Control": "no-store"},
            )

    @fastapi_app.get("/api/vault/documents/{doc_id}/pages/{page}")
    async def get_vault_document_page_preview(doc_id: str, page: int):
        try:
            prepared = vault.documents.get_page_preview(doc_id, page)
            return Response(
                content=prepared.preview_bytes,
                media_type=prepared.preview_mime,
                headers={"Cache-Control": "no-store"},
            )
        except DocumentSessionError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"code": exc.code, "detail": str(exc)},
                headers={"Cache-Control": "no-store"},
            )

    @fastapi_app.put("/api/vault/documents/{doc_id}/role")
    async def set_vault_document_role(doc_id: str, body: DocumentRoleRequest, response: Response):
        _no_store(response)
        try:
            doc = vault.documents.set_document_role(doc_id, body.doc_role)
            return {"doc_id": doc.doc_id, "doc_role": doc.doc_role}
        except DocumentSessionError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"code": exc.code, "detail": str(exc)},
                headers={"Cache-Control": "no-store"},
            )

    @fastapi_app.post("/api/vault/batches/{batch_id}/confirm")
    async def confirm_vault_batch(batch_id: str, body: BatchConfirmRequestBody, response: Response):
        _no_store(response)
        if not vault.storage_ready:
            return JSONResponse(
                status_code=503,
                content={
                    "code": vault.storage_error_code or "vault_unavailable",
                    "detail": vault.storage_error_message or "Encrypted profile storage is unavailable.",
                },
                headers={"Cache-Control": "no-store"},
            )
        try:
            decisions = tuple(
                ReviewGroupDecision(
                    group_id=d.group_id,
                    action=d.action,  # type: ignore[arg-type]
                    option_id=d.option_id,
                    edited_value=d.edited_value,
                    target_key=d.target_key,
                    custom_key=d.custom_key,
                    custom_label=d.custom_label,
                    custom_type=d.custom_type,
                    custom_sensitive=d.custom_sensitive,
                    approve_key_only=d.approve_key_only,
                )
                for d in body.decisions
            )
            result = vault.reviews.confirm_review(
                batch_id,
                ConfirmBatchRequest(
                    review_generation=body.review_generation,
                    idempotency_key=body.idempotency_key,
                    decisions=decisions,
                ),
            )
            return {
                "confirmation_id": result.confirmation_id,
                "batch_id": result.batch_id,
                "profile_revision": result.profile_revision,
                "added_fields": list(result.added_fields),
                "added_custom_keys": list(result.added_custom_keys),
                "skipped_existing": list(result.skipped_existing),
                "skipped_by_user": list(result.skipped_by_user),
                "dismissed": list(result.dismissed),
                "rejected": list(result.rejected),
                "unresolved_group_ids": list(result.unresolved_group_ids),
                "unresolved_count": result.unresolved_count,
                "vault": vault.get_snapshot(include_raw=False).model_dump(mode="json"),
            }
        except DocumentSessionError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"code": exc.code, "detail": str(exc)},
                headers={"Cache-Control": "no-store"},
            )
        except VaultWriteError as exc:
            return JSONResponse(
                status_code=500,
                content={"code": exc.code, "detail": str(exc)},
                headers={"Cache-Control": "no-store"},
            )
        except VaultStorageError as exc:
            return JSONResponse(
                status_code=503,
                content={"code": exc.code, "detail": str(exc)},
                headers={"Cache-Control": "no-store"},
            )

    @fastapi_app.delete("/api/vault/batches/{batch_id}")
    async def cancel_vault_batch(batch_id: str, response: Response):
        _no_store(response)
        try:
            await vault.reviews.cancel_batch(batch_id)
            return vault.reviews.get_batch_status_payload(batch_id)
        except DocumentSessionError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"code": exc.code, "detail": str(exc)},
                headers={"Cache-Control": "no-store"},
            )

    @fastapi_app.delete("/api/vault/documents/{doc_id}")
    async def delete_vault_document(doc_id: str, response: Response):
        _no_store(response)
        try:
            vault.reviews.remove_document(doc_id)
            return {"removed_doc_id": doc_id, "vault": vault.get_snapshot(include_raw=False).model_dump(mode="json")}
        except DocumentSessionError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"code": exc.code, "detail": str(exc)},
                headers={"Cache-Control": "no-store"},
            )

    @fastapi_app.get("/api/tasks/active")
    async def get_active_task():
        return orchestrator.get_active_task()

    @fastapi_app.post("/api/tasks")
    async def start_task(req: TaskStartRequest):
        try:
            return await orchestrator.start_task(req)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @fastapi_app.get("/api/tasks/{task_id}")
    async def get_task(task_id: str):
        try:
            return orchestrator.get_task(task_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @fastapi_app.post("/api/tasks/{task_id}/messages")
    async def send_message(task_id: str, body: ChatMessageRequest):
        try:
            return await orchestrator.send_chat_followup(task_id, body.text)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @fastapi_app.post("/api/tasks/{task_id}/handoff")
    async def resolve_handoff(task_id: str, reply: HandoffResponse):
        try:
            return await orchestrator.submit_handoff(task_id, reply)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @fastapi_app.post("/api/tasks/{task_id}/stop")
    async def master_stop(task_id: str):
        try:
            return await orchestrator.stop_task(task_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @fastapi_app.websocket("/ws/tasks/{task_id}")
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

    # Serve built React frontend if present (always registered after API routes)
    frontend_dist = Path(ROOT_DIR) / "frontend" / "dist"
    if frontend_dist.exists():
        assets_dir = frontend_dist / "assets"
        if assets_dir.exists():
            fastapi_app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @fastapi_app.get("/{full_path:path}")
        async def serve_spa(full_path: str):
            candidate = frontend_dist / full_path
            if full_path and candidate.is_file():
                return FileResponse(str(candidate))
            return FileResponse(str(frontend_dist / "index.html"))

    return fastapi_app


app = create_app()
vault = app.state.vault
worker_router = app.state.worker_router
policy_engine = app.state.policy_engine
orchestrator = app.state.orchestrator
