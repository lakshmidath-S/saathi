"""Predefined field definitions, custom-key validation, and profile schema helpers."""

from __future__ import annotations

import re
from datetime import date

from saathi.models import (
    PROFILE_SCHEMA_VERSION,
    ApprovedCustomKeySpec,
    ConfirmedProfile,
    FieldDefinition,
    VaultFieldType,
)

CUSTOM_KEY_PATTERN = re.compile(r"^custom_[a-z][a-z0-9_]{1,56}$")
_ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def _normalize_token(text: str) -> str:
    return _NON_ALNUM.sub(" ", text.strip().lower()).strip()


PREDEFINED_FIELDS: tuple[FieldDefinition, ...] = (
    FieldDefinition(
        key="full_name",
        label="Applicant Full Name",
        category="Identity",
        type="text",
        sensitive=False,
        aliases=["name", "applicant name", "applicant full name", "full name", "candidate name", "holder name"],
        role_hints=["applicant", "identity"],
    ),
    FieldDefinition(
        key="father_or_husband_name",
        label="Father / Husband Name",
        category="Family",
        type="text",
        sensitive=False,
        aliases=[
            "father name",
            "fathers name",
            "father's name",
            "husband name",
            "father husband name",
            "father or husband name",
            "guardian name",
            "parent name",
        ],
        role_hints=["relative", "guardian"],
    ),
    FieldDefinition(
        key="date_of_birth",
        label="Date of Birth",
        category="Identity",
        type="date",
        sensitive=True,
        aliases=["dob", "birth date", "date of birth"],
        role_hints=["applicant", "identity"],
    ),
    FieldDefinition(
        key="gender",
        label="Gender",
        category="Identity",
        type="select",
        sensitive=False,
        aliases=["sex", "gender"],
        options=["Male", "Female", "Other"],
        role_hints=["applicant", "identity"],
    ),
    FieldDefinition(
        key="mobile_number",
        label="Mobile Number",
        category="Contact",
        type="tel",
        sensitive=True,
        aliases=["mobile", "mobile no", "mobile number", "phone", "phone number", "contact number"],
        role_hints=["contact"],
    ),
    FieldDefinition(
        key="email",
        label="Email Address",
        category="Contact",
        type="email",
        sensitive=False,
        aliases=["email", "e mail", "email address", "email id"],
        role_hints=["contact"],
    ),
    FieldDefinition(
        key="address_line",
        label="Residential Address",
        category="Address",
        type="text",
        sensitive=True,
        aliases=[
            "address",
            "residential address",
            "current address",
            "permanent address",
            "street address",
            "address line",
        ],
        role_hints=["address"],
    ),
    FieldDefinition(
        key="district",
        label="District",
        category="Address",
        type="text",
        sensitive=False,
        aliases=["district", "dist"],
        role_hints=["address"],
    ),
    FieldDefinition(
        key="state",
        label="State",
        category="Address",
        type="text",
        sensitive=False,
        aliases=["state", "province", "state ut"],
        role_hints=["address"],
    ),
    FieldDefinition(
        key="pincode",
        label="PIN Code",
        category="Address",
        type="text",
        sensitive=False,
        aliases=["pin", "pin code", "pincode", "postal code", "zip", "zip code"],
        validation_pattern=r"^[0-9]{4,6}(?:-[0-9]{2,4})?$",
        role_hints=["address"],
    ),
    FieldDefinition(
        key="occupation",
        label="Occupation",
        category="Income",
        type="select",
        sensitive=False,
        aliases=["occupation", "profession", "employment", "work"],
        options=["Salaried", "Self-Employed", "Agriculture", "Student"],
        role_hints=["income"],
    ),
    FieldDefinition(
        key="annual_family_income",
        label="Annual Family Income (INR)",
        category="Income",
        type="number",
        sensitive=True,
        aliases=["annual family income", "family income", "annual income", "yearly income", "total family income"],
        validation_pattern=r"^[0-9]+(?:\.[0-9]+)?$",
        role_hints=["income"],
    ),
    FieldDefinition(
        key="purpose",
        label="Purpose of Certificate",
        category="Application",
        type="text",
        sensitive=False,
        aliases=["purpose", "purpose of certificate", "purpose of income certificate", "application purpose", "reason"],
        role_hints=["application"],
    ),
)

PREDEFINED_FIELD_MAP: dict[str, FieldDefinition] = {f.key: f for f in PREDEFINED_FIELDS}


def empty_profile() -> ConfirmedProfile:
    """Create a fresh confirmed profile with zero occupied fields."""
    return ConfirmedProfile(
        schema_version=PROFILE_SCHEMA_VERSION,
        revision=0,
        fields={},
        approved_custom_keys={},
    )


def is_key_occupied(profile: ConfirmedProfile, key: str) -> bool:
    """Return True only if `key` has a confirmed, non-empty string value."""
    val = profile.fields.get(key)
    return isinstance(val, str) and bool(val.strip())


class FieldRegistry:
    """Combines the 13 predefined definitions with user-approved custom definitions."""

    def __init__(self, approved_custom_keys: dict[str, ApprovedCustomKeySpec] | None = None) -> None:
        self._definitions: dict[str, FieldDefinition] = dict(PREDEFINED_FIELD_MAP)
        if approved_custom_keys:
            for key, spec in approved_custom_keys.items():
                self.validate_custom_key_format(key)
                if key in PREDEFINED_FIELD_MAP:
                    raise ValueError(f"Custom key '{key}' collides with a predefined key.")
                self._definitions[key] = FieldDefinition(
                    key=key,
                    label=spec.label,
                    category=spec.category,
                    type=spec.type,
                    sensitive=spec.sensitive,
                    aliases=list(spec.aliases),
                    role_hints=list(spec.role_hints),
                    is_custom=True,
                )

    def get(self, key: str) -> FieldDefinition | None:
        return self._definitions.get(key)

    def is_known(self, key: str) -> bool:
        return key in self._definitions

    def is_sensitive(self, key: str) -> bool:
        defn = self._definitions.get(key)
        return defn.sensitive if defn else True

    def list_definitions(self) -> list[FieldDefinition]:
        return list(self._definitions.values())

    def all_keys(self) -> list[str]:
        return list(self._definitions.keys())

    def predefined_keys(self) -> list[str]:
        return [f.key for f in PREDEFINED_FIELDS]

    def custom_keys(self) -> list[str]:
        return [k for k, d in self._definitions.items() if d.is_custom]

    def resolve_alias(self, name_or_label: str) -> str | None:
        """Map a key name, label, or known spelling variant to its canonical key."""
        raw = name_or_label.strip()
        if not raw:
            return None
        if raw in self._definitions:
            return raw
        norm = _normalize_token(raw)
        if not norm:
            return None
        for defn in self._definitions.values():
            candidates = [defn.key, defn.label, *defn.aliases]
            if any(_normalize_token(c) == norm for c in candidates):
                return defn.key
        return None

    @staticmethod
    def validate_custom_key_format(key: str) -> None:
        if not isinstance(key, str) or len(key) > 64 or not CUSTOM_KEY_PATTERN.fullmatch(key):
            raise ValueError(
                f"Custom key '{key}' must match '^custom_[a-z][a-z0-9_]{{1,56}}$' and be <= 64 chars."
            )

    def propose_custom_key(self, label: str) -> str:
        """Generate a collision-free `custom_<slug>` identifier from a human label."""
        slug = _NON_ALNUM.sub("_", label.strip().lower()).strip("_")
        if not slug or not slug[0].isalpha():
            slug = f"field_{slug}" if slug else "field"
        base = f"custom_{slug[:50]}"
        candidate = base
        suffix = 2
        while candidate in self._definitions:
            tag = f"_{suffix}"
            candidate = f"{base[:64 - len(tag)]}{tag}"
            suffix += 1
        return candidate

    def validate_new_custom_key(self, key: str, label: str) -> None:
        """Validate a new custom key name and label against format and collision rules."""
        self.validate_custom_key_format(key)
        cleaned_label = label.strip()
        if not cleaned_label:
            raise ValueError("Custom key label cannot be empty.")
        if key in self._definitions:
            raise ValueError(f"Key '{key}' already exists.")
        if self.resolve_alias(cleaned_label) is not None:
            existing = self.resolve_alias(cleaned_label)
            raise ValueError(f"Label '{cleaned_label}' collides with existing field '{existing}'.")
        if self.resolve_alias(key.removeprefix("custom_")) is not None:
            existing = self.resolve_alias(key.removeprefix("custom_"))
            raise ValueError(f"Custom key '{key}' collides with existing field '{existing}'.")

    def validate_value(self, key: str, value: str) -> str:
        """Validate and normalize a confirmed value while preserving identifier strings."""
        defn = self._definitions.get(key)
        if defn is None:
            raise KeyError(f"Unknown vault field '{key}'.")
        if not isinstance(value, str):
            raise ValueError(f"Value for '{key}' must be a string.")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError(f"Value for '{key}' cannot be empty.")

        field_type: VaultFieldType = defn.type
        if field_type == "date":
            if not _ISO_DATE_PATTERN.fullmatch(cleaned):
                raise ValueError(f"Date value for '{key}' must use unambiguous ISO format YYYY-MM-DD.")
            date.fromisoformat(cleaned)
        elif field_type == "email":
            if not _EMAIL_PATTERN.fullmatch(cleaned):
                raise ValueError(f"Email value for '{key}' is invalid.")
        elif field_type == "tel":
            if any(ch.isalpha() for ch in cleaned):
                raise ValueError(f"Phone number for '{key}' cannot contain letters.")
            digits = [ch for ch in cleaned if ch.isdigit()]
            if len(digits) < 6 or len(digits) > 15:
                raise ValueError(f"Phone number for '{key}' must contain 6 to 15 digits.")
        elif field_type == "number":
            if defn.validation_pattern and not re.fullmatch(defn.validation_pattern, cleaned):
                raise ValueError(f"Numeric value for '{key}' must be digits (with optional decimal).")
        elif defn.validation_pattern and not re.fullmatch(defn.validation_pattern, cleaned):
            raise ValueError(f"Value for '{key}' does not match expected format.")

        return cleaned
