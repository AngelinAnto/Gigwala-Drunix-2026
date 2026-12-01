"""
GigWala REST API Server
Production-hardened Tornado REST API enforcing:
- Strict CORS origin allowlist (never '*')
- KeyDB/rate-limiter throttling on auth, uploads, and assessments
- Public registration restricted strictly to 'worker' (no admin/lender self-signup)
- Explicit DPDP consent gating prior to document processing, assessment, or loan application
- Strict ownership & lender-assignment authorization on every resource (zero IDOR)
- Authentic health & DRUNIX explorer telemetry (DB backend, KeyDB mode, Fabric Gateway status)
- Non-PII audit logging for all security, financial, assessment, lending, and DRUNIX events
"""

import os
import sys
import hmac
import json
import uuid
import logging
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List

import tornado.web
import tornado.ioloop
import tornado.httpserver

current_dir = os.path.dirname(os.path.abspath(__file__))
backend_dir = os.path.dirname(current_dir)
sys.path.insert(0, backend_dir)

from app.core.config import (
    APP_ENV,
    IS_PRODUCTION,
    CORS_ALLOWED_ORIGINS,
    MAX_UPLOAD_BYTES,
    RATE_LIMIT_AUTH_PER_MIN,
    RATE_LIMIT_UPLOAD_PER_MIN,
)
from app.core.database import (
    init_db,
    execute_query,
    execute_one,
    execute_update,
    record_audit,
    create_notification,
    transaction,
    check_db_health,
)
from app.core.keydb import check_rate_limit, check_keydb_health
from app.core.security import (
    hash_password,
    verify_password,
    validate_password_strength,
    create_access_token,
    verify_access_token,
)
from app.drunix.adapter import (
    verify_feature_digest_on_chain,
    get_ledger_blocks,
    check_drunix_health,
    get_drunix_mode,
    DRUNIX_CHANNEL,
    DRUNIX_CHAINCODE,
)
from app.services.document_service import process_uploaded_document, UPLOAD_DIR
from app.services.assessment_service import generate_assessment_for_worker, REPORTS_DIR
from app.services.loan_service import (
    submit_loan_application,
    lender_decide_application,
    confirm_repayment_payment,
    trigger_missed_repayment_workflow,
    decide_schedule_revision,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("gigwala.server")

CONSENT_VERSION = "DPDP-2023-v1"


class BaseHandler(tornado.web.RequestHandler):
    """Base API handler with strict CORS allowlist, security headers, auth, and safe JSON."""

    def set_default_headers(self):
        origin = self.request.headers.get("Origin", "")
        if origin and origin in CORS_ALLOWED_ORIGINS:
            self.set_header("Access-Control-Allow-Origin", origin)
            self.set_header("Vary", "Origin")
        elif not origin and CORS_ALLOWED_ORIGINS:
            self.set_header("Access-Control-Allow-Origin", CORS_ALLOWED_ORIGINS[0])
        self.set_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.set_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Requested-With")
        self.set_header("X-Content-Type-Options", "nosniff")
        self.set_header("X-Frame-Options", "DENY")
        self.set_header("Cache-Control", "no-store")
        self.set_header("Content-Type", "application/json; charset=utf-8")

    def options(self, *args, **kwargs):
        origin = self.request.headers.get("Origin", "")
        if origin and origin not in CORS_ALLOWED_ORIGINS:
            self.set_status(403)
            self.finish(json.dumps({"error": "CORS origin not allowed"}))
            return
        self.set_status(204)
        self.finish()

    def client_ip(self) -> str:
        xff = self.request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        return xff or self.request.remote_ip or "127.0.0.1"

    def enforce_rate_limit(self, scope: str, max_req: int, identifier: Optional[str] = None) -> None:
        key = identifier or self.client_ip()
        allowed, count = check_rate_limit(scope, key, max_req, window_seconds=60)
        if not allowed:
            self.write_json({"error": f"Rate limit exceeded for {scope}. Please retry in 60 seconds."}, 429)
            raise tornado.web.Finish()

    def get_current_user_payload(self) -> Optional[Dict[str, Any]]:
        auth_header = self.request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return None
        token = auth_header[7:].strip()
        return verify_access_token(token)

    def require_auth(self, allowed_roles: Optional[List[str]] = None) -> Dict[str, Any]:
        payload = self.get_current_user_payload()
        if not payload:
            self.write_json({"error": "Authentication required. Invalid or expired token."}, 401)
            raise tornado.web.Finish()
        user_row = execute_one("SELECT id, is_active, role FROM users WHERE id = ?", (payload["sub"],))
        if not user_row or not user_row.get("is_active"):
            self.write_json({"error": "Account disabled or not found."}, 401)
            raise tornado.web.Finish()
        # Enforce live role parity so demoted/modified users cannot retain stale JWT privileges
        if user_row.get("role") != payload.get("role"):
            record_audit(
                action="TOKEN_ROLE_MISMATCH_REJECTED",
                entity_type="users",
                entity_id=payload["sub"],
                details={"tokenRole": payload.get("role"), "currentRole": user_row.get("role")},
                user_id=payload["sub"],
                role=user_row.get("role"),
                ip_address=self.client_ip(),
            )
            self.write_json({"error": "Token role no longer matches account role. Please sign in again."}, 401)
            raise tornado.web.Finish()
        if allowed_roles and payload.get("role") not in allowed_roles:
            self.write_json({"error": "Forbidden. Insufficient role permissions."}, 403)
            raise tornado.web.Finish()
        return payload

    def get_worker_profile_for_auth(self, auth: Dict[str, Any]) -> Dict[str, Any]:
        wp = execute_one("SELECT * FROM worker_profiles WHERE user_id = ?", (auth["sub"],))
        if not wp:
            self.write_json({"error": "Worker profile not found"}, 404)
            raise tornado.web.Finish()
        return wp

    def get_lender_profile_for_auth(self, auth: Dict[str, Any]) -> Dict[str, Any]:
        lp = execute_one("SELECT * FROM lender_profiles WHERE user_id = ?", (auth["sub"],))
        if not lp:
            self.write_json({"error": "Lender profile not found"}, 404)
            raise tornado.web.Finish()
        return lp

    def get_json_body(self) -> Dict[str, Any]:
        if len(self.request.body or b"") > 1024 * 1024:
            self.write_json({"error": "JSON payload exceeds 1 MB limit"}, 413)
            raise tornado.web.Finish()
        try:
            if not self.request.body:
                return {}
            data = json.loads(self.request.body.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Expected JSON object")
            return data
        except Exception:
            self.write_json({"error": "Invalid JSON request body"}, 400)
            raise tornado.web.Finish()

    def write_json(self, data: Any, status: int = 200):
        self.set_status(status)
        self.write(json.dumps(data, default=str))


# -----------------------------------------------------------------------------
# System & Health
# -----------------------------------------------------------------------------

class HealthHandler(BaseHandler):
    def get(self):
        db_health = check_db_health()
        keydb_health = check_keydb_health()
        drunix_health = check_drunix_health()
        overall_ok = db_health.get("healthy", False) and keydb_health.get("healthy", False)
        if get_drunix_mode() == "REAL_NETWORK" and not drunix_health.get("connected"):
            status = "degraded"
        elif overall_ok:
            status = "healthy"
        else:
            status = "unhealthy"

        self.write_json({
            "status": status,
            "service": "GigWala Credit Assessment & Repayment Platform",
            "version": "1.1.0",
            "environment": APP_ENV,
            "drunix_mode": get_drunix_mode(),
            "database": db_health,
            "keydb": keydb_health,
            "drunix": drunix_health,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })


# -----------------------------------------------------------------------------
# Authentication & Provisioning Endpoints
# -----------------------------------------------------------------------------

class RegisterHandler(BaseHandler):
    def post(self):
        self.enforce_rate_limit("auth_register", RATE_LIMIT_AUTH_PER_MIN)
        data = self.get_json_body()
        email = str(data.get("email", "")).strip().lower()
        password = str(data.get("password", ""))
        requested_role = str(data.get("role", "worker")).strip().lower()
        name = str(data.get("name", "")).strip()
        phone = str(data.get("phone", "")).strip()

        if not email or "@" not in email or not name:
            self.write_json({"error": "Valid email, password, and name are required"}, 400)
            return

        # Privilege escalation prevention: public registration is STRICTLY worker-only
        if requested_role != "worker":
            record_audit(
                action="PRIVILEGE_ESCALATION_BLOCKED",
                entity_type="users",
                entity_id=email,
                details={"attemptedRole": requested_role},
                ip_address=self.client_ip(),
            )
            self.write_json(
                {"error": "Public registration is restricted to worker accounts. Lender and admin accounts must be provisioned by an administrator."},
                403,
            )
            return

        pw_ok, pw_err = validate_password_strength(password)
        if not pw_ok:
            self.write_json({"error": pw_err}, 400)
            return

        existing = execute_one("SELECT id FROM users WHERE email = ?", (email,))
        if existing:
            self.write_json({"error": "An account with this email already exists"}, 400)
            return

        # Explicit consent ONLY: NEVER default consent to True during registration!
        consent_accepted = data.get("consent_accepted") is True
        consent_version = str(data.get("consent_version") or CONSENT_VERSION).strip()
        consent_scope = str(data.get("consent_scope") or "INCOME_ASSESSMENT_AND_REPAYMENT_ONLY").strip()

        user_id = f"usr_{int(datetime.now().timestamp() * 1000)}_{uuid.uuid4().hex[:6]}"
        profile_id = f"wp_{user_id[4:]}"
        pw_hash = hash_password(password)
        now = datetime.now(timezone.utc).isoformat()
        platforms = data.get("platforms", ["Swiggy"])
        if not isinstance(platforms, list) or not platforms:
            platforms = ["Swiggy"]
        primary_plat = str(data.get("primary_platform") or platforms[0])

        with transaction() as conn:
            conn.execute(
                """
                INSERT INTO users (id, email, password_hash, role, name, phone, is_active, created_at)
                VALUES (?, ?, ?, 'worker', ?, ?, 1, ?)
                """,
                (user_id, email, pw_hash, name, phone, now),
            )
            conn.execute(
                """
                INSERT INTO worker_profiles (
                    id, user_id, full_name, phone, city, platforms,
                    primary_platform, vehicle_type, years_in_gig,
                    monthly_target_earnings, consent_given, consent_timestamp,
                    consent_version, dpdp_consent_scope, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    profile_id,
                    user_id,
                    name,
                    phone,
                    str(data.get("city", "Bengaluru")),
                    json.dumps(platforms),
                    primary_plat,
                    str(data.get("vehicle_type", "Two-Wheeler")),
                    float(data.get("years_in_gig", 1.0)),
                    float(data.get("monthly_target", 25000.0)),
                    1 if consent_accepted else 0,
                    now if consent_accepted else None,
                    consent_version,
                    consent_scope,
                    now,
                    now,
                ),
            )
            if consent_accepted:
                conn.execute(
                    """
                    INSERT INTO consent_records (
                        id, worker_id, user_id, granted, consent_version, consent_scope, ip_address, recorded_at
                    ) VALUES (?, ?, ?, 1, ?, ?, ?, ?)
                    """,
                    (f"cns_{uuid.uuid4().hex[:12]}", profile_id, user_id, consent_version, consent_scope, self.client_ip(), now),
                )

        record_audit(
            action="USER_REGISTER",
            entity_type="users",
            entity_id=user_id,
            details={"role": "worker", "consentGranted": consent_accepted},
            user_id=user_id,
            role="worker",
            ip_address=self.client_ip(),
        )
        if consent_accepted:
            record_audit(
                action="CONSENT_GRANTED",
                entity_type="worker_profiles",
                entity_id=profile_id,
                details={"version": consent_version, "scope": consent_scope},
                user_id=user_id,
                role="worker",
                ip_address=self.client_ip(),
            )

        create_notification(
            user_id,
            "Welcome to GigWala",
            "Account created. Ensure DPDP consent is enabled before uploading statements.",
            "info",
            "/worker/profile",
        )

        token = create_access_token(user_id, "worker", email, name)
        self.write_json(
            {
                "message": "Worker registered successfully",
                "token": token,
                "user": {"id": user_id, "email": email, "role": "worker", "name": name},
                "consent_given": consent_accepted,
            },
            201,
        )


class LoginHandler(BaseHandler):
    def post(self):
        self.enforce_rate_limit("auth_login", RATE_LIMIT_AUTH_PER_MIN)
        data = self.get_json_body()
        email = str(data.get("email", "")).strip().lower()
        password = str(data.get("password", ""))

        user = execute_one("SELECT * FROM users WHERE email = ?", (email,))
        if not user or not user.get("is_active") or not verify_password(password, user["password_hash"]):
            record_audit(
                action="USER_LOGIN_FAILED",
                entity_type="users",
                entity_id=email or "unknown",
                details={"reason": "invalid_credentials"},
                ip_address=self.client_ip(),
            )
            self.write_json({"error": "Invalid email or password"}, 401)
            return

        profile_data = {}
        if user["role"] == "worker":
            wp = execute_one("SELECT * FROM worker_profiles WHERE user_id = ?", (user["id"],))
            if wp:
                profile_data = wp
        elif user["role"] == "lender":
            lp = execute_one("SELECT * FROM lender_profiles WHERE user_id = ?", (user["id"],))
            if lp:
                profile_data = lp

        token = create_access_token(user["id"], user["role"], user["email"], user["name"])
        record_audit(
            action="USER_LOGIN_SUCCESS",
            entity_type="users",
            entity_id=user["id"],
            details={"role": user["role"]},
            user_id=user["id"],
            role=user["role"],
            ip_address=self.client_ip(),
        )

        self.write_json({
            "token": token,
            "user": {
                "id": user["id"],
                "email": user["email"],
                "role": user["role"],
                "name": user["name"],
                "phone": user["phone"],
            },
            "profile": profile_data,
        })


class CurrentUserHandler(BaseHandler):
    def get(self):
        auth_user = self.require_auth()
        user = execute_one("SELECT id, email, role, name, phone, created_at FROM users WHERE id = ?", (auth_user["sub"],))
        if not user:
            self.write_json({"error": "User not found"}, 404)
            return

        profile = None
        if user["role"] == "worker":
            profile = execute_one("SELECT * FROM worker_profiles WHERE user_id = ?", (user["id"],))
        elif user["role"] == "lender":
            profile = execute_one("SELECT * FROM lender_profiles WHERE user_id = ?", (user["id"],))

        self.write_json({"user": user, "profile": profile})


# -----------------------------------------------------------------------------
# Worker Profile, Consent & Documents
# -----------------------------------------------------------------------------

class WorkerProfileHandler(BaseHandler):
    def get(self):
        auth = self.require_auth(["worker"])
        wp = self.get_worker_profile_for_auth(auth)
        self.write_json({**wp, "profile": wp})

    def put(self):
        auth = self.require_auth(["worker"])
        data = self.get_json_body()
        wp = self.get_worker_profile_for_auth(auth)

        now = datetime.now(timezone.utc).isoformat()
        platforms = data.get("platforms", wp.get("platforms") or ["Swiggy"])
        if not isinstance(platforms, list) or not platforms:
            platforms = ["Swiggy"]

        execute_update(
            """
            UPDATE worker_profiles SET
                full_name = ?,
                phone = ?,
                city = ?,
                platforms = ?,
                primary_platform = ?,
                vehicle_type = ?,
                years_in_gig = ?,
                monthly_target_earnings = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                str(data.get("full_name", wp["full_name"])).strip(),
                str(data.get("phone", wp.get("phone") or "")).strip(),
                str(data.get("city", wp.get("city") or "Bengaluru")).strip(),
                json.dumps(platforms),
                str(data.get("primary_platform", wp.get("primary_platform") or "Swiggy")).strip(),
                str(data.get("vehicle_type", wp.get("vehicle_type") or "Two-Wheeler")).strip(),
                float(data.get("years_in_gig", wp.get("years_in_gig") or 1.0)),
                float(data.get("monthly_target_earnings", wp.get("monthly_target_earnings") or 25000.0)),
                now,
                wp["id"],
            ),
        )

        record_audit(
            "PROFILE_UPDATED",
            "worker_profiles",
            wp["id"],
            {"city": data.get("city"), "platformCount": len(platforms)},
            auth["sub"],
            "worker",
            self.client_ip(),
        )
        self.write_json({"message": "Profile updated successfully"})


class WorkerConsentHandler(BaseHandler):
    def post(self):
        auth = self.require_auth(["worker"])
        data = self.get_json_body()
        wp = self.get_worker_profile_for_auth(auth)

        granted = data.get("granted", True)
        if not isinstance(granted, bool):
            self.write_json({"error": "'granted' must be a boolean"}, 400)
            return

        now = datetime.now(timezone.utc).isoformat()
        scope = str(data.get("scope") or "INCOME_ASSESSMENT_AND_REPAYMENT_ONLY").strip()
        version = str(data.get("consent_version") or CONSENT_VERSION).strip()

        with transaction() as conn:
            conn.execute(
                """
                UPDATE worker_profiles SET
                    consent_given = ?,
                    consent_timestamp = ?,
                    consent_version = ?,
                    dpdp_consent_scope = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (1 if granted else 0, now, version, scope, now, wp["id"]),
            )
            conn.execute(
                """
                INSERT INTO consent_records (
                    id, worker_id, user_id, granted, consent_version, consent_scope, ip_address, recorded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (f"cns_{uuid.uuid4().hex[:12]}", wp["id"], auth["sub"], 1 if granted else 0, version, scope, self.client_ip(), now),
            )

        record_audit(
            "CONSENT_GRANTED" if granted else "CONSENT_REVOKED",
            "worker_profiles",
            wp["id"],
            {"granted": granted, "version": version, "scope": scope},
            auth["sub"],
            "worker",
            self.client_ip(),
        )
        self.write_json({
            "message": "Consent recorded under DPDP Act requirements" if granted else "Consent withdrawn",
            "consent_given": granted,
            "consent_version": version,
            "timestamp": now,
        })


class WorkerDocumentsHandler(BaseHandler):
    def get(self):
        auth = self.require_auth(["worker", "lender", "admin"])
        if auth["role"] == "worker":
            wp = self.get_worker_profile_for_auth(auth)
            docs = execute_query(
                "SELECT id, worker_id, document_type, platform_name, filename, file_size, mime_type, status, reconciliation_status, opening_balance, closing_balance, calculated_closing, reconciliation_gap, total_credits, total_debits, verified_share, duplicate_count, unmatched_count, conflicting_count, reconciliation_details, created_at FROM uploaded_documents WHERE worker_id = ? ORDER BY created_at DESC",
                (wp["id"],),
            )
            self.write_json(docs)
            return

        if auth["role"] == "lender":
            lp = self.get_lender_profile_for_auth(auth)
            requested_worker_id = self.get_argument("worker_id", None)
            if requested_worker_id:
                assigned = execute_one(
                    "SELECT id FROM loan_applications WHERE worker_id = ? AND assigned_lender_id = ? LIMIT 1",
                    (requested_worker_id, lp["id"]),
                )
                if not assigned:
                    self.write_json({"error": "Forbidden. Worker does not have an application assigned to your lender account."}, 403)
                    return
                wp = execute_one("SELECT consent_given FROM worker_profiles WHERE id = ?", (requested_worker_id,))
                if not wp or not wp.get("consent_given"):
                    self.write_json({"error": "Access denied: worker has not granted DPDP consent."}, 403)
                    return
                docs = execute_query(
                    "SELECT id, worker_id, document_type, platform_name, filename, file_size, status, reconciliation_status, opening_balance, closing_balance, calculated_closing, reconciliation_gap, total_credits, total_debits, verified_share, duplicate_count, unmatched_count, conflicting_count, reconciliation_details, created_at FROM uploaded_documents WHERE worker_id = ? ORDER BY created_at DESC",
                    (requested_worker_id,),
                )
            else:
                docs = execute_query(
                    """
                    SELECT ud.id, ud.worker_id, ud.document_type, ud.platform_name, ud.filename, ud.file_size,
                           ud.status, ud.reconciliation_status, ud.reconciliation_gap, ud.verified_share, ud.created_at
                    FROM uploaded_documents ud
                    JOIN worker_profiles wp ON ud.worker_id = wp.id
                    WHERE wp.consent_given = 1
                      AND EXISTS (
                        SELECT 1 FROM loan_applications la
                        WHERE la.worker_id = ud.worker_id AND la.assigned_lender_id = ?
                      )
                    ORDER BY ud.created_at DESC LIMIT 100
                    """,
                    (lp["id"],),
                )
            self.write_json(docs)
            return

        # Admin: aggregate operational metadata only (no raw paths or sensitive worker financials)
        docs = execute_query(
            "SELECT id, document_type, platform_name, status, reconciliation_status, reconciliation_gap, duplicate_count, unmatched_count, conflicting_count, created_at FROM uploaded_documents ORDER BY created_at DESC LIMIT 100"
        )
        self.write_json(docs)

    def post(self):
        auth = self.require_auth(["worker"])
        self.enforce_rate_limit("doc_upload", RATE_LIMIT_UPLOAD_PER_MIN, auth["sub"])
        wp = self.get_worker_profile_for_auth(auth)

        # Strict consent enforcement before processing any financial document
        if not wp.get("consent_given"):
            self.write_json(
                {"error": "Explicit DPDP consent is required before uploading or processing financial documents."},
                403,
            )
            return

        doc_type = self.get_argument("document_type", "bank_statement").strip()
        if doc_type not in {"bank_statement", "platform_payout", "identity", "other"}:
            self.write_json({"error": "Invalid document_type"}, 400)
            return
        platform_name = self.get_argument("platform_name", "Swiggy").strip()

        if "file" not in self.request.files:
            self.write_json({"error": "No file uploaded"}, 400)
            return

        file_obj = self.request.files["file"][0]
        original_filename = os.path.basename(file_obj["filename"] or "upload")
        content = file_obj["body"]
        file_size = len(content)

        allowed_exts = {".pdf", ".csv", ".xlsx", ".txt"}
        ext = os.path.splitext(original_filename)[1].lower()
        if ext not in allowed_exts:
            self.write_json({"error": f"Invalid file type. Allowed: {', '.join(sorted(allowed_exts))}"}, 400)
            return

        if file_size == 0 or file_size > MAX_UPLOAD_BYTES:
            self.write_json({"error": f"File size must be between 1 byte and {MAX_UPLOAD_BYTES // (1024 * 1024)} MB"}, 400)
            return

        doc_id = f"doc_{int(datetime.now().timestamp() * 1000)}_{uuid.uuid4().hex[:6]}"
        safe_name = f"{doc_id}_{original_filename.replace(' ', '_')}"
        file_path = os.path.join(UPLOAD_DIR, safe_name)
        with open(file_path, "wb") as f:
            f.write(content)

        now = datetime.now(timezone.utc).isoformat()
        execute_update(
            """
            INSERT INTO uploaded_documents (
                id, worker_id, document_type, platform_name, filename,
                file_path, file_size, mime_type, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'uploaded', ?)
            """,
            (
                doc_id, wp["id"], doc_type, platform_name, original_filename,
                file_path, file_size, file_obj.get("content_type", "application/octet-stream"), now,
            ),
        )

        result = process_uploaded_document(
            doc_id=doc_id,
            worker_id=wp["id"],
            document_type=doc_type,
            platform_name=platform_name,
            file_path=file_path,
            filename=original_filename,
        )

        record_audit(
            "DOCUMENT_UPLOADED_AND_VERIFIED",
            "uploaded_documents",
            doc_id,
            {
                "type": doc_type,
                "status": result["status"],
                "reconciliationStatus": result.get("reconciliation_status"),
                "duplicates": result.get("duplicate_count", 0),
                "conflicts": result.get("conflicting_count", 0),
            },
            auth["sub"],
            "worker",
            self.client_ip(),
        )
        self.write_json(result, 201)


# -----------------------------------------------------------------------------
# Assessment Endpoints
# -----------------------------------------------------------------------------

def _authorize_assessment_access(auth: Dict[str, Any], ass: Dict[str, Any]) -> bool:
    role = auth["role"]
    if role == "worker":
        wp = execute_one("SELECT id FROM worker_profiles WHERE user_id = ?", (auth["sub"],))
        return bool(wp and wp["id"] == ass["worker_id"])
    if role == "lender":
        lp = execute_one("SELECT id FROM lender_profiles WHERE user_id = ?", (auth["sub"],))
        if not lp:
            return False
        assigned = execute_one(
            "SELECT id FROM loan_applications WHERE worker_id = ? AND assigned_lender_id = ? LIMIT 1",
            (ass["worker_id"], lp["id"]),
        )
        wp = execute_one("SELECT consent_given FROM worker_profiles WHERE id = ?", (ass["worker_id"],))
        return bool(assigned and wp and wp.get("consent_given"))
    if role == "admin":
        return True
    return False


class AssessmentHandler(BaseHandler):
    def get(self, assessment_id=None):
        auth = self.require_auth(["worker", "lender", "admin"])

        if assessment_id:
            ass = execute_one("SELECT * FROM assessments WHERE id = ?", (assessment_id,))
            if not ass:
                self.write_json({"error": "Assessment not found"}, 404)
                return
            if not _authorize_assessment_access(auth, ass):
                self.write_json({"error": "Forbidden. You are not authorized to access this assessment."}, 403)
                return

            if auth["role"] == "admin":
                # Do not expose raw PII/reports to admin
                ass.pop("report_pdf_path", None)
                ass.pop("why_pdf_path", None)
            else:
                worker = execute_one(
                    "SELECT id, full_name, city, platforms, primary_platform, years_in_gig, consent_given FROM worker_profiles WHERE id = ?",
                    (ass["worker_id"],),
                )
                ass["worker"] = worker
            self.write_json(ass)
            return

        if auth["role"] == "worker":
            wp = self.get_worker_profile_for_auth(auth)
            assessments = execute_query("SELECT * FROM assessments WHERE worker_id = ? ORDER BY created_at DESC", (wp["id"],))
        elif auth["role"] == "lender":
            lp = self.get_lender_profile_for_auth(auth)
            assessments = execute_query(
                """
                SELECT a.* FROM assessments a
                JOIN worker_profiles wp ON a.worker_id = wp.id
                WHERE wp.consent_given = 1
                  AND EXISTS (
                    SELECT 1 FROM loan_applications la
                    WHERE la.worker_id = a.worker_id AND la.assigned_lender_id = ?
                  )
                ORDER BY a.created_at DESC LIMIT 50
                """,
                (lp["id"],),
            )
        else:
            assessments = execute_query(
                "SELECT id, worker_hash, gai, capacity_band, evidence_grade, routing, drunix_status, drunix_tx_id, drunix_block_height, created_at FROM assessments ORDER BY created_at DESC LIMIT 50"
            )

        self.write_json(assessments)

    def post(self, assessment_id=None):
        auth = self.require_auth(["worker"])
        self.enforce_rate_limit("assessment_run", RATE_LIMIT_UPLOAD_PER_MIN, auth["sub"])
        data = self.get_json_body()
        wp = self.get_worker_profile_for_auth(auth)

        if not wp.get("consent_given"):
            self.write_json({"error": "Explicit DPDP consent is required before running credit assessment."}, 403)
            return

        requested_loan = float(data.get("requested_loan_inr", 15000.0))
        requested_tenure = int(data.get("requested_tenure_days", 84))
        if requested_loan <= 0 or requested_tenure <= 0:
            self.write_json({"error": "requested_loan_inr and requested_tenure_days must be positive"}, 400)
            return

        try:
            result = generate_assessment_for_worker(
                worker_id=wp["id"],
                requested_loan_inr=requested_loan,
                requested_tenure_days=requested_tenure,
                user_id=auth["sub"],
            )
            self.write_json(result, 201)
        except PermissionError as pe:
            self.write_json({"error": str(pe)}, 403)
        except Exception as e:
            logger.error("Assessment generation error: %s", e)
            self.write_json({"error": "Assessment calculation failed"}, 500)


class LatestAssessmentHandler(BaseHandler):
    def get(self):
        auth = self.require_auth(["worker", "lender"])
        if auth["role"] == "worker":
            wp = self.get_worker_profile_for_auth(auth)
            worker_id = wp["id"]
        else:
            lp = self.get_lender_profile_for_auth(auth)
            worker_id = self.get_argument("worker_id", None)
            if not worker_id:
                self.write_json({"error": "worker_id query parameter is required for lenders"}, 400)
                return
            assigned = execute_one(
                "SELECT id FROM loan_applications WHERE worker_id = ? AND assigned_lender_id = ? LIMIT 1",
                (worker_id, lp["id"]),
            )
            if not assigned:
                self.write_json({"error": "Forbidden. Worker is not assigned to your lender account."}, 403)
                return

        ass = execute_one("SELECT * FROM assessments WHERE worker_id = ? ORDER BY created_at DESC LIMIT 1", (worker_id,))
        if not ass:
            self.write_json({"error": "No assessment found"}, 404)
            return
        self.write_json(ass)


class DownloadReportHandler(BaseHandler):
    def get(self, assessment_id):
        auth = self.require_auth(["worker", "lender"])
        report_type = self.get_argument("type", "evidence")
        if report_type not in {"evidence", "why"}:
            self.write_json({"error": "Invalid report type"}, 400)
            return

        ass = execute_one("SELECT * FROM assessments WHERE id = ?", (assessment_id,))
        if not ass:
            self.write_json({"error": "Assessment not found"}, 404)
            return
        if not _authorize_assessment_access(auth, ass):
            self.write_json({"error": "Forbidden. You are not authorized to download this report."}, 403)
            return

        path = ass["report_pdf_path"] if report_type == "evidence" else ass["why_pdf_path"]
        if not path:
            self.write_json({"error": "Report file not recorded"}, 404)
            return
        if not os.path.isabs(path):
            path = os.path.join(backend_dir, path)
        if not os.path.exists(path):
            self.write_json({"error": "Report PDF not found on server"}, 404)
            return

        self.set_header("Content-Type", "application/pdf")
        self.set_header("Content-Disposition", f"attachment; filename={os.path.basename(path)}")
        with open(path, "rb") as f:
            self.write(f.read())


# -----------------------------------------------------------------------------
# Loan & Repayment Endpoints
# -----------------------------------------------------------------------------

class LoanApplicationHandler(BaseHandler):
    def get(self, app_id=None):
        auth = self.require_auth(["worker", "lender", "admin"])

        if app_id:
            app = execute_one(
                """
                SELECT la.*, wp.full_name, wp.city, wp.primary_platform, wp.vehicle_type,
                       ass.gai, ass.capacity_band, ass.evidence_grade, ass.routing,
                       ass.feature_digest, ass.drunix_status, ass.drunix_tx_id
                FROM loan_applications la
                JOIN worker_profiles wp ON la.worker_id = wp.id
                LEFT JOIN assessments ass ON la.assessment_id = ass.id
                WHERE la.id = ?
                """,
                (app_id,),
            )
            if not app:
                self.write_json({"error": "Application not found"}, 404)
                return

            if auth["role"] == "worker":
                wp = self.get_worker_profile_for_auth(auth)
                if app["worker_id"] != wp["id"]:
                    self.write_json({"error": "Forbidden. You can only access your own applications."}, 403)
                    return
            elif auth["role"] == "lender":
                lp = self.get_lender_profile_for_auth(auth)
                if app.get("assigned_lender_id") != lp["id"]:
                    self.write_json({"error": "Forbidden. Application is not assigned to your institution."}, 403)
                    return

            self.write_json(app)
            return

        if auth["role"] == "worker":
            wp = self.get_worker_profile_for_auth(auth)
            apps = execute_query(
                """
                SELECT la.*, ass.gai, ass.capacity_band, ass.evidence_grade
                FROM loan_applications la
                LEFT JOIN assessments ass ON la.assessment_id = ass.id
                WHERE la.worker_id = ?
                ORDER BY la.created_at DESC
                """,
                (wp["id"],),
            )
            self.write_json({"applications": apps, "items": apps})
            return

        if auth["role"] == "lender":
            lp = self.get_lender_profile_for_auth(auth)
            apps = execute_query(
                """
                SELECT la.*, wp.full_name, wp.city, wp.primary_platform,
                       ass.gai, ass.capacity_band, ass.evidence_grade, ass.routing
                FROM loan_applications la
                JOIN worker_profiles wp ON la.worker_id = wp.id
                LEFT JOIN assessments ass ON la.assessment_id = ass.id
                WHERE la.assigned_lender_id = ?
                ORDER BY la.created_at DESC
                """,
                (lp["id"],),
            )
            self.write_json({"applications": apps, "items": apps})
            return

        # Admin operational view (no raw worker PII)
        apps = execute_query(
            """
            SELECT la.id, la.status, la.requested_amount, la.requested_tenure_days,
                   la.assigned_lender_id, la.created_at,
                   ass.gai, ass.capacity_band, ass.evidence_grade, ass.routing
            FROM loan_applications la
            LEFT JOIN assessments ass ON la.assessment_id = ass.id
            ORDER BY la.created_at DESC
            """
        )
        self.write_json({"applications": apps, "items": apps})

    def post(self, app_id=None):
        auth = self.require_auth(["worker"])
        data = self.get_json_body()
        wp = self.get_worker_profile_for_auth(auth)

        if not wp.get("consent_given"):
            self.write_json({"error": "Explicit DPDP consent is required before applying for credit."}, 403)
            return

        amount = float(data.get("requested_amount", 15000.0))
        tenure = int(data.get("requested_tenure_days", 84))
        purpose = str(data.get("purpose", "Working capital")).strip()
        assessment_id = data.get("assessment_id", None)

        try:
            result = submit_loan_application(
                worker_id=wp["id"],
                requested_amount=amount,
                requested_tenure_days=tenure,
                purpose=purpose,
                assessment_id=assessment_id,
            )
            self.write_json(result, 201)
        except PermissionError as pe:
            self.write_json({"error": str(pe)}, 403)
        except Exception as e:
            self.write_json({"error": str(e)}, 400)


class LenderUnderwritingDecisionHandler(BaseHandler):
    def post(self, app_id):
        # Only authorized lenders make lending decisions (never admin or worker)
        auth = self.require_auth(["lender"])
        data = self.get_json_body()
        decision = str(data.get("decision", "")).strip().lower()

        if decision not in {"approved", "rejected"}:
            self.write_json({"error": "Decision must be 'approved' or 'rejected'"}, 400)
            return

        # Accept both backend and frontend field shapes seamlessly
        principal = data.get("principal_amount") if data.get("principal_amount") is not None else data.get("principal_inr")
        apr = data.get("interest_rate_apr")
        if apr is None and data.get("apr_bps") is not None:
            apr = float(data["apr_bps"]) / 100.0
        freq = data.get("repayment_frequency") or data.get("frequency") or "weekly"

        try:
            result = lender_decide_application(
                application_id=app_id,
                decision=decision,
                lender_user_id=auth["sub"],
                principal_amount=principal,
                interest_rate_apr=apr,
                tenure_days=data.get("tenure_days"),
                repayment_frequency=freq,
                num_instalments=data.get("num_instalments"),
                instalment_amount_override=data.get("instalment_amount"),
                disbursement_ref=data.get("disbursement_ref"),
                lender_notes=data.get("lender_notes"),
                decision_reason=data.get("decision_reason"),
            )
            self.write_json(result)
        except PermissionError as pe:
            self.write_json({"error": str(pe)}, 403)
        except Exception as e:
            logger.error("Lender decision error: %s", e)
            self.write_json({"error": str(e)}, 400)


class RepaymentsHandler(BaseHandler):
    def get(self):
        auth = self.require_auth(["worker", "lender"])
        if auth["role"] == "worker":
            wp = self.get_worker_profile_for_auth(auth)
            loan = execute_one(
                "SELECT * FROM loans WHERE worker_id = ? AND status = 'active' ORDER BY created_at DESC LIMIT 1",
                (wp["id"],),
            )
            if not loan:
                loan = execute_one("SELECT * FROM loans WHERE worker_id = ? ORDER BY created_at DESC LIMIT 1", (wp["id"],))
        else:
            lp = self.get_lender_profile_for_auth(auth)
            worker_id = self.get_argument("worker_id", None)
            if worker_id:
                loan = execute_one(
                    "SELECT * FROM loans WHERE worker_id = ? AND lender_id = ? AND status = 'active' ORDER BY created_at DESC LIMIT 1",
                    (worker_id, lp["id"]),
                )
                if not loan:
                    loan = execute_one(
                        "SELECT * FROM loans WHERE worker_id = ? AND lender_id = ? ORDER BY created_at DESC LIMIT 1",
                        (worker_id, lp["id"]),
                    )
            else:
                loan = execute_one(
                    "SELECT * FROM loans WHERE lender_id = ? AND status = 'active' ORDER BY created_at DESC LIMIT 1",
                    (lp["id"],),
                )

        if not loan:
            self.write_json({"has_active_loan": False, "loan": None, "schedule": None, "instalments": []})
            return

        schedule = execute_one("SELECT * FROM repayment_schedules WHERE loan_id = ? AND status = 'active'", (loan["id"],))
        instalments = []
        if schedule:
            instalments = execute_query(
                "SELECT * FROM repayment_instalments WHERE schedule_id = ? ORDER BY instalment_number ASC",
                (schedule["id"],),
            )

        revision = execute_one(
            "SELECT * FROM schedule_revision_proposals WHERE loan_id = ? AND status = 'pending_lender_approval' ORDER BY created_at DESC LIMIT 1",
            (loan["id"],),
        )

        # Normalize schedule frequency field for frontend compatibility
        sched_out = dict(schedule) if schedule else None
        if sched_out is not None:
            sched_out["frequency"] = loan.get("repayment_frequency", "weekly")
        loan_out = dict(loan)
        loan_out["principal_paise"] = int(round(float(loan["principal_amount"]) * 100))
        loan_out["apr_bps"] = int(round(float(loan["interest_rate_apr"]) * 100))

        self.write_json({
            "has_active_loan": True,
            "loan": loan_out,
            "schedule": sched_out,
            "instalments": instalments,
            "pending_revision": revision,
        })


class PaymentConfirmationHandler(BaseHandler):
    def post(self, loan_id):
        auth = self.require_auth(["lender"])
        data = self.get_json_body()
        instalment_id = data.get("instalment_id")
        amount = float(data.get("amount", 0.0))
        ref = str(data.get("external_txn_ref", "")).strip()
        notes = data.get("notes", "Lender external payment confirmation")

        if not instalment_id or amount <= 0 or not ref:
            self.write_json({"error": "instalment_id, positive amount, and external_txn_ref are required"}, 400)
            return

        inst = execute_one("SELECT loan_id FROM repayment_instalments WHERE id = ?", (instalment_id,))
        if not inst or inst["loan_id"] != loan_id:
            self.write_json({"error": "Instalment does not belong to specified loan"}, 400)
            return

        try:
            result = confirm_repayment_payment(
                instalment_id=instalment_id,
                paid_amount=amount,
                external_txn_ref=ref,
                lender_user_id=auth["sub"],
                notes=notes,
            )
            self.write_json(result)
        except PermissionError as pe:
            self.write_json({"error": str(pe)}, 403)
        except Exception as e:
            self.write_json({"error": str(e)}, 400)


class TriggerOverdueHandler(BaseHandler):
    def post(self, instalment_id):
        auth = self.require_auth(["lender", "worker"])
        data = self.get_json_body()
        reason = str(data.get("reason", "Missed scheduled payment due date")).strip()

        try:
            result = trigger_missed_repayment_workflow(
                instalment_id,
                reason,
                actor_user_id=auth["sub"],
                actor_role=auth["role"],
            )
            self.write_json(result)
        except PermissionError as pe:
            self.write_json({"error": str(pe)}, 403)
        except Exception as e:
            self.write_json({"error": str(e)}, 400)


class RevisionDecisionHandler(BaseHandler):
    def post(self, revision_id):
        auth = self.require_auth(["lender"])
        data = self.get_json_body()
        decision = str(data.get("decision", "")).strip().lower()
        notes = data.get("notes")

        if decision not in {"approved", "rejected"}:
            self.write_json({"error": "Decision must be 'approved' or 'rejected'"}, 400)
            return

        try:
            result = decide_schedule_revision(revision_id, decision, auth["sub"], notes)
            self.write_json(result)
        except PermissionError as pe:
            self.write_json({"error": str(pe)}, 403)
        except Exception as e:
            self.write_json({"error": str(e)}, 400)


# -----------------------------------------------------------------------------
# DRUNIX Blockchain Explorer & Verification Endpoints
# -----------------------------------------------------------------------------

class DrunixExplorerHandler(BaseHandler):
    def get(self):
        self.require_auth(["admin", "lender", "worker"])
        blocks = get_ledger_blocks(100)
        drunix_health = check_drunix_health()
        db_health = check_db_health()
        keydb_health = check_keydb_health()

        self.write_json({
            "mode": drunix_health["mode"],
            "is_simulation": drunix_health["is_simulation"],
            "network_connected": drunix_health.get("connected", False),
            "channel": DRUNIX_CHANNEL,
            "chaincode": DRUNIX_CHAINCODE,
            "peer_endpoint": drunix_health.get("peer_endpoint"),
            "contract_version": drunix_health.get("contract_version"),
            "drunix_error": drunix_health.get("error"),
            "drunix_note": drunix_health.get("note"),
            "latest_block_height": blocks[0]["block_number"] if blocks else 0,
            "blocks": blocks,
            "database": db_health,
            "keydb": keydb_health,
        })


class DrunixVerifyHandler(BaseHandler):
    def get(self, assessment_id):
        auth = self.require_auth(["worker", "lender", "admin"])
        ass = execute_one("SELECT * FROM assessments WHERE id = ?", (assessment_id,))
        if not ass:
            self.write_json({"error": "Assessment not found"}, 404)
            return
        if not _authorize_assessment_access(auth, ass):
            self.write_json({"error": "Forbidden. Not authorized to verify this assessment."}, 403)
            return

        result = verify_feature_digest_on_chain(assessment_id, ass["feature_digest"])
        self.write_json(result)


# -----------------------------------------------------------------------------
# Admin & Analytics (Strictly Scoped - No Unauthorized Worker PII)
# -----------------------------------------------------------------------------

class AdminStatsHandler(BaseHandler):
    def get(self):
        self.require_auth(["admin"])
        total_workers = (execute_one("SELECT COUNT(*) AS cnt FROM worker_profiles") or {}).get("cnt", 0)
        total_lenders = (execute_one("SELECT COUNT(*) AS cnt FROM lender_profiles") or {}).get("cnt", 0)
        total_assessments = (execute_one("SELECT COUNT(*) AS cnt FROM assessments") or {}).get("cnt", 0)
        total_apps = (execute_one("SELECT COUNT(*) AS cnt FROM loan_applications") or {}).get("cnt", 0)
        active_loans = (execute_one("SELECT COUNT(*) AS cnt FROM loans WHERE status = 'active'") or {}).get("cnt", 0)
        overdue_cases = (execute_one("SELECT COUNT(*) AS cnt FROM repayment_instalments WHERE status = 'overdue'") or {}).get("cnt", 0)
        drunix_height = (execute_one("SELECT COUNT(*) AS cnt FROM drunix_ledger") or {}).get("cnt", 0)
        audit_events = (execute_one("SELECT COUNT(*) AS cnt FROM audit_logs") or {}).get("cnt", 0)

        apps_by_status = execute_query("SELECT status, COUNT(*) as count FROM loan_applications GROUP BY status")
        bands = execute_query("SELECT capacity_band, COUNT(*) as count FROM assessments GROUP BY capacity_band")

        self.write_json({
            "total_workers": total_workers,
            "total_lenders": total_lenders,
            "total_assessments": total_assessments,
            "total_applications": total_apps,
            "active_loans": active_loans,
            "overdue_cases": overdue_cases,
            "drunix_block_height": drunix_height,
            "audit_events": audit_events,
            "drunix_mode": get_drunix_mode(),
            "drunix_channel": DRUNIX_CHANNEL,
            "database": check_db_health(),
            "keydb": check_keydb_health(),
            "drunix": check_drunix_health(),
            "applications_by_status": apps_by_status,
            "capacity_band_distribution": bands,
        })


class AdminUsersHandler(BaseHandler):
    def get(self):
        self.require_auth(["admin"])
        users = execute_query("SELECT id, email, role, name, phone, is_active, created_at FROM users ORDER BY created_at DESC")
        self.write_json({"users": users})


class AdminProvisionUserHandler(BaseHandler):
    def post(self):
        """
        Admin-only provisioning endpoint for lender or admin accounts.
        Provisioning an admin account additionally requires a valid X-Admin-Provision-Token
        matching ADMIN_PROVISION_TOKEN (>= 24 chars, non-placeholder); otherwise additional
        admins must be provisioned out-of-band via scripts/provision_user.py.
        """
        auth = self.require_auth(["admin"])
        data = self.get_json_body()
        email = str(data.get("email", "")).strip().lower()
        password = str(data.get("password", ""))
        role = str(data.get("role", "")).strip().lower()
        name = str(data.get("name", "")).strip()
        phone = str(data.get("phone", "")).strip()

        if role not in {"lender", "admin"}:
            self.write_json({"error": "Provisioning endpoint is for 'lender' or 'admin' accounts"}, 400)
            return

        if role == "admin":
            expected_tok = os.environ.get("ADMIN_PROVISION_TOKEN", "").strip()
            supplied_tok = self.request.headers.get("X-Admin-Provision-Token", "").strip()
            if (
                not expected_tok
                or len(expected_tok) < 24
                or expected_tok.startswith("CHANGE_ME")
                or not supplied_tok
                or not hmac.compare_digest(expected_tok, supplied_tok)
            ):
                record_audit(
                    action="ADMIN_PROVISION_DENIED",
                    entity_type="users",
                    entity_id=email or "unknown",
                    details={"attemptedRole": "admin", "reason": "missing_or_invalid_provision_token"},
                    user_id=auth["sub"],
                    role="admin",
                    ip_address=self.client_ip(),
                )
                self.write_json(
                    {"error": "Admin HTTP provisioning requires valid ADMIN_PROVISION_TOKEN configuration and X-Admin-Provision-Token header. Use scripts/provision_user.py CLI instead."},
                    403,
                )
                return
        if not email or "@" not in email or not name:
            self.write_json({"error": "Valid email and name required"}, 400)
            return
        ok, err = validate_password_strength(password)
        if not ok:
            self.write_json({"error": err}, 400)
            return
        if execute_one("SELECT id FROM users WHERE email = ?", (email,)):
            self.write_json({"error": "Email already registered"}, 400)
            return

        now = datetime.now(timezone.utc).isoformat()
        user_id = f"usr_{role}_{uuid.uuid4().hex[:10]}"
        pw_hash = hash_password(password)

        with transaction() as conn:
            conn.execute(
                "INSERT INTO users (id, email, password_hash, role, name, phone, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
                (user_id, email, pw_hash, role, name, phone, now),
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
                    (
                        lender_id,
                        user_id,
                        str(data.get("institution_name", "Partner Financial Institution")),
                        str(data.get("institution_type", "NBFC")),
                        str(data.get("license_number", "")),
                        email,
                        now,
                    ),
                )

        record_audit(
            "ADMIN_PROVISIONED_USER",
            "users",
            user_id,
            {"role": role},
            auth["sub"],
            "admin",
            self.client_ip(),
        )
        self.write_json({"user": {"id": user_id, "email": email, "role": role, "name": name}}, 201)


class AdminAuditLogsHandler(BaseHandler):
    def get(self):
        self.require_auth(["admin"])
        logs = execute_query("SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT 200")
        self.write_json({"logs": logs})


class AdminResetDemoHandler(BaseHandler):
    def post(self):
        auth = self.require_auth(["admin"])
        if IS_PRODUCTION:
            self.write_json({"error": "Demo reset is disabled in production"}, 403)
            return
        from seed_demo import seed_all_demo_data
        seed_all_demo_data()
        record_audit("DEMO_DATA_RESET", "system", "demo", {}, auth["sub"], "admin", self.client_ip())
        self.write_json({"message": "Synthetic demo data reset successfully"})


# -----------------------------------------------------------------------------
# Notifications
# -----------------------------------------------------------------------------

class NotificationsHandler(BaseHandler):
    def get(self):
        auth = self.require_auth()
        notifs = execute_query("SELECT * FROM notifications WHERE user_id = ? ORDER BY created_at DESC LIMIT 30", (auth["sub"],))
        self.write_json(notifs)


class NotificationReadHandler(BaseHandler):
    def post(self, notif_id):
        auth = self.require_auth()
        execute_update("UPDATE notifications SET is_read = 1 WHERE id = ? AND user_id = ?", (notif_id, auth["sub"]))
        self.write_json({"success": True})


def make_app():
    return tornado.web.Application([
        (r"/api/health", HealthHandler),

        (r"/api/auth/register", RegisterHandler),
        (r"/api/auth/login", LoginHandler),
        (r"/api/auth/me", CurrentUserHandler),

        (r"/api/worker/profile", WorkerProfileHandler),
        (r"/api/worker/consent", WorkerConsentHandler),
        (r"/api/worker/documents", WorkerDocumentsHandler),

        (r"/api/worker/assessments", AssessmentHandler),
        (r"/api/worker/assessments/latest", LatestAssessmentHandler),
        (r"/api/worker/assessments/([a-zA-Z0-9_\-]+)", AssessmentHandler),
        (r"/api/worker/assessments/([a-zA-Z0-9_\-]+)/download-report", DownloadReportHandler),

        (r"/api/loans/apply", LoanApplicationHandler),
        (r"/api/loans/applications", LoanApplicationHandler),
        (r"/api/loans/applications/([a-zA-Z0-9_\-]+)", LoanApplicationHandler),
        (r"/api/loans/applications/([a-zA-Z0-9_\-]+)/decision", LenderUnderwritingDecisionHandler),
        (r"/api/repayments", RepaymentsHandler),
        (r"/api/repayments/([a-zA-Z0-9_\-]+)/confirm", PaymentConfirmationHandler),
        (r"/api/repayments/instalments/([a-zA-Z0-9_\-]+)/overdue", TriggerOverdueHandler),
        (r"/api/repayments/revisions/([a-zA-Z0-9_\-]+)/decide", RevisionDecisionHandler),

        (r"/api/drunix/explorer", DrunixExplorerHandler),
        (r"/api/drunix/verify/([a-zA-Z0-9_\-]+)", DrunixVerifyHandler),

        (r"/api/admin/stats", AdminStatsHandler),
        (r"/api/admin/users", AdminUsersHandler),
        (r"/api/admin/users/provision", AdminProvisionUserHandler),
        (r"/api/admin/audit-logs", AdminAuditLogsHandler),
        (r"/api/admin/reset-demo", AdminResetDemoHandler),

        (r"/api/notifications", NotificationsHandler),
        (r"/api/notifications/([a-zA-Z0-9_\-]+)/read", NotificationReadHandler),
    ])


if __name__ == "__main__":
    init_db()
    port = int(os.environ.get("PORT", 8000))
    app = make_app()
    server = tornado.httpserver.HTTPServer(app, max_buffer_size=MAX_UPLOAD_BYTES + 1024 * 1024)
    server.listen(port)
    logger.info("GigWala API Server (%s) listening on http://localhost:%d", APP_ENV, port)
    tornado.ioloop.IOLoop.current().start()
