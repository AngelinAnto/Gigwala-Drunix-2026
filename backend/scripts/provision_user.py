"""
Secure Administrative Provisioning CLI for Admin & Lender Accounts.
Public registration only allows 'worker' accounts; admin and lender accounts
must be provisioned out-of-band via this script (using getpass prompt or piped stdin,
never CLI password flags that leak into shell history or process listings).
"""

import os
import sys
import uuid
import getpass
import argparse
from datetime import datetime, timezone
from pathlib import Path

backend_dir = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(backend_dir))

from app.core.database import init_db, execute_one, transaction, record_audit
from app.core.security import hash_password, validate_password_strength


def provision_privileged_user(
    email: str,
    password: str,
    role: str,
    name: str,
    phone: str = "",
    institution_name: str = "Partner Financial Institution",
    institution_type: str = "NBFC",
    license_number: str = "",
    provisioned_by: str = "cli_operator",
) -> dict:
    init_db()
    role = role.strip().lower()
    if role not in ("admin", "lender"):
        raise ValueError("Privileged provisioning is for 'admin' or 'lender' roles only")

    ok, err = validate_password_strength(password)
    if not ok:
        raise ValueError(err)

    email = email.strip().lower()
    if execute_one("SELECT id FROM users WHERE email = ?", (email,)):
        raise ValueError(f"User with email {email} already exists")

    now = datetime.now(timezone.utc).isoformat()
    user_id = f"usr_{role}_{uuid.uuid4().hex[:10]}"
    pw_hash = hash_password(password)

    with transaction() as conn:
        conn.execute(
            "INSERT INTO users (id, email, password_hash, role, name, phone, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
            (user_id, email, pw_hash, role, name.strip(), phone.strip(), now),
        )
        if role == "lender":
            lender_id = f"lp_{uuid.uuid4().hex[:10]}"
            conn.execute(
                """
                INSERT INTO lender_profiles (
                    id, user_id, institution_name, institution_type,
                    license_number, contact_email, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (lender_id, user_id, institution_name, institution_type, license_number, email, now),
            )

    record_audit(
        action="PRIVILEGED_USER_PROVISIONED_CLI",
        entity_type="users",
        entity_id=user_id,
        details={"role": role, "email": email, "provisionedBy": provisioned_by},
        user_id=user_id,
        role="system_cli",
        ip_address="cli-local",
    )
    return {"user_id": user_id, "email": email, "role": role, "name": name}


def _read_password_securely(from_stdin: bool = False) -> str:
    if from_stdin:
        if sys.stdin.isatty():
            raise ValueError("--password-stdin requires piped stdin input")
        pw = sys.stdin.readline().rstrip("\r\n")
        if not pw:
            raise ValueError("Empty password on stdin")
        return pw

    pw = getpass.getpass("Enter password for new privileged user: ")
    pw2 = getpass.getpass("Confirm password: ")
    if pw != pw2:
        raise ValueError("Passwords do not match")
    return pw


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Securely provision GigWala Admin or Lender account (prompts for password via getpass)",
        allow_abbrev=False,
    )
    parser.add_argument("--email", required=True)
    parser.add_argument("--role", required=True, choices=["admin", "lender"])
    parser.add_argument("--name", required=True)
    parser.add_argument("--phone", default="")
    parser.add_argument("--institution", default="Partner Bank / NBFC")
    parser.add_argument("--license", default="")
    parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read password from piped stdin instead of interactive prompt (never pass via CLI flags)",
    )
    args = parser.parse_args()

    password = _read_password_securely(from_stdin=args.password_stdin)
    res = provision_privileged_user(
        email=args.email,
        password=password,
        role=args.role,
        name=args.name,
        phone=args.phone,
        institution_name=args.institution,
        license_number=args.license,
    )
    print("Provisioned:", res)
