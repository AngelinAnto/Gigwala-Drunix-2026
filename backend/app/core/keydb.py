"""
GigWala KeyDB Private & Transient Data Store
Mirrors DRUNIX KeyDB transient store architecture:
- Holds temporary extracted statement transactions, sensitive verification buffers,
  private worker vault tokens, assessment caches, and API rate-limit counters.
- Enforces strict TTL expiration policies (DPDP Act data minimization).
- NEVER stores raw financial statements or PII on the shared DRUNIX ledger.
- Supports KEYDB_MODE=keydb (real KeyDB/Redis server) and KEYDB_MODE=memory (explicit dev/test only).
  Never silently falls back to memory when KEYDB_MODE=keydb.
"""

import os
import json
import time
import threading
import logging
from typing import Any, Dict, Optional

from app.core.config import KEYDB_MODE, KEYDB_CONFIG, APP_ENV

logger = logging.getLogger("gigwala.keydb")


class KeyDBUnavailableError(RuntimeError):
    """Raised when KeyDB is configured (KEYDB_MODE=keydb) but unreachable."""


class _InMemoryTTLStore:
    """Thread-safe TTL store used ONLY when KEYDB_MODE=memory in dev/test."""

    def __init__(self):
        self._data: Dict[str, tuple[str, Optional[float]]] = {}
        self._lock = threading.Lock()

    def _purge_if_expired(self, key: str) -> None:
        item = self._data.get(key)
        if item is not None and item[1] is not None and time.time() >= item[1]:
            del self._data[key]

    def setex(self, key: str, ttl_seconds: int, value: str) -> bool:
        if ttl_seconds <= 0:
            raise ValueError("TTL must be positive")
        expires_at = time.time() + ttl_seconds
        with self._lock:
            self._data[key] = (value, expires_at)
        return True

    def get(self, key: str) -> Optional[str]:
        with self._lock:
            self._purge_if_expired(key)
            item = self._data.get(key)
            return item[0] if item else None

    def delete(self, key: str) -> int:
        with self._lock:
            return 1 if self._data.pop(key, None) is not None else 0

    def ttl(self, key: str) -> int:
        with self._lock:
            self._purge_if_expired(key)
            item = self._data.get(key)
            if item is None:
                return -2
            if item[1] is None:
                return -1
            return max(0, int(item[1] - time.time()))

    def incr_with_ttl(self, key: str, window_seconds: int) -> int:
        with self._lock:
            self._purge_if_expired(key)
            item = self._data.get(key)
            if item is None:
                self._data[key] = ("1", time.time() + window_seconds)
                return 1
            count = int(item[0]) + 1
            self._data[key] = (str(count), item[1])
            return count

    def ping(self) -> bool:
        return True


_mem_store = _InMemoryTTLStore()
_redis_client = None


def get_keydb_mode() -> str:
    return os.environ.get("KEYDB_MODE", KEYDB_MODE).strip().lower()


def _get_redis_client():
    global _redis_client
    if _redis_client is not None:
        return _redis_client
    try:
        import redis
    except ImportError as exc:
        raise KeyDBUnavailableError("redis package is required for KEYDB_MODE=keydb") from exc

    host = os.environ.get("KEYDB_HOST", KEYDB_CONFIG["host"])
    port = int(os.environ.get("KEYDB_PORT", str(KEYDB_CONFIG["port"])))
    password = os.environ.get("KEYDB_PASSWORD", KEYDB_CONFIG["password"] or "") or None
    db = int(os.environ.get("KEYDB_DB", str(KEYDB_CONFIG["db"])))
    use_tls = os.environ.get("KEYDB_TLS", str(KEYDB_CONFIG["tls"])).strip().lower() == "true"

    client = redis.Redis(
        host=host,
        port=port,
        password=password,
        db=db,
        ssl=use_tls,
        decode_responses=True,
        socket_connect_timeout=3,
        socket_timeout=3,
    )
    try:
        client.ping()
    except Exception as exc:
        raise KeyDBUnavailableError(f"KeyDB unreachable at {host}:{port}: {exc}") from exc

    _redis_client = client
    return _redis_client


def reset_keydb_client() -> None:
    global _redis_client
    if _redis_client is not None:
        try:
            _redis_client.close()
        except Exception:
            pass
        _redis_client = None


def set_transient_json(key: str, data: Any, ttl_seconds: Optional[int] = None) -> str:
    """Store sensitive/temporary JSON with mandatory TTL."""
    ttl = int(ttl_seconds or KEYDB_CONFIG["transient_ttl"])
    if ttl <= 0:
        raise ValueError("TTL must be positive for DPDP transient storage")
    payload = json.dumps(data, default=str)
    mode = get_keydb_mode()
    if mode == "keydb":
        client = _get_redis_client()
        client.setex(key, ttl, payload)
    elif mode == "memory":
        if APP_ENV == "production":
            raise KeyDBUnavailableError("In-memory KeyDB store is forbidden in production")
        _mem_store.setex(key, ttl, payload)
    else:
        raise KeyDBUnavailableError(f"Invalid KEYDB_MODE: {mode}")
    return key


def get_transient_json(key: str) -> Optional[Any]:
    mode = get_keydb_mode()
    if mode == "keydb":
        client = _get_redis_client()
        raw = client.get(key)
    elif mode == "memory":
        raw = _mem_store.get(key)
    else:
        raise KeyDBUnavailableError(f"Invalid KEYDB_MODE: {mode}")
    if raw is None:
        return None
    return json.loads(raw)


def delete_transient(key: str) -> int:
    mode = get_keydb_mode()
    if mode == "keydb":
        return int(_get_redis_client().delete(key))
    return _mem_store.delete(key)


def get_ttl(key: str) -> int:
    mode = get_keydb_mode()
    if mode == "keydb":
        return int(_get_redis_client().ttl(key))
    return _mem_store.ttl(key)


def check_rate_limit(scope: str, identifier: str, max_requests: int, window_seconds: int = 60) -> tuple[bool, int]:
    """Fixed-window rate limit counter backed by KeyDB (or in-memory in dev/test)."""
    key = f"gw:ratelimit:{scope}:{identifier}"
    mode = get_keydb_mode()
    if mode == "keydb":
        try:
            client = _get_redis_client()
            pipe = client.pipeline()
            pipe.incr(key)
            pipe.expire(key, window_seconds, nx=True)
            count, _ = pipe.execute()
            return int(count) <= max_requests, int(count)
        except Exception as exc:
            raise KeyDBUnavailableError(f"KeyDB rate-limit failure: {exc}") from exc
    count = _mem_store.incr_with_ttl(key, window_seconds)
    return count <= max_requests, count


def check_keydb_health() -> Dict[str, Any]:
    mode = get_keydb_mode()
    start = time.time()
    if mode == "memory":
        return {
            "healthy": True,
            "mode": "memory",
            "is_real_keydb": False,
            "note": "In-memory TTL store (development/test only)",
        }
    try:
        client = _get_redis_client()
        pong = client.ping()
        return {
            "healthy": bool(pong),
            "mode": "keydb",
            "is_real_keydb": True,
            "host": os.environ.get("KEYDB_HOST", KEYDB_CONFIG["host"]),
            "port": int(os.environ.get("KEYDB_PORT", str(KEYDB_CONFIG["port"]))),
            "latency_ms": round((time.time() - start) * 1000, 2),
        }
    except Exception as exc:
        return {
            "healthy": False,
            "mode": "keydb",
            "is_real_keydb": True,
            "host": os.environ.get("KEYDB_HOST", KEYDB_CONFIG["host"]),
            "port": int(os.environ.get("KEYDB_PORT", str(KEYDB_CONFIG["port"]))),
            "error": str(exc),
        }
