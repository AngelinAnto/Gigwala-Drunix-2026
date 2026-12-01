"""
GigWala Central Configuration
Loads environment variables, validates production invariants, and strictly separates
local development/simulation settings from production YugabyteDB/KeyDB/DRUNIX config.
"""

import os
import secrets
import logging
from pathlib import Path
from typing import List

try:
    from dotenv import load_dotenv
    _env_path = Path(__file__).resolve().parents[3] / ".env"
    if _env_path.exists():
        load_dotenv(_env_path)
    _backend_env = Path(__file__).resolve().parents[2] / ".env"
    if _backend_env.exists():
        load_dotenv(_backend_env)
except ImportError:
    pass

logger = logging.getLogger("gigwala.config")

APP_ENV: str = os.environ.get("APP_ENV", "development").strip().lower()
IS_PRODUCTION: bool = APP_ENV == "production"

_INSECURE_PLACEHOLDERS = {
    "",
    "CHANGE_ME_USE_AT_LEAST_32_RANDOM_CHARS_IN_PRODUCTION",
    "gigwala_drunix_secure_secret_key_2026_finance_poc",
    "gigwala_drunix_secure_secret_2026",
    "secret",
    "changeme",
}

_INSECURE_SALTS = {
    "",
    "CHANGE_ME_SALT_FOR_PSEUDONYMOUS_WORKER_HASHES",
    "gigwala_dev_salt_change_me_before_real_deployment_2026",
}


def load_jwt_secret() -> str:
    raw = os.environ.get("GIGWALA_SECRET_KEY", "").strip()
    if raw in _INSECURE_PLACEHOLDERS or len(raw) < 32:
        if IS_PRODUCTION:
            raise RuntimeError(
                "FATAL: GIGWALA_SECRET_KEY must be set to a strong random secret (>= 32 chars) in production."
            )
        if raw and raw in _INSECURE_PLACEHOLDERS:
            raise RuntimeError(
                "FATAL: Refusing to start with a known placeholder/insecure GIGWALA_SECRET_KEY."
            )
        # Ephemeral per-process CSPRNG secret for local development/testing only
        ephemeral = secrets.token_urlsafe(48)
        logger.warning(
            "GIGWALA_SECRET_KEY not set in %s mode; generated an ephemeral per-process dev secret.",
            APP_ENV,
        )
        return ephemeral
    return raw


_DEV_EPHEMERAL_SALT: str = ""


def load_data_salt() -> str:
    global _DEV_EPHEMERAL_SALT
    raw = os.environ.get("GIGWALA_DATA_SALT", "").strip()
    if raw in _INSECURE_SALTS or len(raw) < 16:
        if IS_PRODUCTION:
            raise RuntimeError(
                "FATAL: GIGWALA_DATA_SALT must be explicitly configured (>= 16 chars) in production."
            )
        if raw and raw in _INSECURE_SALTS:
            raise RuntimeError(
                "FATAL: Refusing to start with a known placeholder GIGWALA_DATA_SALT."
            )
        if not _DEV_EPHEMERAL_SALT:
            _DEV_EPHEMERAL_SALT = secrets.token_hex(24)
            logger.warning(
                "GIGWALA_DATA_SALT not set in %s mode; generated an ephemeral dev salt "
                "(workerHash values will not persist across restarts until GIGWALA_DATA_SALT is set).",
                APP_ENV,
            )
        return _DEV_EPHEMERAL_SALT
    return raw


def load_cors_origins() -> List[str]:
    raw = os.environ.get("CORS_ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    origins = [o.strip() for o in raw.split(",") if o.strip()]
    if "*" in origins:
        if IS_PRODUCTION:
            raise RuntimeError("FATAL: Wildcard '*' is forbidden in CORS_ALLOWED_ORIGINS in production.")
        logger.warning("Wildcard CORS origin is disallowed; falling back to localhost defaults.")
        return ["http://localhost:5173", "http://127.0.0.1:5173"]
    return origins or ["http://localhost:5173"]


# Database configuration
DB_BACKEND: str = os.environ.get("DB_BACKEND", "sqlite").strip().lower()
if DB_BACKEND not in {"sqlite", "yugabyte"}:
    raise RuntimeError(f"Unsupported DB_BACKEND={DB_BACKEND!r}; expected 'yugabyte' or 'sqlite'.")
if IS_PRODUCTION and DB_BACKEND != "yugabyte":
    raise RuntimeError("FATAL: Production requires DB_BACKEND=yugabyte (SQLite is dev/test only).")

YB_CONFIG = {
    "host": os.environ.get("YB_HOST", "localhost"),
    "port": int(os.environ.get("YB_PORT", "5433")),
    "user": os.environ.get("YB_USER", "yugabyte"),
    "password": os.environ.get("YB_PASSWORD", ""),
    "database": os.environ.get("YB_DATABASE", "yugabyte"),
    "sslmode": os.environ.get("YB_SSLMODE", "disable"),
    "minconn": int(os.environ.get("YB_POOL_MIN", "2")),
    "maxconn": int(os.environ.get("YB_POOL_MAX", "10")),
}

# KeyDB configuration
KEYDB_MODE: str = os.environ.get("KEYDB_MODE", "memory").strip().lower()
if KEYDB_MODE not in {"keydb", "memory"}:
    raise RuntimeError(f"Unsupported KEYDB_MODE={KEYDB_MODE!r}; expected 'keydb' or 'memory'.")
if IS_PRODUCTION and KEYDB_MODE != "keydb":
    raise RuntimeError("FATAL: Production requires KEYDB_MODE=keydb.")

KEYDB_CONFIG = {
    "host": os.environ.get("KEYDB_HOST", "localhost"),
    "port": int(os.environ.get("KEYDB_PORT", "6479")),
    "password": os.environ.get("KEYDB_PASSWORD", "") or None,
    "db": int(os.environ.get("KEYDB_DB", "0")),
    "tls": os.environ.get("KEYDB_TLS", "false").strip().lower() == "true",
    "transient_ttl": int(os.environ.get("KEYDB_TRANSIENT_TTL_SECONDS", "900")),
    "private_ttl": int(os.environ.get("KEYDB_PRIVATE_TTL_SECONDS", "3600")),
    "cache_ttl": int(os.environ.get("KEYDB_CACHE_TTL_SECONDS", "300")),
}

# DRUNIX / Hyperledger Fabric configuration
DRUNIX_MODE: str = os.environ.get("DRUNIX_MODE", "SIMULATION").strip().upper()
if DRUNIX_MODE not in {"SIMULATION", "REAL_NETWORK"}:
    raise RuntimeError(f"Unsupported DRUNIX_MODE={DRUNIX_MODE!r}; expected 'SIMULATION' or 'REAL_NETWORK'.")
if IS_PRODUCTION and DRUNIX_MODE != "REAL_NETWORK":
    raise RuntimeError("FATAL: Production requires DRUNIX_MODE=REAL_NETWORK.")

CORS_ALLOWED_ORIGINS: List[str] = load_cors_origins()
MAX_UPLOAD_BYTES: int = int(os.environ.get("MAX_UPLOAD_BYTES", str(15 * 1024 * 1024)))
RATE_LIMIT_AUTH_PER_MIN: int = int(os.environ.get("RATE_LIMIT_AUTH_PER_MIN", "20"))
RATE_LIMIT_UPLOAD_PER_MIN: int = int(os.environ.get("RATE_LIMIT_UPLOAD_PER_MIN", "30"))
ADMIN_PROVISION_TOKEN: str = os.environ.get("ADMIN_PROVISION_TOKEN", "").strip()
