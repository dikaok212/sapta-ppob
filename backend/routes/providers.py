"""Provider account and deposit API routes for SAPTA PPOB.

Register this blueprint in api/index.py:
    from backend.routes.providers import provider_bp
    app.register_blueprint(provider_bp)

The routes reuse backend.services.provider_deposits and the existing
Flask session authentication used by api/index.py.
"""
from datetime import date, datetime
from decimal import Decimal
from functools import wraps
import hmac
from uuid import UUID

from flask import Blueprint, current_app, jsonify, request, session

from backend.services.provider_deposits import (
    ProviderDepositError,
    create_provider_account,
    get_provider_account,
    list_provider_accounts,
    list_provider_entries,
    record_provider_entry,
    record_provider_topup,
)

provider_bp = Blueprint("provider_api", __name__)


def _success(data=None, message="Berhasil", status=200):
    return jsonify({
        "success": True,
        "message": message,
        "data": _json_safe(data),
    }), status


def _failure(message="Terjadi kesalahan", status=400):
    return jsonify({
        "success": False,
        "message": message,
    }), status


def _json_safe(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _get_json_object():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValueError("Body request harus berupa objek JSON.")
    return data


def _login_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if not session.get("authenticated"):
            return _failure("Silakan login terlebih dahulu.", 401)
        return func(*args, **kwargs)
    return wrapper


def _csrf_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if not session.get("authenticated"):
            return _failure("Sesi login tidak ditemukan.", 401)

        supplied = request.headers.get("X-CSRF-Token", "")
        expected = session.get("csrf_token", "")

        if not supplied or not expected:
            return _failure("Token keamanan tidak ditemukan.", 403)
        if not hmac.compare_digest(supplied, expected):
            return _failure("Token keamanan tidak valid.", 403)

        return func(*args, **kwargs)
    return wrapper


def _handle_validation_error(exc):
    return _failure(str(exc), 400)


@provider_bp.get("/api/providers")
@_login_required
def providers_list():
    try:
        include_inactive = (
            request.args.get("include_inactive", "false").lower()
            in ("1", "true", "yes")
        )
        rows = list_provider_accounts(include_inactive=include_inactive)
        return _success(rows, "Daftar provider berhasil dimuat.")
    except (ProviderDepositError, ValueError) as exc:
        return _handle_validation_error(exc)
    except Exception:
        current_app.logger.exception("Gagal memuat daftar provider.")
        return _failure("Daftar provider gagal dimuat.", 500)


@provider_bp.post("/api/providers")
@_login_required
@_csrf_required
def providers_create():
    try:
        data = _get_json_object()
        row = create_provider_account(data)
        return _success(row, "Akun provider berhasil dibuat.", 201)
    except (ProviderDepositError, ValueError) as exc:
        message = str(exc)
        status = 409 if "sudah terdaftar" in message.lower() else 400
        return _failure(message, status)
    except Exception:
        current_app.logger.exception("Gagal membuat akun provider.")
        return _failure("Akun provider gagal dibuat.", 500)


@provider_bp.get("/api/providers/<provider_account_id>")
@_login_required
def providers_detail(provider_account_id):
    try:
        row = get_provider_account(provider_account_id)
        return _success(row, "Detail provider berhasil dimuat.")
    except (ProviderDepositError, ValueError) as exc:
        message = str(exc)
        status = 404 if "tidak ditemukan" in message.lower() else 400
        return _failure(message, status)
    except Exception:
        current_app.logger.exception("Gagal memuat detail provider.")
        return _failure("Detail provider gagal dimuat.", 500)


@provider_bp.get("/api/providers/<provider_account_id>/entries")
@_login_required
def providers_entries(provider_account_id):
    try:
        rows = list_provider_entries(
            provider_account_id=provider_account_id,
            start_date=request.args.get("start_date"),
            end_date=request.args.get("end_date"),
            limit=request.args.get("limit", 500),
            offset=request.args.get("offset", 0),
        )
        return _success(rows, "Riwayat mutasi provider berhasil dimuat.")
    except (ProviderDepositError, ValueError) as exc:
        message = str(exc)
        status = 404 if "tidak ditemukan" in message.lower() else 400
        return _failure(message, status)
    except Exception:
        current_app.logger.exception("Gagal memuat mutasi provider.")
        return _failure("Riwayat mutasi provider gagal dimuat.", 500)


@provider_bp.post("/api/providers/<provider_account_id>/entries")
@_login_required
@_csrf_required
def providers_entry_create(provider_account_id):
    try:
        data = _get_json_object()
        row = record_provider_entry(provider_account_id, data)
        return _success(row, "Mutasi saldo provider berhasil dicatat.", 201)
    except (ProviderDepositError, ValueError) as exc:
        message = str(exc)
        status = 404 if "tidak ditemukan" in message.lower() else 400
        return _failure(message, status)
    except Exception:
        current_app.logger.exception("Gagal mencatat mutasi provider.")
        return _failure("Mutasi saldo provider gagal dicatat.", 500)


@provider_bp.post("/api/providers/<provider_account_id>/topups")
@_login_required
@_csrf_required
def providers_topup(provider_account_id):
    try:
        data = _get_json_object()
        row = record_provider_topup(provider_account_id, data)
        return _success(
            row,
            "Top-up berhasil dicatat sebagai pengeluaran kas dan penambahan saldo provider.",
            201,
        )
    except (ProviderDepositError, ValueError) as exc:
        message = str(exc)
        status = 404 if "tidak ditemukan" in message.lower() else 400
        return _failure(message, status)
    except Exception:
        current_app.logger.exception("Gagal mencatat top-up provider.")
        return _failure("Top-up provider gagal dicatat.", 500)
