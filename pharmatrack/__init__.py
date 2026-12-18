import hmac
import os
import secrets

from flask import Flask, abort, flash, g, jsonify, redirect, render_template, request, session, url_for
from flask_login import current_user
from sqlalchemy import inspect, text

from config import config_by_name
from pharmatrack.extensions import db, login_manager
from pharmatrack.models import Alert, Medicine, User
from pharmatrack.routes.api import api_bp
from pharmatrack.routes.auth import auth_bp
from pharmatrack.routes.main import main_bp
from pharmatrack.services.scheduler import start_expiry_scheduler
from pharmatrack.services.scoping import scoped_alerts_query
from pharmatrack.services.seed import seed_demo_data


def _extract_api_token() -> str | None:
    auth_header = (request.headers.get("Authorization") or "").strip()
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        if token:
            return token
    api_key = (request.headers.get("X-API-Key") or "").strip()
    return api_key or None


def _ensure_schema_columns() -> None:
    """Idempotently add newly introduced columns on existing SQL databases."""
    inspector = inspect(db.engine)
    if "users" not in inspector.get_table_names():
        return
    existing = {col["name"] for col in inspector.get_columns("users")}
    dialect = db.engine.dialect.name
    bool_default = "FALSE" if dialect == "postgresql" else "0"

    migrations = {
        "daily_digest_enabled": f"ALTER TABLE users ADD COLUMN daily_digest_enabled BOOLEAN NOT NULL DEFAULT {bool_default}",
        "last_digest_sent_on": "ALTER TABLE users ADD COLUMN last_digest_sent_on DATE",
        "api_token_hash": "ALTER TABLE users ADD COLUMN api_token_hash VARCHAR(128)",
        "api_token_prefix": "ALTER TABLE users ADD COLUMN api_token_prefix VARCHAR(16)",
    }
    for col_name, ddl in migrations.items():
        if col_name not in existing:
            db.session.execute(text(ddl))
    db.session.commit()


def generate_csrf_token() -> str:
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def create_app(config_name: str | None = None) -> Flask:
    env_name = config_name or os.environ.get("FLASK_ENV", "development")
    cfg = config_by_name.get(env_name, config_by_name["development"])

    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )
    app.config.from_object(cfg)

    db.init_app(app)
    login_manager.init_app(app)

    @login_manager.user_loader
    def load_user(user_id: str) -> User | None:
        return db.session.get(User, int(user_id))

    @login_manager.request_loader
    def load_user_from_api_token(req) -> User | None:
        if not req.path.startswith("/api/"):
            return None
        auth_header = (req.headers.get("Authorization") or "").strip()
        raw_token = ""
        if auth_header.lower().startswith("bearer "):
            raw_token = auth_header[7:].strip()
        elif req.headers.get("X-API-Key"):
            raw_token = (req.headers.get("X-API-Key") or "").strip()
        if not raw_token:
            return None

        token_hash = User.hash_api_token(raw_token)
        user = User.query.filter_by(api_token_hash=token_hash, is_active=True).first()
        if user and user.api_token_hash and hmac.compare_digest(user.api_token_hash, token_hash):
            return user
        return None

    @login_manager.unauthorized_handler
    def handle_unauthorized():
        if request.path.startswith("/api/"):
            return jsonify({"error": "Authentication required"}), 401
        flash(login_manager.login_message, login_manager.login_message_category)
        return redirect(url_for(login_manager.login_view, next=request.path))

    @app.teardown_request
    def clear_login_cache(_exc=None):
        # Prevent Flask-Login's g._login_user from leaking across test_client requests
        # that share an outer app_context.
        g.pop("_login_user", None)

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(api_bp)

    @app.before_request
    def protect_against_csrf():
        if not app.config.get("WTF_CSRF_ENABLED", True):
            return None
        if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
            return None
        if request.path.startswith("/api/") and _extract_api_token():
            # Bearer/API-key requests are stateless and exempt from cookie CSRF.
            return None

        expected = session.get("_csrf_token") or ""
        submitted = request.form.get("csrf_token") or request.headers.get("X-CSRFToken") or ""
        if not expected or not submitted or not hmac.compare_digest(expected, submitted):
            abort(403)
        return None

    @app.context_processor
    def inject_globals():
        unread_count = 0
        if current_user.is_authenticated:
            unread_count = (
                scoped_alerts_query(current_user)
                .filter(Alert.is_read.is_(False), Alert.is_acknowledged.is_(False))
                .count()
            )
        return {
            "unread_alert_count": unread_count,
            "csrf_token": generate_csrf_token,
            "UserRole": User,
            "MedicineModel": Medicine,
        }

    @app.errorhandler(403)
    def forbidden(_err):
        return (
            render_template(
                "errors/error.html",
                code=403,
                title="Access Denied",
                message="You do not have permission or a valid security token to perform this action.",
            ),
            403,
        )

    @app.errorhandler(404)
    def not_found(_err):
        return (
            render_template(
                "errors/error.html",
                code=404,
                title="Page Not Found",
                message="The requested medicine record or page could not be found.",
            ),
            404,
        )

    with app.app_context():
        db.create_all()
        _ensure_schema_columns()
        if app.config.get("AUTO_SEED_DEMO", False):
            seed_demo_data()

    if os.environ.get("ENABLE_ALERT_SCHEDULER", "true").lower() == "true":
        interval = int(os.environ.get("ALERT_CHECK_INTERVAL_SECONDS", "3600"))
        start_expiry_scheduler(app, interval_seconds=interval)

    @app.cli.command("seed-db")
    def seed_db_command():
        """Seed demo users and sample medicine expiry records."""
        created = seed_demo_data()
        print("Demo data seeded." if created else "Database already contains users; skipping seed.")

    return app
