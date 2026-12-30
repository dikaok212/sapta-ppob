
"""Reusable request validation helpers."""

import uuid
from typing import Any


def require_json_object(data: Any) -> dict:
    """Ensure request body is a JSON object."""
    if not isinstance(data, dict):
        raise ValueError("Body request harus berupa objek JSON.")
    return data


def required_text(
    data: dict,
    key: str,
    label: str,
    max_length: int = 500,
) -> str:
    """Validate a required text field."""
    value = data.get(key)

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} wajib diisi.")

    value = value.strip()

    if len(value) > max_length:
        raise ValueError(
            f"{label} maksimal {max_length} karakter."
        )

    return value


def optional_text(
    data: dict,
    key: str,
    max_length: int = 2000,
):
    """Validate an optional text field."""
    value = data.get(key)

    if value is None:
        return None

    if not isinstance(value, str):
        raise ValueError(f"{key} harus berupa teks.")

    value = value.strip()

    if len(value) > max_length:
        raise ValueError(
            f"{key} maksimal {max_length} karakter."
        )

    return value or None


def required_uuid(
    data: dict,
    key: str,
    label: str,
) -> str:
    """Validate and normalize a UUID field."""
    value = data.get(key)

    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError(f"{label} tidak valid.")
