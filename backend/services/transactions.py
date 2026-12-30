"""Cash transaction service for SAPTA PPOB.

This module handles ordinary cashbook entries only. Advance creation/repayment
and provider-deposit pairing are intentionally handled by their own services.
"""
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from psycopg.errors import ForeignKeyViolation, UniqueViolation

from backend.database import get_db
from backend.utils.dates import parse_date
from backend.utils.money import parse_amount
from backend.validators import required_text, optional_text


VALID_TYPES = {"income", "expense"}
MAX_LIMIT = 2000
DEFAULT_LIMIT = 500


class TransactionServiceError(ValueError):
    """Expected business-rule or input validation error."""


def _uuid(value: Any, label: str = "ID transaksi") -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise TransactionServiceError(f"{label} tidak valid.")


def _row_to_dict(row):
    if row is None:
        return None
    return dict(row)


def list_transactions(
    start_date: str | date | None = None,
    end_date: str | date | None = None,
    transaction_type: str | None = None,
    category_id: str | None = None,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
) -> list[dict]:
    """Return cashbook rows with category names, newest first."""
    try:
        limit = int(limit)
        offset = int(offset)
    except (TypeError, ValueError):
        raise TransactionServiceError("Limit dan offset harus berupa angka.")

    if not 1 <= limit <= MAX_LIMIT:
        raise TransactionServiceError(f"Limit harus antara 1 sampai {MAX_LIMIT}.")
    if offset < 0:
        raise TransactionServiceError("Offset tidak boleh negatif.")

    conditions = []
    params = []

    if start_date not in (None, ""):
        conditions.append("t.transaction_date >= %s")
        params.append(parse_date(start_date, "tanggal awal"))

    if end_date not in (None, ""):
        conditions.append("t.transaction_date <= %s")
        params.append(parse_date(end_date, "tanggal akhir"))

    if start_date and end_date:
        if parse_date(start_date, "tanggal awal") > parse_date(end_date, "tanggal akhir"):
            raise TransactionServiceError("Tanggal awal tidak boleh melewati tanggal akhir.")

    if transaction_type not in (None, ""):
        if transaction_type not in VALID_TYPES:
            raise TransactionServiceError("Jenis transaksi harus income atau expense.")
        conditions.append("t.transaction_type = %s")
        params.append(transaction_type)

    if category_id not in (None, ""):
        conditions.append("t.category_id = %s")
        params.append(_uuid(category_id, "ID kategori"))

    where_sql = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    params.extend([limit, offset])

    with get_db() as conn:
        rows = conn.execute(
            f"""
            SELECT
                t.id,
                t.transaction_date,
                t.transaction_type,
                t.category_id,
                c.name AS category_name,
                t.description,
                t.amount,
                t.reference_number,
                t.fund_advance_id,
                t.notes,
                t.created_at
            FROM transactions AS t
            LEFT JOIN categories AS c ON c.id = t.category_id
            {where_sql}
            ORDER BY t.transaction_date DESC, t.created_at DESC, t.id DESC
            LIMIT %s OFFSET %s
            """,
            tuple(params),
        ).fetchall()

    return [_row_to_dict(row) for row in rows]


def create_transaction(data: dict) -> dict:
    """Create one ordinary income/expense entry after validating its category."""
    if not isinstance(data, dict):
        raise TransactionServiceError("Body request harus berupa objek JSON.")

    transaction_type = data.get("transaction_type")
    if transaction_type not in VALID_TYPES:
        raise TransactionServiceError("Jenis transaksi harus income atau expense.")

    try:
        amount = parse_amount(data.get("amount"))
        transaction_date = (
            parse_date(data["transaction_date"], "tanggal transaksi")
            if data.get("transaction_date")
            else date.today()
        )
    except ValueError as exc:
        raise TransactionServiceError(str(exc))

    description = required_text(data, "description", "Keterangan", 500)
    category_id = _uuid(data.get("category_id"), "ID kategori")
    reference_number = optional_text(data, "reference_number", 150)
    notes = optional_text(data, "notes", 2000)

    # Ordinary transaction endpoint must not create or alter an advance repayment.
    if data.get("fund_advance_id"):
        raise TransactionServiceError(
            "Transaksi talangan harus dibuat melalui layanan talangan."
        )

    with get_db() as conn:
        category = conn.execute(
            """
            SELECT id, name, transaction_type
            FROM categories
            WHERE id = %s AND is_active = TRUE
            """,
            (category_id,),
        ).fetchone()

        if not category:
            raise TransactionServiceError("Kategori tidak ditemukan atau tidak aktif.")

        if category["transaction_type"] != transaction_type:
            raise TransactionServiceError(
                "Jenis transaksi tidak sesuai dengan jenis kategori."
            )

        row = conn.execute(
            """
            INSERT INTO transactions (
                transaction_date,
                transaction_type,
                category_id,
                description,
                amount,
                reference_number,
                notes
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING
                id, transaction_date, transaction_type, category_id,
                description, amount, reference_number, fund_advance_id,
                notes, created_at
            """,
            (
                transaction_date,
                transaction_type,
                category_id,
                description,
                amount,
                reference_number,
                notes,
            ),
        ).fetchone()

    result = _row_to_dict(row)
    result["category_name"] = category["name"]
    return result


def delete_transaction(transaction_id: str) -> dict:
    """Delete only an ordinary cashbook row, never an advance-linked row."""
    transaction_id = _uuid(transaction_id)

    with get_db() as conn:
        # Lock the target row to avoid races with another operation.
        row = conn.execute(
            """
            SELECT id, fund_advance_id
            FROM transactions
            WHERE id = %s
            FOR UPDATE
            """,
            (transaction_id,),
        ).fetchone()

        if not row:
            raise TransactionServiceError("Transaksi tidak ditemukan.")

        if row["fund_advance_id"] is not None:
            raise TransactionServiceError(
                "Transaksi pengembalian talangan tidak dapat dihapus melalui menu transaksi biasa."
            )

        initial_advance = conn.execute(
            """
            SELECT id
            FROM fund_advances
            WHERE initial_transaction_id = %s
            LIMIT 1
            """,
            (transaction_id,),
        ).fetchone()

        if initial_advance:
            raise TransactionServiceError(
                "Transaksi ini merupakan pencatatan talangan awal dan tidak boleh dihapus."
            )

        deleted = conn.execute(
            """
            DELETE FROM transactions
            WHERE id = %s
            RETURNING id
            """,
            (transaction_id,),
        ).fetchone()

    return {"id": str(deleted["id"]), "deleted": True}


def transaction_summary(start_date: str | date, end_date: str | date) -> dict:
    """Return income/expense totals for a date interval (inclusive)."""
    start = parse_date(start_date, "tanggal awal")
    end = parse_date(end_date, "tanggal akhir")
    if start > end:
        raise TransactionServiceError("Tanggal awal tidak boleh melewati tanggal akhir.")

    with get_db() as conn:
        row = conn.execute(
            """
            SELECT
                COALESCE(SUM(amount) FILTER (WHERE transaction_type = 'income'), 0) AS income,
                COALESCE(SUM(amount) FILTER (WHERE transaction_type = 'expense'), 0) AS expense,
                COUNT(*) AS transaction_count
            FROM transactions
            WHERE transaction_date >= %s AND transaction_date <= %s
            """,
            (start, end),
        ).fetchone()

    income = Decimal(str(row["income"]))
    expense = Decimal(str(row["expense"]))
    return {
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "total_income": income,
        "total_expense": expense,
        "net": income - expense,
        "transaction_count": int(row["transaction_count"]),
    }
