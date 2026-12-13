import os
from flask import Flask, render_template
from flask_login import current_user

from config import config_by_name
from pharmatrack.extensions import db, login_manager
from pharmatrack.models import Alert, Medicine, User
from pharmatrack.routes.api import api_bp
from pharmatrack.routes.auth import auth_bp
from pharmatrack.routes.main import main_bp, scoped_alerts_query
from pharmatrack.services.seed import seed_demo_data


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

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(api_bp)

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
            "UserRole": User,
            "MedicineModel": Medicine,
        }

    @app.errorhandler(403)
    def forbidden(_err):
        return render_template("errors/error.html", code=403, title="Access Denied", message="You do not have permission to access this resource."), 403

    @app.errorhandler(404)
    def not_found(_err):
        return render_template("errors/error.html", code=404, title="Page Not Found", message="The requested medicine record or page could not be found."), 404

    with app.app_context():
        db.create_all()
        if app.config.get("AUTO_SEED_DEMO", False):
            seed_demo_data()

    @app.cli.command("seed-db")
    def seed_db_command():
        """Seed demo users and sample medicine expiry records."""
        created = seed_demo_data()
        print("Demo data seeded." if created else "Database already contains users; skipping seed.")

    return app
