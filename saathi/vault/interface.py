"""Personal information vault contract and reference stub.

Privacy rule:
- `get_llm_context()` exposes ONLY field keys, labels, and document keys.
- Raw values are resolved locally inside the Playwright action executor
  and are never included in prompts sent to inference workers.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from saathi.models import VaultDocumentView, VaultFieldView, VaultSnapshot


class VaultProvider(Protocol):
    """Contract that the real encrypted local vault will implement later."""

    def get_llm_context(self) -> tuple[list[str], list[str]]:
        """Return (available_profile_keys, available_document_keys) without raw values."""

    def has_field(self, key: str) -> bool:
        ...

    def is_sensitive(self, key: str) -> bool:
        ...

    def resolve_field(self, key: str) -> str:
        ...

    def set_field(self, key: str, value: str) -> None:
        ...

    def has_document(self, doc_key: str) -> bool:
        ...

    def resolve_document_path(self, doc_key: str) -> Path:
        ...

    def get_snapshot(self, include_raw: bool = False) -> VaultSnapshot:
        ...


@dataclass
class _FieldSpec:
    label: str
    category: str
    sensitive: bool
    value: str = ""


@dataclass
class _DocSpec:
    label: str
    doc_type: str
    filename: str
    available: bool = True


def _mask_value(value: str, sensitive: bool) -> str:
    if not value:
        return "(not set)"
    if not sensitive and len(value) <= 32:
        return "•" * min(len(value), 8)
    visible = value[-4:] if len(value) > 4 else ""
    return f"{'•' * 6}{visible}"


class ReferenceVault:
    """In-memory reference vault stub for outer-interface wiring and testing.

    Replace this class with the encrypted local vault implementation once ready.
    """

    def __init__(self, scratch_dir: Path | None = None) -> None:
        self._locked = False
        self._scratch_dir = scratch_dir or (Path(__file__).resolve().parent.parent.parent / "vault_data" / "ref_docs")
        self._fields: dict[str, _FieldSpec] = {
            "full_name": _FieldSpec("Applicant Full Name", "Identity", False, "Aarav Sharma"),
            "father_or_husband_name": _FieldSpec("Father / Husband Name", "Family", False, "Rajesh Sharma"),
            "date_of_birth": _FieldSpec("Date of Birth", "Identity", True, "1999-05-14"),
            "gender": _FieldSpec("Gender", "Identity", False, "Male"),
            "mobile_number": _FieldSpec("Mobile Number", "Contact", True, "9876543210"),
            "email": _FieldSpec("Email Address", "Contact", False, "aarav.sharma@example.in"),
            "address_line": _FieldSpec("Residential Address", "Address", True, "14 MG Road, Indiranagar"),
            "district": _FieldSpec("District", "Address", False, "Bengaluru Urban"),
            "state": _FieldSpec("State", "Address", False, "Karnataka"),
            "pincode": _FieldSpec("PIN Code", "Address", False, "560038"),
            "occupation": _FieldSpec("Occupation", "Income", False, "Salaried"),
            "annual_family_income": _FieldSpec("Annual Family Income (INR)", "Income", True, "180000"),
            "purpose": _FieldSpec("Purpose of Certificate", "Application", False, ""),
        }
        self._documents: dict[str, _DocSpec] = {
            "aadhaar_card": _DocSpec("Aadhaar Card (Identity & Address)", "identity_proof", "aadhaar_reference.txt", True),
            "income_proof": _DocSpec("Salary Slip / Income Proof", "income_proof", "income_proof_reference.txt", True),
            "self_declaration": _DocSpec("Signed Self-Declaration", "declaration", "self_declaration_reference.txt", True),
        }

    def get_llm_context(self) -> tuple[list[str], list[str]]:
        return list(self._fields.keys()), [k for k, d in self._documents.items() if d.available]

    def has_field(self, key: str) -> bool:
        spec = self._fields.get(key)
        return bool(spec and spec.value.strip())

    def is_sensitive(self, key: str) -> bool:
        spec = self._fields.get(key)
        return bool(spec and spec.sensitive)

    def resolve_field(self, key: str) -> str:
        if self._locked:
            raise PermissionError("Vault is locked.")
        spec = self._fields.get(key)
        if not spec or not spec.value.strip():
            raise KeyError(f"Vault field '{key}' is missing or empty.")
        return spec.value

    def set_field(self, key: str, value: str) -> None:
        if key in self._fields:
            self._fields[key].value = value.strip()
        else:
            self._fields[key] = _FieldSpec(label=key.replace("_", " ").title(), category="Custom", sensitive=True, value=value.strip())

    def has_document(self, doc_key: str) -> bool:
        spec = self._documents.get(doc_key)
        return bool(spec and spec.available)

    def resolve_document_path(self, doc_key: str) -> Path:
        if self._locked:
            raise PermissionError("Vault is locked.")
        spec = self._documents.get(doc_key)
        if not spec or not spec.available:
            raise KeyError(f"Document '{doc_key}' is not available in vault.")
        self._scratch_dir.mkdir(parents=True, exist_ok=True)
        doc_path = self._scratch_dir / spec.filename
        if not doc_path.exists():
            doc_path.write_text(
                f"SAATHI REFERENCE DOCUMENT PLACEHOLDER\nDocument Key: {doc_key}\nType: {spec.doc_type}\n",
                encoding="utf-8",
            )
        return doc_path

    def get_snapshot(self, include_raw: bool = False) -> VaultSnapshot:
        fields = [
            VaultFieldView(
                key=key,
                label=spec.label,
                category=spec.category,
                sensitive=spec.sensitive,
                has_value=bool(spec.value.strip()),
                masked_value=_mask_value(spec.value, spec.sensitive),
                raw_value=spec.value if include_raw else None,
            )
            for key, spec in self._fields.items()
        ]
        documents = [
            VaultDocumentView(
                key=key,
                label=spec.label,
                doc_type=spec.doc_type,
                available=spec.available,
                filename=spec.filename,
                status="reference_stub",
            )
            for key, spec in self._documents.items()
        ]
        return VaultSnapshot(
            is_reference_stub=True,
            locked=self._locked,
            note="Reference Vault Stub active. Values stay local and only field/document keys are exposed to AI workers.",
            fields=fields,
            documents=documents,
        )
