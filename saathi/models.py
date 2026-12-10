"""Core domain models and state schemas shared across Saathi modules."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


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
    PLAN_REVIEW = "plan_review"
    CLARIFICATION = "clarification"
    LOGIN = "login"
    APPROVAL = "approval"
    SENSITIVE_FIELD = "sensitive_field"
    MISSING_INFO = "missing_info"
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
    proposed_action: dict[str, Any] | None = None
    target_label: str | None = None
    target_box: dict[str, float] | None = None
    superseded: bool = False
    resolved: bool = False
    manual_input_received: bool = False
    approved: bool | None = None
    user_value: str | None = None


class HandoffResponse(BaseModel):
    handoff_id: str
    approved: bool = True
    value: str | None = None
    save_to_vault: bool = False


class TaskInput(BaseModel):
    """One user input event for the browser during a pending handoff."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    handoff_id: str = Field(min_length=1)
    type: Literal["click", "wheel", "key"]
    x: float | None = Field(default=None, ge=0, lt=1200)
    y: float | None = Field(default=None, ge=0, lt=820)
    delta_x: float = 0
    delta_y: float = 0
    key: str | None = None

    @model_validator(mode="after")
    def check_event(self) -> TaskInput:
        if self.type != "wheel" and {"delta_x", "delta_y"}.intersection(self.model_fields_set):
            raise ValueError("Scroll deltas require a wheel event.")
        if self.type in {"click", "wheel"}:
            if self.x is None or self.y is None or self.key is not None:
                raise ValueError("Pointer input requires x and y coordinates and cannot include a key.")
            return self

        if self.x is not None or self.y is not None:
            raise ValueError("Key input cannot include pointer coordinates.")
        named_keys = {
            "Backspace", "Delete", "Enter", "Tab", "Escape", "Home", "End",
            "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "PageUp", "PageDown",
        }
        if self.key not in named_keys and not (self.key and len(self.key) == 1 and self.key.isprintable()):
            raise ValueError("Enter one printable character or a supported editing or navigation key.")
        return self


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
    has_password_prompt: bool = False
    application_review: bool = False
    approval_text: str | None = None
    status_text: str | None = None
    confirmation_reference: str | None = None
    confirmation_text: str | None = None
    result_context: str = ""
    scroll_y: int = 0


class VaultFieldView(BaseModel):
    key: str
    label: str
    category: str
    sensitive: bool = False
    has_value: bool = False
    masked_value: str = ""
    raw_value: str | None = None


class VaultDocumentView(BaseModel):
    key: str
    label: str
    doc_type: str
    available: bool = False
    filename: str | None = None
    status: str = "reference_stub"


class VaultSnapshot(BaseModel):
    is_reference_stub: bool = True
    locked: bool = False
    note: str
    fields: list[VaultFieldView]
    documents: list[VaultDocumentView]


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


class TaskResult(BaseModel):
    outcome: Literal["draft_prepared", "submitted", "approved", "status_checked", "completed", "stopped", "failed"]
    status_text: str
    reference: str | None = None
    next_action: str | None = None


class TaskState(BaseModel):
    id: str
    goal: str
    start_url: str
    mode: ExecutionMode
    status: TaskStatus = TaskStatus.IDLE
    revision: int = 0
    current_step: int = 0
    plan: list[str] = Field(default_factory=list)
    plan_step: int = 0
    can_steer: bool = False
    finish_line: str = ""
    result: TaskResult | None = None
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
