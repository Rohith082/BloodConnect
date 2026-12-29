from datetime import datetime

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import func
from werkzeug.security import check_password_hash, generate_password_hash

from database import db
from models import Donor, Hospital, User
from utils import log_audit, rate_limit, save_uploaded_file

auth_bp = Blueprint("auth", __name__)

ALLOWED_REGISTRATION_ROLES = {"donor", "hospital", "patient"}


def _sync_legacy_session(user):
    """Keep legacy session keys populated for template backward compatibility."""
    session["user_id"] = user.id
    session["name"] = user.name
    session["role"] = user.role


def _redirect_for_role(user):
    if user.role == "donor":
        donor = Donor.query.filter_by(user_id=user.id).first()
        return redirect(url_for("donor.dashboard") if donor else url_for("donor.profile"))
    if user.role == "hospital":
        hospital = Hospital.query.filter_by(user_id=user.id).first()
        if hospital is None:
            return redirect(url_for("hospital.profile"))
        if hospital.approval_status != "Approved":
            return redirect(url_for("hospital.profile"))
        return redirect(url_for("hospital.dashboard"))
    if user.role == "patient":
        return redirect(url_for("patient.dashboard"))
    if user.role == "admin":
        return redirect(url_for("admin.dashboard"))
    return redirect(url_for("main.home"))


@auth_bp.route("/register", methods=["GET", "POST"])
@rate_limit(max_calls=10, period_seconds=60)
def register():
    if current_user.is_authenticated:
        return _redirect_for_role(current_user)

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        role = request.form.get("role", "").strip().lower()

        if not all([name, email, password, confirm_password, role]):
            flash("All required fields must be filled.", "danger")
            return redirect(url_for("auth.register"))

        if role not in ALLOWED_REGISTRATION_ROLES:
            flash("Invalid role selected. Please choose Donor, Hospital, or Patient.", "danger")
            return redirect(url_for("auth.register"))

        if len(password) < 6:
            flash("Password must be at least 6 characters long.", "danger")
            return redirect(url_for("auth.register"))

        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return redirect(url_for("auth.register"))

        if User.query.filter(func.lower(User.email) == email).first():
            flash("An account with this email is already registered.", "danger")
            return redirect(url_for("auth.register"))

        new_user = User(
            name=name,
            email=email,
            phone=phone or None,
            password=generate_password_hash(password),
            role=role,
            is_active_account=True,
        )
        db.session.add(new_user)
        db.session.flush()
        log_audit("USER_REGISTERED", "User", new_user.id, f"Role: {role}", user_id=new_user.id)
        db.session.commit()

        flash("Registration successful! Please log in to continue.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/register.html")


@auth_bp.route("/login", methods=["GET", "POST"])
@rate_limit(max_calls=15, period_seconds=60)
def login():
    if current_user.is_authenticated:
        return _redirect_for_role(current_user)

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        remember = request.form.get("remember") == "on"

        user = User.query.filter(func.lower(User.email) == email).first()
        if not user or not check_password_hash(user.password, password):
            flash("Invalid email or password.", "danger")
            return redirect(url_for("auth.login"))

        if not user.is_active_account:
            flash("Your account has been suspended. Please contact an administrator.", "danger")
            return redirect(url_for("auth.login"))

        if user.role == "hospital":
            hospital = Hospital.query.filter_by(user_id=user.id).first()
            if hospital and hospital.approval_status == "Rejected":
                flash("Your hospital registration was rejected by the administrator.", "danger")
                return redirect(url_for("auth.login"))

        user.last_login = datetime.utcnow()
        login_user(user, remember=remember)
        _sync_legacy_session(user)
        log_audit("USER_LOGIN", "User", user.id, f"Role: {user.role}", user_id=user.id)
        db.session.commit()

        next_page = request.args.get("next")
        if next_page and next_page.startswith("/"):
            return redirect(next_page)
        return _redirect_for_role(user)

    return render_template("auth/login.html")


@auth_bp.route("/logout")
@login_required
def logout():
    log_audit("USER_LOGOUT", "User", current_user.id, user_id=current_user.id)
    db.session.commit()
    logout_user()
    session.clear()
    flash("You have been logged out safely.", "success")
    return redirect(url_for("auth.login"))


@auth_bp.route("/account/profile", methods=["GET", "POST"])
@login_required
def account_settings():
    if request.method == "POST":
        action = request.form.get("action", "update_info")

        if action == "update_info":
            name = request.form.get("name", "").strip()
            phone = request.form.get("phone", "").strip()
            if name:
                current_user.name = name
                session["name"] = name
            current_user.phone = phone or None

            file = request.files.get("profile_image")
            if file and file.filename:
                saved = save_uploaded_file(
                    file,
                    current_app.config["PROFILE_UPLOAD_FOLDER"],
                    current_app.config["ALLOWED_IMAGE_EXTENSIONS"],
                    prefix=f"user_{current_user.id}_",
                    validate_image=True,
                )
                if not saved:
                    flash("Invalid profile image. Allowed types: PNG, JPG, JPEG, WEBP.", "danger")
                    return redirect(url_for("auth.account_settings"))
                current_user.profile_image = saved

            db.session.commit()
            flash("Account profile updated successfully.", "success")

        elif action == "change_password":
            current_pw = request.form.get("current_password", "")
            new_pw = request.form.get("new_password", "")
            confirm_pw = request.form.get("confirm_password", "")

            if not check_password_hash(current_user.password, current_pw):
                flash("Current password is incorrect.", "danger")
                return redirect(url_for("auth.account_settings"))
            if len(new_pw) < 6:
                flash("New password must be at least 6 characters.", "danger")
                return redirect(url_for("auth.account_settings"))
            if new_pw != confirm_pw:
                flash("New passwords do not match.", "danger")
                return redirect(url_for("auth.account_settings"))

            current_user.password = generate_password_hash(new_pw)
            log_audit("PASSWORD_CHANGED", "User", current_user.id)
            db.session.commit()
            flash("Password updated successfully.", "success")

        return redirect(url_for("auth.account_settings"))

    return render_template("auth/account.html")
