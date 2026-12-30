
"""Date parsing helpers using the business timezone."""

from datetime import date, datetime
from zoneinfo import ZoneInfo


BUSINESS_TZ = ZoneInfo("Asia/Jakarta")


def today_local() -> date:
    """Return the current date in the business timezone."""
    return datetime.now(BUSINESS_TZ).date()


def parse_date(
    value,
    field_name: str = "tanggal",
) -> date:
    """Parse and validate a date value."""

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"{field_name.capitalize()} wajib diisi."
        )

    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise ValueError(
            f"Format {field_name} harus YYYY-MM-DD."
        )
