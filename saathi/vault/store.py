"""Authenticated encrypted confirmed profile store and OS key providers."""

from __future__ import annotations

import base64
import json
import os
import sys
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import keyring
from keyring.errors import KeyringError, NoKeyringError
from pydantic import ValidationError

from saathi.models import (
    PROFILE_SCHEMA_VERSION,
    ApprovedCustomKeySpec,
    ConfirmedProfile,
)
from saathi.vault.registry import FieldRegistry, empty_profile, is_key_occupied

ENVELOPE_VERSION = 1
KEYRING_SERVICE_NAME = "saathi.vault"
_NONCE_BYTES = 12
_KEY_BYTES = 32


class VaultStorageError(Exception):
    """Recoverable diagnostic for encrypted profile storage failures."""

    code: str = "vault_storage_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code


class KeyProviderUnavailableError(VaultStorageError):
    code = "keyring_unavailable"


class MissingVaultKeyError(VaultStorageError):
    code = "missing_vault_key"


class UnsupportedEnvelopeError(VaultStorageError):
    code = "unsupported_envelope_version"


class UnsupportedSchemaError(VaultStorageError):
    code = "unsupported_schema_version"


class VaultCorruptError(VaultStorageError):
    code = "vault_corrupt"


class ConcurrentWriterError(VaultStorageError):
    code = "concurrent_writer"


class VaultWriteError(VaultStorageError):
    code = "vault_write_failed"


class StaleRevisionError(VaultStorageError):
    code = "stale_revision"


class KeyProvider(Protocol):
    """Retrieves and registers the per-profile 256-bit key without a vault password."""

    @property
    def backend_name(self) -> str:
        ...

    def check_available(self) -> None:
        ...

    def get_key(self, profile_id: str) -> bytes | None:
        ...

    def set_key(self, profile_id: str, key: bytes) -> None:
        ...


class InMemoryKeyProvider:
    """Injectable key provider for automated tests."""

    def __init__(
        self,
        initial_keys: dict[str, bytes] | None = None,
        *,
        available: bool = True,
        fail_on_set: bool = False,
    ) -> None:
        self._keys: dict[str, bytes] = dict(initial_keys or {})
        self.available = available
        self.fail_on_set = fail_on_set

    @property
    def backend_name(self) -> str:
        return "in_memory"

    def check_available(self) -> None:
        if not self.available:
            raise KeyProviderUnavailableError("Injected key provider is marked unavailable.")

    def get_key(self, profile_id: str) -> bytes | None:
        self.check_available()
        return self._keys.get(profile_id)

    def set_key(self, profile_id: str, key: bytes) -> None:
        self.check_available()
        if self.fail_on_set:
            raise KeyProviderUnavailableError("Injected key provider failed to persist key.")
        if len(key) != _KEY_BYTES:
            raise ValueError("Encryption key must be 32 bytes.")
        self._keys[profile_id] = key

    def delete_key(self, profile_id: str) -> None:
        self._keys.pop(profile_id, None)


def _is_usable_keyring_backend(backend: object) -> bool:
    mod = type(backend).__module__.lower()
    name = type(backend).__name__.lower()
    if "fail" in mod or "null" in mod or "plaintext" in mod or "plaintext" in name:
        return False
    sub_backends = getattr(backend, "backends", None)
    if sub_backends is not None:
        return any(_is_usable_keyring_backend(sub) for sub in sub_backends)
    return True


class OSKeyringKeyProvider:
    """OS credential store adapter (Windows Credential Manager / Linux Secret Service)."""

    def __init__(self, service_name: str = KEYRING_SERVICE_NAME) -> None:
        self._service_name = service_name

    @property
    def backend_name(self) -> str:
        kr = keyring.get_keyring()
        return f"{type(kr).__module__}.{type(kr).__name__}"

    def check_available(self) -> None:
        try:
            kr = keyring.get_keyring()
        except Exception as exc:
            raise KeyProviderUnavailableError(f"OS credential service could not be queried: {exc}") from exc
        if not _is_usable_keyring_backend(kr):
            raise KeyProviderUnavailableError(
                f"No supported OS credential store backend is active (found {self.backend_name})."
            )

    def get_key(self, profile_id: str) -> bytes | None:
        self.check_available()
        account = f"profile:{profile_id}"
        try:
            encoded = keyring.get_password(self._service_name, account)
        except (NoKeyringError, KeyringError, Exception) as exc:
            raise KeyProviderUnavailableError(f"Failed to read key from OS credential store: {exc}") from exc
        if encoded is None:
            return None
        try:
            raw = base64.urlsafe_b64decode(encoded.encode("ascii"))
        except Exception as exc:
            raise VaultCorruptError("Stored OS credential key is malformed.") from exc
        if len(raw) != _KEY_BYTES:
            raise VaultCorruptError("Stored OS credential key has unexpected length.")
        return raw

    def set_key(self, profile_id: str, key: bytes) -> None:
        self.check_available()
        if len(key) != _KEY_BYTES:
            raise ValueError("Encryption key must be 32 bytes.")
        account = f"profile:{profile_id}"
        encoded = base64.urlsafe_b64encode(key).decode("ascii")
        try:
            keyring.set_password(self._service_name, account, encoded)
            readback = keyring.get_password(self._service_name, account)
        except (NoKeyringError, KeyringError, Exception) as exc:
            raise KeyProviderUnavailableError(f"Failed to save key to OS credential store: {exc}") from exc
        if readback != encoded:
            raise KeyProviderUnavailableError("OS credential store did not retain the registered vault key.")


def default_vault_dir() -> Path:
    """Return the per-OS-user application-data directory for Saathi."""
    override = os.environ.get("SAATHI_VAULT_DIR", "").strip()
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "Saathi"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Saathi"
    base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return base / "saathi"


def default_profile_path() -> Path:
    return default_vault_dir() / "profile.enc"


@dataclass(frozen=True)
class InsertBatchResult:
    added_fields: tuple[str, ...]
    skipped_existing: tuple[str, ...]
    added_custom_keys: tuple[str, ...]
    revision: int
    changed: bool


class _FileWriterLock:
    """Cross-process advisory exclusive lock on a sidecar `.lock` file."""

    def __init__(self, lock_path: Path) -> None:
        self._lock_path = lock_path
        self._fd: int | None = None

    def acquire(self) -> None:
        if self._fd is not None:
            return
        try:
            self._lock_path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(self._lock_path), os.O_CREAT | os.O_RDWR, 0o600)
        except OSError as exc:
            raise VaultWriteError(f"Could not access vault storage directory: {exc}") from exc
        try:
            if sys.platform == "win32":
                import msvcrt

                if os.fstat(fd).st_size == 0:
                    os.write(fd, b"0")
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            os.close(fd)
            raise ConcurrentWriterError(
                "Another Saathi controller instance already holds the profile writer lock."
            ) from exc
        self._fd = fd

    def release(self) -> None:
        if self._fd is None:
            return
        fd = self._fd
        self._fd = None
        try:
            if sys.platform == "win32":
                import msvcrt

                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


class EncryptedProfileStore:
    """Single-writer AES-256-GCM encrypted confirmed profile store."""

    def __init__(
        self,
        profile_path: Path | None = None,
        key_provider: KeyProvider | None = None,
    ) -> None:
        self.profile_path = profile_path or default_profile_path()
        self.key_provider: KeyProvider = key_provider or OSKeyringKeyProvider()
        self._write_lock = threading.RLock()
        self._file_lock = _FileWriterLock(self.profile_path.with_name(f"{self.profile_path.name}.lock"))
        self._opened = False
        self._profile_id: str | None = None
        self._key: bytes | None = None
        self._profile: ConfirmedProfile = empty_profile()

    def __enter__(self) -> EncryptedProfileStore:
        self.open()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    @property
    def is_open(self) -> bool:
        return self._opened

    @property
    def revision(self) -> int:
        return self._profile.revision

    @staticmethod
    def _aad(envelope_version: int, profile_id: str) -> bytes:
        return f"saathi-vault-envelope:v{envelope_version}:{profile_id}".encode("utf-8")

    def open(self) -> ConfirmedProfile:
        """Automatically open or initialize the encrypted profile under the OS user account."""
        with self._write_lock:
            if self._opened:
                return self._profile.model_copy(deep=True)
            self._file_lock.acquire()
            try:
                self.key_provider.check_available()
                if self.profile_path.exists():
                    profile_id, key, profile = self._load_existing()
                else:
                    profile_id = uuid.uuid4().hex
                    key = AESGCM.generate_key(bit_length=256)
                    # Durably register the key before writing the first ciphertext.
                    self.key_provider.set_key(profile_id, key)
                    profile = empty_profile()
                    self._persist_atomic(profile_id, key, profile)

                self._profile_id = profile_id
                self._key = key
                self._profile = profile
                self._opened = True
                return self._profile.model_copy(deep=True)
            except Exception:
                self._file_lock.release()
                raise

    def close(self) -> None:
        with self._write_lock:
            self._opened = False
            self._key = None
            self._profile_id = None
            self._file_lock.release()

    def _require_open(self) -> tuple[str, bytes]:
        if not self._opened or self._profile_id is None or self._key is None:
            raise VaultStorageError("Profile store is not open.", code="vault_unavailable")
        return self._profile_id, self._key

    def snapshot(self) -> ConfirmedProfile:
        with self._write_lock:
            self._require_open()
            return self._profile.model_copy(deep=True)

    def registry(self) -> FieldRegistry:
        with self._write_lock:
            self._require_open()
            return FieldRegistry(self._profile.approved_custom_keys)

    def _load_existing(self) -> tuple[str, bytes, ConfirmedProfile]:
        try:
            raw_text = self.profile_path.read_text(encoding="utf-8")
            envelope = json.loads(raw_text)
        except Exception as exc:
            raise VaultCorruptError(f"Profile envelope could not be parsed: {exc}") from exc

        if not isinstance(envelope, dict):
            raise VaultCorruptError("Profile envelope must be a JSON object.")

        version = envelope.get("envelope_version")
        if version != ENVELOPE_VERSION:
            raise UnsupportedEnvelopeError(f"Unsupported vault envelope version: {version!r}.")

        if envelope.get("alg") != "AES-256-GCM":
            raise UnsupportedEnvelopeError(f"Unsupported vault cipher: {envelope.get('alg')!r}.")

        profile_id = envelope.get("profile_id")
        nonce_b64 = envelope.get("nonce")
        ct_b64 = envelope.get("ciphertext")
        if not all(isinstance(x, str) and x for x in (profile_id, nonce_b64, ct_b64)):
            raise VaultCorruptError("Profile envelope is missing required fields.")

        key = self.key_provider.get_key(profile_id)
        if key is None:
            raise MissingVaultKeyError(
                f"Encryption key for profile '{profile_id}' is missing from the OS credential store."
            )

        try:
            nonce = base64.b64decode(nonce_b64.encode("ascii"), validate=True)
            ciphertext = base64.b64decode(ct_b64.encode("ascii"), validate=True)
        except Exception as exc:
            raise VaultCorruptError("Profile envelope contains invalid base64 payload.") from exc

        if len(nonce) != _NONCE_BYTES:
            raise VaultCorruptError("Profile envelope nonce has invalid length.")

        try:
            plaintext = AESGCM(key).decrypt(nonce, ciphertext, self._aad(ENVELOPE_VERSION, profile_id))
        except InvalidTag as exc:
            raise VaultCorruptError("Profile envelope failed authentication or used a wrong key.") from exc

        try:
            payload = json.loads(plaintext.decode("utf-8"))
        except Exception as exc:
            raise VaultCorruptError(f"Decrypted profile payload is not valid UTF-8 JSON: {exc}") from exc

        if not isinstance(payload, dict):
            raise VaultCorruptError("Decrypted profile payload must be a JSON object.")
        schema_version = payload.get("schema_version")
        if schema_version != PROFILE_SCHEMA_VERSION:
            raise UnsupportedSchemaError(f"Unsupported profile schema version: {schema_version!r}.")

        try:
            profile = ConfirmedProfile.model_validate(payload)
            FieldRegistry(profile.approved_custom_keys)
        except (ValidationError, ValueError) as exc:
            raise VaultCorruptError(f"Decrypted profile failed schema validation: {exc}") from exc

        return profile_id, key, profile

    def _persist_atomic(self, profile_id: str, key: bytes, profile: ConfirmedProfile) -> None:
        self.profile_path.parent.mkdir(parents=True, exist_ok=True)
        serialized = profile.model_dump_json().encode("utf-8")
        nonce = os.urandom(_NONCE_BYTES)
        ciphertext = AESGCM(key).encrypt(nonce, serialized, self._aad(ENVELOPE_VERSION, profile_id))
        envelope = {
            "envelope_version": ENVELOPE_VERSION,
            "alg": "AES-256-GCM",
            "profile_id": profile_id,
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        }
        tmp_path = self.profile_path.with_name(f".{self.profile_path.name}.{uuid.uuid4().hex}.tmp")
        try:
            fd = os.open(str(tmp_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(envelope, handle, separators=(",", ":"))
                    handle.flush()
                    os.fsync(handle.fileno())
            except Exception:
                raise
            os.replace(str(tmp_path), str(self.profile_path))
        except Exception as exc:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise VaultWriteError(f"Failed to persist encrypted profile: {exc}") from exc

    def insert_if_absent(
        self,
        fields: dict[str, str],
        approved_custom_keys: dict[str, ApprovedCustomKeySpec] | None = None,
    ) -> InsertBatchResult:
        """Atomically approve custom keys and insert confirmed values only for absent keys."""
        with self._write_lock:
            profile_id, key = self._require_open()
            candidate = self._profile.model_copy(deep=True)
            next_custom = dict(candidate.approved_custom_keys)
            added_custom: list[str] = []

            if approved_custom_keys:
                pre_registry = FieldRegistry(next_custom)
                for custom_key, spec in approved_custom_keys.items():
                    if custom_key in next_custom:
                        continue
                    pre_registry.validate_new_custom_key(custom_key, spec.label)
                    next_custom[custom_key] = spec
                    added_custom.append(custom_key)
                    pre_registry = FieldRegistry(next_custom)

            next_registry = FieldRegistry(next_custom)
            next_fields = dict(candidate.fields)
            added_fields: list[str] = []
            skipped_existing: list[str] = []

            for field_key, raw_value in fields.items():
                if not next_registry.is_known(field_key):
                    raise KeyError(f"Field '{field_key}' is not in the approved registry.")
                validated = next_registry.validate_value(field_key, raw_value)
                if is_key_occupied(candidate, field_key):
                    skipped_existing.append(field_key)
                    continue
                next_fields[field_key] = validated
                added_fields.append(field_key)

            if not added_fields and not added_custom:
                return InsertBatchResult(
                    added_fields=(),
                    skipped_existing=tuple(skipped_existing),
                    added_custom_keys=(),
                    revision=candidate.revision,
                    changed=False,
                )

            next_profile = ConfirmedProfile(
                schema_version=PROFILE_SCHEMA_VERSION,
                revision=candidate.revision + 1,
                fields=next_fields,
                approved_custom_keys=next_custom,
            )
            self._persist_atomic(profile_id, key, next_profile)
            self._profile = next_profile
            return InsertBatchResult(
                added_fields=tuple(added_fields),
                skipped_existing=tuple(skipped_existing),
                added_custom_keys=tuple(added_custom),
                revision=next_profile.revision,
                changed=True,
            )

    def update_field(self, field_key: str, value: str, *, expected_revision: int) -> ConfirmedProfile:
        """Explicit manual edit with optimistic revision checking."""
        with self._write_lock:
            profile_id, key = self._require_open()
            if expected_revision != self._profile.revision:
                raise StaleRevisionError(
                    f"Profile revision changed (expected {expected_revision}, current {self._profile.revision})."
                )
            registry = FieldRegistry(self._profile.approved_custom_keys)
            validated = registry.validate_value(field_key, value)
            if self._profile.fields.get(field_key) == validated:
                return self._profile.model_copy(deep=True)

            next_fields = dict(self._profile.fields)
            next_fields[field_key] = validated
            next_profile = ConfirmedProfile(
                schema_version=PROFILE_SCHEMA_VERSION,
                revision=self._profile.revision + 1,
                fields=next_fields,
                approved_custom_keys=dict(self._profile.approved_custom_keys),
            )
            self._persist_atomic(profile_id, key, next_profile)
            self._profile = next_profile
            return self._profile.model_copy(deep=True)

    def clear_field(self, field_key: str, *, expected_revision: int) -> ConfirmedProfile:
        """Explicitly remove a saved field value with revision checking."""
        with self._write_lock:
            profile_id, key = self._require_open()
            if expected_revision != self._profile.revision:
                raise StaleRevisionError(
                    f"Profile revision changed (expected {expected_revision}, current {self._profile.revision})."
                )
            registry = FieldRegistry(self._profile.approved_custom_keys)
            if not registry.is_known(field_key):
                raise KeyError(f"Unknown vault field '{field_key}'.")
            if field_key not in self._profile.fields:
                return self._profile.model_copy(deep=True)

            next_fields = dict(self._profile.fields)
            next_fields.pop(field_key, None)
            next_profile = ConfirmedProfile(
                schema_version=PROFILE_SCHEMA_VERSION,
                revision=self._profile.revision + 1,
                fields=next_fields,
                approved_custom_keys=dict(self._profile.approved_custom_keys),
            )
            self._persist_atomic(profile_id, key, next_profile)
            self._profile = next_profile
            return self._profile.model_copy(deep=True)
