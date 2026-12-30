    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Nominal tidak valid.")

    if not amount.is_finite():
        raise ValueError("Nominal tidak valid.")

    if amount < 0 or (amount == 0 and not allow_zero):
        raise ValueError("Nominal harus lebih besar dari nol.")

    if amount.as_tuple().exponent < -2:
        raise ValueError("Nominal maksimal memiliki dua angka desimal.")

    return amount.quantize(Decimal("0.01"))


def parse_date(value):
    if not value:
        return datetime.now(JAKARTA).date()

    try:
        return date.fromisoformat(str(value))
    except (ValueError, TypeError):
        raise ValueError("Format tanggal harus YYYY-MM-DD.")


def required_text(value, field, max_length=500):
    result = str(value or "").strip()

    if not result:
        raise ValueError(f"{field} wajib diisi.")

    if len(result) > max_length:
        raise ValueError(f"{field} terlalu panjang.")

    return result


def get_db():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL belum dikonfigurasi.")

    return psycopg.connect(
