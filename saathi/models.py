"""Core domain models and state schemas shared across Saathi modules."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class WorkerRole(str, Enum):
    REASONING = "reasoning"
    VISION = "vision"


class WorkerStatus(str, Enum):
    UNKNOWN = "unknown"
    ONLINE = "online"
    OFFLINE = "offline"
    BUSY = "busy"


class WorkerNode(BaseModel):
    """Represents one dedicated machine serving one specialized local model."""

    id: str
    name: str
    role: WorkerRole
    host_url: str
    model: str
    enabled: bool = True
    status: WorkerStatus = WorkerStatus.UNKNOWN
    latency_ms: int | None = None
    last_error: str | None = None


class ExecutionMode(str, Enum):
    WORKERS = "workers"
    UI_DEMO = "ui_demo"


class TaskStatus(str, Enum):
    IDLE = "idle"
    RUNNING = "running"
    AWAITING_HANDOFF = "awaiting_handoff"
    STOPPED = "stopped"
    COMPLETED = "completed"
    FAILED = "failed"


class HandoffType(str, Enum):
    APPROVAL = "approval"
    SENSITIVE_FIELD = "sensitive_field"
    MISSING_INFO = "missing_info"
    MISSING_DOCUMENT = "missing_document"
    OTP = "otp"
    CAPTCHA = "captcha"
    LEGAL_DECLARATION = "legal_declaration"
    FINAL_SUBMIT = "final_submit"


class HandoffRequest(BaseModel):
    """Structured pause point requiring explicit human input or approval."""

    id: str
    type: HandoffType
    title: str
    description: str
    field_key: str | None = None
    doc_role: str | None = None
    selected_doc_id: str | None = None
    available_documents: list[dict[str, Any]] = Field(default_factory=list)
    proposed_action: dict[str, Any] | None = None
    target_label: str | None = None
    resolved: bool = False
    approved: bool | None = None
    user_value: str | None = None


class HandoffResponse(BaseModel):
    handoff_id: str
    approved: bool = True
    value: str | None = None
    save_to_vault: bool = False
    doc_id: str | None = None
    save_role: bool = False


class ChatMessage(BaseModel):
    id: str
    sender: Literal["user", "saathi", "system"]
    text: str
    timestamp: str = Field(default_factory=utc_now_iso)
    worker_role: WorkerRole | None = None
    handoff: HandoffRequest | None = None


class DOMElement(BaseModel):
    index: int
    tag: str
    type: str | None = None
    name: str | None = None
    id: str | None = None
    label: str = ""
    placeholder: str | None = None
    value: str | None = None
    disabled: bool = False
    required: bool = False
    frame_index: int = 0


class PageSignals(BaseModel):
    url: str = ""
    title: str = ""
    has_otp_prompt: bool = False
    has_captcha: bool = False
    confirmation_reference: str | None = None
    confirmation_text: str | None = None
    result_context: str = ""
    scroll_y: int = 0


VaultFieldType = Literal["text", "date", "number", "tel", "email", "select"]
PROFILE_SCHEMA_VERSION = 1


class FieldDefinition(BaseModel):
    """Typed metadata for a predefined or approved custom vault field."""

    model_config = ConfigDict(extra="forbid")

    key: str
    label: str
    category: str = "General"
    type: VaultFieldType = "text"
    sensitive: bool = False
    aliases: list[str] = Field(default_factory=list)
    validation_pattern: str | None = None
    options: list[str] = Field(default_factory=list)
    role_hints: list[str] = Field(default_factory=list)
    is_custom: bool = False


class ApprovedCustomKeySpec(BaseModel):
    """Persisted definition for a user-approved custom profile key."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=80)
    type: VaultFieldType = "text"
    sensitive: bool = True
    category: str = Field(default="Custom", min_length=1, max_length=40)
    aliases: list[str] = Field(default_factory=list)
    role_hints: list[str] = Field(default_factory=list)

    @field_validator("label", "category")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Value cannot be blank.")
        return cleaned


class ConfirmedProfile(BaseModel):
    """Persisted confirmed profile schema (no drafts, documents, or previews)."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = Field(default=PROFILE_SCHEMA_VERSION, ge=1)
    revision: int = Field(default=0, ge=0)
    fields: dict[str, str] = Field(default_factory=dict)
    approved_custom_keys: dict[str, ApprovedCustomKeySpec] = Field(default_factory=dict)

    @field_validator("fields")
    @classmethod
    def _validate_fields(cls, value: dict[str, str]) -> dict[str, str]:
        cleaned: dict[str, str] = {}
        for k, v in value.items():
            if not isinstance(k, str) or not k.strip():
                raise ValueError("Field key must be a non-empty string.")
            if not isinstance(v, str) or not v.strip():
                raise ValueError(f"Confirmed value for '{k}' must be a non-empty string.")
            cleaned[k] = v.strip()
        return cleaned


class KnownKeyCandidate(BaseModel):
    """Vision extraction candidate matching a known profile key."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, max_length=64)
    value: str = Field(min_length=1, max_length=500)
    source_label: str = Field(min_length=1, max_length=120)
    evidence: str = Field(min_length=1, max_length=300)


class SuggestedKeyCandidate(BaseModel):
    """Vision extraction candidate proposing a new concept outside known keys."""

    model_config = ConfigDict(extra="forbid")

    suggested_label: str = Field(min_length=1, max_length=80)
    suggested_type: VaultFieldType = "text"
    value: str = Field(min_length=1, max_length=500)
    source_label: str = Field(min_length=1, max_length=120)
    evidence: str = Field(min_length=1, max_length=300)


RawVisionCandidate = KnownKeyCandidate | SuggestedKeyCandidate


class RawVisionPageResponse(BaseModel):
    """Structured output returned by the vision worker for one document page."""

    model_config = ConfigDict(extra="forbid")

    candidates: list[RawVisionCandidate] = Field(max_length=40)


class VaultFieldView(BaseModel):
    key: str
    label: str
    category: str
    sensitive: bool = False
    has_value: bool = False
    masked_value: str = ""
    raw_value: str | None = None
    type: VaultFieldType = "text"
    is_custom: bool = False


class VaultDocumentView(BaseModel):
    key: str
    label: str
    doc_type: str
    available: bool = False
    filename: str | None = None
    status: str = "reference_stub"
    doc_id: str | None = None
    batch_id: str | None = None
    display_name: str | None = None
    mime_type: str | None = None
    size_bytes: int = 0
    page_count: int = 0
    doc_role: str | None = None
    error_code: str | None = None
    error_message: str | None = None


class VaultLimitsView(BaseModel):
    max_files_per_batch: int
    max_file_bytes: int
    max_session_bytes: int
    max_pages_per_file: int
    accepted_types: list[str] = Field(default_factory=lambda: ["application/pdf", "image/jpeg", "image/png"])


class VaultSnapshot(BaseModel):
    document_provider: str = "ollama"
    is_reference_stub: bool = False
    locked: bool = False
    note: str
    session_id: str = ""
    storage_ready: bool = True
    storage_status: Literal["ready", "unavailable"] = "ready"
    storage_error_code: str | None = None
    storage_error_message: str | None = None
    key_backend: str = ""
    revision: int = 0
    active_batches: list[str] = Field(default_factory=list)
    limits: VaultLimitsView | None = None
    fields: list[VaultFieldView]
    documents: list[VaultDocumentView]


class VaultFieldDetail(BaseModel):
    key: str
    label: str
    category: str
    type: VaultFieldType = "text"
    sensitive: bool = False
    is_custom: bool = False
    has_value: bool = False
    value: str = ""
    revision: int = 0


class TaskStartRequest(BaseModel):
    goal: str
    start_url: str | None = None
    mode: ExecutionMode = ExecutionMode.WORKERS


class StepLog(BaseModel):
    step: int
    worker_role: WorkerRole | None = None
    action: dict[str, Any]
    outcome: str
    timestamp: str = Field(default_factory=utc_now_iso)


class TaskState(BaseModel):
    id: str
    goal: str
    start_url: str
    mode: ExecutionMode
    status: TaskStatus = TaskStatus.IDLE
    revision: int = 0
    current_step: int = 0
    max_steps: int = 25
    active_worker: WorkerRole | None = None
    current_url: str = ""
    page_title: str = ""
    screenshot_b64: str | None = None
    dom_elements: list[DOMElement] = Field(default_factory=list)
    messages: list[ChatMessage] = Field(default_factory=list)
    pending_handoff: HandoffRequest | None = None
    step_logs: list[StepLog] = Field(default_factory=list)
    confirmation_reference: str | None = None
    error: str | None = None
