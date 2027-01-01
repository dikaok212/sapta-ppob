
"""Fund advance service for SAPTA PPOB.

A fund advance is recorded as cash income when funds enter PPOB cash.
Repayments are recorded as cash expenses and linked to the advance record.
All paired database writes happen in one PostgreSQL transaction.
"""

from decimal import Decimal
from typing import Any
from uuid import UUID

from backend.database import get_db
from backend.utils.dates import parse_date, today_local
from backend.utils.money import parse_amount
from backend.validators import optional_text, required_text


class AdvanceServiceError(ValueError):
    """Expected business-rule or input validation error."""


def _uuid(value: Any, label: str) -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise AdvanceServiceError(f"{label} tidak valid.")


def _dict(row):
    return dict(row) if row is not None else None


def list_advances(status: str | None = None) -> list[dict]:
    """List advances and their current repayment balances."""

    if status not in (None, "", "all", "open", "partial", "paid"):
        raise AdvanceServiceError("Status talangan tidak valid.")

    sql = """
        SELECT
            id, fund_source_id, source_name, advance_date, amount,
            purpose, repaid_amount, remaining_amount, status, notes
        FROM v_fund_advance_balances
    """

    params = ()

    if status and status != "all":
        sql += " WHERE status = %s"
        params = (status,)

    sql += " ORDER BY advance_date DESC, id DESC"

    with get_db() as conn:
        rows = conn.execute(sql, params).fetchall()

    return [_dict(row) for row in rows]


def get_advance(advance_id: str) -> dict:
    """Get one advance and its linked repayment history."""

    advance_id = _uuid(advance_id, "ID talangan")

    with get_db() as conn:
        advance = conn.execute(
            """
            SELECT
                id, fund_source_id, source_name, advance_date, amount,
                purpose, repaid_amount, remaining_amount, status, notes
            FROM v_fund_advance_balances
            WHERE id = %s
            """,
            (advance_id,),
        ).fetchone()

        if not advance:
            raise AdvanceServiceError(
                "Data talangan tidak ditemukan."
            )

        repayments = conn.execute(
            """
            SELECT
                t.id,
                t.transaction_date,
                t.amount,
                t.description,
                t.reference_number,
                t.notes,
                c.name AS category_name
            FROM transactions t
            LEFT JOIN categories c
                ON c.id = t.category_id
            WHERE t.fund_advance_id = %s
              AND t.transaction_type = 'expense'
            ORDER BY
                t.transaction_date ASC,
                t.created_at ASC,
                t.id ASC
            """,
            (advance_id,),
        ).fetchall()

    result = _dict(advance)
    result["repayments"] = [_dict(row) for row in repayments]

    return result


def create_advance(data: dict) -> dict:
    """Record incoming funds and create the linked advance atomically."""

    if not isinstance(data, dict):
        raise AdvanceServiceError(
            "Body request harus berupa objek JSON."
        )

    source_id = _uuid(
        data.get("fund_source_id"),
        "ID sumber dana"
    )

    try:
        amount = parse_amount(data.get("amount"))

        advance_date = (
            parse_date(data["advance_date"], "tanggal talangan")
            if data.get("advance_date")
            else today_local()
        )

    except ValueError as exc:
        raise AdvanceServiceError(str(exc))

    purpose = required_text(
        data,
        "purpose",
        "Tujuan talangan",
        500
    )

    notes = optional_text(data, "notes", 2000)

    with get_db() as conn:
        source = conn.execute(
            """
            SELECT id, name, source_type
            FROM fund_sources
            WHERE id = %s
            """,
            (source_id,),
        ).fetchone()

        if not source:
            raise AdvanceServiceError(
                "Sumber dana tidak ditemukan."
            )

        requested_category_name = "Talangan " + source["name"]

        category = conn.execute(
            """
            SELECT id, name
            FROM categories
            WHERE name = %s
              AND transaction_type = 'income'
              AND is_active = TRUE
            LIMIT 1
            """,
            (requested_category_name,),
        ).fetchone()

        if not category:
            category = conn.execute(
                """
                SELECT id, name
                FROM categories
                WHERE name = 'Pemasukan Lainnya'
                  AND transaction_type = 'income'
                  AND is_active = TRUE
                LIMIT 1
                """
            ).fetchone()

        if not category:
            raise AdvanceServiceError(
                "Kategori pemasukan talangan tidak tersedia."
            )

        transaction = conn.execute(
            """
            INSERT INTO transactions (
                transaction_date,
                transaction_type,
                category_id,
                description,
                amount,
                notes
            )
            VALUES (%s, 'income', %s, %s, %s, %s)
            RETURNING id
            """,
            (
                advance_date,
                category["id"],
                f"Talangan dari {source['name']} - {purpose}",
                amount,
                notes,
            ),
        ).fetchone()

        advance = conn.execute(
            """
            INSERT INTO fund_advances (
                fund_source_id,
                advance_date,
                amount,
                purpose,
                initial_transaction_id,
                notes
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING
                id,
                fund_source_id,
                advance_date,
                amount,
                purpose,
                initial_transaction_id,
                notes
            """,
            (
                source_id,
                advance_date,
                amount,
                purpose,
                transaction["id"],
                notes,
            ),
        ).fetchone()

    result = _dict(advance)
    result["source_name"] = source["name"]
    result["initial_transaction_id"] = str(
        result["initial_transaction_id"]
    )
    result["category_name"] = category["name"]
    result["repaid_amount"] = Decimal("0.00")
    result["remaining_amount"] = amount
    result["status"] = "open"

    return result


def repay_advance(advance_id: str, data: dict) -> dict:
    """Record a partial/full repayment, rejecting amounts above outstanding."""

    advance_id = _uuid(advance_id, "ID talangan")

    if not isinstance(data, dict):
        raise AdvanceServiceError(
            "Body request harus berupa objek JSON."
        )

    try:
        amount = parse_amount(data.get("amount"))

        repayment_date = (
            parse_date(
                data["transaction_date"],
                "tanggal pengembalian"
            )
            if data.get("transaction_date")
            else today_local()
        )

    except ValueError as exc:
        raise AdvanceServiceError(str(exc))

    notes = optional_text(data, "notes", 2000)
    reference_number = optional_text(
        data,
        "reference_number",
        150
    )

    with get_db() as conn:
        advance = conn.execute(
            """
            SELECT
                fa.id,
                fa.amount,
                fs.name AS source_name
            FROM fund_advances fa
            JOIN fund_sources fs
                ON fs.id = fa.fund_source_id
            WHERE fa.id = %s
            FOR UPDATE OF fa
            """,
            (advance_id,),
        ).fetchone()

        if not advance:
            raise AdvanceServiceError(
                "Data talangan tidak ditemukan."
            )

        paid_row = conn.execute(
            """
            SELECT COALESCE(SUM(amount), 0) AS repaid
            FROM transactions
            WHERE fund_advance_id = %s
              AND transaction_type = 'expense'
            """,
            (advance_id,),
        ).fetchone()

        original_amount = Decimal(str(advance["amount"]))
        already_paid = Decimal(str(paid_row["repaid"]))
        remaining = original_amount - already_paid

        if remaining <= 0:
            raise AdvanceServiceError(
                "Talangan ini sudah lunas."
            )

        if amount > remaining:
            raise AdvanceServiceError(
                "Pengembalian melebihi sisa talangan. "
                f"Sisa: Rp{remaining:,.2f}"
            )

        requested_category_name = (
            "Pengembalian Talangan " + advance["source_name"]
        )

        category = conn.execute(
            """
            SELECT id, name
            FROM categories
            WHERE name = %s
              AND transaction_type = 'expense'
              AND is_active = TRUE
            LIMIT 1
            """,
            (requested_category_name,),
        ).fetchone()

        if not category:
            category = conn.execute(
                """
                SELECT id, name
                FROM categories
                WHERE name = 'Pengeluaran Lainnya'
                  AND transaction_type = 'expense'
                  AND is_active = TRUE
                LIMIT 1
                """
            ).fetchone()

        if not category:
            raise AdvanceServiceError(
                "Kategori pengeluaran pengembalian talangan "
                "tidak tersedia."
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
                fund_advance_id,
                notes
            )
            VALUES (%s, 'expense', %s, %s, %s, %s, %s, %s)
            RETURNING
                id,
                transaction_date,
                transaction_type,
                category_id,
                description,
                amount,
                reference_number,
                fund_advance_id,
                notes,
                created_at
            """,
            (
                repayment_date,
                category["id"],
                "Pengembalian talangan kepada "
                + advance["source_name"],
                amount,
                reference_number,
                advance_id,
                notes,
            ),
        ).fetchone()

    result = _dict(row)
    result["category_name"] = category["name"]
    result["remaining_after_repayment"] = remaining - amount
    result["advance_status"] = (
        "paid" if remaining == amount else "partial"
    )

    return result


def delete_advance_repayment(
    advance_id: str,
    transaction_id: str
) -> dict:
    """Delete one repayment transaction belonging to an advance."""

    advance_id = _uuid(advance_id, "ID talangan")
    transaction_id = _uuid(
        transaction_id,
        "ID pengembalian"
    )

    with get_db() as conn:
        # Lock the parent advance first.
        advance = conn.execute(
            """
            SELECT id, amount
            FROM fund_advances
            WHERE id = %s
            FOR UPDATE
            """,
            (advance_id,),
        ).fetchone()

        if not advance:
            raise AdvanceServiceError(
                "Data talangan tidak ditemukan."
            )

        # Verify that this transaction is a repayment
        # belonging to the requested advance.
        repayment = conn.execute(
            """
            SELECT
                id,
                amount,
                transaction_date,
                description
            FROM transactions
            WHERE id = %s
              AND fund_advance_id = %s
              AND transaction_type = 'expense'
            FOR UPDATE
            """,
            (transaction_id, advance_id),
        ).fetchone()

        if not repayment:
            raise AdvanceServiceError(
                "Data pengembalian tidak ditemukan atau "
                "bukan milik talangan ini."
            )

        # Delete only the selected repayment.
        conn.execute(
            """
            DELETE FROM transactions
            WHERE id = %s
              AND fund_advance_id = %s
              AND transaction_type = 'expense'
            """,
            (transaction_id, advance_id),
        )

        # Recalculate the remaining advance balance.
        balance = conn.execute(
            """
            SELECT
                fa.amount AS original_amount,
                COALESCE(
                    SUM(t.amount) FILTER (
                        WHERE t.transaction_type = 'expense'
                    ),
                    0
                ) AS repaid_amount
            FROM fund_advances fa
            LEFT JOIN transactions t
                ON t.fund_advance_id = fa.id
            WHERE fa.id = %s
            GROUP BY fa.id, fa.amount
            """,
            (advance_id,),
        ).fetchone()

        original_amount = Decimal(
            str(balance["original_amount"])
        )

        repaid_amount = Decimal(
            str(balance["repaid_amount"])
        )

        remaining_amount = original_amount - repaid_amount

    return {
        "advance_id": advance_id,
        "transaction_id": transaction_id,
        "deleted": True,
        "deleted_amount": str(repayment["amount"]),
        "repaid_amount": str(repaid_amount),
        "remaining_amount": str(remaining_amount),
        "status": (
            "paid"
            if remaining_amount <= 0
            else "partial"
            if repaid_amount > 0
            else "open"
        ),
        "message": "Pengembalian talangan berhasil dihapus.",
    }


def delete_advance(advance_id: str) -> dict:
    """Delete an advance and its initial cash transaction.

    An advance cannot be deleted while it still has repayment records.
    """

    advance_id = _uuid(advance_id, "ID talangan")

    with get_db() as conn:
        advance = conn.execute(
            """
            SELECT
                id,
                initial_transaction_id,
                amount,
                purpose
            FROM fund_advances
            WHERE id = %s
            FOR UPDATE
            """,
            (advance_id,),
        ).fetchone()

        if not advance:
            raise AdvanceServiceError(
                "Data talangan tidak ditemukan."
            )

        repayment = conn.execute(
            """
            SELECT
                id,
                amount
            FROM transactions
            WHERE fund_advance_id = %s
              AND transaction_type = 'expense'
            LIMIT 1
            FOR UPDATE
            """,
            (advance_id,),
        ).fetchone()

        if repayment:
            raise AdvanceServiceError(
                "Talangan masih memiliki riwayat pengembalian. "
                "Hapus seluruh pengembaliannya terlebih dahulu."
            )

        # Delete the advance record before its original transaction
        # to respect the foreign-key relationship.
        conn.execute(
            """
            DELETE FROM fund_advances
            WHERE id = %s
            """,
            (advance_id,),
        )

        if advance["initial_transaction_id"]:
            conn.execute(
                """
                DELETE FROM transactions
                WHERE id = %s
                """,
                (advance["initial_transaction_id"],),
            )

    return {
        "advance_id": advance_id,
        "deleted": True,
        "message": "Data talangan berhasil dihapus.",
    }
