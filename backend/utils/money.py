
"""Safe money parsing and formatting helpers."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


CENT = Decimal("0.01")


def parse_amount(
    value,
    *,
    allow_zero: bool = False,
) -> Decimal:
    """Parse monetary input into a validated Decimal."""

    if value is None or isinstance(value, bool):
        raise ValueError(
            "Nominal wajib diisi dengan angka yang valid."
        )

    raw = (
        str(value)
        .strip()
        .replace("Rp", "")
        .replace("rp", "")
        .replace(" ", "")
    )

    # Support Indonesian number format:
    # 1.250.000,50
    if "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    elif raw.count(".") > 1:
        raw = raw.replace(".", "")

    try:
        amount = Decimal(raw).quantize(
            CENT,
            rounding=ROUND_HALF_UP,
        )
    except (InvalidOperation, ValueError):
        raise ValueError("Nominal tidak valid.")

    if not amount.is_finite():
        raise ValueError(
            "Nominal harus berupa angka terbatas."
        )

    if amount < 0 or (
        amount == 0 and not allow_zero
    ):
        raise ValueError(
            "Nominal harus lebih besar dari nol."
        )

    return amount


def format_idr(value) -> str:
    """Format a monetary value into Indonesian Rupiah."""

    amount = Decimal(str(value)).quantize(
        CENT,
        rounding=ROUND_HALF_UP,
    )

    whole, fraction = f"{amount:.2f}".split(".")

    grouped = f"{int(whole):,}".replace(",", ".")

    return f"Rp{grouped},{fraction}"
