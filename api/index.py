
import os
import uuid
import hmac
from decimal import Decimal, InvalidOperation
from datetime import date, datetime, timedelta
from io import BytesIO
from zoneinfo import ZoneInfo
from functools import wraps

import psycopg
from psycopg.rows import dict_row
from psycopg.errors import UniqueViolation, ForeignKeyViolation
from flask import Flask, request, jsonify, session, send_file
from werkzeug.security import check_password_hash
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Border, Side, Alignment
from openpyxl.utils import get_column_letter

from backend.routes.frontend import frontend_bp

from backend.services.provider_deposits import (
    ProviderDepositError,
    list_provider_accounts,
    create_provider_account,
    get_provider_account,
    list_provider_entries,
    record_provider_entry,
    record_provider_topup,
    delete_provider_topup,
)


# ============================================================
# SAPTA PPOB - BACKEND API
# Database: Neon PostgreSQL
# Hosting: Vercel Python Function
# ============================================================

APP_NAME = "SAPTA PPOB"
JAKARTA = ZoneInfo("Asia/Jakarta")

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
SESSION_SECRET = os.getenv("SESSION_SECRET", "").strip()
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "").strip()
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "").strip()

IS_VERCEL = bool(os.getenv("VERCEL"))

app = Flask(
    __name__,
    static_folder="../static",
    template_folder="../templates"
)

if not SESSION_SECRET:
    if IS_VERCEL:
        raise RuntimeError("SESSION_SECRET belum dikonfigurasi.")
    SESSION_SECRET = "development-only-change-this-secret"

app.secret_key = SESSION_SECRET
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=IS_VERCEL,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    MAX_CONTENT_LENGTH=2 * 1024 * 1024
)


# ============================================================
# FRONTEND SAPTA PPOB
# ============================================================

app.register_blueprint(frontend_bp)


# ============================================================
# RESPONSE DAN UTILITAS
# ============================================================

def success(data=None, message="Berhasil", status=200):
    return jsonify({
        "success": True,
        "message": message,
        "data": data
    }), status


def failure(message="Terjadi kesalahan", status=400):
    return jsonify({
        "success": False,
        "message": message
    }), status


def json_safe(value):
    if isinstance(value, Decimal):
        return str(value)

    if isinstance(value, (date, datetime)):
        return value.isoformat()

    if isinstance(value, uuid.UUID):
        return str(value)

    if isinstance(value, dict):
        return {k: json_safe(v) for k, v in value.items()}

    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]

    return value


def parse_amount(value, allow_zero=False):
    try:
        amount = Decimal(str(value))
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
        DATABASE_URL,
        row_factory=dict_row,
        connect_timeout=10,
        sslmode="require"
    )


def fetch_one(query, params=()):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            return cur.fetchone()


def fetch_all(query, params=()):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            return cur.fetchall()


def execute(query, params=()):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)


def get_json():
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        raise ValueError("Data JSON tidak valid.")

    return data


# ============================================================
# AUTENTIKASI
# ============================================================

def password_matches(stored_password, supplied_password):
    if not stored_password or not supplied_password:
        return False

    if stored_password.startswith(("scrypt:", "pbkdf2:")):
        try:
            return check_password_hash(
                stored_password,
                supplied_password
            )
        except Exception:
            return False

    return hmac.compare_digest(
        str(stored_password),
        str(supplied_password)
    )


def login_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if not session.get("authenticated"):
            return failure("Silakan login terlebih dahulu.", 401)

        return func(*args, **kwargs)

    return wrapper


def csrf_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if not session.get("authenticated"):
            return failure("Sesi login tidak ditemukan.", 401)

        supplied = request.headers.get("X-CSRF-Token", "")
        expected = session.get("csrf_token", "")

        if not supplied or not expected:
            return failure("Token keamanan tidak ditemukan.", 403)

        if not hmac.compare_digest(supplied, expected):
            return failure("Token keamanan tidak valid.", 403)

        return func(*args, **kwargs)

    return wrapper


@app.post("/api/login")
def login():
    try:
        data = get_json()
        username = str(data.get("username", "")).strip()
        password = str(data.get("password", ""))

        if not ADMIN_USERNAME or not ADMIN_PASSWORD:
            return failure(
                "Konfigurasi administrator belum lengkap.",
                500
            )

        valid_username = hmac.compare_digest(
            username,
            ADMIN_USERNAME
        )

        valid_password = password_matches(
            ADMIN_PASSWORD,
            password
        )

        if not valid_username or not valid_password:
            return failure("Username atau password salah.", 401)

        session.clear()
        session.permanent = True
        session["authenticated"] = True
        session["username"] = username
        session["csrf_token"] = str(uuid.uuid4())

        return success({
            "username": username,
            "csrf_token": session["csrf_token"]
        }, "Login berhasil.")

    except ValueError as exc:
        return failure(str(exc))


@app.post("/api/logout")
@login_required
def logout():
    session.clear()
    return success(message="Logout berhasil.")


@app.get("/api/session")
def get_session():
    if not session.get("authenticated"):
        return success({"authenticated": False})

    return success({
        "authenticated": True,
        "username": session.get("username"),
        "csrf_token": session.get("csrf_token")
    })


# ============================================================
# HEALTH CHECK
# ============================================================

@app.get("/api/health")
def health():
    try:
        row = fetch_one("SELECT CURRENT_TIMESTAMP AS server_time")

        return success({
            "application": APP_NAME,
            "database": "connected",
            "server_time": row["server_time"]
        })

    except Exception:
        app.logger.exception("Health check database gagal.")
        return failure("Database tidak dapat dihubungi.", 503)


# ============================================================
# KATEGORI
# ============================================================

@app.get("/api/categories")
@login_required
def categories():
    rows = fetch_all("""
        SELECT
            id,
            name,
            transaction_type,
            description,
            is_system,
            is_active,
            sort_order
        FROM categories
        WHERE is_active = TRUE
        ORDER BY transaction_type, sort_order, name
    """)

    return success(json_safe(rows))


@app.post("/api/categories")
@login_required
@csrf_required
def create_category():
    try:
        data = get_json()

        name = required_text(data.get("name"), "Nama kategori", 100)
        transaction_type = data.get("transaction_type")

        if transaction_type not in ("income", "expense"):
            return failure("Jenis kategori tidak valid.")

        description = str(data.get("description") or "").strip()

        row = fetch_one("""
            INSERT INTO categories (
                name,
                transaction_type,
                description,
                is_system,
                is_active,
                sort_order
            )
            VALUES (%s, %s, %s, FALSE, TRUE, 999)
            RETURNING *
        """, (name, transaction_type, description))

        return success(json_safe(row), "Kategori berhasil dibuat.", 201)

    except ValueError as exc:
        return failure(str(exc))
    except UniqueViolation:
        return failure("Nama kategori tersebut sudah digunakan.")
    except Exception:
        app.logger.exception("Gagal membuat kategori.")
        return failure("Gagal menyimpan kategori.", 500)


@app.delete("/api/categories/<category_id>")
@login_required
@csrf_required
def delete_category(category_id):
    try:
        with get_db() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT id, name, is_system
                    FROM categories
                    WHERE id = %s
                    FOR UPDATE
                """, (category_id,))
                category = cur.fetchone()
                if not category:
                    return failure("Kategori tidak ditemukan.", 404)
                if category["is_system"]:
                    return failure("Kategori sistem tidak dapat dihapus.")

                cur.execute("""
                    SELECT EXISTS (
                        SELECT 1 FROM transactions WHERE category_id = %s
                    ) AS is_used
                """, (category_id,))
                used = cur.fetchone()["is_used"]

                if used:
                    cur.execute(
                        "UPDATE categories SET is_active = FALSE WHERE id = %s",
                        (category_id,)
                    )
                    action = "deactivated"
                    message = (
                        "Kategori sudah digunakan dalam transaksi. "
                        "Kategori dinonaktifkan agar riwayat tetap aman."
                    )
                else:
                    cur.execute("DELETE FROM categories WHERE id = %s", (category_id,))
                    action = "deleted"
                    message = "Kategori yang belum digunakan berhasil dihapus permanen."

        return success({"action": action}, message)
    except Exception:
        app.logger.exception("Gagal menghapus kategori.")
        return failure("Kategori gagal dihapus.", 500)


# ============================================================
# SUMBER DANA
# ============================================================

@app.get("/api/fund-sources")
@login_required
def fund_sources():
    rows = fetch_all("""
        SELECT id, name, source_type, is_active
        FROM fund_sources
        WHERE is_active = TRUE
        ORDER BY name
    """)

    return success(json_safe(rows))


# ============================================================
# TRANSAKSI KAS PPOB
# ============================================================

@app.get("/api/transactions")
@login_required
def transactions():
    try:
        start_date = request.args.get("start_date")
        end_date = request.args.get("end_date")
        transaction_type = request.args.get("type")
        limit = min(max(int(request.args.get("limit", 500)), 1), 2000)

        conditions = []
        params = []

        if start_date:
            conditions.append("t.transaction_date >= %s")
            params.append(parse_date(start_date))

        if end_date:
            conditions.append("t.transaction_date <= %s")
            params.append(parse_date(end_date))

        if transaction_type:
            if transaction_type not in ("income", "expense"):
                return failure("Jenis transaksi tidak valid.")

            conditions.append("t.transaction_type = %s")
            params.append(transaction_type)

        where_clause = (
            "WHERE " + " AND ".join(conditions)
            if conditions else ""
        )

        params.append(limit)

        rows = fetch_all(f"""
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
            FROM transactions t
            LEFT JOIN categories c ON c.id = t.category_id
            {where_clause}
            ORDER BY t.transaction_date DESC, t.created_at DESC
            LIMIT %s
        """, tuple(params))

        return success(json_safe(rows))

    except ValueError as exc:
        return failure(str(exc))
    except Exception:
        app.logger.exception("Gagal memuat transaksi.")
        return failure("Data transaksi tidak dapat dimuat.", 500)


@app.post("/api/transactions")
@login_required
@csrf_required
def create_transaction():
    try:
        data = get_json()

        transaction_type = data.get("transaction_type")

        if transaction_type not in ("income", "expense"):
            return failure("Jenis transaksi tidak valid.")

        amount = parse_amount(data.get("amount"))
        transaction_date = parse_date(data.get("transaction_date"))

        description = required_text(
            data.get("description"),
            "Keterangan",
            500
        )

        category_id = required_text(
            data.get("category_id"),
            "Kategori",
            100
        )

        category = fetch_one("""
            SELECT id, name, transaction_type
            FROM categories
            WHERE id = %s AND is_active = TRUE
        """, (category_id,))

        if not category:
            return failure("Kategori tidak ditemukan.")

        if category["transaction_type"] != transaction_type:
            return failure(
                "Jenis transaksi tidak sesuai dengan kategori."
            )

        reference_number = str(
            data.get("reference_number") or ""
        ).strip()

        notes = str(data.get("notes") or "").strip()

        row = fetch_one("""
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
            RETURNING *
        """, (
            transaction_date,
            transaction_type,
            category_id,
            description,
            amount,
            reference_number,
            notes
        ))

        return success(
            json_safe(row),
            "Transaksi berhasil disimpan.",
            201
        )

    except ValueError as exc:
        return failure(str(exc))
    except Exception:
        app.logger.exception("Gagal menyimpan transaksi.")
        return failure("Gagal menyimpan transaksi.", 500)


@app.delete("/api/transactions/<transaction_id>")
@login_required
@csrf_required
def delete_transaction(transaction_id):
    try:
        advance = fetch_one("""
            SELECT id
            FROM fund_advances
            WHERE initial_transaction_id = %s
        """, (transaction_id,))

        if advance:
            return failure(
                "Transaksi ini merupakan sumber talangan. "
                "Tidak dapat dihapus."
            )

        transaction = fetch_one("""
            SELECT id, fund_advance_id
            FROM transactions
            WHERE id = %s
        """, (transaction_id,))

        if not transaction:
            return failure("Transaksi tidak ditemukan.", 404)

        if transaction["fund_advance_id"]:
            return failure(
                "Transaksi pengembalian talangan tidak dapat "
                "dihapus melalui menu transaksi biasa."
            )

        execute("""
            DELETE FROM transactions
            WHERE id = %s
        """, (transaction_id,))

        return success(message="Transaksi berhasil dihapus.")

    except Exception:
        app.logger.exception("Gagal menghapus transaksi.")
        return failure("Gagal menghapus transaksi.", 500)


# ============================================================
# TALANGAN DANA
# ============================================================

@app.get("/api/advances")
@login_required
def advances():
    rows = fetch_all("""
        SELECT
            id,
            fund_source_id,
            source_name,
            advance_date,
            amount,
            purpose,
            repaid_amount,
            remaining_amount,
            status,
            notes
        FROM v_fund_advance_balances
        ORDER BY advance_date DESC
    """)

    return success(json_safe(rows))


@app.post("/api/advances")
@login_required
@csrf_required
def create_advance():
    try:
        data = get_json()

        source_id = required_text(
            data.get("fund_source_id"),
            "Sumber dana",
            100
        )

        amount = parse_amount(data.get("amount"))
        advance_date = parse_date(data.get("advance_date"))

        purpose = required_text(
            data.get("purpose"),
            "Tujuan talangan",
            500
        )

        notes = str(data.get("notes") or "").strip()

        with get_db() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT id, name, source_type
                    FROM fund_sources
                    WHERE id = %s AND is_active = TRUE
                """, (source_id,))

                source = cur.fetchone()

                if not source:
                    return failure("Sumber dana tidak ditemukan.")

                category_name = "Talangan " + source["name"]

                cur.execute("""
                    SELECT id
                    FROM categories
                    WHERE name = %s
                      AND transaction_type = 'income'
                      AND is_active = TRUE
                    LIMIT 1
                """, (category_name,))

                category = cur.fetchone()

                if not category:
                    cur.execute("""
                        SELECT id
                        FROM categories
                        WHERE name = 'Pemasukan Lainnya'
                          AND transaction_type = 'income'
                          AND is_active = TRUE
                        LIMIT 1
                    """)
                    category = cur.fetchone()

                if not category:
                    raise ValueError(
                        "Kategori pemasukan talangan tidak tersedia."
                    )

                cur.execute("""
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
                """, (
                    advance_date,
                    category["id"],
                    "Talangan dari " + source["name"] + " - " + purpose,
                    amount,
                    notes
                ))

                initial_transaction = cur.fetchone()

                cur.execute("""
                    INSERT INTO fund_advances (
                        fund_source_id,
                        advance_date,
                        amount,
                        purpose,
                        initial_transaction_id,
                        notes
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING *
                """, (
                    source_id,
                    advance_date,
                    amount,
                    purpose,
                    initial_transaction["id"],
                    notes
                ))

                result = cur.fetchone()

        return success(
            json_safe(result),
            "Talangan berhasil dicatat sebagai pemasukan.",
            201
        )

    except ValueError as exc:
        return failure(str(exc))
    except Exception:
        app.logger.exception("Gagal mencatat talangan.")
        return failure("Gagal mencatat talangan.", 500)


@app.post("/api/advances/<advance_id>/repayments")
@login_required
@csrf_required
def repay_advance(advance_id):
    try:
        data = get_json()

        amount = parse_amount(data.get("amount"))
        repayment_date = parse_date(data.get("transaction_date"))
        notes = str(data.get("notes") or "").strip()

        with get_db() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT
                        fa.id,
                        fa.amount,
                        fs.name AS source_name
                    FROM fund_advances fa
                    JOIN fund_sources fs
                      ON fs.id = fa.fund_source_id
                    WHERE fa.id = %s
                    FOR UPDATE
                """, (advance_id,))

                advance = cur.fetchone()

                if not advance:
                    return failure("Data talangan tidak ditemukan.", 404)

                cur.execute("""
                    SELECT COALESCE(SUM(amount), 0) AS total
                    FROM transactions
                    WHERE fund_advance_id = %s
                      AND transaction_type = 'expense'
                """, (advance_id,))

                repayment = cur.fetchone()
                already_paid = Decimal(str(repayment["total"]))
                original_amount = Decimal(str(advance["amount"]))
                remaining = original_amount - already_paid

                if amount > remaining:
                    return failure(
                        "Pengembalian melebihi sisa talangan. "
                        f"Sisa: Rp{remaining:,.2f}"
                    )

                category_name = (
                    "Pengembalian Talangan " + advance["source_name"]
                )

                cur.execute("""
                    SELECT id
                    FROM categories
                    WHERE name = %s
                      AND transaction_type = 'expense'
                      AND is_active = TRUE
                    LIMIT 1
                """, (category_name,))

                category = cur.fetchone()

                if not category:
                    cur.execute("""
                        SELECT id
                        FROM categories
                        WHERE name = 'Pengeluaran Lainnya'
                          AND transaction_type = 'expense'
                          AND is_active = TRUE
                        LIMIT 1
                    """)
                    category = cur.fetchone()

                if not category:
                    raise ValueError(
                        "Kategori pengembalian talangan tidak tersedia."
                    )

                cur.execute("""
                    INSERT INTO transactions (
                        transaction_date,
                        transaction_type,
                        category_id,
                        description,
                        amount,
                        fund_advance_id,
                        notes
                    )
                    VALUES (%s, 'expense', %s, %s, %s, %s, %s)
                    RETURNING *
                """, (
                    repayment_date,
                    category["id"],
                    "Pengembalian talangan kepada "
                    + advance["source_name"],
                    amount,
                    advance_id,
                    notes
                ))

                result = cur.fetchone()

        return success(
            json_safe(result),
            "Pengembalian talangan berhasil dicatat.",
            201
        )

    except ValueError as exc:
        return failure(str(exc))
    except Exception:
        app.logger.exception("Gagal mencatat pengembalian talangan.")
        return failure("Gagal mencatat pengembalian talangan.", 500)


# ============================================================
# SALDO AWAL
# ============================================================

@app.get("/api/opening-balances")
@login_required
def opening_balances():
    rows = fetch_all("""
        SELECT id, period_start, amount, notes, created_at
        FROM opening_balances
        ORDER BY period_start DESC
    """)

    return success(json_safe(rows))


@app.post("/api/opening-balances")
@login_required
@csrf_required
def create_opening_balance():
    try:
        data = get_json()

        period_start = parse_date(data.get("period_start"))
        amount = parse_amount(
            data.get("amount"),
            allow_zero=True
        )
        notes = str(data.get("notes") or "").strip()

        row = fetch_one("""
            INSERT INTO opening_balances (
                period_start,
                amount,
                notes
            )
            VALUES (%s, %s, %s)
            RETURNING *
        """, (period_start, amount, notes))

        return success(
            json_safe(row),
            "Saldo awal berhasil disimpan.",
            201
        )

    except ValueError as exc:
        return failure(str(exc))
    except UniqueViolation:
        return failure(
            "Saldo awal untuk tanggal tersebut sudah tersedia."
        )
    except Exception:
        app.logger.exception("Gagal menyimpan saldo awal.")
        return failure("Gagal menyimpan saldo awal.", 500)


# ============================================================
# PROVIDER DAN DEPOSIT PPOB
# ============================================================

@app.get("/api/providers")
@login_required
def providers():
    try:
        include_inactive = (
            request.args.get("include_inactive", "false").lower()
            in ("1", "true", "yes")
        )
        rows = list_provider_accounts(include_inactive=include_inactive)
        return success(json_safe(rows), "Daftar provider berhasil dimuat.")

    except (ProviderDepositError, ValueError) as exc:
        return failure(str(exc), 400)
    except Exception:
        app.logger.exception("Gagal memuat daftar provider.")
        return failure("Daftar provider gagal dimuat.", 500)


@app.post("/api/providers")
@login_required
@csrf_required
def provider_create():
    try:
        data = get_json()
        row = create_provider_account(data)

        return success(
            json_safe(row),
            "Akun provider berhasil dibuat.",
            201
        )

    except (ProviderDepositError, ValueError) as exc:
        return failure(str(exc), 400)
    except UniqueViolation:
        return failure("Nama provider tersebut sudah digunakan.", 409)
    except Exception:
        app.logger.exception("Gagal membuat akun provider.")
        return failure("Akun provider gagal dibuat.", 500)


@app.get("/api/providers/<provider_account_id>")
@login_required
def provider_detail(provider_account_id):
    try:
        row = get_provider_account(provider_account_id)

        if not row:
            return failure("Akun provider tidak ditemukan.", 404)

        return success(
            json_safe(row),
            "Detail provider berhasil dimuat."
        )

    except (ProviderDepositError, ValueError) as exc:
        return failure(str(exc), 400)
    except Exception:
        app.logger.exception("Gagal memuat detail provider.")
        return failure("Detail provider gagal dimuat.", 500)


@app.get("/api/providers/<provider_account_id>/entries")
@login_required
def provider_entries(provider_account_id):
    try:
        limit = int(request.args.get("limit", 500))
        offset = int(request.args.get("offset", 0))

        if limit < 1 or limit > 2000:
            return failure("Limit harus antara 1 sampai 2000.")
        if offset < 0:
            return failure("Offset tidak boleh negatif.")

        rows = list_provider_entries(
            provider_account_id=provider_account_id,
            start_date=request.args.get("start_date"),
            end_date=request.args.get("end_date"),
            limit=limit,
            offset=offset
        )

        return success(
            json_safe(rows),
            "Riwayat mutasi provider berhasil dimuat."
        )

    except (ProviderDepositError, ValueError) as exc:
        return failure(str(exc), 400)
    except Exception:
        app.logger.exception("Gagal memuat mutasi provider.")
        return failure("Riwayat mutasi provider gagal dimuat.", 500)


@app.post("/api/providers/<provider_account_id>/entries")
@login_required
@csrf_required
def provider_entry_create(provider_account_id):
    try:
        data = get_json()
        row = record_provider_entry(provider_account_id, data)

        return success(
            json_safe(row),
            "Mutasi saldo provider berhasil dicatat.",
            201
        )

    except (ProviderDepositError, ValueError) as exc:
        return failure(str(exc), 400)
    except Exception:
        app.logger.exception("Gagal mencatat mutasi provider.")
        return failure("Mutasi saldo provider gagal dicatat.", 500)


@app.post("/api/providers/<provider_account_id>/topups")
@login_required
@csrf_required
def provider_topup(provider_account_id):
    try:
        data = get_json()

        provider = get_provider_account(provider_account_id)

        if not provider:
            return failure("Akun provider tidak ditemukan.", 404)

        provider_name = str(provider.get("provider_name", "")).strip()

        if provider_name.casefold() != "mitra shopee":
            return failure(
                "Top-up otomatis saat ini hanya tersedia untuk "
                "akun Mitra Shopee. Provider lain harus menunggu "
                "pemetaan kategori top-up."
            )

        row = record_provider_topup(provider_account_id, data)

        return success(
            json_safe(row),
            "Top-up berhasil dicatat sebagai pengeluaran kas "
            "dan penambahan saldo provider.",
            201
        )

    except (ProviderDepositError, ValueError) as exc:
        return failure(str(exc), 400)
    except Exception:
        app.logger.exception("Gagal mencatat top-up provider.")
        return failure("Top-up provider gagal dicatat.", 500)


@app.delete("/api/providers/<provider_account_id>/entries/<entry_id>")
@login_required
@csrf_required
def provider_topup_delete(provider_account_id, entry_id):
    try:
        result = delete_provider_topup(provider_account_id, entry_id)
        return success(
            json_safe(result),
            "Top-up dan transaksi pengeluaran kas terkait berhasil dihapus."
        )
    except (ProviderDepositError, ValueError) as exc:
        return failure(str(exc), 400)
    except Exception:
        app.logger.exception("Gagal menghapus top-up provider.")
        return failure("Top-up provider gagal dihapus.", 500)


# ============================================================
# DASHBOARD
# ============================================================

@app.get("/api/dashboard")
@login_required
def dashboard():
    try:
        today = datetime.now(JAKARTA).date()
        month_start = today.replace(day=1)

        opening = fetch_one("""
            SELECT period_start, amount
            FROM opening_balances
            WHERE period_start <= %s
            ORDER BY period_start DESC
            LIMIT 1
        """, (month_start,))

        if opening:
            base_date = opening["period_start"]
            opening_amount = Decimal(str(opening["amount"]))
        else:
            base_date = date(1900, 1, 1)
            opening_amount = Decimal("0")

        totals = fetch_one("""
            SELECT
                COALESCE(
                    SUM(amount) FILTER (
                        WHERE transaction_type = 'income'
                    ), 0
                ) AS total_income,

                COALESCE(
                    SUM(amount) FILTER (
                        WHERE transaction_type = 'expense'
                    ), 0
                ) AS total_expense,

                COALESCE(
                    SUM(amount) FILTER (
                        WHERE transaction_type = 'income'
                          AND transaction_date >= %s
                    ), 0
                ) AS month_income,

                COALESCE(
                    SUM(amount) FILTER (
                        WHERE transaction_type = 'expense'
                          AND transaction_date >= %s
                    ), 0
                ) AS month_expense

            FROM transactions
            WHERE transaction_date >= %s
              AND transaction_date <= %s
        """, (month_start, month_start, base_date, today))

        income = Decimal(str(totals["total_income"]))
        expense = Decimal(str(totals["total_expense"]))
        month_income = Decimal(str(totals["month_income"]))
        month_expense = Decimal(str(totals["month_expense"]))

        current_balance = opening_amount + income - expense

        return success({
            "date": today.isoformat(),
            "opening_balance": str(opening_amount),
            "total_income": str(income),
            "total_expense": str(expense),
            "current_balance": str(current_balance),
            "month_income": str(month_income),
            "month_expense": str(month_expense),
            "month_net": str(month_income - month_expense)
        })

    except Exception:
        app.logger.exception("Dashboard gagal dimuat.")
        return failure("Data dashboard tidak dapat dimuat.", 500)


# ============================================================
# LAPORAN BULANAN + REKAP PER KATEGORI
# ============================================================

@app.get("/api/reports/monthly")
@login_required
def monthly_report():
    try:
        year = int(
            request.args.get(
                "year",
                datetime.now(JAKARTA).year
            )
        )
        month = int(
            request.args.get(
                "month",
                datetime.now(JAKARTA).month
            )
        )

        if not 1 <= month <= 12:
            return failure("Bulan tidak valid.")

        if not 2000 <= year <= 2100:
            return failure("Tahun tidak valid.")

        start_date = date(year, month, 1)

        if month == 12:
            next_month = date(year + 1, 1, 1)
        else:
            next_month = date(year, month + 1, 1)

        end_date = next_month - timedelta(days=1)

        # Saldo awal dari saldo pembukaan terakhir sebelum periode.
        opening = fetch_one("""
            SELECT period_start, amount
            FROM opening_balances
            WHERE period_start <= %s
            ORDER BY period_start DESC
            LIMIT 1
        """, (start_date,))

        if opening:
            base_date = opening["period_start"]
            opening_amount = Decimal(str(opening["amount"]))
        else:
            base_date = date(1900, 1, 1)
            opening_amount = Decimal("0")

        # Menghitung transaksi sebelum bulan laporan.
        previous = fetch_one("""
            SELECT
                COALESCE(
                    SUM(amount) FILTER (
                        WHERE transaction_type = 'income'
                    ), 0
                ) AS income,

                COALESCE(
                    SUM(amount) FILTER (
                        WHERE transaction_type = 'expense'
                    ), 0
                ) AS expense

            FROM transactions
            WHERE transaction_date >= %s
              AND transaction_date < %s
        """, (base_date, start_date))

        previous_income = Decimal(str(previous["income"]))
        previous_expense = Decimal(str(previous["expense"]))

        balance_before_month = (
            opening_amount + previous_income - previous_expense
        )

        # Rincian transaksi buku kas pada periode.
        rows = fetch_all("""
            SELECT
                t.id,
                t.transaction_date,
                t.transaction_type,
                t.description,
                t.amount,
                t.reference_number,
                c.name AS category_name,
                t.notes
            FROM transactions t
            LEFT JOIN categories c ON c.id = t.category_id
            WHERE t.transaction_date >= %s
              AND t.transaction_date < %s
            ORDER BY
                t.transaction_date ASC,
                t.created_at ASC,
                t.id ASC
        """, (start_date, next_month))

        income_total = Decimal("0")
        expense_total = Decimal("0")
        running_balance = balance_before_month
        ledger = []

        # Mengelompokkan transaksi berdasarkan kategori.
        category_map = {}

        for row in rows:
            amount = Decimal(str(row["amount"]))
            transaction_type = row["transaction_type"]

            category_name = (
                row["category_name"] or "Tanpa kategori"
            )

            if category_name not in category_map:
                category_map[category_name] = {
                    "category_name": category_name,
                    "transaction_type": transaction_type,
                    "transaction_count": 0,
                    "total_amount": Decimal("0")
                }

            category_map[category_name]["transaction_count"] += 1
            category_map[category_name]["total_amount"] += amount

            if transaction_type == "income":
                income_total += amount
                running_balance += amount
            else:
                expense_total += amount
                running_balance -= amount

            item = json_safe(row)
            item["running_balance"] = str(running_balance)
            ledger.append(item)

        category_summary = []

        for item in category_map.values():
            category_summary.append({
                "category_name": item["category_name"],
                "transaction_type": item["transaction_type"],
                "transaction_count": item["transaction_count"],
                "total_amount": str(item["total_amount"])
            })

        category_summary.sort(
            key=lambda x: (
                x["transaction_type"],
                x["category_name"].lower()
            )
        )

        income_categories = [
            item for item in category_summary
            if item["transaction_type"] == "income"
        ]

        expense_categories = [
            item for item in category_summary
            if item["transaction_type"] == "expense"
        ]

        closing_balance = (
            balance_before_month
            + income_total
            - expense_total
        )

        return success({
            "year": year,
            "month": month,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),

            "opening_balance": str(balance_before_month),
            "total_income": str(income_total),
            "total_expense": str(expense_total),
            "closing_balance": str(closing_balance),

            "category_summary": category_summary,
            "income_categories": income_categories,
            "expense_categories": expense_categories,

            "transactions": ledger
        })

    except ValueError:
        return failure("Parameter laporan tidak valid.")
    except Exception:
        app.logger.exception("Laporan bulanan gagal dibuat.")
        return failure("Laporan bulanan tidak dapat dibuat.", 500)


@app.get("/api/reports/monthly/export.xlsx")
@login_required
def export_monthly_report_excel():
    """Ekspor laporan bulanan sesuai format resmi laporan keuangan BUMDes."""
    try:
        year = int(request.args.get("year", datetime.now(JAKARTA).year))
        month = int(request.args.get("month", datetime.now(JAKARTA).month))
        if not 1 <= month <= 12:
            return failure("Bulan tidak valid.")
        if not 2000 <= year <= 2100:
            return failure("Tahun tidak valid.")

        month_names = [
            "JANUARI", "FEBRUARI", "MARET", "APRIL", "MEI", "JUNI",
            "JULI", "AGUSTUS", "SEPTEMBER", "OKTOBER", "NOVEMBER", "DESEMBER"
        ]
        start_date = date(year, month, 1)
        next_month = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)

        opening = fetch_one("""
            SELECT period_start, amount
            FROM opening_balances
            WHERE period_start <= %s
            ORDER BY period_start DESC
            LIMIT 1
        """, (start_date,))
        if opening:
            base_date = opening["period_start"]
            opening_amount = Decimal(str(opening["amount"]))
        else:
            base_date = date(1900, 1, 1)
            opening_amount = Decimal("0")

        previous = fetch_one("""
            SELECT
                COALESCE(SUM(amount) FILTER (WHERE transaction_type = 'income'), 0) AS income,
                COALESCE(SUM(amount) FILTER (WHERE transaction_type = 'expense'), 0) AS expense
            FROM transactions
            WHERE transaction_date >= %s AND transaction_date < %s
        """, (base_date, start_date))
        opening_balance = (
            opening_amount
            + Decimal(str(previous["income"]))
            - Decimal(str(previous["expense"]))
        )

        rows = fetch_all("""
            SELECT
                t.transaction_date,
                t.transaction_type,
                t.description,
                t.amount,
                t.reference_number,
                c.name AS category_name,
                t.notes
            FROM transactions t
            LEFT JOIN categories c ON c.id = t.category_id
            WHERE t.transaction_date >= %s AND t.transaction_date < %s
            ORDER BY t.transaction_date ASC, t.created_at ASC, t.id ASC
        """, (start_date, next_month))

        wb = Workbook()
        ws = wb.active
        ws.title = month_names[month - 1].title()
        navy = "17365D"
        light_blue = "D9EAF7"
        white = "FFFFFF"
        gray = "D9E1F2"
        thin = Side(style="thin", color=gray)
        money_fmt = '"Rp" #,##0;[Red]-"Rp" #,##0'

        # Judul dan identitas laporan sesuai format resmi BUMDes.
        title_rows = [
            (1, "LAPORAN KEUANGAN BUMDESA SAPTA UTAMA"),
            (2, "DESA MOJOPITU KECAMATAN SLAHUNG"),
            (3, f"TAHUN {year}"),
            (4, f"BULAN {month_names[month - 1]}"),
        ]
        for row_num, title_text in title_rows:
            ws.merge_cells(start_row=row_num, start_column=2, end_row=row_num, end_column=7)
            cell = ws.cell(row_num, 2, title_text)
            cell.font = Font(name="Arial", bold=True, size=14 if row_num == 1 else 11, color=white)
            cell.fill = PatternFill("solid", fgColor=navy)
            cell.alignment = Alignment(horizontal="center", vertical="center")
            ws.row_dimensions[row_num].height = 24 if row_num == 1 else 20
            for col in range(2, 8):
                ws.cell(row_num, col).fill = PatternFill("solid", fgColor=navy)

        headers = [
            ("NO", 2), ("TANGGAL", 3), ("URAIAN", 4),
            ("PENERIMAAN (Rp)", 5), ("PENGELUARAN (Rp)", 6),
            ("SALDO ANGGARAN (Rp)", 7)
        ]
        for label, col in headers:
            ws.merge_cells(start_row=5, start_column=col, end_row=7, end_column=col)
            cell = ws.cell(5, col, label)
            cell.font = Font(bold=True, color=white)
            cell.fill = PatternFill("solid", fgColor=navy)
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = Border(left=thin, right=thin, top=thin, bottom=thin)
            for r in range(5, 8):
                ws.cell(r, col).fill = PatternFill("solid", fgColor=navy)
                ws.cell(r, col).border = Border(left=thin, right=thin, top=thin, bottom=thin)

        for col, label in enumerate(["a", "b", "c", "d", "e", "f"], start=2):
            cell = ws.cell(8, col, label)
            cell.font = Font(italic=True, color="666666")
            cell.alignment = Alignment(horizontal="center")
            cell.border = Border(left=thin, right=thin, top=thin, bottom=thin)

        # Baris saldo awal menjadi dasar saldo berjalan bulan laporan.
        row_num = 10
        running_balance = opening_balance
        ws.cell(row_num, 3, start_date)
        ws.cell(row_num, 4, "Saldo awal bulan")
        ws.cell(row_num, 5, float(opening_balance))
        ws.cell(row_num, 7, float(opening_balance))
        ws.cell(row_num, 3).number_format = "dd/mm/yyyy"
        row_num += 1

        income_total = Decimal("0")
        expense_total = Decimal("0")
        for index, item in enumerate(rows, start=1):
            amount = Decimal(str(item["amount"]))
            income = amount if item["transaction_type"] == "income" else Decimal("0")
            expense = amount if item["transaction_type"] == "expense" else Decimal("0")
            income_total += income
            expense_total += expense
            running_balance += income - expense

            ws.cell(row_num, 2, index)
            ws.cell(row_num, 3, item["transaction_date"])
            description = item["description"] or ""
            if item["category_name"]:
                description += f" ({item['category_name']})"
            if item["reference_number"]:
                description += f" | Ref: {item['reference_number']}"
            if item["notes"]:
                description += f" | {item['notes']}"
            ws.cell(row_num, 4, description)
            if income:
                ws.cell(row_num, 5, float(income))
            if expense:
                ws.cell(row_num, 6, float(expense))
            ws.cell(row_num, 7, float(running_balance))
            ws.cell(row_num, 3).number_format = "dd/mm/yyyy"
            row_num += 1

        total_row = row_num
        ws.cell(total_row, 4, "JUMLAH")
        ws.cell(total_row, 5, float(income_total))
        ws.cell(total_row, 6, float(expense_total))
        ws.cell(total_row, 7, float(running_balance))
        for col in range(2, 8):
            cell = ws.cell(total_row, col)
            cell.font = Font(bold=True)
            cell.fill = PatternFill("solid", fgColor=light_blue)
            cell.border = Border(top=Side(style="medium", color=navy), bottom=thin)
        row_num += 3

        ws.merge_cells(start_row=row_num, start_column=5, end_row=row_num, end_column=7)
        ws.cell(row_num, 5, f"Mojopitu, {datetime.now(JAKARTA).strftime('%d-%m-%Y')}")
        ws.cell(row_num, 5).alignment = Alignment(horizontal="center")
        row_num += 1
        ws.merge_cells(start_row=row_num, start_column=2, end_row=row_num, end_column=4)
        ws.merge_cells(start_row=row_num, start_column=5, end_row=row_num, end_column=7)
        ws.cell(row_num, 2, "Direktur BUMDes")
        ws.cell(row_num, 5, "Bendahara BUMDes")
        ws.cell(row_num, 2).alignment = Alignment(horizontal="center")
        ws.cell(row_num, 5).alignment = Alignment(horizontal="center")
        row_num += 4
        ws.merge_cells(start_row=row_num, start_column=2, end_row=row_num, end_column=4)
        ws.merge_cells(start_row=row_num, start_column=5, end_row=row_num, end_column=7)
        ws.cell(row_num, 2, "(............................)")
        ws.cell(row_num, 5, "(............................)")
        ws.cell(row_num, 2).alignment = Alignment(horizontal="center")
        ws.cell(row_num, 5).alignment = Alignment(horizontal="center")

        for col, width in {"B": 5, "C": 16, "D": 43, "E": 19, "F": 19, "G": 21}.items():
            ws.column_dimensions[col].width = width
        for row in ws.iter_rows(min_row=8, max_row=row_num, min_col=2, max_col=7):
            for cell in row:
                cell.border = Border(left=thin, right=thin, top=thin, bottom=thin)
                if cell.column in (5, 6, 7) and cell.row >= 10:
                    cell.number_format = money_fmt
                if cell.column in (2, 3):
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                elif cell.column in (5, 6, 7):
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                elif cell.column == 4:
                    cell.alignment = Alignment(vertical="center", wrap_text=True)

        ws.freeze_panes = "B10"
        ws.sheet_view.showGridLines = False
        ws.page_setup.orientation = "landscape"
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_margins.left = 0.25
        ws.page_margins.right = 0.25
        ws.page_margins.top = 0.5
        ws.page_margins.bottom = 0.5
        ws.print_title_rows = "1:8"
        ws.print_area = f"B1:G{row_num}"
        ws.oddFooter.center.text = "BUMDesa Sapta Utama Mojopitu"
        ws.oddFooter.right.text = "Halaman &P dari &N"

        output = BytesIO()
        wb.save(output)
        output.seek(0)
        filename = f"laporan_bumdes_sapta_utama_{year}_{month:02d}.xlsx"
        return send_file(
            output,
            as_attachment=True,
            download_name=filename,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
    except ValueError:
        return failure("Parameter laporan tidak valid.")
    except Exception:
        app.logger.exception("Ekspor laporan Excel gagal.")
        return failure("Laporan Excel tidak dapat dibuat.", 500)


# ============================================================
# ERROR HANDLER
# ============================================================

@app.errorhandler(404)
def not_found(error):
    return failure("Endpoint tidak ditemukan.", 404)


@app.errorhandler(405)
def method_not_allowed(error):
    return failure("Metode permintaan tidak diizinkan.", 405)


@app.errorhandler(413)
def request_too_large(error):
    return failure("Ukuran data terlalu besar.", 413)


@app.errorhandler(500)
def internal_error(error):
    app.logger.exception("Internal server error.")
    return failure("Terjadi kesalahan pada server.", 500)


# ============================================================
# VERCEL ENTRY POINT / LOCAL DEVELOPMENT
# ============================================================

if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=7009,
        debug=False
    )
