"""Provider deposit ledger service for SAPTA PPOB.

Provider deposit is tracked separately from physical PPOB cash.
A top-up creates one cashbook expense and one provider-ledger credit
inside the same PostgreSQL transaction.
"""
from decimal import Decimal
from typing import Any
from uuid import UUID

from backend.database import get_db
from backend.utils.dates import parse_date, today_local
from backend.utils.money import parse_amount
from backend.validators import optional_text, required_text


class ProviderDepositError(ValueError):
    """Expected provider-deposit validation or business-rule error."""


VALID_ENTRY_TYPES = {
    "opening", "usage", "adjustment_in", "adjustment_out", "refund"
}


def _uuid(value: Any, label: str) -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise ProviderDepositError(f"{label} tidak valid.")


def _dict(row):
    return dict(row) if row is not None else None


def list_provider_accounts(include_inactive: bool = False) -> list[dict]:
    """Return provider accounts with their calculated deposit balances."""
    sql = """
        SELECT
            provider_account_id AS id,
            provider_name,
            is_active,
            account_notes,
            current_balance,
            entry_count
        FROM v_provider_deposit_balances
    """
    if not include_inactive:
        sql += " WHERE is_active = TRUE"
    sql += " ORDER BY provider_name ASC"

    with get_db() as conn:
        rows = conn.execute(sql).fetchall()
    return [_dict(row) for row in rows]


def create_provider_account(data: dict) -> dict:
    """Create a provider account without creating a balance entry."""
    if not isinstance(data, dict):
        raise ProviderDepositError("Body request harus berupa objek JSON.")

    name = required_text(data, "provider_name", "Nama provider", 120)
    notes = optional_text(data, "notes", 2000)

    with get_db() as conn:
        row = conn.execute(
            """
            INSERT INTO provider_accounts (provider_name, notes)
            VALUES (%s, %s)
            ON CONFLICT (provider_name) DO NOTHING
            RETURNING id, provider_name, is_active, notes, created_at
            """,
            (name, notes),
        ).fetchone()

        if not row:
            raise ProviderDepositError("Nama provider sudah terdaftar.")

    return _dict(row)


def list_provider_entries(
    provider_account_id: str,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 500,
    offset: int = 0,
) -> list[dict]:
    """List provider ledger entries, optionally filtered by date."""
    account_id = _uuid(provider_account_id, "ID akun provider")
    try:
        start = parse_date(start_date, "tanggal awal") if start_date else None
        end = parse_date(end_date, "tanggal akhir") if end_date else None
    except ValueError as exc:
        raise ProviderDepositError(str(exc))

    if start and end and start > end:
        raise ProviderDepositError("Tanggal awal tidak boleh melewati tanggal akhir.")

    try:
        limit = int(limit)
        offset = int(offset)
    except (TypeError, ValueError):
        raise ProviderDepositError("Limit dan offset harus berupa angka.")

    limit = max(1, min(limit, 1000))
    offset = max(0, offset)

    sql = """
        SELECT
            id, provider_account_id, entry_date, entry_type, amount,
            description, reference_number, cash_transaction_id,
            notes, created_at
        FROM provider_deposit_entries
        WHERE provider_account_id = %s
    """
    params: list[Any] = [account_id]
    if start:
        sql += " AND entry_date >= %s"
        params.append(start)
    if end:
        sql += " AND entry_date <= %s"
        params.append(end)
    sql += " ORDER BY entry_date DESC, created_at DESC, id DESC LIMIT %s OFFSET %s"
    params.extend([limit, offset])

    with get_db() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    return [_dict(row) for row in rows]


def get_provider_account(provider_account_id: str) -> dict:
    """Return one provider account and its current calculated balance."""
    account_id = _uuid(provider_account_id, "ID akun provider")
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT
                provider_account_id AS id, provider_name, is_active,
                account_notes, current_balance, entry_count
            FROM v_provider_deposit_balances
            WHERE provider_account_id = %s
            """,
            (account_id,),
        ).fetchone()
    if not row:
        raise ProviderDepositError("Akun provider tidak ditemukan.")
    return _dict(row)


def record_provider_entry(provider_account_id: str, data: dict) -> dict:
    """Record non-top-up provider movement (opening, usage, adjustment, refund).

    Top-ups must use record_provider_topup() so the cashbook expense and
    provider credit are written atomically.
    """
    account_id = _uuid(provider_account_id, "ID akun provider")
    if not isinstance(data, dict):
        raise ProviderDepositError("Body request harus berupa objek JSON.")

    entry_type = str(data.get("entry_type") or "").strip().lower()
    if entry_type not in VALID_ENTRY_TYPES:
        raise ProviderDepositError("Jenis mutasi saldo provider tidak valid.")

    try:
        amount = parse_amount(data.get("amount"))
        entry_date = (
            parse_date(data["entry_date"], "tanggal mutasi")
            if data.get("entry_date")
            else today_local()
        )
    except ValueError as exc:
        raise ProviderDepositError(str(exc))

    description = required_text(data, "description", "Keterangan mutasi", 500)
    reference_number = optional_text(data, "reference_number", 150)
    notes = optional_text(data, "notes", 2000)

    with get_db() as conn:
        account = conn.execute(
            """
            SELECT id, provider_name
            FROM provider_accounts
            WHERE id = %s AND is_active = TRUE
            FOR UPDATE
            """,
            (account_id,),
        ).fetchone()
        if not account:
            raise ProviderDepositError("Akun provider tidak ditemukan atau nonaktif.")

        if entry_type in ("usage", "adjustment_out"):
            balance_row = conn.execute(
                """
                SELECT COALESCE(SUM(
                    CASE
                        WHEN entry_type IN ('opening', 'deposit', 'adjustment_in', 'refund')
                            THEN amount
                        ELSE -amount
                    END
                ), 0) AS balance
                FROM provider_deposit_entries
                WHERE provider_account_id = %s
                """,
                (account_id,),
            ).fetchone()
            balance = Decimal(str(balance_row["balance"]))
            if amount > balance:
                raise ProviderDepositError(
                    f"Mutasi keluar melebihi saldo provider. Saldo tersedia: Rp{balance:,.2f}"
                )

        row = conn.execute(
            """
            INSERT INTO provider_deposit_entries (
                provider_account_id, entry_date, entry_type, amount,
                description, reference_number, notes
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING *
            """,
            (
                account_id, entry_date, entry_type, amount,
                description, reference_number, notes
            ),
        ).fetchone()

    return _dict(row)


def record_provider_topup(provider_account_id: str, data: dict) -> dict:
    """Record cashbook expense and provider deposit credit atomically."""
    account_id = _uuid(provider_account_id, "ID akun provider")
    if not isinstance(data, dict):
        raise ProviderDepositError("Body request harus berupa objek JSON.")

    try:
        amount = parse_amount(data.get("amount"))
        entry_date = (
            parse_date(data["entry_date"], "tanggal top-up")
            if data.get("entry_date")
            else today_local()
        )
    except ValueError as exc:
        raise ProviderDepositError(str(exc))

    description = required_text(data, "description", "Keterangan top-up", 500)
    reference_number = optional_text(data, "reference_number", 150)
    notes = optional_text(data, "notes", 2000)

    with get_db() as conn:
        account = conn.execute(
            """
            SELECT id, provider_name
            FROM provider_accounts
            WHERE id = %s AND is_active = TRUE
            FOR UPDATE
            """,
            (account_id,),
        ).fetchone()
        if not account:
            raise ProviderDepositError("Akun provider tidak ditemukan atau nonaktif.")

        category = conn.execute(
            """
            SELECT id, name
            FROM categories
            WHERE name = 'Deposit Mitra Shopee'
              AND transaction_type = 'expense'
              AND is_active = TRUE
            LIMIT 1
            """
        ).fetchone()
        if not category:
            raise ProviderDepositError(
                "Kategori pengeluaran 'Deposit Mitra Shopee' tidak tersedia."
            )

        cash_transaction = conn.execute(
            """
            INSERT INTO transactions (
                transaction_date, transaction_type, category_id,
                description, amount, reference_number, notes
            )
            VALUES (%s, 'expense', %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                entry_date,
                category["id"],
                f"Top-up saldo {account['provider_name']} - {description}",
                amount,
                reference_number,
                notes,
            ),
        ).fetchone()

        provider_entry = conn.execute(
            """
            INSERT INTO provider_deposit_entries (
                provider_account_id, entry_date, entry_type, amount,
                description, reference_number, cash_transaction_id, notes
            )
            VALUES (%s, %s, 'deposit', %s, %s, %s, %s, %s)
            RETURNING *
            """,
            (
                account_id,
                entry_date,
                amount,
                description,
                reference_number,
                cash_transaction["id"],
                notes,
            ),
        ).fetchone()

    result = _dict(provider_entry)
    result["cash_transaction_id"] = str(result["cash_transaction_id"])
    result["cash_transaction_type"] = "expense"
    result["cash_category_name"] = category["name"]
    return result



def delete_provider_topup(provider_account_id: str, entry_id: str) -> dict:
    """Delete a top-up together with its linked cashbook expense atomically."""
    account_id = _uuid(provider_account_id, "ID akun provider")
    ledger_id = _uuid(entry_id, "ID mutasi provider")

    with get_db() as conn:
        account = conn.execute(
            """SELECT id FROM provider_accounts WHERE id = %s FOR UPDATE""",
            (account_id,),
        ).fetchone()
        if not account:
            raise ProviderDepositError("Akun provider tidak ditemukan.")

        entry = conn.execute(
            """
            SELECT id, entry_type, cash_transaction_id
            FROM provider_deposit_entries
            WHERE id = %s AND provider_account_id = %s
            FOR UPDATE
            """,
            (ledger_id, account_id),
        ).fetchone()
        if not entry:
            raise ProviderDepositError("Mutasi provider tidak ditemukan.")
        if entry["entry_type"] != "deposit" or not entry["cash_transaction_id"]:
            raise ProviderDepositError(
                "Hanya top-up yang memiliki transaksi kas terkait yang dapat dihapus."
            )

        cash = conn.execute(
            """
            SELECT t.id, t.transaction_type, c.name AS category_name
            FROM transactions t
            LEFT JOIN categories c ON c.id = t.category_id
            WHERE t.id = %s
            FOR UPDATE OF t
            """,
            (entry["cash_transaction_id"],),
        ).fetchone()
        if not cash:
            raise ProviderDepositError(
                "Transaksi pengeluaran kas terkait tidak ditemukan. Tidak ada data yang dihapus."
            )
        if cash["transaction_type"] != "expense" or cash["category_name"] != "Deposit Mitra Shopee":
            raise ProviderDepositError(
                "Transaksi kas terkait tidak cocok dengan catatan top-up. Penghapusan dibatalkan."
            )

        protected = conn.execute(
            """
            SELECT id FROM fund_advances
            WHERE initial_transaction_id = %s
            LIMIT 1
            """,
            (entry["cash_transaction_id"],),
        ).fetchone()
        if protected:
            raise ProviderDepositError(
                "Transaksi kas terkait digunakan sebagai sumber talangan dan tidak dapat dihapus."
            )

        conn.execute(
            "DELETE FROM provider_deposit_entries WHERE id = %s",
            (ledger_id,),
        )
        conn.execute(
            "DELETE FROM transactions WHERE id = %s",
            (entry["cash_transaction_id"],),
        )

    return {
        "provider_entry_id": ledger_id,
        "cash_transaction_id": str(entry["cash_transaction_id"]),
    }
