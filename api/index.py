
import os
import hmac
import secrets
from datetime import date, datetime
from decimal import Decimal
from functools import wraps
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from flask import Flask, jsonify, request, session
from werkzeug.security import check_password_hash


# ============================================================
# SAPTA PPOB - BACKEND API
# Flask + PostgreSQL Neon + Vercel
# ============================================================

APP_NAME = "SAPTA PPOB"
APP_VERSION = "1.0.0"

DATABASE_URL = os.getenv("DATABASE_URL", "")
SESSION_SECRET = os.getenv("SESSION_SECRET", "")
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")

COOKIE_SECURE = os.getenv("COOKIE_SECURE", "true").lower() == "true"

app = Flask(
    __name__,
    static_folder="../static",
    template_folder="../templates"
)

app.secret_key = SESSION_SECRET or secrets.token_hex(32)

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=COOKIE_SECURE,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=3600 * 8,
    MAX_CONTENT_LENGTH=1024 * 1024
)


# ============================================================
# RESPONSE AND SERIALIZATION
# ============================================================

def json_safe(value):
    """Convert PostgreSQL values into JSON-compatible values."""

    if isinstance(value, Decimal):
        return float(value)

    if isinstance(value, (date, datetime)):
        return value.isoformat()

    if isinstance(value, (UUID,)):
        return str(value)

    if isinstance(value, dict):
        return {key: json_safe(item) for key, item in value.items()}

    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]

    return value


def success(data=None, message="Berhasil", status=200):
    return jsonify({
        "success": True,
        "message": message,
        "data": json_safe(data)
    }), status


def error(message="Terjadi kesalahan", status=400):
    return jsonify({
        "success": False,
        "message": message,
        "data": None
    }), status


def get_json():
    if not request.is_json:
        return None
    return request.get_json(silent=True)


# ============================================================
# DATABASE
# ============================================================

def get_db():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL belum dikonfigurasi.")

    return psycopg.connect(
        DATABASE_URL,
        row_factory=dict_row,
        connect_timeout=10
    )


def fetch_one(query, params=()):
    with get_db() as conn:
        return conn.execute(query, params).fetchone()


def fetch_all(query, params=()):
    with get_db() as conn:
        return conn.execute(query, params).fetchall()


def execute(query, params=()):
    with get_db() as conn:
        conn.execute(query, params)


# ============================================================
# AUTHENTICATION
# ============================================================

def password_matches(stored_password, supplied_password):
    """
    Supports a Werkzeug password hash.
    Plain-text environment password is also supported for initial setup.
    """

    if not stored_password:
        return False

    try:
        if stored_password.startswith(("scrypt:", "pbkdf2:")):
            return check_password_hash(stored_password, supplied_password)
    except Exception:
        return False

    return hmac.compare_digest(stored_password, supplied_password)


def login_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if not session.get("authenticated"):
            return error("Silakan login terlebih dahulu.", 401)
        return func(*args, **kwargs)

    return wrapper


def csrf_required(func):
    """
    Require a CSRF token for authenticated state-changing requests.
    The token is created at login and returned to the frontend.
    """

    @wraps(func)
    def wrapper(*args, **kwargs):
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            expected = session.get("csrf_token", "")
            supplied = request.headers.get("X-CSRF-Token", "")

            if not expected or not supplied:
                return error("Token keamanan tidak ditemukan.", 403)

            if not hmac.compare_digest(expected, supplied):
                return error("Token keamanan tidak valid.", 403)

        return func(*args, **kwargs)

    return wrapper


# ============================================================
# VALIDATION
# ============================================================

def parse_amount(value):
    try:
        amount = Decimal(str(value))
    except Exception:
        raise ValueError("Nominal tidak valid.")

    if not amount.is_finite() or amount <= 0:
        raise ValueError("Nominal harus lebih besar dari nol.")

    if amount > Decimal("999999999999999999"):
        raise ValueError("Nominal terlalu besar.")

    return amount.quantize(Decimal("0.01"))


def parse_date(value):
    try:
        return date.fromisoformat(str(value))
    except Exception:
        raise ValueError("Format tanggal harus YYYY-MM-DD.")


def required_text(value, field, max_length=500):
    text = str(value or "").strip()

    if not text:
        raise ValueError(f"{field} wajib diisi.")

    if len(text) > max_length:
        raise ValueError(f"{field} maksimal {max_length} karakter.")

    return text


# ============================================================
# GENERAL
# ============================================================

@app.get("/")
def home():
    return jsonify({
        "app": APP_NAME,
        "version": APP_VERSION,
        "status": "running",
        "message": "SAPTA PPOB API aktif."
    })


@app.get("/api/health")
def health():
    try:
        row = fetch_one("SELECT CURRENT_TIMESTAMP AS server_time")

        return success({
            "application": APP_NAME,
            "version": APP_VERSION,
            "database": "connected",
            "server_time": row["server_time"]
        }, "API dan database terhubung.")

    except Exception:
        app.logger.exception("Health check gagal.")
        return error("Database belum dapat dihubungi.", 503)


# ============================================================
# AUTH ROUTES
# ============================================================

@app.post("/api/login")
def login():
    data = get_json()

    if not isinstance(data, dict):
        return error("Data login tidak valid.")

    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))

    if not ADMIN_USERNAME or not ADMIN_PASSWORD:
        return error(
            "ADMIN_USERNAME dan ADMIN_PASSWORD belum dikonfigurasi.",
            503
        )

    if not hmac.compare_digest(username, ADMIN_USERNAME):
        return error("Username atau password salah.", 401)

    if not password_matches(ADMIN_PASSWORD, password):
        return error("Username atau password salah.", 401)

    session.clear()
    session.permanent = True
    session["authenticated"] = True
    session["username"] = username
    session["csrf_token"] = secrets.token_urlsafe(32)

    return success({
        "username": username,
        "csrf_token": session["csrf_token"]
    }, "Login berhasil.")


@app.post("/api/logout")
@login_required
@csrf_required
def logout():
    session.clear()
    return success(message="Logout berhasil.")


@app.get("/api/session")
def session_status():
    authenticated = bool(session.get("authenticated"))

    return success({
        "authenticated": authenticated,
        "username": session.get("username") if authenticated else None,
        "csrf_token": session.get("csrf_token") if authenticated else None
    })


# ============================================================
# CATEGORIES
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

    return success(rows)


@app.post("/api/categories")
@login_required
@csrf_required
def create_category():
    data = get_json()

    if not isinstance(data, dict):
        return error("Data kategori tidak valid.")

    try:
        name = required_text(data.get("name"), "Nama kategori", 100)
        transaction_type = str(data.get("transaction_type", "")).lower()

        if transaction_type not in ("income", "expense"):
            raise ValueError("Jenis kategori harus income atau expense.")

        description = str(data.get("description", "")).strip()

        with get_db() as conn:
            row = conn.execute("""
                INSERT INTO categories (
                    name,
                    transaction_type,
                    description,
                    is_system,
                    is_active,
                    sort_order
                )
                VALUES (%s, %s, %s, FALSE, TRUE, 100)
                RETURNING *
            """, (name, transaction_type, description)).fetchone()

        return success(row, "Kategori berhasil ditambahkan.", 201)

    except ValueError as exc:
        return error(str(exc))

    except psycopg.errors.UniqueViolation:
        return error("Kategori tersebut sudah tersedia.", 409)

    except Exception:
        app.logger.exception("Gagal membuat kategori.")
        return error("Gagal menyimpan kategori.", 500)


# ============================================================
# TRANSACTIONS
# ============================================================

@app.get("/api/transactions")
@login_required
def transactions():
    start_date = request.args.get("start_date")
    end_date = request.args.get("end_date")
    transaction_type = request.args.get("type")
    limit = request.args.get("limit", "100")

    try:
        limit = max(1, min(int(limit), 500))

        conditions = ["1=1"]
        params = []

        if start_date:
            conditions.append("t.transaction_date >= %s")
            params.append(parse_date(start_date))

        if end_date:
            conditions.append("t.transaction_date <= %s")
            params.append(parse_date(end_date))

        if transaction_type:
            if transaction_type not in ("income", "expense"):
                raise ValueError("Jenis transaksi tidak valid.")

            conditions.append("t.transaction_type = %s")
            params.append(transaction_type)

        params.append(limit)

        query = f"""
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
            WHERE {" AND ".join(conditions)}
            ORDER BY t.transaction_date DESC, t.created_at DESC
            LIMIT %s
        """

        rows = fetch_all(query, tuple(params))
        return success(rows)

    except ValueError as exc:
        return error(str(exc))

    except Exception:
        app.logger.exception("Gagal mengambil transaksi.")
        return error("Gagal mengambil data transaksi.", 500)


@app.post("/api/transactions")
@login_required
@csrf_required
def create_transaction():
    data = get_json()

    if not isinstance(data, dict):
        return error("Data transaksi tidak valid.")

    try:
        transaction_date = parse_date(data.get("transaction_date"))
        transaction_type = str(data.get("transaction_type", "")).lower()

        if transaction_type not in ("income", "expense"):
            raise ValueError("Jenis transaksi harus income atau expense.")

        amount = parse_amount(data.get("amount"))
        description = required_text(
            data.get("description"),
            "Keterangan",
            500
        )

        category_id = required_text(
            data.get("category_id"),
            "Kategori",
            50
        )

        reference_number = str(data.get("reference_number", "")).strip()
        notes = str(data.get("notes", "")).strip()

        # Ordinary transactions cannot be linked to an advance.
        # Advance repayments must use the dedicated endpoint.
        if data.get("fund_advance_id"):
            raise ValueError(
                "Gunakan endpoint pengembalian talangan untuk transaksi talangan."
            )

        with get_db() as conn:
            category = conn.execute("""
                SELECT id, transaction_type
                FROM categories
                WHERE id = %s AND is_active = TRUE
            """, (category_id,)).fetchone()

            if not category:
                raise ValueError("Kategori tidak ditemukan atau tidak aktif.")

            if category["transaction_type"] != transaction_type:
                raise ValueError(
                    "Jenis transaksi tidak sesuai dengan jenis kategori."
                )

            row = conn.execute("""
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
                reference_number or None,
                notes or None
            )).fetchone()

        return success(row, "Transaksi berhasil disimpan.", 201)

    except ValueError as exc:
        return error(str(exc))

    except Exception:
        app.logger.exception("Gagal menyimpan transaksi.")
        return error("Gagal menyimpan transaksi.", 500)


@app.delete("/api/transactions/<transaction_id>")
@login_required
@csrf_required
def delete_transaction(transaction_id):
    """
    Deletion is deliberately restricted.
    Transactions linked to an advance cannot be deleted here.
    """

    try:
        UUID(transaction_id)

        with get_db() as conn:
            row = conn.execute("""
                SELECT id, fund_advance_id
                FROM transactions
                WHERE id = %s
                FOR UPDATE
            """, (transaction_id,)).fetchone()

            if not row:
                return error("Transaksi tidak ditemukan.", 404)

            if row["fund_advance_id"]:
                return error(
                    "Transaksi pengembalian talangan tidak dapat dihapus melalui fitur ini.",
                    409
                )

            conn.execute("""
                DELETE FROM transactions WHERE id = %s
            """, (transaction_id,))

        return success(message="Transaksi berhasil dihapus.")

    except ValueError:
        return error("ID transaksi tidak valid.")

    except Exception:
        app.logger.exception("Gagal menghapus transaksi.")
        return error("Gagal menghapus transaksi.", 500)


# ============================================================
# FUND ADVANCES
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

    return success(rows)


@app.post("/api/advances")
@login_required
@csrf_required
def create_advance():
    data = get_json()

    if not isinstance(data, dict):
        return error("Data talangan tidak valid.")

    try:
        advance_date = parse_date(data.get("advance_date"))
        amount = parse_amount(data.get("amount"))
        purpose = required_text(data.get("purpose"), "Tujuan talangan", 500)
        fund_source_id = required_text(
            data.get("fund_source_id"),
            "Sumber dana",
            50
        )

        notes = str(data.get("notes", "")).strip()

        with get_db() as conn:
            source = conn.execute("""
                SELECT id, name
                FROM fund_sources
                WHERE id = %s AND is_active = TRUE
            """, (fund_source_id,)).fetchone()

            if not source:
                raise ValueError("Sumber dana tidak ditemukan.")

            category = conn.execute("""
                SELECT id
                FROM categories
                WHERE name = %s
                  AND transaction_type = 'income'
                  AND is_active = TRUE
                LIMIT 1
            """, (
                "Talangan " + source["name"]
                if source["name"] != "Lainnya"
                else "Pemasukan Lainnya",
            )).fetchone()

            if not category:
                raise ValueError(
                    "Kategori pemasukan talangan belum tersedia untuk sumber dana ini."
                )

            transaction = conn.execute("""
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
                notes or None
            )).fetchone()

            advance = conn.execute("""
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
                fund_source_id,
                advance_date,
                amount,
                purpose,
                transaction["id"],
                notes or None
            )).fetchone()

        return success(advance, "Talangan berhasil dicatat.", 201)

    except ValueError as exc:
        return error(str(exc))

    except Exception:
        app.logger.exception("Gagal menyimpan talangan.")
        return error("Gagal menyimpan talangan.", 500)


# ============================================================
# ADVANCE REPAYMENTS
# ============================================================

@app.post("/api/advances/<advance_id>/repayments")
@login_required
@csrf_required
def repay_advance(advance_id):
    data = get_json()

    if not isinstance(data, dict):
        return error("Data pengembalian tidak valid.")

    try:
        UUID(advance_id)

        repayment_date = parse_date(data.get("transaction_date"))
        amount = parse_amount(data.get("amount"))
        description = str(data.get("description", "")).strip()
        notes = str(data.get("notes", "")).strip()

        with get_db() as conn:
            advance = conn.execute("""
                SELECT
                    id,
                    fund_source_id,
                    amount,
                    purpose
                FROM fund_advances
                WHERE id = %s
                FOR UPDATE
            """, (advance_id,)).fetchone()

            if not advance:
                return error("Data talangan tidak ditemukan.", 404)

            repaid = conn.execute("""
                SELECT COALESCE(SUM(amount), 0) AS total
                FROM transactions
                WHERE fund_advance_id = %s
                  AND transaction_type = 'expense'
            """, (advance_id,)).fetchone()["total"]

            remaining = Decimal(str(advance["amount"])) - Decimal(str(repaid))

            if amount > remaining:
                raise ValueError(
                    "Pengembalian melebihi sisa talangan. "
                    f"Sisa talangan: Rp{remaining:,.2f}"
                )

            source = conn.execute("""
                SELECT name
                FROM fund_sources
                WHERE id = %s
            """, (advance["fund_source_id"],)).fetchone()

            category_name = (
                "Pengembalian Talangan " + source["name"]
                if source and source["name"] != "Lainnya"
                else "Pengeluaran Lainnya"
            )

            category = conn.execute("""
                SELECT id
                FROM categories
                WHERE name = %s
                  AND transaction_type = 'expense'
                  AND is_active = TRUE
                LIMIT 1
            """, (category_name,)).fetchone()

            if not category:
                raise ValueError(
                    f"Kategori '{category_name}' belum tersedia."
                )

            final_description = description or (
                "Pengembalian talangan " +
                (source["name"] if source else "Lainnya") +
                " - " + advance["purpose"]
            )

            transaction = conn.execute("""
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
                final_description,
                amount,
                advance_id,
                notes or None
            )).fetchone()

        return success(
            transaction,
            "Pengembalian talangan berhasil dicatat."
        )

    except ValueError as exc:
        return error(str(exc))

    except Exception:
        app.logger.exception("Gagal menyimpan pengembalian talangan.")
        return error("Gagal menyimpan pengembalian talangan.", 500)


# ============================================================
# FUND SOURCES
# ============================================================

@app.get("/api/fund-sources")
@login_required
def fund_sources():
    rows = fetch_all("""
        SELECT id, name, source_type
        FROM fund_sources
        WHERE is_active = TRUE
        ORDER BY name
    """)

    return success(rows)


# ============================================================
# OPENING BALANCE
# ============================================================

@app.get("/api/opening-balances")
@login_required
def get_opening_balances():
    rows = fetch_all("""
        SELECT id, period_start, amount, notes
        FROM opening_balances
        ORDER BY period_start DESC
    """)

    return success(rows)


@app.post("/api/opening-balances")
@login_required
@csrf_required
def set_opening_balance():
    data = get_json()

    if not isinstance(data, dict):
        return error("Data saldo awal tidak valid.")

    try:
        period_start = parse_date(data.get("period_start"))
        amount = Decimal(str(data.get("amount", 0)))

        if not amount.is_finite():
            raise ValueError("Saldo awal tidak valid.")

        notes = str(data.get("notes", "")).strip()

        with get_db() as conn:
            row = conn.execute("""
                INSERT INTO opening_balances (
                    period_start,
                    amount,
                    notes
                )
                VALUES (%s, %s, %s)
                ON CONFLICT (period_start)
                DO UPDATE SET
                    amount = EXCLUDED.amount,
                    notes = EXCLUDED.notes
                RETURNING *
            """, (
                period_start,
                amount,
                notes or None
            )).fetchone()

        return success(row, "Saldo awal berhasil disimpan.")

    except ValueError as exc:
        return error(str(exc))

    except Exception:
        app.logger.exception("Gagal menyimpan saldo awal.")
        return error("Gagal menyimpan saldo awal.", 500)


# ============================================================
# DASHBOARD
# ============================================================

@app.get("/api/dashboard")
@login_required
def dashboard():
    try:
        today = date.today()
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
            base_amount = opening["amount"]
        else:
            base_date = date(1900, 1, 1)
            base_amount = Decimal("0")

        totals = fetch_one("""
            SELECT
                COALESCE(SUM(
                    CASE WHEN transaction_type = 'income'
                    THEN amount ELSE 0 END
                ), 0) AS total_income,

                COALESCE(SUM(
                    CASE WHEN transaction_type = 'expense'
                    THEN amount ELSE 0 END
                ), 0) AS total_expense
            FROM transactions
            WHERE transaction_date >= %s
              AND transaction_date <= %s
        """, (base_date, today))

        monthly = fetch_one("""
            SELECT
                COALESCE(SUM(
                    CASE WHEN transaction_type = 'income'
                    THEN amount ELSE 0 END
                ), 0) AS income,

                COALESCE(SUM(
                    CASE WHEN transaction_type = 'expense'
                    THEN amount ELSE 0 END
                ), 0) AS expense
            FROM transactions
            WHERE transaction_date >= %s
              AND transaction_date <= %s
        """, (month_start, today))

        current_balance = (
            Decimal(str(base_amount))
            + Decimal(str(totals["total_income"]))
            - Decimal(str(totals["total_expense"]))
        )

        outstanding = fetch_one("""
            SELECT COALESCE(SUM(remaining_amount), 0) AS total
            FROM v_fund_advance_balances
        """)["total"]

        return success({
            "date": today,
            "opening_balance": base_amount,
            "total_income": totals["total_income"],
            "total_expense": totals["total_expense"],
            "current_balance": current_balance,
            "monthly_income": monthly["income"],
            "monthly_expense": monthly["expense"],
            "outstanding_advances": outstanding
        })

    except Exception:
        app.logger.exception("Dashboard gagal dimuat.")
        return error("Gagal mengambil data dashboard.", 500)


# ============================================================
# MONTHLY REPORT
# ============================================================

@app.get("/api/reports/monthly")
@login_required
def monthly_report():
    try:
        year = int(request.args.get("year", date.today().year))
        month = int(request.args.get("month", date.today().month))

        if year < 2000 or year > 2200 or month < 1 or month > 12:
            raise ValueError("Periode laporan tidak valid.")

        start_date = date(year, month, 1)

        if month == 12:
            end_date = date(year + 1, 1, 1)
        else:
            end_date = date(year, month + 1, 1)

        end_inclusive = date.fromordinal(end_date.toordinal() - 1)

        opening = fetch_one("""
            SELECT period_start, amount
            FROM opening_balances
            WHERE period_start <= %s
            ORDER BY period_start DESC
            LIMIT 1
        """, (start_date,))

        if opening:
            base_date = opening["period_start"]
            base_amount = Decimal(str(opening["amount"]))
        else:
            base_date = date(1900, 1, 1)
            base_amount = Decimal("0")

        previous = fetch_one("""
            SELECT
                COALESCE(SUM(
                    CASE WHEN transaction_type = 'income'
                    THEN amount ELSE 0 END
                ), 0) AS income,

                COALESCE(SUM(
                    CASE WHEN transaction_type = 'expense'
                    THEN amount ELSE 0 END
                ), 0) AS expense
            FROM transactions
            WHERE transaction_date >= %s
              AND transaction_date < %s
        """, (base_date, start_date))

        opening_balance = (
            base_amount
            + Decimal(str(previous["income"]))
            - Decimal(str(previous["expense"]))
        )

        rows = fetch_all("""
            SELECT
                t.id,
                t.transaction_date,
                t.transaction_type,
                c.name AS category_name,
                t.description,
                t.amount,
                t.reference_number,
                t.notes
            FROM transactions t
            LEFT JOIN categories c ON c.id = t.category_id
            WHERE t.transaction_date >= %s
              AND t.transaction_date <= %s
            ORDER BY t.transaction_date ASC, t.created_at ASC
        """, (start_date, end_inclusive))

        total_income = Decimal("0")
        total_expense = Decimal("0")
        balance = opening_balance
        ledger = []

        for row in rows:
            amount = Decimal(str(row["amount"]))

            if row["transaction_type"] == "income":
                total_income += amount
                balance += amount
                income = amount
                expense = Decimal("0")
            else:
                total_expense += amount
                balance -= amount
                income = Decimal("0")
                expense = amount

            item = dict(row)
            item["income"] = income
            item["expense"] = expense
            item["balance"] = balance
            ledger.append(item)

        return success({
            "period": {
                "year": year,
                "month": month,
                "start_date": start_date,
                "end_date": end_inclusive
            },
            "opening_balance": opening_balance,
            "total_income": total_income,
            "total_expense": total_expense,
            "closing_balance": balance,
            "transactions": ledger
        })

    except ValueError as exc:
        return error(str(exc))

    except Exception:
        app.logger.exception("Laporan bulanan gagal.")
        return error("Gagal membuat laporan bulanan.", 500)


# ============================================================
# ERROR HANDLERS
# ============================================================

@app.errorhandler(404)
def not_found(_error):
    if request.path.startswith("/api/"):
        return error("Endpoint tidak ditemukan.", 404)

    return error("Halaman tidak ditemukan.", 404)


@app.errorhandler(405)
def method_not_allowed(_error):
    return error("Metode request tidak diizinkan.", 405)


@app.errorhandler(413)
def request_too_large(_error):
    return error("Ukuran data terlalu besar.", 413)


@app.errorhandler(500)
def internal_error(_error):
    app.logger.exception("Internal server error.")
    return error("Terjadi kesalahan internal server.", 500)


# ============================================================
# LOCAL DEVELOPMENT
# ============================================================

if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=int(os.getenv("PORT", "5000")),
        debug=False
    )
