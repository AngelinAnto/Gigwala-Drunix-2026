"""
GigWala REST API Server
Asynchronous, production-grade REST API backend powered by Tornado.
Includes:
- Full JWT authentication & Role-Based Access Control (Worker, Lender, Admin)
- CORS preflight and headers
- Multipart file upload parsing for bank statements and payout slips
- Assessment engine trigger & PDF report serving
- DRUNIX blockchain ledger & verification endpoints
- Loan lifecycle & lender underwriting endpoints
- Repayment management & lender confirmation recording
- Missed payment detection & schedule revision workflow
- Admin analytics and demo data management
- In-app notification delivery
"""

import os
import sys
import json
import logging
import asyncio
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List

import tornado.web
import tornado.ioloop
import tornado.httpserver

# Path setup
current_dir = os.path.dirname(os.path.abspath(__file__))
backend_dir = os.path.dirname(current_dir)
sys.path.insert(0, backend_dir)

from app.core.database import (
    init_db, get_db_connection, execute_query, execute_one,
    execute_update, record_audit, create_notification
)
from app.core.security import (
    hash_password, verify_password, create_access_token, verify_access_token
)
from app.drunix.adapter import (
    anchor_assessment, anchor_decision_reference,
    verify_feature_digest_on_chain, get_ledger_blocks, DRUNIX_MODE
)
from app.services.document_service import process_uploaded_document, UPLOAD_DIR
from app.services.assessment_service import generate_assessment_for_worker, REPORTS_DIR
from app.services.loan_service import (
    submit_loan_application, lender_decide_application,
    confirm_repayment_payment, trigger_missed_repayment_workflow,
    decide_schedule_revision
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("gigwala.server")


class BaseHandler(tornado.web.RequestHandler):
    """Base API handler with CORS and JSON utilities."""

    def set_default_headers(self):
        self.set_header("Access-Control-Allow-Origin", "*")
        self.set_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.set_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Requested-With")
        self.set_header("Content-Type", "application/json; charset=utf-8")

    def options(self, *args, **kwargs):
        self.set_status(204)
        self.finish()

    def get_current_user_payload(self) -> Optional[Dict[str, Any]]:
        auth_header = self.request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return None
        token = auth_header[7:].strip()
        return verify_access_token(token)

    def require_auth(self, allowed_roles: Optional[List[str]] = None) -> Dict[str, Any]:
        payload = self.get_current_user_payload()
        if not payload:
            self.set_status(401)
            self.write(json.dumps({"error": "Authentication required. Invalid or expired token."}))
            raise tornado.web.Finish()
        if allowed_roles and payload.get("role") not in allowed_roles:
            self.set_status(403)
            self.write(json.dumps({"error": f"Forbidden. Role '{payload.get('role')}' not authorized for this resource."}))
            raise tornado.web.Finish()
        return payload

    def get_json_body(self) -> Dict[str, Any]:
        try:
            if not self.request.body:
                return {}
            return json.loads(self.request.body.decode("utf-8"))
        except Exception as e:
            self.set_status(400)
            self.write(json.dumps({"error": f"Invalid JSON body: {str(e)}"}))
            raise tornado.web.Finish()

    def write_json(self, data: Any, status: int = 200):
        self.set_status(status)
        self.write(json.dumps(data, default=str))


# -----------------------------------------------------------------------------
# System & Health
# -----------------------------------------------------------------------------

class HealthHandler(BaseHandler):
    def get(self):
        self.write_json({
            "status": "healthy",
            "service": "GigWala Credit Assessment & Repayment Platform",
            "version": "1.1.0",
            "drunix_mode": DRUNIX_MODE,
            "timestamp": datetime.now(timezone.utc).isoformat()
        })


# -----------------------------------------------------------------------------
# Authentication Endpoints
# -----------------------------------------------------------------------------

class RegisterHandler(BaseHandler):
    def post(self):
        data = self.get_json_body()
        email = data.get("email", "").strip().lower()
        password = data.get("password", "")
        role = data.get("role", "worker")
        name = data.get("name", "").strip()
        phone = data.get("phone", "").strip()

        if not email or not password or not name:
            self.write_json({"error": "Email, password, and name are required"}, 400)
            return

        if role not in ["worker", "lender", "admin"]:
            self.write_json({"error": "Role must be 'worker', 'lender', or 'admin'"}, 400)
            return

        existing = execute_one("SELECT id FROM users WHERE email = ?", (email,))
        if existing:
            self.write_json({"error": "An account with this email already exists"}, 400)
            return

        user_id = f"usr_{int(datetime.now().timestamp() * 1000)}"
        pw_hash = hash_password(password)
        now = datetime.now(timezone.utc).isoformat()

        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO users (id, email, password_hash, role, name, phone, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?)
            """, (user_id, email, pw_hash, role, name, phone, now))

            # Create corresponding profile
            if role == "worker":
                platforms = data.get("platforms", ["Swiggy"])
                primary_plat = data.get("primary_platform", platforms[0] if platforms else "Swiggy")
                profile_id = f"wp_{user_id[4:]}"
                cursor.execute("""
                    INSERT INTO worker_profiles (
                        id, user_id, full_name, phone, city, platforms,
                        primary_platform, vehicle_type, years_in_gig,
                        monthly_target_earnings, consent_given, consent_timestamp,
                        dpdp_consent_scope, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, 'INCOME_ASSESSMENT_AND_REPAYMENT_ONLY', ?, ?)
                """, (
                    profile_id, user_id, name, phone, data.get("city", "Bengaluru"),
                    json.dumps(platforms), primary_plat, data.get("vehicle_type", "Two-Wheeler"),
                    float(data.get("years_in_gig", 1.0)), float(data.get("monthly_target", 25000.0)),
                    now, now, now
                ))

            elif role == "lender":
                lender_id = f"lp_{user_id[4:]}"
                cursor.execute("""
                    INSERT INTO lender_profiles (
                        id, user_id, institution_name, institution_type,
                        license_number, contact_email, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (
                    lender_id, user_id, data.get("institution_name", "Partner Bank"),
                    data.get("institution_type", "Bank"), data.get("license", "RBI-2026"),
                    email, now
                ))

            conn.commit()
        finally:
            conn.close()

        record_audit("USER_REGISTER", "users", user_id, {"role": role, "email": email}, user_id, role)
        create_notification(user_id, "Welcome to GigWala", "Your account has been created. Start by connecting your gig platforms.", "info", "/worker/profile")

        token = create_access_token(user_id, role, email, name)
        self.write_json({
            "message": "User registered successfully",
            "token": token,
            "user": {"id": user_id, "email": email, "role": role, "name": name}
        }, 201)


class LoginHandler(BaseHandler):
    def post(self):
        data = self.get_json_body()
        email = data.get("email", "").strip().lower()
        password = data.get("password", "")

        user = execute_one("SELECT * FROM users WHERE email = ?", (email,))
        if not user or not verify_password(password, user["password_hash"]):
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
        record_audit("USER_LOGIN", "users", user["id"], {"email": email}, user["id"], user["role"])

        self.write_json({
            "token": token,
            "user": {
                "id": user["id"],
                "email": user["email"],
                "role": user["role"],
                "name": user["name"],
                "phone": user["phone"]
            },
            "profile": profile_data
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
# Worker Profile & Documents
# -----------------------------------------------------------------------------

class WorkerProfileHandler(BaseHandler):
    def get(self):
        auth = self.require_auth(["worker", "admin"])
        wp = execute_one("SELECT * FROM worker_profiles WHERE user_id = ?", (auth["sub"],))
        if not wp:
            self.write_json({"error": "Worker profile not found"}, 404)
            return
        self.write_json(wp)

    def put(self):
        auth = self.require_auth(["worker"])
        data = self.get_json_body()
        wp = execute_one("SELECT id FROM worker_profiles WHERE user_id = ?", (auth["sub"],))
        if not wp:
            self.write_json({"error": "Profile not found"}, 404)
            return

        now = datetime.now(timezone.utc).isoformat()
        platforms_json = json.dumps(data.get("platforms", ["Swiggy"]))

        execute_update("""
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
        """, (
            data.get("full_name", ""),
            data.get("phone", ""),
            data.get("city", "Bengaluru"),
            platforms_json,
            data.get("primary_platform", "Swiggy"),
            data.get("vehicle_type", "Two-Wheeler"),
            float(data.get("years_in_gig", 1.0)),
            float(data.get("monthly_target_earnings", 25000.0)),
            now,
            wp["id"]
        ))

        record_audit("PROFILE_UPDATED", "worker_profiles", wp["id"], data, auth["sub"], "worker")
        self.write_json({"message": "Profile updated successfully"})


class WorkerConsentHandler(BaseHandler):
    def post(self):
        auth = self.require_auth(["worker"])
        data = self.get_json_body()
        wp = execute_one("SELECT id FROM worker_profiles WHERE user_id = ?", (auth["sub"],))
        if not wp:
            self.write_json({"error": "Profile not found"}, 404)
            return

        now = datetime.now(timezone.utc).isoformat()
        scope = data.get("scope", "INCOME_ASSESSMENT_AND_REPAYMENT_ONLY")

        execute_update("""
            UPDATE worker_profiles SET
                consent_given = 1,
                consent_timestamp = ?,
                dpdp_consent_scope = ?
            WHERE id = ?
        """, (now, scope, wp["id"]))

        record_audit("CONSENT_GRANTED", "worker_profiles", wp["id"], {"scope": scope, "dpdp": True}, auth["sub"], "worker")
        self.write_json({"message": "Consent recorded under DPDP Act requirements", "timestamp": now})


class WorkerDocumentsHandler(BaseHandler):
    def get(self):
        auth = self.require_auth(["worker", "lender", "admin"])
        # If worker, fetch own; if lender/admin, allow worker_id query param
        worker_id = None
        if auth["role"] == "worker":
            wp = execute_one("SELECT id FROM worker_profiles WHERE user_id = ?", (auth["sub"],))
            if wp:
                worker_id = wp["id"]
        else:
            worker_id = self.get_argument("worker_id", None)

        if not worker_id:
            docs = execute_query("SELECT * FROM uploaded_documents ORDER BY created_at DESC LIMIT 100")
        else:
            docs = execute_query("SELECT * FROM uploaded_documents WHERE worker_id = ? ORDER BY created_at DESC", (worker_id,))
        self.write_json(docs)

    def post(self):
        auth = self.require_auth(["worker"])
        wp = execute_one("SELECT id FROM worker_profiles WHERE user_id = ?", (auth["sub"],))
        if not wp:
            self.write_json({"error": "Worker profile not found"}, 404)
            return

        doc_type = self.get_argument("document_type", "bank_statement")
        platform_name = self.get_argument("platform_name", "Swiggy")

        if "file" not in self.request.files:
            self.write_json({"error": "No file uploaded"}, 400)
            return

        file_obj = self.request.files["file"][0]
        original_filename = file_obj["filename"]
        content = file_obj["body"]
        file_size = len(content)

        # File validation
        allowed_exts = [".pdf", ".csv", ".xlsx", ".txt"]
        ext = os.path.splitext(original_filename)[1].lower()
        if ext not in allowed_exts:
            self.write_json({"error": f"Invalid file type. Allowed: {', '.join(allowed_exts)}"}, 400)
            return

        if file_size > 15 * 1024 * 1024:  # 15 MB
            self.write_json({"error": "File size exceeds 15 MB limit"}, 400)
            return

        # Save to disk
        doc_id = f"doc_{int(datetime.now().timestamp() * 1000)}"
        safe_name = f"{doc_id}_{original_filename.replace(' ', '_')}"
        file_path = os.path.join(UPLOAD_DIR, safe_name)
        with open(file_path, "wb") as f:
            f.write(content)

        now = datetime.now(timezone.utc).isoformat()

        # Insert initial record
        execute_update("""
            INSERT INTO uploaded_documents (
                id, worker_id, document_type, platform_name, filename,
                file_path, file_size, mime_type, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'uploaded', ?)
        """, (
            doc_id, wp["id"], doc_type, platform_name, original_filename,
            file_path, file_size, file_obj.get("content_type", "application/octet-stream"), now
        ))

        # Process document through verification engine
        result = process_uploaded_document(
            doc_id=doc_id,
            worker_id=wp["id"],
            document_type=doc_type,
            platform_name=platform_name,
            file_path=file_path,
            filename=original_filename
        )

        record_audit(
            "DOCUMENT_UPLOADED", "uploaded_documents", doc_id,
            {"filename": original_filename, "type": doc_type, "status": result["status"]},
            auth["sub"], "worker"
        )

        self.write_json(result, 201)


# -----------------------------------------------------------------------------
# Assessment Endpoints
# -----------------------------------------------------------------------------

class AssessmentHandler(BaseHandler):
    def get(self, assessment_id=None):
        auth = self.require_auth(["worker", "lender", "admin"])

        if assessment_id:
            ass = execute_one("SELECT * FROM assessments WHERE id = ?", (assessment_id,))
            if not ass:
                self.write_json({"error": "Assessment not found"}, 404)
                return
            # Add worker details
            worker = execute_one("SELECT * FROM worker_profiles WHERE id = ?", (ass["worker_id"],))
            ass["worker"] = worker
            self.write_json(ass)
            return

        # List assessments
        if auth["role"] == "worker":
            wp = execute_one("SELECT id FROM worker_profiles WHERE user_id = ?", (auth["sub"],))
            if not wp:
                self.write_json([])
                return
            assessments = execute_query("SELECT * FROM assessments WHERE worker_id = ? ORDER BY created_at DESC", (wp["id"],))
        else:
            assessments = execute_query("SELECT * FROM assessments ORDER BY created_at DESC LIMIT 50")

        self.write_json(assessments)

    def post(self, assessment_id=None):
        """Worker requests a creditworthiness assessment."""
        auth = self.require_auth(["worker"])
        data = self.get_json_body()
        wp = execute_one("SELECT * FROM worker_profiles WHERE user_id = ?", (auth["sub"],))
        if not wp:
            self.write_json({"error": "Worker profile not found"}, 404)
            return

        if not wp.get("consent_given"):
            self.write_json({"error": "Consent required before assessment can be executed under DPDP guidelines"}, 400)
            return

        requested_loan = float(data.get("requested_loan_inr", 15000.0))
        requested_tenure = int(data.get("requested_tenure_days", 84))

        try:
            result = generate_assessment_for_worker(
                worker_id=wp["id"],
                requested_loan_inr=requested_loan,
                requested_tenure_days=requested_tenure,
                user_id=auth["sub"]
            )
            self.write_json(result, 201)
        except Exception as e:
            logger.error("Assessment generation failed: %s", e)
            self.write_json({"error": f"Assessment calculation failed: {str(e)}"}, 500)


class LatestAssessmentHandler(BaseHandler):
    def get(self):
        auth = self.require_auth(["worker", "lender", "admin"])
        worker_id = None
        if auth["role"] == "worker":
            wp = execute_one("SELECT id FROM worker_profiles WHERE user_id = ?", (auth["sub"],))
            if wp:
                worker_id = wp["id"]
        else:
            worker_id = self.get_argument("worker_id", None)

        if not worker_id:
            ass = execute_one("SELECT * FROM assessments ORDER BY created_at DESC LIMIT 1")
        else:
            ass = execute_one("SELECT * FROM assessments WHERE worker_id = ? ORDER BY created_at DESC LIMIT 1", (worker_id,))

        if not ass:
            self.write_json({"error": "No assessment found"}, 404)
            return
        self.write_json(ass)


class DownloadReportHandler(BaseHandler):
    def get(self, assessment_id):
        auth = self.require_auth(["worker", "lender", "admin"])
        report_type = self.get_argument("type", "evidence")  # "evidence" or "why"
        ass = execute_one("SELECT report_pdf_path, why_pdf_path FROM assessments WHERE id = ?", (assessment_id,))
        if not ass:
            self.write_json({"error": "Assessment not found"}, 404)
            return

        path = ass["report_pdf_path"] if report_type == "evidence" else ass["why_pdf_path"]
        if not path or not os.path.exists(path):
            self.write_json({"error": "Report file not found on server"}, 404)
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
            app = execute_one("""
                SELECT la.*, wp.full_name, wp.city, wp.primary_platform, wp.vehicle_type,
                       ass.gai, ass.capacity_band, ass.evidence_grade, ass.routing,
                       ass.feature_digest, ass.drunix_status, ass.drunix_tx_id
                FROM loan_applications la
                JOIN worker_profiles wp ON la.worker_id = wp.id
                LEFT JOIN assessments ass ON la.assessment_id = ass.id
                WHERE la.id = ?
            """, (app_id,))
            if not app:
                self.write_json({"error": "Application not found"}, 404)
                return
            self.write_json(app)
            return

        if auth["role"] == "worker":
            wp = execute_one("SELECT id FROM worker_profiles WHERE user_id = ?", (auth["sub"],))
            if not wp:
                self.write_json([])
                return
            apps = execute_query("""
                SELECT la.*, ass.gai, ass.capacity_band, ass.evidence_grade
                FROM loan_applications la
                LEFT JOIN assessments ass ON la.assessment_id = ass.id
                WHERE la.worker_id = ?
                ORDER BY la.created_at DESC
            """, (wp["id"],))
        else:
            apps = execute_query("""
                SELECT la.*, wp.full_name, wp.city, wp.primary_platform,
                       ass.gai, ass.capacity_band, ass.evidence_grade, ass.routing
                FROM loan_applications la
                JOIN worker_profiles wp ON la.worker_id = wp.id
                LEFT JOIN assessments ass ON la.assessment_id = ass.id
                ORDER BY la.created_at DESC
            """)
        self.write_json(apps)

    def post(self, app_id=None):
        auth = self.require_auth(["worker"])
        data = self.get_json_body()
        wp = execute_one("SELECT id FROM worker_profiles WHERE user_id = ?", (auth["sub"],))
        if not wp:
            self.write_json({"error": "Worker profile not found"}, 404)
            return

        amount = float(data.get("requested_amount", 15000.0))
        tenure = int(data.get("requested_tenure_days", 84))
        purpose = data.get("purpose", "Working capital")
        assessment_id = data.get("assessment_id", None)

        try:
            result = submit_loan_application(
                worker_id=wp["id"],
                requested_amount=amount,
                requested_tenure_days=tenure,
                purpose=purpose,
                assessment_id=assessment_id
            )
            self.write_json(result, 201)
        except Exception as e:
            self.write_json({"error": str(e)}, 400)


class LenderUnderwritingDecisionHandler(BaseHandler):
    def post(self, app_id):
        auth = self.require_auth(["lender", "admin"])
        data = self.get_json_body()
        decision = data.get("decision", "").lower()

        if decision not in ["approved", "rejected"]:
            self.write_json({"error": "Decision must be 'approved' or 'rejected'"}, 400)
            return

        try:
            result = lender_decide_application(
                application_id=app_id,
                decision=decision,
                lender_user_id=auth["sub"],
                principal_amount=data.get("principal_amount"),
                interest_rate_apr=data.get("interest_rate_apr"),
                tenure_days=data.get("tenure_days"),
                repayment_frequency=data.get("repayment_frequency", "weekly"),
                lender_notes=data.get("lender_notes"),
                decision_reason=data.get("decision_reason")
            )
            self.write_json(result)
        except Exception as e:
            logger.error("Lender decision error: %s", e)
            self.write_json({"error": str(e)}, 400)


class RepaymentsHandler(BaseHandler):
    def get(self):
        auth = self.require_auth(["worker", "lender", "admin"])
        worker_id = None
        if auth["role"] == "worker":
            wp = execute_one("SELECT id FROM worker_profiles WHERE user_id = ?", (auth["sub"],))
            if wp:
                worker_id = wp["id"]
        else:
            worker_id = self.get_argument("worker_id", None)

        # Get active loan
        if worker_id:
            loan = execute_one("SELECT * FROM loans WHERE worker_id = ? AND status = 'active' ORDER BY created_at DESC LIMIT 1", (worker_id,))
            if not loan:
                loan = execute_one("SELECT * FROM loans WHERE worker_id = ? ORDER BY created_at DESC LIMIT 1", (worker_id,))
        else:
            loan = execute_one("SELECT * FROM loans WHERE status = 'active' ORDER BY created_at DESC LIMIT 1")

        if not loan:
            self.write_json({"has_active_loan": False, "loan": None, "schedule": None, "instalments": []})
            return

        schedule = execute_one("SELECT * FROM repayment_schedules WHERE loan_id = ? AND status = 'active'", (loan["id"],))
        instalments = []
        if schedule:
            instalments = execute_query("SELECT * FROM repayment_instalments WHERE schedule_id = ? ORDER BY instalment_number ASC", (schedule["id"],))

        # Check for pending revisions
        revision = execute_one("SELECT * FROM schedule_revision_proposals WHERE loan_id = ? AND status = 'pending_lender_approval' ORDER BY created_at DESC LIMIT 1", (loan["id"],))

        self.write_json({
            "has_active_loan": True,
            "loan": loan,
            "schedule": schedule,
            "instalments": instalments,
            "pending_revision": revision
        })


class PaymentConfirmationHandler(BaseHandler):
    def post(self, loan_id):
        auth = self.require_auth(["lender", "admin"])
        data = self.get_json_body()
        instalment_id = data.get("instalment_id")
        amount = float(data.get("amount", 0.0))
        ref = data.get("external_txn_ref", f"UPI/CR/EXT_{int(datetime.now().timestamp())}")
        notes = data.get("notes", "Lender external payment confirmation")

        if not instalment_id or amount <= 0:
            self.write_json({"error": "Valid instalment_id and positive amount are required"}, 400)
            return

        try:
            result = confirm_repayment_payment(
                instalment_id=instalment_id,
                paid_amount=amount,
                external_txn_ref=ref,
                lender_user_id=auth["sub"],
                notes=notes
            )
            self.write_json(result)
        except Exception as e:
            self.write_json({"error": str(e)}, 400)


class TriggerOverdueHandler(BaseHandler):
    def post(self, instalment_id):
        """Simulate or trigger overdue workflow on an instalment."""
        auth = self.require_auth(["lender", "admin"])
        data = self.get_json_body()
        reason = data.get("reason", "Missed scheduled payment due date")

        try:
            result = trigger_missed_repayment_workflow(instalment_id, reason)
            self.write_json(result)
        except Exception as e:
            self.write_json({"error": str(e)}, 400)


class RevisionDecisionHandler(BaseHandler):
    def post(self, revision_id):
        auth = self.require_auth(["lender", "admin"])
        data = self.get_json_body()
        decision = data.get("decision", "").lower()
        notes = data.get("notes")

        if decision not in ["approved", "rejected"]:
            self.write_json({"error": "Decision must be 'approved' or 'rejected'"}, 400)
            return

        try:
            result = decide_schedule_revision(revision_id, decision, auth["sub"], notes)
            self.write_json(result)
        except Exception as e:
            self.write_json({"error": str(e)}, 400)


# -----------------------------------------------------------------------------
# DRUNIX Blockchain Explorer & Verification Endpoints
# -----------------------------------------------------------------------------

class DrunixExplorerHandler(BaseHandler):
    def get(self):
        blocks = get_ledger_blocks(100)
        latest_height = len(blocks)
        self.write_json({
            "mode": DRUNIX_MODE,
            "is_simulation": (DRUNIX_MODE == "SIMULATION"),
            "latest_block_height": latest_height,
            "blocks": blocks,
            "assessor_peer": "peer0.assessor.gigwala.org",
            "committing_peer": "peer0.committing.gigwala.org",
            "lite_peers": ["lite1.swiggy.partner.org", "lite2.zomato.partner.org"],
            "state_database": "YugabyteDB-compatible (Distributed SQL)"
        })


class DrunixVerifyHandler(BaseHandler):
    def get(self, assessment_id):
        ass = execute_one("SELECT * FROM assessments WHERE id = ?", (assessment_id,))
        if not ass:
            self.write_json({"error": "Assessment not found"}, 404)
            return
        result = verify_feature_digest_on_chain(assessment_id, ass["feature_digest"])
        self.write_json(result)


# -----------------------------------------------------------------------------
# Admin & Analytics
# -----------------------------------------------------------------------------

class AdminStatsHandler(BaseHandler):
    def get(self):
        self.require_auth(["admin"])
        total_workers = execute_one("SELECT COUNT(*) FROM worker_profiles")[0]
        total_lenders = execute_one("SELECT COUNT(*) FROM lender_profiles")[0]
        total_assessments = execute_one("SELECT COUNT(*) FROM assessments")[0]
        total_apps = execute_one("SELECT COUNT(*) FROM loan_applications")[0]
        active_loans = execute_one("SELECT COUNT(*) FROM loans WHERE status = 'active'")[0]
        overdue_cases = execute_one("SELECT COUNT(*) FROM repayment_instalments WHERE status = 'overdue'")[0]
        drunix_height = execute_one("SELECT COUNT(*) FROM drunix_ledger")[0]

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
            "drunix_mode": DRUNIX_MODE,
            "applications_by_status": apps_by_status,
            "capacity_band_distribution": bands
        })


class AdminUsersHandler(BaseHandler):
    def get(self):
        self.require_auth(["admin"])
        users = execute_query("SELECT id, email, role, name, phone, is_active, created_at FROM users ORDER BY created_at DESC")
        self.write_json(users)


class AdminAuditLogsHandler(BaseHandler):
    def get(self):
        self.require_auth(["admin"])
        logs = execute_query("SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT 100")
        self.write_json(logs)


class AdminResetDemoHandler(BaseHandler):
    def post(self):
        self.require_auth(["admin"])
        from seed_demo import seed_all_demo_data
        seed_all_demo_data()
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


# -----------------------------------------------------------------------------
# Application Setup & Routing
# -----------------------------------------------------------------------------

def make_app():
    return tornado.web.Application([
        # Health
        (r"/api/health", HealthHandler),

        # Auth
        (r"/api/auth/register", RegisterHandler),
        (r"/api/auth/login", LoginHandler),
        (r"/api/auth/me", CurrentUserHandler),

        # Worker Profile & Documents
        (r"/api/worker/profile", WorkerProfileHandler),
        (r"/api/worker/consent", WorkerConsentHandler),
        (r"/api/worker/documents", WorkerDocumentsHandler),

        # Assessments
        (r"/api/worker/assessments", AssessmentHandler),
        (r"/api/worker/assessments/latest", LatestAssessmentHandler),
        (r"/api/worker/assessments/([a-zA-Z0-9_\-]+)", AssessmentHandler),
        (r"/api/worker/assessments/([a-zA-Z0-9_\-]+)/download-report", DownloadReportHandler),

        # Loans & Repayments
        (r"/api/loans/apply", LoanApplicationHandler),
        (r"/api/loans/applications", LoanApplicationHandler),
        (r"/api/loans/applications/([a-zA-Z0-9_\-]+)", LoanApplicationHandler),
        (r"/api/loans/applications/([a-zA-Z0-9_\-]+)/decision", LenderUnderwritingDecisionHandler),
        (r"/api/repayments", RepaymentsHandler),
        (r"/api/repayments/([a-zA-Z0-9_\-]+)/confirm", PaymentConfirmationHandler),
        (r"/api/repayments/instalments/([a-zA-Z0-9_\-]+)/overdue", TriggerOverdueHandler),
        (r"/api/repayments/revisions/([a-zA-Z0-9_\-]+)/decide", RevisionDecisionHandler),

        # DRUNIX Blockchain
        (r"/api/drunix/explorer", DrunixExplorerHandler),
        (r"/api/drunix/verify/([a-zA-Z0-9_\-]+)", DrunixVerifyHandler),

        # Admin
        (r"/api/admin/stats", AdminStatsHandler),
        (r"/api/admin/users", AdminUsersHandler),
        (r"/api/admin/audit-logs", AdminAuditLogsHandler),
        (r"/api/admin/reset-demo", AdminResetDemoHandler),

        # Notifications
        (r"/api/notifications", NotificationsHandler),
        (r"/api/notifications/([a-zA-Z0-9_\-]+)/read", NotificationReadHandler),
    ])


if __name__ == "__main__":
    init_db()
    port = int(os.environ.get("PORT", 8000))
    app = make_app()
    server = tornado.httpserver.HTTPServer(app)
    server.listen(port)
    logger.info("GigWala API Server listening on http://localhost:%d", port)
    tornado.ioloop.IOLoop.current().start()
