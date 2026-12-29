from datetime import date, datetime

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy.orm import joinedload

from database import db
from models import Appointment, BloodRequest, Donation, Donor, Notification, RequestResponse
from utils import (
    BLOOD_GROUPS,
    check_donor_eligibility,
    create_notification,
    get_city_coordinates,
    get_compatible_donor_groups,
    role_required,
)

donor_bp = Blueprint("donor", __name__, url_prefix="/donor")


@donor_bp.route("/profile", methods=["GET", "POST"])
@login_required
@role_required("donor")
def profile():
    donor = Donor.query.filter_by(user_id=current_user.id).first()
    if donor:
        return redirect(url_for("donor.dashboard"))

    if request.method == "POST":
        blood_group = request.form.get("blood_group", "").strip()
        age = request.form.get("age", type=int)
        gender = request.form.get("gender", "").strip()
        weight = request.form.get("weight", type=float)
        phone = request.form.get("phone", "").strip()
        city = request.form.get("city", "").strip()
        address = request.form.get("address", "").strip()
        donated_before = request.form.get("donated_before") == "yes"
        last_donation_str = request.form.get("last_donation_date", "").strip()
        available = request.form.get("available") == "yes"
        medical_conditions = request.form.get("medical_conditions", "").strip()

        if not all([blood_group, age, gender, weight, phone, city, address]):
            flash("Please fill in all required fields.", "danger")
            return redirect(url_for("donor.profile"))

        if blood_group not in BLOOD_GROUPS:
            flash("Please select a valid blood group.", "danger")
            return redirect(url_for("donor.profile"))

        if age < 18 or age > 65:
            flash("Donor age must be between 18 and 65 years.", "danger")
            return redirect(url_for("donor.profile"))

        if weight < 50:
            flash("Minimum weight for blood donation is 50 kg.", "danger")
            return redirect(url_for("donor.profile"))

        last_donation_date = None
        if donated_before:
            if not last_donation_str:
                flash("Please select your last donation date.", "danger")
                return redirect(url_for("donor.profile"))
            try:
                last_donation_date = datetime.strptime(last_donation_str, "%Y-%m-%d").date()
                if last_donation_date > date.today():
                    flash("Last donation date cannot be in the future.", "danger")
                    return redirect(url_for("donor.profile"))
            except ValueError:
                flash("Invalid date format.", "danger")
                return redirect(url_for("donor.profile"))

        lat, lon = get_city_coordinates(city)

        donor = Donor(
            user_id=current_user.id,
            blood_group=blood_group,
            age=age,
            gender=gender,
            weight=weight,
            phone=phone,
            city=city,
            latitude=lat,
            longitude=lon,
            address=address,
            donated_before=donated_before,
            last_donation_date=last_donation_date,
            available=available,
            medical_conditions=medical_conditions or None,
        )
        db.session.add(donor)
        db.session.flush()
        donor.donor_uid = f"DON-{donor.id:06d}"
        db.session.commit()

        flash("Donor profile completed successfully!", "success")
        return redirect(url_for("donor.dashboard"))

    return render_template("donor/profile.html", donor=None, blood_groups=BLOOD_GROUPS)


@donor_bp.route("/edit-profile", methods=["GET", "POST"])
@login_required
@role_required("donor")
def edit_profile():
    donor = Donor.query.filter_by(user_id=current_user.id).first()
    if donor is None:
        flash("Please complete your donor profile first.", "warning")
        return redirect(url_for("donor.profile"))

    if request.method == "POST":
        blood_group = request.form.get("blood_group", "").strip()
        age = request.form.get("age", type=int)
        gender = request.form.get("gender", "").strip()
        weight = request.form.get("weight", type=float)
        phone = request.form.get("phone", "").strip()
        city = request.form.get("city", "").strip()
        address = request.form.get("address", "").strip()
        donated_before = request.form.get("donated_before") == "yes"
        last_donation_str = request.form.get("last_donation_date", "").strip()
        available = request.form.get("available") == "yes"
        medical_conditions = request.form.get("medical_conditions", "").strip()

        if not all([blood_group, age, gender, weight, phone, city, address]):
            flash("Please fill in all required fields.", "danger")
            return redirect(url_for("donor.edit_profile"))

        donor.blood_group = blood_group
        donor.age = age
        donor.gender = gender
        donor.weight = weight
        donor.phone = phone
        donor.city = city
        donor.address = address
        donor.medical_conditions = medical_conditions or None
        donor.donated_before = donated_before
        donor.available = available

        lat_str = request.form.get("latitude", "").strip()
        lon_str = request.form.get("longitude", "").strip()
        if lat_str and lon_str:
            try:
                donor.latitude = float(lat_str)
                donor.longitude = float(lon_str)
            except ValueError:
                pass
        else:
            lat, lon = get_city_coordinates(city)
            if lat is not None:
                donor.latitude, donor.longitude = lat, lon

        if donated_before and last_donation_str:
            try:
                donor.last_donation_date = datetime.strptime(last_donation_str, "%Y-%m-%d").date()
            except ValueError:
                pass
        elif not donated_before:
            donor.last_donation_date = None

        db.session.commit()
        flash("Donor profile updated successfully.", "success")
        return redirect(url_for("donor.dashboard"))

    return render_template("donor/edit_profile.html", donor=donor, blood_groups=BLOOD_GROUPS)


@donor_bp.route("/dashboard")
@login_required
@role_required("donor")
def dashboard():
    donor = Donor.query.filter_by(user_id=current_user.id).first()
    if donor is None:
        flash("Please complete your donor profile first.", "warning")
        return redirect(url_for("donor.profile"))

    # Find blood requests that this donor can donate to (where donor.blood_group is compatible)
    compatible_recipient_groups = [
        recipient_bg
        for recipient_bg in BLOOD_GROUPS
        if donor.blood_group in get_compatible_donor_groups(recipient_bg)
    ]

    requests_list = (
        BloodRequest.query.options(joinedload(BloodRequest.hospital))
        .filter(
            BloodRequest.status.in_(["Pending", "Approved", "Accepted"]),
            BloodRequest.blood_group.in_(compatible_recipient_groups),
        )
        .order_by(BloodRequest.emergency.desc(), BloodRequest.created_at.desc())
        .limit(20)
        .all()
    )

    total_donations = Donation.query.filter_by(donor_id=donor.id, status="Completed").count()
    unread_notifications = Notification.query.filter(
        (Notification.user_id == current_user.id) | (Notification.donor_id == donor.id),
        Notification.is_read.is_(False),
    ).count()

    upcoming_appointments = (
        Appointment.query.options(joinedload(Appointment.hospital))
        .filter(
            Appointment.donor_id == donor.id,
            Appointment.appointment_date >= date.today(),
            Appointment.status.in_(["Scheduled", "Confirmed"]),
        )
        .order_by(Appointment.appointment_date.asc())
        .all()
    )

    elig = check_donor_eligibility(donor)

    return render_template(
        "donor/dashboard.html",
        donor=donor,
        requests=requests_list,
        total_donations=total_donations,
        unread_notifications=unread_notifications,
        upcoming_appointments=upcoming_appointments,
        days_remaining=elig["days_remaining"],
        next_eligible_date=elig["next_eligible_date"],
        eligible_to_donate=elig["eligible"],
        eligibility_reasons=elig["reasons"],
    )


@donor_bp.route("/toggle-availability", methods=["POST"])
@login_required
@role_required("donor")
def toggle_availability():
    donor = Donor.query.filter_by(user_id=current_user.id).first_or_404()
    donor.available = not donor.available
    db.session.commit()
    state_label = "Available" if donor.available else "Unavailable"
    flash(f"Your availability status is now: {state_label}.", "info")
    return redirect(request.referrer or url_for("donor.dashboard"))


@donor_bp.route("/accept-request/<int:request_id>", methods=["GET", "POST"])
@login_required
@role_required("donor")
def accept_request(request_id):
    donor = Donor.query.filter_by(user_id=current_user.id).first()
    if donor is None:
        flash("Please complete your donor profile first.", "warning")
        return redirect(url_for("donor.profile"))

    request_obj = BloodRequest.query.get_or_404(request_id)

    # Validate medical blood compatibility
    compatible_donors = get_compatible_donor_groups(request_obj.blood_group)
    if donor.blood_group not in compatible_donors:
        flash(
            f"Your blood group ({donor.blood_group}) is not medically compatible with {request_obj.blood_group}.",
            "danger",
        )
        return redirect(url_for("donor.dashboard"))

    elig = check_donor_eligibility(donor)
    if not elig["eligible"]:
        flash(" ".join(elig["reasons"]), "warning")
        return redirect(url_for("donor.dashboard"))

    existing = RequestResponse.query.filter_by(donor_id=donor.id, request_id=request_id).first()
    if existing and existing.response == "Accepted":
        flash("You have already accepted this blood request.", "warning")
        return redirect(url_for("donor.dashboard"))

    active = (
        RequestResponse.query.join(BloodRequest)
        .filter(
            RequestResponse.donor_id == donor.id,
            RequestResponse.response == "Accepted",
            BloodRequest.status.notin_(["Completed", "Expired", "Rejected"]),
        )
        .first()
    )
    if active:
        flash("Please complete your current accepted donation before accepting another.", "warning")
        return redirect(url_for("donor.dashboard"))

    if existing:
        existing.response = "Accepted"
        existing.response_time = datetime.utcnow()
    else:
        db.session.add(
            RequestResponse(
                donor_id=donor.id,
                request_id=request_obj.id,
                response="Accepted",
                response_time=datetime.utcnow(),
            )
        )

    if request_obj.status == "Pending":
        request_obj.status = "Accepted"

    # Notify hospital or patient requester
    target_user_id = None
    if request_obj.hospital:
        target_user_id = request_obj.hospital.user_id
    elif request_obj.requester_user_id:
        target_user_id = request_obj.requester_user_id

    if target_user_id:
        create_notification(
            user_id=target_user_id,
            title="Donor Accepted Request",
            message=f"Donor {current_user.name} ({donor.blood_group}) accepted blood request {request_obj.request_uid or request_obj.id}.",
            notification_type="accepted_request",
            request_id=request_obj.id,
            link=url_for("hospital.view_responses", request_id=request_obj.id) if request_obj.hospital else None,
        )

    db.session.commit()
    return render_template("donor/request_accepted.html", request=request_obj, hospital=request_obj.hospital)


@donor_bp.route("/notifications")
@login_required
@role_required("donor")
def notifications():
    return redirect(url_for("main.notifications"))


@donor_bp.route("/history")
@login_required
@role_required("donor")
def history():
    donor = Donor.query.filter_by(user_id=current_user.id).first()
    if donor is None:
        flash("Please complete your donor profile first.", "warning")
        return redirect(url_for("donor.profile"))

    donations = (
        Donation.query.options(joinedload(Donation.hospital), joinedload(Donation.request))
        .filter_by(donor_id=donor.id)
        .order_by(Donation.donation_date.desc())
        .all()
    )
    return render_template("donor/donation_history.html", donations=donations, donor=donor)
