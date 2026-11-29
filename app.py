"""Flask web server for Truth Mirror."""

from __future__ import annotations

import concurrent.futures
from dataclasses import asdict
import html
from http import HTTPStatus
import json
import logging
import os
from pathlib import Path
import re
import sys
import threading
import time
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlparse
import uuid

from dotenv import load_dotenv
from flask import Flask, Response, g, jsonify, request, send_from_directory
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from truth_mirror.auth_service import (
    authenticate_user,
    generate_code,
    login_user,
    register_user,
    seed_test_user,
    verify_email_code,
)
from truth_mirror.db import (
    get_db,
    get_user_by_email,
    store_verification_code,
)
from truth_mirror.admin_auth import authenticate_admin, validate_admin_session
from truth_mirror.analytics import (
    get_analytics_summary,
    get_key_health_metrics,
    get_overall_analytics,
    init_analytics_db,
    log_event,
)
from truth_mirror.caching import EvidenceCache
from truth_mirror.geo_orchestrator import GeopoliticalPipeline
from truth_mirror.models import GeopoliticalResult
from truth_mirror.pipeline_status import clear_status, get_status, set_result, set_stage
from truth_mirror.session_store import SessionStore
from seo import seo_bp

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

AUTH_DB_PATH = os.environ.get("AUTH_DB_PATH", "truth_mirror.db")
WHATSAPP_NUMBER = os.environ.get("WHATSAPP_NUMBER", "")
MAX_PAYLOAD_SIZE = 5 * 1024 * 1024  # 5MB
SESSION_TTL = 24 * 3600  # 24 hours

RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")
RESEND_FROM_EMAIL = os.environ.get("RESEND_FROM_EMAIL", "onboarding@resend.dev")
_resend_lock = threading.Lock()
UUID_REGEX = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)

_session_store = SessionStore()
_guest_semaphore = threading.Semaphore(2)
_executor = concurrent.futures.ThreadPoolExecutor(max_workers=10)

BASE_DIR = Path(__file__).parent
STATIC_DIR = BASE_DIR / "static"
INDEX_FILE = STATIC_DIR / "index.html"
LANDING_FILE = STATIC_DIR / "landing.html"
ADMIN_FILE = STATIC_DIR / "admin.html"


def _inject_ga_tag(html: str) -> str:
    ga_id = os.environ.get("GA_MEASUREMENT_ID", "").strip()
    if not ga_id:
        return html
    tag = f"""<!-- Google tag (gtag.js) -->
<script async src="https://www.googletagmanager.com/gtag/js?id={ga_id}"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){{dataLayer.push(arguments);}}
  gtag('js', new Date());
  gtag('config', '{ga_id}');
</script>"""
    if "</head>" in html:
        return html.replace("</head>", f"{tag}\n</head>", 1)
    return tag + "\n" + html



def send_verification_email(email: str, code: str) -> bool:
    """Send verification email with 6-digit code via Resend."""
    if not RESEND_API_KEY:
        logger.warning(f"RESEND_API_KEY not configured. Verification email suppressed for {email[:3]}***")
        return True
    try:
        import resend
        with _resend_lock:
            resend.api_key = RESEND_API_KEY
            params = {
                "from": RESEND_FROM_EMAIL,
                "to": [email],
                "subject": "Your Truth Mirror Verification Code",
                "html": (
                    f"<div style='font-family: sans-serif; padding: 20px;'>"
                    f"<h2>Truth Mirror Verification</h2>"
                    f"<p>Your verification code is: <b style='font-size: 24px; letter-spacing: 2px;'>{code}</b></p>"
                    f"<p>This code will expire in 15 minutes.</p>"
                    f"</div>"
                ),
            }
            resend.Emails.send(params)
        return True
    except Exception as e:
        logger.error(f"Failed to send verification email: {e}")
        return False


def _create_session(user_id_or_email: str) -> str:
    return _session_store.create_session(user_id_or_email)


def _get_authenticated_user_from_token(auth_header: Optional[str]) -> Optional[str]:
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        if token:
            return _session_store.validate_session(token)
    return None


def _check_session(handler=None) -> bool:
    """Session check helper supporting both Flask requests and legacy HTTP handler mocks."""
    if handler is not None:
        auth_header = handler.headers.get("Authorization") if hasattr(handler, "headers") and handler.headers else None
        user = _get_authenticated_user_from_token(auth_header)
        if user:
            return True
        if hasattr(handler, "send_response"):
            handler.send_response(401)
            if hasattr(handler, "send_header") and hasattr(handler, "end_headers") and hasattr(handler, "wfile"):
                body = json.dumps({"error": "Unauthorized"}).encode("utf-8")
                handler.send_header("Content-Type", "application/json")
                handler.send_header("Content-Length", str(len(body)))
                handler.end_headers()
                handler.wfile.write(body)
        return False

    auth_header = request.headers.get("Authorization")
    return _get_authenticated_user_from_token(auth_header) is not None


def _handle_pipeline_result(
    fut,
    request_id: str,
    pipeline_inst: Any,
    claim: Optional[str] = None,
    start_time: Optional[float] = None,
    user_identifier: Optional[str] = "guest",
    ip: Optional[str] = None,
    db_path: Optional[str] = None,
    db_conn: Optional[Any] = None,
) -> None:
    now = time.time()
    latency = round(now - start_time, 2) if start_time else 1.0

    def _safe_log(evt_type: str, **kwargs: Any) -> None:
        try:
            if db_conn is not None:
                log_event(
                    db_conn,
                    event_type=evt_type,
                    user_identifier=user_identifier,
                    ip=ip,
                    **kwargs,
                )
            else:
                conn = get_db(db_path or AUTH_DB_PATH)
                try:
                    log_event(
                        conn,
                        event_type=evt_type,
                        user_identifier=user_identifier,
                        ip=ip,
                        **kwargs,
                    )
                finally:
                    conn.close()
        except Exception as log_err:
            logger.warning(f"Failed to log {evt_type}: {log_err}")

    try:
        result = fut.result()
        if isinstance(result, GeopoliticalResult):
            res_dict = asdict(result)
        elif isinstance(result, dict):
            res_dict = dict(result)
        elif hasattr(result, "__dataclass_fields__"):
            res_dict = asdict(result)
        elif hasattr(pipeline_inst, "to_json"):
            json_res = pipeline_inst.to_json(result)
            res_dict = json_res if isinstance(json_res, dict) else getattr(result, "__dict__", {})
        else:
            res_dict = getattr(result, "__dict__", {}) if result is not None else {}

        if not isinstance(res_dict, dict):
            res_dict = {}

        res_dict["final_verdict"] = res_dict.get("final_verdict") or res_dict.get("verdict")
        res_dict["request_id"] = request_id

        err_val = res_dict.get("error")
        if err_val and isinstance(err_val, (str, dict, list, int)):
            _safe_log(
                "claim_failed",
                claim_preview=str(claim or res_dict.get("original_claim") or ""),
                error_details=str(res_dict.get("details") or err_val),
                latency=latency,
            )
        else:
            verdict_val = res_dict.get("final_verdict") or res_dict.get("verdict") or "UNVERIFIED"
            _safe_log(
                "claim_completed",
                claim_preview=str(claim or res_dict.get("original_claim") or ""),
                verdict=str(verdict_val),
                latency=latency,
                is_cached=False,
            )
        set_result(request_id, res_dict)
    except Exception as e:
        logger.exception(f"Unhandled exception during claim analysis for request {request_id}: {e}")
        _safe_log(
            "claim_failed",
            claim_preview=str(claim) if claim else None,
            error_details=str(e),
            latency=latency,
        )
        set_result(
            request_id,
            {
                "error": "An unexpected error occurred during claim processing. Please try again later.",
                "details": "An unexpected error occurred during claim processing. Please try again later.",
                "verdict": "ERROR",
                "verdict_data": {
                    "verdict": "ERROR",
                    "confidence": 0.0,
                    "confidence_label": "N/A",
                    "one_line_verdict": "An internal error occurred during claim processing.",
                    "full_reasoning": "An unexpected error occurred during claim processing. Please try again later.",
                    "what_is_true": "N/A — system error.",
                    "what_is_false": "N/A — system error.",
                    "what_is_unclear": "N/A — system error.",
                },
                "is_geopolitical": False,
            },
        )
    finally:
        if user_identifier == "guest":
            try:
                _guest_semaphore.release()
            except ValueError:
                pass


def _start_verification(
    claim: str,
    request_id: str,
    pipeline_inst: Any,
    user_identifier: Optional[str] = "guest",
    ip: Optional[str] = None,
    db_conn: Optional[Any] = None,
    db_path: Optional[str] = None,
    raw_error: bool = False,
) -> tuple[dict, int]:
    if not claim:
        return {"error": "Claim is required"}, 400

    if user_identifier == "guest":
        if not _guest_semaphore.acquire(blocking=False):
            return {"error": "Guest verification queue is full. Please try again shortly or sign up for priority access."}, 503

    set_stage("classifying", request_id=request_id)
    start_time = time.time()

    try:
        if db_conn is not None:
            log_event(
                db_conn,
                event_type="claim_submitted",
                user_identifier=user_identifier,
                ip=ip,
                claim_preview=claim,
            )
        else:
            conn = get_db(db_path or AUTH_DB_PATH)
            try:
                log_event(
                    conn,
                    event_type="claim_submitted",
                    user_identifier=user_identifier,
                    ip=ip,
                    claim_preview=claim,
                )
            finally:
                conn.close()
    except Exception as log_err:
        logger.warning(f"Failed to log claim_submitted: {log_err}")

    try:
        future = _executor.submit(pipeline_inst.verify, claim, request_id=request_id)
        future.add_done_callback(
            lambda fut: _handle_pipeline_result(
                fut,
                request_id,
                pipeline_inst,
                claim=claim,
                start_time=start_time,
                user_identifier=user_identifier,
                ip=ip,
                db_path=db_path or AUTH_DB_PATH,
                db_conn=db_conn,
            )
        )
        return {"status": "Started", "request_id": request_id}, 202
    except Exception as e:
        logger.exception(f"Failed to start analysis for request {request_id}: {e}")
        if user_identifier == "guest":
            try:
                _guest_semaphore.release()
            except ValueError:
                pass
        clear_status(request_id)
        details_msg = str(e) if raw_error else "An unexpected error occurred while starting analysis. Please try again later."
        return {"error": "Failed to start analysis", "details": details_msg}, 500


def create_app(db_path: Optional[str] = None, test_config: Optional[dict] = None) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config["DEBUG"] = False
    app.config["AUTH_DB_PATH"] = db_path or AUTH_DB_PATH
    app.config["CACHE_DB_PATH"] = os.environ.get("CACHE_DB_PATH", ".tm_cache.db")
    app.config["MAX_CONTENT_LENGTH"] = MAX_PAYLOAD_SIZE

    if test_config:
        app.config.update(test_config)

    # Initialize DB schema & optionally seed test users strictly under explicit SEED_TEST_USERS env flag or config
    has_seed_flag = os.environ.get("SEED_TEST_USERS", "").strip().lower() in ("1", "true", "yes") or bool(app.config.get("SEED_TEST_USERS", False))
    should_seed = has_seed_flag
    init_conn = get_db(app.config["AUTH_DB_PATH"])
    try:
        init_analytics_db(init_conn)
        if should_seed:
            seed_test_user(init_conn)
    finally:
        init_conn.close()

    redis_url = os.environ.get("REDIS_URL")
    storage_uri = redis_url if redis_url else "memory://"
    limiter = Limiter(
        get_remote_address,
        app=app,
        default_limits=[],
        storage_uri=storage_uri,
    )
    app.limiter = limiter
    app.session_store = _session_store

    pipeline = GeopoliticalPipeline()
    if app.config.get("CACHE_DB_PATH"):
        pipeline._result_cache = EvidenceCache(app.config["CACHE_DB_PATH"])

    def get_req_db():
        if "db" not in g:
            g.db = get_db(app.config["AUTH_DB_PATH"])
        return g.db

    @app.teardown_appcontext
    def teardown_db(exception=None):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    @app.after_request
    def set_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://www.googletagmanager.com https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            "img-src 'self' data: https:; "
            "connect-src 'self' https://www.google-analytics.com;"
        )
        if os.environ.get("PRODUCTION", "").lower() in ("1", "true"):
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

        cors_origins_env = os.environ.get("CORS_ORIGINS")
        if cors_origins_env is not None:
            allowed_origins = [o.strip() for o in cors_origins_env.split(",") if o.strip()]
        else:
            allowed_origins = ["https://truth-mirror.net"]

        origin = request.headers.get("Origin")
        if origin and (origin in allowed_origins or "*" in allowed_origins):
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS, PUT, DELETE"
            response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, X-Requested-With"
        return response

    @app.before_request
    def handle_options_preflight():
        if request.method == "OPTIONS":
            return Response(status=204)

    @app.route("/health", methods=["GET"])
    def health():
        return jsonify({"status": "ok"}), 200

    @app.route("/", methods=["GET"])
    def root():
        if LANDING_FILE.exists():
            html_content = LANDING_FILE.read_text(encoding="utf-8")
        elif INDEX_FILE.exists():
            html_content = INDEX_FILE.read_text(encoding="utf-8")
        else:
            html_content = "<!DOCTYPE html><html><head><title>Truth Mirror</title></head><body><h1>Truth Mirror</h1><a href='/app'>Go to App</a></body></html>"
        whatsapp_target = WHATSAPP_NUMBER or os.environ.get("WHATSAPP_NUMBER", "")
        if whatsapp_target:
            html_content = html_content.replace("{{WHATSAPP_NUMBER}}", html.escape(whatsapp_target))
        html_content = _inject_ga_tag(html_content)
        return Response(html_content, mimetype="text/html")

    @app.route("/app", methods=["GET"])
    def app_page():
        if INDEX_FILE.exists():
            html_content = INDEX_FILE.read_text(encoding="utf-8")
        else:
            html_content = "<!DOCTYPE html><html><head><title>Truth Mirror App</title></head><body><h1>Truth Mirror App</h1></body></html>"
        whatsapp_target = WHATSAPP_NUMBER or os.environ.get("WHATSAPP_NUMBER", "")
        if whatsapp_target:
            html_content = html_content.replace("{{WHATSAPP_NUMBER}}", html.escape(whatsapp_target))
        html_content = _inject_ga_tag(html_content)
        return Response(html_content, mimetype="text/html")

    @app.route("/admin", methods=["GET"])
    def admin_page():
        if ADMIN_FILE.exists():
            html = ADMIN_FILE.read_text(encoding="utf-8")
            html = _inject_ga_tag(html)
            return Response(html, mimetype="text/html")
        return Response("<h1>Admin Dashboard File Missing</h1>", status=404)


    @app.route("/static/<path:filename>", methods=["GET"])
    def static_files(filename: str):
        return send_from_directory(STATIC_DIR, filename)

    @app.route("/api/register", methods=["POST"])
    @limiter.limit("10 per day")
    def register():
        if request.content_length and request.content_length > MAX_PAYLOAD_SIZE:
            return jsonify({"error": "Payload too large"}), 413
        data = request.get_json(silent=True) or {}
        email = str(data.get("email", "")).strip()
        password = str(data.get("password", ""))

        if not email or not password:
            return jsonify({"error": "Missing required fields", "code": "missing_fields"}), 400

        conn = get_req_db()
        res = register_user(conn, email, password)
        if not res.get("success"):
            err = res.get("error", "Registration failed")
            err_lower = err.lower()
            if "email is already registered" in err_lower:
                return jsonify({"error": err, "code": "email_taken"}), 409
            elif "invalid email" in err_lower:
                return jsonify({"error": err, "code": "invalid_email"}), 400
            elif "password" in err_lower:
                return jsonify({"error": err, "code": "invalid_password"}), 400
            else:
                return jsonify({"error": err, "code": "invalid_registration"}), 400

        code = res.get("verification_code") or res.get("code")
        send_verification_email(email, code)
        try:
            log_event(
                conn,
                event_type="user_registered",
                user_identifier=email,
                ip=request.remote_addr,
            )
        except Exception as e:
            logger.warning(f"Failed to log user_registered: {e}")
        return jsonify({
            "status": "verification_sent",
            "message": "Verification code sent to your email.",
            "email": email,
        }), 201

    @app.route("/api/verify-email", methods=["POST"])
    @limiter.limit("5 per minute")
    def verify_email():
        data = request.get_json(silent=True) or {}
        email = str(data.get("email", "")).strip()
        code = str(data.get("code", "")).strip()

        if not email or not code:
            return jsonify({"error": "Email and verification code are required", "code": "missing_fields"}), 400

        conn = get_req_db()
        res = verify_email_code(conn, email, code)
        if not res.get("success"):
            return jsonify({"error": res.get("error", "Invalid code"), "code": "invalid"}), 400

        user = get_user_by_email(conn, email)
        user_email = user["email"] if user else email
        token = _create_session(user_email)
        return jsonify({
            "status": "verified",
            "message": "Email verified successfully.",
            "token": token,
            "email": user_email,
        }), 200

    @app.route("/api/resend-code", methods=["POST"])
    @limiter.limit("3 per hour")
    def resend_code():
        data = request.get_json(silent=True) or {}
        email = str(data.get("email", "")).strip()
        if not email:
            return jsonify({"error": "Email is required", "code": "missing_fields"}), 400

        conn = get_req_db()
        user = get_user_by_email(conn, email)
        if not user:
            return jsonify({"error": "User not found", "code": "not_found"}), 404
        if user["is_verified"]:
            return jsonify({"error": "User already verified", "code": "already_verified"}), 400

        code = generate_code()
        expires_at = time.time() + 900.0  # 15 mins
        store_verification_code(conn, email, code, expires_at)
        send_verification_email(email, code)
        return jsonify({"status": "resent", "message": "Verification code resent."}), 200

    @app.route("/api/login", methods=["POST"])
    @limiter.limit("5 per minute")
    def login():
        if request.content_length and request.content_length > MAX_PAYLOAD_SIZE:
            return jsonify({"error": "Payload too large"}), 413

        data = request.get_json(silent=True) or {}
        identifier = str(data.get("email") or data.get("username") or data.get("identifier") or "").strip()
        password = str(data.get("password") or "")

        if not identifier or not password:
            return jsonify({"error": "Invalid email or password."}), 401

        # Check DB users (including seeded test user)
        conn = get_req_db()
        res = authenticate_user(conn, identifier, password)
        if res.get("success"):
            user = res["user"]
            token = _create_session(user["email"])
            try:
                log_event(
                    conn,
                    event_type="user_login",
                    user_identifier=user["email"],
                    ip=request.remote_addr,
                )
            except Exception as e:
                logger.warning(f"Failed to log user_login: {e}")
            return jsonify({"token": token, "email": user["email"]}), 200

        return jsonify({"error": res.get("error", "Invalid email or password.")}), 401

    @app.route("/api/validate", methods=["GET"])
    def validate_session():
        auth_header = request.headers.get("Authorization")
        user = _get_authenticated_user_from_token(auth_header)
        if user:
            return jsonify({"valid": True, "email": user}), 200
        return jsonify({"error": "Unauthorized"}), 401

    @app.route("/api/logout", methods=["POST"])
    def logout():
        auth_header = request.headers.get("Authorization")
        if auth_header and auth_header.startswith("Bearer "):
            token = auth_header[7:].strip()
            if token:
                _session_store.revoke_session(token)
        return jsonify({"status": "logged_out", "message": "Successfully logged out."}), 200

    @app.route("/api/cached-claims", methods=["GET"])
    def cached_claims():
        try:
            cache = getattr(pipeline, "_result_cache", None) or EvidenceCache(app.config.get("CACHE_DB_PATH", ".tm_cache.db"))
            cache.maybe_cleanup(interval_seconds=3600)
            active_results = cache.get_active_results(limit=15)

            unique_claims = []
            seen = set()
            for data in active_results:
                claim_str = data.get("original_claim") or data.get("claim")
                if claim_str:
                    claim_lower = claim_str.strip().lower()
                    if claim_lower not in seen:
                        seen.add(claim_lower)
                        unique_claims.append({"claim": claim_str.strip()})
                        if len(unique_claims) >= 5:
                            break
            return jsonify({"claims": unique_claims}), 200
        except Exception as e:
            logger.exception(f"Failed to retrieve cached claims: {e}")
            return jsonify({"error": "Failed to retrieve cached claims. Please try again later."}), 500

    @app.route("/api/status", methods=["GET"])
    def status():
        is_guest = request.args.get("guest") in ("1", "true", "True")
        auth_header = request.headers.get("Authorization")
        user = _get_authenticated_user_from_token(auth_header)
        if not is_guest and not user:
            return jsonify({"error": "Unauthorized"}), 401

        req_id = request.args.get("request_id", "__global__")
        return jsonify(get_status(req_id)), 200

    @app.route("/api/status/<path:request_id>", methods=["GET"])
    def status_by_id(request_id: str):
        is_guest = request.args.get("guest") in ("1", "true", "True")
        auth_header = request.headers.get("Authorization")
        user = _get_authenticated_user_from_token(auth_header)
        if not is_guest and not user:
            return jsonify({"error": "Unauthorized"}), 401

        if not UUID_REGEX.match(request_id):
            return jsonify({"error": "Invalid request_id format"}), 400

        return jsonify(get_status(request_id)), 200

    @app.route("/api/verify", methods=["POST"])
    def verify():
        if request.content_length and request.content_length > MAX_PAYLOAD_SIZE:
            return jsonify({"error": "Payload too large"}), 413

        auth_header = request.headers.get("Authorization")
        user = _get_authenticated_user_from_token(auth_header)
        if not user:
            return jsonify({"error": "Unauthorized"}), 401

        data = request.get_json(silent=True)
        if data is None:
            return jsonify({"error": "Missing body"}), 400
        claim = str(data.get("claim", "")).strip()
        if len(claim) > 2000:
            return jsonify({"error": "Claims are limited to 2000 characters."}), 400
        raw_req_id = data.get("request_id")
        if raw_req_id and isinstance(raw_req_id, str) and UUID_REGEX.match(raw_req_id):
            request_id = raw_req_id
        else:
            request_id = str(uuid.uuid4())

        cached_res = pipeline._check_cache(claim)
        if cached_res:
            from dataclasses import asdict
            res_dict = asdict(cached_res)
            res_dict["final_verdict"] = res_dict.get("verdict")
            res_dict["_from_cache"] = True
            try:
                conn = get_req_db()
                log_event(
                    conn,
                    event_type="claim_completed",
                    user_identifier=user,
                    ip=request.remote_addr,
                    claim_preview=claim,
                    verdict=str(res_dict.get("verdict") or "CACHED"),
                    latency=0.01,
                    is_cached=True,
                )
            except Exception as e:
                logger.warning(f"Failed to log cached claim: {e}")
            return jsonify({"stage": "completed", "result": res_dict}), 200

        resp_data, status_code = _start_verification(
            claim,
            request_id,
            pipeline,
            user_identifier=user,
            ip=request.remote_addr,
            db_path=app.config.get("AUTH_DB_PATH"),
        )
        return jsonify(resp_data), status_code

    @app.route("/api/guest-verify", methods=["POST"])
    @limiter.limit("1 per day")
    def guest_verify():
        if request.content_length and request.content_length > MAX_PAYLOAD_SIZE:
            return jsonify({"error": "Payload too large"}), 413

        data = request.get_json(silent=True)
        if data is None:
            return jsonify({"error": "Missing body"}), 400
        claim = str(data.get("claim", "")).strip()
        if len(claim) > 500:
            return jsonify({"error": "Guest claims are limited to 500 characters. Please sign up to verify longer claims."}), 400
        raw_req_id = data.get("request_id")
        if raw_req_id and isinstance(raw_req_id, str) and UUID_REGEX.match(raw_req_id):
            request_id = raw_req_id
        else:
            request_id = str(uuid.uuid4())

        cached_res = pipeline._check_cache(claim)
        if cached_res:
            from dataclasses import asdict
            res_dict = asdict(cached_res)
            res_dict["final_verdict"] = res_dict.get("verdict")
            res_dict["_from_cache"] = True
            try:
                conn = get_req_db()
                log_event(
                    conn,
                    event_type="claim_completed",
                    user_identifier="guest",
                    ip=request.remote_addr,
                    claim_preview=claim,
                    verdict=str(res_dict.get("verdict") or "CACHED"),
                    latency=0.01,
                    is_cached=True,
                )
            except Exception as e:
                logger.warning(f"Failed to log cached claim: {e}")
            return jsonify({"stage": "completed", "result": res_dict}), 200

        resp_data, status_code = _start_verification(
            claim,
            request_id,
            pipeline,
            user_identifier="guest",
            ip=request.remote_addr,
            db_path=app.config.get("AUTH_DB_PATH"),
        )
        return jsonify(resp_data), status_code

    def _is_admin_authorized() -> bool:
        admin_secret_key = app.config.get("ADMIN_SECRET_KEY") or os.environ.get("ADMIN_SECRET_KEY", "passwordtm")
        req_key = request.args.get("key")
        if req_key and req_key == admin_secret_key:
            return True
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:].strip()
            if token == admin_secret_key or validate_admin_session(token, secret_key=admin_secret_key):
                return True
        return False

    @app.route("/api/admin/login", methods=["POST"])
    def admin_login():
        data = request.get_json(silent=True) or {}
        password = str(data.get("password", ""))
        client_ip = request.headers.get("X-Forwarded-For", request.remote_addr or "127.0.0.1").split(",")[0].strip()
        admin_secret_key = app.config.get("ADMIN_SECRET_KEY") or os.environ.get("ADMIN_SECRET_KEY", "passwordtm")

        conn = get_req_db()
        success, msg, token = authenticate_admin(conn, password, client_ip, secret_key=admin_secret_key)
        if success:
            return jsonify({"token": token, "message": msg}), 200
        if "locked" in msg.lower():
            return jsonify({"error": msg, "locked": True}), 429
        return jsonify({"error": msg, "locked": False}), 401

    @app.route("/api/admin/metrics", methods=["GET"])
    def admin_metrics():
        if not _is_admin_authorized():
            return jsonify({"error": "Unauthorized"}), 401
        summary = get_analytics_summary(get_req_db())
        return jsonify(summary), 200

    @app.route("/api/admin/keys", methods=["GET"])
    def admin_keys():
        if not _is_admin_authorized():
            return jsonify({"error": "Unauthorized"}), 401
        key_metrics = get_key_health_metrics(get_req_db())
        return jsonify(key_metrics), 200

    @app.route("/api/admin/overall", methods=["GET"])
    def admin_overall():
        if not _is_admin_authorized():
            return jsonify({"error": "Unauthorized"}), 401
        overall = get_overall_analytics(get_req_db(), cache_db_path=app.config.get("CACHE_DB_PATH"))
        return jsonify(overall), 200

    app.register_blueprint(seo_bp)

    return app


class TruthMirrorHandler:
    """Compatibility shim for tests expecting the legacy HTTP handler."""
    pipeline = GeopoliticalPipeline()

    def send_response(self, code: int, message: Optional[str] = None) -> None:
        pass

    def send_header(self, keyword: str, value: str) -> None:
        pass

    def end_headers(self) -> None:
        pass

    def _write_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        if hasattr(self, "send_response"):
            self.send_response(status)
        if hasattr(self, "send_header"):
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
        if hasattr(self, "end_headers"):
            self.end_headers()
        if hasattr(self, "wfile") and hasattr(self.wfile, "write"):
            self.wfile.write(body)

    def do_GET(self) -> None:
        parsed_path = urlparse(self.path)
        if parsed_path.path in {"/", "/index.html"}:
            html = INDEX_FILE.read_text(encoding="utf-8") if INDEX_FILE.exists() else ""
            whatsapp_target = WHATSAPP_NUMBER or os.environ.get("WHATSAPP_NUMBER", "")
            if whatsapp_target:
                html = html.replace("{{WHATSAPP_NUMBER}}", html.escape(whatsapp_target))
            body = html.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed_path.path == "/api/status":
            if not _check_session(self):
                return
            query = parse_qs(parsed_path.query)
            req_id = query.get("request_id", ["__global__"])[0]
            self._write_json(get_status(req_id), status=200)
            return

        self._write_json({"error": "Not found"}, status=404)

    def do_POST(self) -> None:
        length = int(getattr(self, "headers", {}).get("Content-Length", 0)) if hasattr(self, "headers") else 0
        if length > MAX_PAYLOAD_SIZE:
            self._write_json({"error": "Payload too large"}, status=413)
            return

        if self.path == "/api/login":
            raw = self.rfile.read(length) if hasattr(self, "rfile") else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8"))
            except Exception:
                self._write_json({"error": "Invalid JSON"}, status=400)
                return
            identifier = str(payload.get("email") or payload.get("username") or payload.get("identifier") or "").strip()
            password = str(payload.get("password", ""))
            if not identifier or not password:
                self._write_json({"error": "Invalid email or password"}, status=401)
                return
            conn = get_db(AUTH_DB_PATH)
            try:
                res = authenticate_user(conn, identifier, password)
                if res.get("success"):
                    token = _create_session(res["user"]["email"])
                    self._write_json({"token": token, "email": res["user"]["email"]})
                    return
            finally:
                conn.close()
            self._write_json({"error": res.get("error", "Invalid email or password")}, status=401)
            return

        if self.path == "/api/verify":
            if not _check_session(self):
                return
            raw = self.rfile.read(length) if hasattr(self, "rfile") else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8"))
            except Exception:
                self._write_json({"error": "Invalid JSON"}, status=400)
                return
            claim = str(payload.get("claim", "")).strip()
            request_id = payload.get("request_id", str(uuid.uuid4()))
            res_dict, status_code = _start_verification(
                claim,
                request_id,
                getattr(self, "pipeline", TruthMirrorHandler.pipeline),
                raw_error=True,
            )
            self._write_json(res_dict, status=status_code)
            return

        self._write_json({"error": "Not found"}, status=404)


app = create_app()


def run_server(host: str = "0.0.0.0", port: int = 8080, debug: Optional[bool] = None) -> None:
    if debug is None:
        debug = os.environ.get("FLASK_DEBUG", "0").lower() in ("1", "true")
    logger.info(f"Truth Mirror running on http://127.0.0.1:{port} (bound to {host}) [debug={debug}]")
    app.run(host=host, port=port, threaded=True, debug=debug)


if __name__ == "__main__":
    debug = os.environ.get("FLASK_DEBUG", "0").lower() in ("1", "true")
    run_server(debug=debug)
