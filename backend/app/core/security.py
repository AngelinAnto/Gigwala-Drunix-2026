"""
GigWala Security & Authentication Module
- PBKDF2-HMAC-SHA256 password hashing with 16-byte CSPRNG salts and 100k iterations.
- Stateless HMAC-SHA256 JWT tokens with jti, iss, iat, exp claims.
- Fails startup in production if GIGWALA_SECRET_KEY is missing or weak.
"""

import os
import re
import hmac
import uuid
import json
import time
import base64
import hashlib
from typing import Optional, Dict, Any, Tuple

from app.core.config import load_jwt_secret

SECRET_KEY = load_jwt_secret()
TOKEN_EXPIRY_SECONDS = int(os.environ.get("TOKEN_EXPIRY_SECONDS", str(86400)))  # 24 hours
TOKEN_ISSUER = "gigwala-api"


def validate_password_strength(password: str) -> Tuple[bool, Optional[str]]:
    if not isinstance(password, str) or len(password) < 8:
        return False, "Password must be at least 8 characters long"
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return False, "Password must include at least one letter and one number"
    return True, None


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 100000)
    return f"{salt.hex()}:{key.hex()}"


def verify_password(password: str, hashed: str) -> bool:
    try:
        salt_hex, key_hex = hashed.split(":")
        salt = bytes.fromhex(salt_hex)
        key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 100000)
        return hmac.compare_digest(key.hex(), key_hex)
    except Exception:
        return False


def _b64_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("utf-8").rstrip("=")


def _b64_decode(data: str) -> bytes:
    padding = 4 - (len(data) % 4)
    if padding != 4:
        data += "=" * padding
    return base64.urlsafe_b64decode(data.encode("utf-8"))


def create_access_token(user_id: str, role: str, email: str, name: str) -> str:
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": user_id,
        "role": role,
        "email": email,
        "name": name,
        "iss": TOKEN_ISSUER,
        "jti": uuid.uuid4().hex,
        "iat": now,
        "exp": now + TOKEN_EXPIRY_SECONDS,
    }
    header_b64 = _b64_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("utf-8")
    signature = hmac.new(SECRET_KEY.encode("utf-8"), signing_input, hashlib.sha256).digest()
    sig_b64 = _b64_encode(signature)
    return f"{header_b64}.{payload_b64}.{sig_b64}"


def verify_access_token(token: str) -> Optional[Dict[str, Any]]:
    try:
        if not token or not isinstance(token, str):
            return None
        parts = token.split(".")
        if len(parts) != 3:
            return None
        header_b64, payload_b64, sig_b64 = parts
        signing_input = f"{header_b64}.{payload_b64}".encode("utf-8")
        expected_sig = hmac.new(SECRET_KEY.encode("utf-8"), signing_input, hashlib.sha256).digest()
        actual_sig = _b64_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, actual_sig):
            return None
        header = json.loads(_b64_decode(header_b64).decode("utf-8"))
        if header.get("alg") != "HS256":
            return None
        payload = json.loads(_b64_decode(payload_b64).decode("utf-8"))
        if payload.get("iss") != TOKEN_ISSUER:
            return None
        if payload.get("exp", 0) < time.time():
            return None
        if not payload.get("sub") or payload.get("role") not in {"worker", "lender", "admin"}:
            return None
        return payload
    except Exception:
        return None
