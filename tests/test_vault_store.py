"""Tests for the shared vault field registry, schema, and encrypted store (V1.1 & V1.2)."""

import base64
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import keyring.backends.fail
from pydantic import ValidationError

from saathi.models import ApprovedCustomKeySpec, ConfirmedProfile, PROFILE_SCHEMA_VERSION
from saathi.vault import (
    ConcurrentWriterError,
    EncryptedProfileStore,
    FieldRegistry,
    InMemoryKeyProvider,
    KeyProviderUnavailableError,
    MissingVaultKeyError,
    OSKeyringKeyProvider,
    PREDEFINED_FIELDS,
    ReferenceVault,
    StaleRevisionError,
    UnsupportedEnvelopeError,
    UnsupportedSchemaError,
    VaultCorruptError,
    VaultWriteError,
    empty_profile,
    is_key_occupied,
)

EXPECTED_13_KEYS = (
    "full_name",
    "father_or_husband_name",
    "date_of_birth",
    "gender",
    "mobile_number",
    "email",
    "address_line",
    "district",
    "state",
    "pincode",
    "occupation",
    "annual_family_income",
    "purpose",
)


class RegistryAndSchemaTests(unittest.TestCase):
    def test_all_13_predefined_names_are_recognized_and_compatible_with_reference_vault(self):
        registry = FieldRegistry()
        self.assertEqual(tuple(registry.predefined_keys()), EXPECTED_13_KEYS)
        self.assertEqual(len(PREDEFINED_FIELDS), 13)
        for key in EXPECTED_13_KEYS:
            with self.subTest(key=key):
                self.assertTrue(registry.is_known(key))
                self.assertIsNotNone(registry.get(key))

        with tempfile.TemporaryDirectory() as tmp:
            ref = ReferenceVault(scratch_dir=Path(tmp))
            profile_keys, _ = ref.get_llm_context()
            self.assertEqual(tuple(profile_keys), EXPECTED_13_KEYS)
            snap = ref.get_snapshot(include_raw=False)
            self.assertTrue(snap.is_reference_stub)
            self.assertEqual(tuple(f.key for f in snap.fields), EXPECTED_13_KEYS)

    def test_new_profile_has_zero_occupied_fields_even_with_declared_custom_keys(self):
        profile = empty_profile()
        self.assertEqual(profile.schema_version, PROFILE_SCHEMA_VERSION)
        self.assertEqual(profile.revision, 0)
        self.assertEqual(profile.fields, {})
        for key in EXPECTED_13_KEYS:
            self.assertFalse(is_key_occupied(profile, key))

        profile_with_decl = ConfirmedProfile(
            schema_version=1,
            revision=1,
            fields={},
            approved_custom_keys={
                "custom_membership_code": ApprovedCustomKeySpec(
                    label="Membership code",
                    type="text",
                    sensitive=True,
                )
            },
        )
        self.assertFalse(is_key_occupied(profile_with_decl, "custom_membership_code"))

    def test_identifiers_preserve_leading_zeros_and_iso_dates_are_enforced(self):
        registry = FieldRegistry(
            approved_custom_keys={
                "custom_membership_code": ApprovedCustomKeySpec(
                    label="Membership code",
                    type="text",
                    sensitive=True,
                )
            }
        )
        pin = registry.validate_value("pincode", "056001")
        phone = registry.validate_value("mobile_number", "0987654321")
        member = registry.validate_value("custom_membership_code", "0007")
        dob = registry.validate_value("date_of_birth", "1999-05-14")

        self.assertEqual(pin, "056001")
        self.assertEqual(phone, "0987654321")
        self.assertEqual(member, "0007")
        self.assertEqual(dob, "1999-05-14")

        profile = ConfirmedProfile(
            schema_version=1,
            revision=1,
            fields={
                "pincode": pin,
                "mobile_number": phone,
                "custom_membership_code": member,
                "date_of_birth": dob,
            },
            approved_custom_keys={
                "custom_membership_code": ApprovedCustomKeySpec(label="Membership code", type="text", sensitive=True)
            },
        )
        restored = ConfirmedProfile.model_validate_json(profile.model_dump_json())
        self.assertEqual(restored.fields["pincode"], "056001")
        self.assertEqual(restored.fields["mobile_number"], "0987654321")
        self.assertEqual(restored.fields["custom_membership_code"], "0007")

        with self.assertRaises(ValueError):
            registry.validate_value("date_of_birth", "04/05/1999")

    def test_drafts_documents_previews_and_raw_responses_are_outside_persisted_schema(self):
        for forbidden_key in ("drafts", "documents", "previews", "page_evidence", "raw_responses", "unapproved_keys"):
            with self.subTest(forbidden_key=forbidden_key):
                with self.assertRaises(ValidationError):
                    ConfirmedProfile.model_validate({
                        "schema_version": 1,
                        "revision": 0,
                        "fields": {},
                        "approved_custom_keys": {},
                        forbidden_key: {"unexpected": True},
                    })

        with self.assertRaises(ValidationError):
            ConfirmedProfile.model_validate({
                "schema_version": 1,
                "revision": 1,
                "fields": {"full_name": "   "},
                "approved_custom_keys": {},
            })

    def test_alias_resolution_and_custom_key_collision_rules(self):
        registry = FieldRegistry()
        self.assertEqual(registry.resolve_alias("Applicant Name"), "full_name")
        self.assertEqual(registry.resolve_alias("DOB"), "date_of_birth")
        self.assertEqual(registry.resolve_alias("PIN Code"), "pincode")
        self.assertEqual(registry.propose_custom_key("Membership Code"), "custom_membership_code")

        with self.assertRaises(ValueError):
            registry.validate_new_custom_key("membership_code", "Membership code")
        with self.assertRaises(ValueError):
            registry.validate_new_custom_key("custom_dob", "DOB")
        with self.assertRaises(ValueError):
            registry.validate_new_custom_key("custom_extra_pin", "PIN Code")


class EncryptedStoreTests(unittest.TestCase):
    def test_automatic_reopen_no_plaintext_canary_and_leading_zeros(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile_path = Path(tmp) / "profile.enc"
            keys = InMemoryKeyProvider()
            canary = "CANARY_SYNTHETIC_HOLDER_987654321"

            with EncryptedProfileStore(profile_path, keys) as store:
                opened = store.open()
                self.assertEqual(opened.fields, {})
                self.assertEqual(opened.revision, 0)

                res = store.insert_if_absent(
                    {
                        "full_name": canary,
                        "pincode": "00501",
                        "custom_membership_code": "0007",
                    },
                    approved_custom_keys={
                        "custom_membership_code": ApprovedCustomKeySpec(
                            label="Membership code",
                            type="text",
                            sensitive=True,
                        )
                    },
                )
                self.assertTrue(res.changed)
                self.assertEqual(res.revision, 1)
                self.assertEqual(set(res.added_fields), {"full_name", "pincode", "custom_membership_code"})

                # Insert-if-absent skips already occupied keys, even with differing values.
                noop = store.insert_if_absent({"full_name": "DIFFERENT PERSON", "pincode": "99999"})
                self.assertFalse(noop.changed)
                self.assertEqual(noop.revision, 1)
                self.assertEqual(set(noop.skipped_existing), {"full_name", "pincode"})

            # Check every file on disk for absence of plaintext canary or secret values.
            for file_path in Path(tmp).rglob("*"):
                if file_path.is_file():
                    raw = file_path.read_bytes()
                    self.assertNotIn(canary.encode("utf-8"), raw)
                    self.assertNotIn(b"00501", raw)
                    self.assertNotIn(b"custom_membership_code", raw)

            # Reopen automatically in a fresh store instance with the same key provider.
            with EncryptedProfileStore(profile_path, keys) as reopened_store:
                reopened = reopened_store.snapshot()
                self.assertEqual(reopened.revision, 1)
                self.assertEqual(reopened.fields["full_name"], canary)
                self.assertEqual(reopened.fields["pincode"], "00501")
                self.assertEqual(reopened.fields["custom_membership_code"], "0007")
                self.assertIn("custom_membership_code", reopened.approved_custom_keys)

    def test_missing_key_wrong_key_tampering_and_unsupported_versions_preserve_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile_path = Path(tmp) / "profile.enc"
            keys = InMemoryKeyProvider()

            with EncryptedProfileStore(profile_path, keys) as store:
                store.insert_if_absent({"full_name": "SYNTHETIC HOLDER"})

            original_bytes = profile_path.read_bytes()
            envelope = json.loads(original_bytes.decode("utf-8"))
            profile_id = envelope["profile_id"]
            real_key = keys.get_key(profile_id)
            assert real_key is not None

            # 1. Missing key must fail and NEVER silently replace key or file.
            empty_keys = InMemoryKeyProvider()
            with self.assertRaises(MissingVaultKeyError):
                EncryptedProfileStore(profile_path, empty_keys).open()
            self.assertEqual(profile_path.read_bytes(), original_bytes)
            self.assertIsNone(empty_keys.get_key(profile_id))

            # 2. Wrong key must fail authentication and preserve file.
            wrong_keys = InMemoryKeyProvider({profile_id: AESGCM.generate_key(bit_length=256)})
            with self.assertRaises(VaultCorruptError):
                EncryptedProfileStore(profile_path, wrong_keys).open()
            self.assertEqual(profile_path.read_bytes(), original_bytes)

            # 3. Tampered ciphertext must fail authentication and preserve file.
            tampered_ct = dict(envelope)
            ct_raw = bytearray(base64.b64decode(envelope["ciphertext"]))
            ct_raw[0] ^= 0xFF
            tampered_ct["ciphertext"] = base64.b64encode(bytes(ct_raw)).decode("ascii")
            profile_path.write_text(json.dumps(tampered_ct), encoding="utf-8")
            with self.assertRaises(VaultCorruptError):
                EncryptedProfileStore(profile_path, keys).open()

            # 4. Unsupported envelope version must fail cleanly.
            bad_env = dict(envelope, envelope_version=99)
            profile_path.write_text(json.dumps(bad_env), encoding="utf-8")
            with self.assertRaises(UnsupportedEnvelopeError):
                EncryptedProfileStore(profile_path, keys).open()

            # 5. Unsupported inner schema_version must fail cleanly.
            nonce = os.urandom(12)
            aad = f"saathi-vault-envelope:v1:{profile_id}".encode("utf-8")
            bad_inner = json.dumps({"schema_version": 99, "revision": 0, "fields": {}, "approved_custom_keys": {}}).encode("utf-8")
            bad_schema_env = dict(
                envelope,
                nonce=base64.b64encode(nonce).decode("ascii"),
                ciphertext=base64.b64encode(AESGCM(real_key).encrypt(nonce, bad_inner, aad)).decode("ascii"),
            )
            profile_path.write_text(json.dumps(bad_schema_env), encoding="utf-8")
            with self.assertRaises(UnsupportedSchemaError):
                EncryptedProfileStore(profile_path, keys).open()

            # Restore valid original bytes and confirm it still opens.
            profile_path.write_bytes(original_bytes)
            with EncryptedProfileStore(profile_path, keys) as restored:
                self.assertEqual(restored.snapshot().fields["full_name"], "SYNTHETIC HOLDER")

    def test_failed_write_preserves_last_readable_ciphertext_and_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile_path = Path(tmp) / "profile.enc"
            keys = InMemoryKeyProvider()

            with EncryptedProfileStore(profile_path, keys) as store:
                store.insert_if_absent({"full_name": "INITIAL HOLDER"})
                good_bytes = profile_path.read_bytes()
                self.assertEqual(store.revision, 1)

                with patch("saathi.vault.store.os.replace", side_effect=OSError("simulated disk error")):
                    with self.assertRaises(VaultWriteError):
                        store.update_field("full_name", "FAILED EDIT", expected_revision=1)

                # In-memory revision and on-disk ciphertext remain intact.
                self.assertEqual(store.revision, 1)
                self.assertEqual(store.snapshot().fields["full_name"], "INITIAL HOLDER")
                self.assertEqual(profile_path.read_bytes(), good_bytes)
                # No orphaned temp files remain.
                self.assertEqual(
                    [p.name for p in Path(tmp).iterdir()],
                    ["profile.enc", "profile.enc.lock"],
                )

    def test_concurrent_writer_lock_and_optimistic_revision_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile_path = Path(tmp) / "profile.enc"
            keys = InMemoryKeyProvider()

            with EncryptedProfileStore(profile_path, keys) as primary:
                primary.insert_if_absent({"full_name": "FIRST HOLDER"})

                # A second controller store cannot acquire the writer lock concurrently.
                secondary = EncryptedProfileStore(profile_path, keys)
                with self.assertRaises(ConcurrentWriterError):
                    secondary.open()

                # Concurrent thread updates using the same stale revision: exactly one wins.
                outcomes: list[str] = []
                lock = threading.Lock()
                barrier = threading.Barrier(2)

                def attempt_edit(new_name: str) -> None:
                    barrier.wait()
                    try:
                        primary.update_field("full_name", new_name, expected_revision=1)
                        with lock:
                            outcomes.append(f"ok:{new_name}")
                    except StaleRevisionError:
                        with lock:
                            outcomes.append("stale")

                t1 = threading.Thread(target=attempt_edit, args=("EDITED ONE",))
                t2 = threading.Thread(target=attempt_edit, args=("EDITED TWO",))
                t1.start()
                t2.start()
                t1.join()
                t2.join()

                self.assertEqual(len(outcomes), 2)
                self.assertEqual(outcomes.count("stale"), 1)
                self.assertEqual(primary.revision, 2)

    def test_key_provider_unavailable_blocks_initial_write_and_os_adapter(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile_path = Path(tmp) / "profile.enc"
            unavailable = InMemoryKeyProvider(available=False)
            with self.assertRaises(KeyProviderUnavailableError):
                EncryptedProfileStore(profile_path, unavailable).open()
            self.assertFalse(profile_path.exists())

            fail_set = InMemoryKeyProvider(fail_on_set=True)
            with self.assertRaises(KeyProviderUnavailableError):
                EncryptedProfileStore(profile_path, fail_set).open()
            self.assertFalse(profile_path.exists())

            # OSKeyringKeyProvider explicitly rejects fail.Keyring instead of storing plaintext.
            adapter = OSKeyringKeyProvider()
            with patch("saathi.vault.store.keyring.get_keyring", return_value=keyring.backends.fail.Keyring()):
                with self.assertRaises(KeyProviderUnavailableError):
                    adapter.check_available()

            # Mock a functioning OS keyring backend (Secret Service / Windows Credential Locker shape).
            mem_keyring: dict[tuple[str, str], str] = {}

            class _MockOSBackend:
                pass

            def fake_set(service: str, account: str, secret: str) -> None:
                mem_keyring[(service, account)] = secret

            def fake_get(service: str, account: str) -> str | None:
                return mem_keyring.get((service, account))

            with (
                patch("saathi.vault.store.keyring.get_keyring", return_value=_MockOSBackend()),
                patch("saathi.vault.store.keyring.set_password", side_effect=fake_set),
                patch("saathi.vault.store.keyring.get_password", side_effect=fake_get),
            ):
                with EncryptedProfileStore(profile_path, adapter) as store:
                    store.insert_if_absent({"full_name": "KEYRING HOLDER"})
                with EncryptedProfileStore(profile_path, adapter) as reopened:
                    self.assertEqual(reopened.snapshot().fields["full_name"], "KEYRING HOLDER")
