from datetime import date, datetime, timedelta

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import func
from sqlalchemy.orm import joinedload

from database import db
from models import BloodInventory, BloodRequest, Donor, Hospital, User
from utils import (
    BLOOD_GROUPS,
    create_notification,
    generate_uid,
    get_compatible_donor_groups,
    log_audit,
    match_donors_for_request,
    rate_limit,
    role_required,
)

patient_bp = Blueprint("patient", __name__, url_prefix="/patient")


@patient_bp.route("/dashboard")
@login_required
@role_required("patient")
def dashboard():
    my_requests = (
        BloodRequest.query.options(joinedload(BloodRequest.hospital))
        .filter_by(requester_user_id=current_user.id)
        .order_by(BloodRequest.created_at.desc())
        .all()
    )

    total_requests = len(my_requests)
    pending_count = sum(1 for r in my_requests if r.status in ("Pending", "Approved", "Accepted"))
    completed_count = sum(1 for r in my_requests if r.status == "Completed")
    emergency_count = sum(1 for r in my_requests if r.emergency and r.status not in ("Completed", "Rejected", "Expired"))

    # Live stock summary by blood group
    stock_rows = (
        db.session.query(BloodInventory.blood_group, func.coalesce(func.sum(BloodInventory.units_available), 0))
        .filter(BloodInventory.status.in_(["Available", "Low"]), BloodInventory.expiry_date >= date.today())
        .group_by(BloodInventory.blood_group)
        .all()
    )
    stock_map = {bg: units for bg, units in stock_rows}

    return render_template(
        "patient/dashboard.html",
        requests=my_requests,
        total_requests=total_requests,
        pending_count=pending_count,
        completed_count=completed_count,
        emergency_count=emergency_count,
        stock_map=stock_map,
        blood_groups=BLOOD_GROUPS,
    )


@patient_bp.route("/create-request", methods=["GET", "POST"])
@login_required
@role_required("patient")
@rate_limit(max_calls=10, period_seconds=120)
def create_request():
    approved_hospitals = Hospital.query.filter_by(approval_status="Approved").order_by(Hospital.hospital_name.asc()).all()

    if request.method == "POST":
        patient_name = request.form.get("patient_name", "").strip()
        patient_age = request.form.get("patient_age", type=int)
        blood_group = request.form.get("blood_group", "").strip()
        units_required = request.form.get("units_required", type=int)
        hospital_id = request.form.get("hospital_id", type=int)
        hospital_name_override = request.form.get("hospital_name_override", "").strip()
        city = request.form.get("city", "").strip()
        contact_phone = request.form.get("contact_phone", "").strip()
        urgency = request.form.get("urgency", "Normal").strip()
        required_before_str = request.form.get("required_before", "").strip()
        medical_reason = request.form.get("medical_reason", "").strip()
        emergency = urgency == "Emergency" or request.form.get("emergency") == "on"

        if not all([patient_name, blood_group, units_required, city, contact_phone, urgency, required_before_str]):
            flash("Please fill in all required fields.", "danger")
            return redirect(url_for("patient.create_request"))

        if blood_group not in BLOOD_GROUPS or units_required < 1 or units_required > 20:
            flash("Invalid blood group or units required (1–20).", "danger")
            return redirect(url_for("patient.create_request"))

        try:
            required_before = datetime.strptime(required_before_str, "%Y-%m-%d").date()
            if required_before < date.today():
                flash("Required-before date cannot be in the past.", "danger")
                return redirect(url_for("patient.create_request"))
        except ValueError:
            flash("Invalid date format.", "danger")
            return redirect(url_for("patient.create_request"))

        # Prevent duplicate active requests
        one_hour_ago = datetime.utcnow() - timedelta(hours=1)
        duplicate = BloodRequest.query.filter(
            BloodRequest.requester_user_id == current_user.id,
            BloodRequest.blood_group == blood_group,
            BloodRequest.status.in_(["Pending", "Approved", "Accepted"]),
            BloodRequest.created_at >= one_hour_ago,
        ).first()
        if duplicate:
            flash(f"You already submitted a similar active request ({duplicate.request_uid}) recently.", "warning")
            return redirect(url_for("patient.dashboard"))

        req_obj = BloodRequest(
            requester_user_id=current_user.id,
            hospital_id=hospital_id or None,
            hospital_name_override=hospital_name_override or None,
            patient_name=patient_name,
            patient_age=patient_age,
            contact_phone=contact_phone,
            medical_reason=medical_reason or None,
            blood_group=blood_group,
            units_required=units_required,
            city=city,
            urgency=urgency,
            emergency=emergency,
            required_before=required_before,
            status="Pending",
        )
        db.session.add(req_obj)
        db.session.flush()
        req_obj.request_uid = generate_uid("REQ", req_obj.id)

        # Notify Admins
        admins = User.query.filter_by(role="admin").all()
        for admin in admins:
            create_notification(
                user_id=admin.id,
                request_id=req_obj.id,
                title="🚨 Emergency Patient Request" if emergency else "New Patient Blood Request",
                message=f"Patient request {req_obj.request_uid} for {units_required} unit(s) of {blood_group} in {city} ({urgency}).",
                notification_type="emergency_request" if emergency else "blood_request",
                link=url_for("admin.view_request", request_id=req_obj.id),
            )

        # Notify Selected Hospital
        if hospital_id:
            hosp = Hospital.query.get(hospital_id)
            if hosp:
                create_notification(
                    user_id=hosp.user_id,
                    request_id=req_obj.id,
                    title="New Blood Request Assigned",
                    message=f"Patient {patient_name} requested {units_required} unit(s) of {blood_group} ({req_obj.request_uid}).",
                    notification_type="blood_request",
                    link=url_for("hospital.view_responses", request_id=req_obj.id),
                )

        # Notify top matching donors if Emergency
        if emergency:
            compatible_groups = get_compatible_donor_groups(blood_group)
            candidates = (
                Donor.query.options(joinedload(Donor.user))
                .filter(Donor.available.is_(True), Donor.blood_group.in_(compatible_groups))
                .all()
            )
            for match in match_donors_for_request(req_obj, candidates)[:15]:
                donor = match["donor"]
                create_notification(
                    user_id=donor.user_id,
                    donor_id=donor.id,
                    request_id=req_obj.id,
                    title="🚨 Emergency Blood Needed",
                    message=f"🚨 EMERGENCY: {blood_group} blood needed in {city} ({req_obj.request_uid}).",
                    notification_type="emergency_request",
                    link=url_for("donor.dashboard"),
                )

        log_audit("PATIENT_REQUEST_CREATED", "BloodRequest", req_obj.id, req_obj.request_uid)
        db.session.commit()

        flash(f"Blood request {req_obj.request_uid} submitted successfully!", "success")
        return redirect(url_for("patient.view_request", request_id=req_obj.id))

    return render_template(
        "patient/create_request.html",
        hospitals=approved_hospitals,
        blood_groups=BLOOD_GROUPS,
        today=date.today().isoformat(),
    )


@patient_bp.route("/request/<int:request_id>")
@login_required
@role_required("patient")
def view_request(request_id):
    req_obj = BloodRequest.query.get_or_404(request_id)
    if req_obj.requester_user_id != current_user.id:
        flash("Unauthorized access.", "danger")
        return redirect(url_for("patient.dashboard"))

    compatible_groups = get_compatible_donor_groups(req_obj.blood_group)
    candidates = (
        Donor.query.options(joinedload(Donor.user))
        .filter(Donor.available.is_(True), Donor.blood_group.in_(compatible_groups))
        .all()
    )
    matches = match_donors_for_request(req_obj, candidates)[:10]

    return render_template("patient/view_request.html", blood_request=req_obj, matches=matches)


@patient_bp.route("/request/<int:request_id>/cancel", methods=["POST"])
@login_required
@role_required("patient")
def cancel_request(request_id):
    req_obj = BloodRequest.query.get_or_404(request_id)
    if req_obj.requester_user_id != current_user.id:
        flash("Unauthorized access.", "danger")
        return redirect(url_for("patient.dashboard"))
    if req_obj.status in ("Completed", "Rejected"):
        flash("Cannot cancel a completed or rejected request.", "warning")
        return redirect(url_for("patient.dashboard"))

    req_obj.status = "Rejected"
    req_obj.admin_notes = "Cancelled by requester."
    db.session.commit()
    flash(f"Request {req_obj.request_uid} has been cancelled.", "info")
    return redirect(url_for("patient.dashboard"))
