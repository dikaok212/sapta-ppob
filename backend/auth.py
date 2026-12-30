
"""Authentication primitives for the Flask API."""

from functools import wraps
from hmac import compare_digest

from flask import current_app, jsonify, request, session
from werkzeug.security import check_password_hash


def verify_admin_password(candidate: str) -> bool:
    """Verify admin password from Flask application config."""
    expected = current_app.config.get("ADMIN_PASSWORD", "")

    if not isinstance(candidate, str) or not expected:
        return False

    # Support Werkzeug password hashes and plaintext environment values.
    if expected.startswith(("scrypt:", "pbkdf2:")):
        try:
            return check_password_hash(expected, candidate)
        except (ValueError, TypeError):
            return False

    return compare_digest(candidate, expected)


def login_required(function):
    """Require an authenticated session."""

    @wraps(function)
    def wrapper(*args, **kwargs):
        if not session.get("authenticated"):
            return (
                jsonify({
                    "success": False,
                    "error": "Akses tidak sah. Silakan login.",
                }),
                401,
            )

        return function(*args, **kwargs)

    return wrapper


def csrf_required(function):
    """Require a valid CSRF token for protected requests."""

    @wraps(function)
    def wrapper(*args, **kwargs):
        expected = session.get("csrf_token")
        supplied = request.headers.get("X-CSRF-Token", "")

        if (
            not expected
            or not supplied
            or not compare_digest(expected, supplied)
        ):
            return (
                jsonify({
                    "success": False,
                    "error": "Token keamanan tidak valid.",
                }),
                403,
            )

        return function(*args, **kwargs)

    return wrapper
