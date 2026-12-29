import os
from datetime import datetime

from flask import Flask, flash, redirect, render_template, request, url_for
from flask_login import LoginManager, current_user
from flask_wtf.csrf import CSRFError, CSRFProtect

from config import Config
from database import db
from migrations import run_safe_migrations
from models import BloodRequest, Notification, User

csrf = CSRFProtect()
login_manager = LoginManager()
login_manager.login_view = "auth.login"
login_manager.login_message = "Please log in to access this page."
login_manager.login_message_category = "warning"


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    os.makedirs(app.config["PROFILE_UPLOAD_FOLDER"], exist_ok=True)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)

    with app.app_context():
        run_safe_migrations()

    # Register Blueprints
    from routes.admin import admin_bp
    from routes.appointments import appointments_bp
    from routes.auth import auth_bp
    from routes.donor import donor_bp
    from routes.hospital import hospital_bp
    from routes.inventory import inventory_bp
    from routes.main import main_bp
    from routes.patient import patient_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(donor_bp)
    app.register_blueprint(hospital_bp)
    app.register_blueprint(patient_bp)
    app.register_blueprint(inventory_bp)
    app.register_blueprint(appointments_bp)
    app.register_blueprint(admin_bp)

    @app.context_processor
    def inject_globals():
        unread_count = 0
        latest_notifications = []

        if current_user.is_authenticated:
            if current_user.role == "donor" and current_user.donor:
                base_q = Notification.query.filter(
                    (Notification.user_id == current_user.id)
                    | (Notification.donor_id == current_user.donor.id)
                )
            elif current_user.role == "hospital" and current_user.hospital:
                base_q = Notification.query.outerjoin(BloodRequest).filter(
                    (Notification.user_id == current_user.id)
                    | (BloodRequest.hospital_id == current_user.hospital.id)
                )
            else:
                base_q = Notification.query.filter(Notification.user_id == current_user.id)

            unread_count = base_q.filter(Notification.is_read.is_(False)).count()
            latest_notifications = base_q.order_by(Notification.created_at.desc()).limit(5).all()

        return {
            "unread_count": unread_count,
            "latest_notifications": latest_notifications,
            "current_year": datetime.utcnow().year,
        }

    @app.errorhandler(CSRFError)
    def handle_csrf_error(e):
        flash("Your session form expired or is invalid. Please try again.", "warning")
        return redirect(request.referrer or url_for("main.home"))

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("errors/error.html", code=403, title="Access Denied", message="You do not have permission to view this resource."), 403

    @app.errorhandler(404)
    def page_not_found(e):
        return render_template("errors/error.html", code=404, title="Page Not Found", message="The page you requested could not be found."), 404

    @app.errorhandler(413)
    def file_too_large(e):
        flash("Uploaded file exceeds the 5 MB size limit.", "danger")
        return redirect(request.referrer or url_for("main.home"))

    @app.errorhandler(500)
    def server_error(e):
        db.session.rollback()
        return render_template("errors/error.html", code=500, title="Server Error", message="An unexpected error occurred. Please try again later."), 500

    return app


app = create_app()

if __name__ == "__main__":
    debug_mode = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    app.run(debug=debug_mode, host="127.0.0.1", port=int(os.getenv("PORT", "5000")))
