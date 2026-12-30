
"""Centralized application configuration."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    session_secret: str
    admin_username: str
    admin_password: str
    is_vercel: bool
    timezone: str = "Asia/Jakarta"


def load_settings() -> Settings:
    is_vercel = os.getenv("VERCEL", "").lower() == "1"

    database_url = os.getenv("DATABASE_URL", "").strip()
    session_secret = os.getenv("SESSION_SECRET", "").strip()
    admin_username = os.getenv("ADMIN_USERNAME", "").strip()
    admin_password = os.getenv("ADMIN_PASSWORD", "").strip()

    missing = []

    if not database_url:
        missing.append("DATABASE_URL")

    if not session_secret:
        missing.append("SESSION_SECRET")

    if not admin_username:
        missing.append("ADMIN_USERNAME")

    if not admin_password:
        missing.append("ADMIN_PASSWORD")

    if missing:
        location = (
            "Vercel Environment Variables"
            if is_vercel
            else "environment/.env"
        )

        raise RuntimeError(
            "Konfigurasi belum lengkap: "
            + ", ".join(missing)
            + f". Atur variabel tersebut melalui {location}."
        )

    if len(session_secret) < 32:
        raise RuntimeError(
            "SESSION_SECRET minimal harus 32 karakter."
        )

    return Settings(
        database_url=database_url,
        session_secret=session_secret,
        admin_username=admin_username,
        admin_password=admin_password,
        is_vercel=is_vercel,
    )
