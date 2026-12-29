from datetime import date, datetime, timedelta

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import func
from sqlalchemy.orm import joinedload

from database import db
from models import (
    Appointment,
    BloodInventory,
    BloodRequest,
    Donation,
    Donor,
    InventoryTransaction,
    Hospital,
    Notification,
    RequestResponse,
)
from utils import (
    BLOOD_GROUPS,
    create_notification,
    generate_uid,
    get_city_coordinates,
    get_compatible_donor_groups,
    hospital_approved_required,
    log_audit,
    match_donors_for_request,
    role_required,
    save_uploaded_file,
)

hospital_bp = Blueprint("hospital", __name__, url_prefix="/hospital")


@hospital_bp.route("/profile", methods=["GET", "POST"])
@login_required
@role_required("hospital")
def profile():
    existing = Hospital.query.filter_by(user_id=current_user.id).first()
    if existing:
        if existing.approval_status == "Approved":
            return redirect(url_for("hospital.dashboard"))
        return render_template("hospital/profile_status.html", hospital=existing)

    if request.method == "POST":
        hospital_name = request.form.get("hospital_name", "").strip()
        license_number = request.form.get("license_number", "").strip()
        phone = request.form.get("phone", "").strip()
        email = request.form.get("email", "").strip()
        emergency_contact = request.form.get("emergency_contact", "").strip()
        city = request.form.get("city", "").strip()
        address = request.form.get("address", "").strip()

        if not all([hospital_name, license_number, phone, city, address]):
            flash("Please fill in all required fields.", "danger")
            return render_template("hospital/profile.html")

        if Hospital.query.filter_by(license_number=license_number).first():
            flash("This license number is already registered.", "danger")
            return render_template("hospital/profile.html")

        lat, lon = get_city_coordinates(city)
        hospital = Hospital(
            user_id=current_user.id,
            hospital_name=hospital_name,
            license_number=license_number,
            phone=phone,
            email=email or current_user.email,
            emergency_contact=emergency_contact or phone,
            city=city,
            latitude=lat,
            longitude=lon,
            address=address,
            approval_status="Pending",
        )
        db.session.add(hospital)
        db.session.flush()
        hospital.hospital_uid = f"HSP-{hospital.id:06d}"
        db.session.commit()

        flash("Hospital profile submitted successfully. Waiting for administrator approval.", "success")
        return redirect(url_for("hospital.profile"))

    return render_template("hospital/profile.html")


@hospital_bp.route("/edit-profile", methods=["GET", "POST"])
@login_required
@role_required("hospital")
def edit_profile():
    hospital = Hospital.query.filter_by(user_id=current_user.id).first()
    if hospital is None:
        return redirect(url_for("hospital.profile"))

    if request.method == "POST":
        hospital.hospital_name = request.form.get("hospital_name", "").strip()
        hospital.license_number = request.form.get("license_number", "").strip()
        hospital.phone = request.form.get("phone", "").strip()
        hospital.email = request.form.get("email", "").strip() or None
        hospital.website = request.form.get("website", "").strip() or None
        hospital.emergency_contact = request.form.get("emergency_contact", "").strip() or None
        hospital.city = request.form.get("city", "").strip()
        hospital.address = request.form.get("address", "").strip()
        hospital.is_donation_center = request.form.get("is_donation_center") == "on"

        lat_str = request.form.get("latitude", "").strip()
        lon_str = request.form.get("longitude", "").strip()
        if lat_str and lon_str:
            try:
                hospital.latitude = float(lat_str)
                hospital.longitude = float(lon_str)
            except ValueError:
                pass
        else:
            lat, lon = get_city_coordinates(hospital.city)
            if lat is not None:
                hospital.latitude, hospital.longitude = lat, lon

        db.session.commit()
        flash("Hospital profile updated successfully.", "success")
        return redirect(url_for("hospital.dashboard"))

    return render_template("hospital/edit_profile.html", hospital=hospital)


@hospital_bp.route("/upload-document", methods=["GET", "POST"])
@login_required
@role_required("hospital")
def upload_document():
    hospital = Hospital.query.filter_by(user_id=current_user.id).first()
    if not hospital:
        flash("Please complete your hospital profile first.", "warning")
        return redirect(url_for("hospital.profile"))

    if request.method == "POST":
        file = request.files.get("document")
        saved = save_uploaded_file(
            file,
            current_app.config["UPLOAD_FOLDER"],
            current_app.config["ALLOWED_DOC_EXTENSIONS"],
            prefix=f"hosp_{hospital.id}_",
        )
        if not saved:
            flash("Invalid file. Allowed formats: PDF, PNG, JPG, JPEG (max 5MB).", "danger")
            return redirect(request.url)

        hospital.document = saved
        db.session.commit()
        flash("Verification document uploaded successfully.", "success")
        return redirect(url_for("hospital.dashboard") if hospital.approval_status == "Approved" else url_for("hospital.profile"))

    return render_template("hospital/upload_document.html", hospital=hospital)


@hospital_bp.route("/dashboard")
@login_required
@hospital_approved_required
def dashboard():
    hospital = Hospital.query.filter_by(user_id=current_user.id).first()

    requests_list = (
        BloodRequest.query.filter(BloodRequest.hospital_id == hospital.id)
        .order_by(BloodRequest.created_at.desc())
        .all()
    )

    today = date.today()
    updated_expired = False
    for req in requests_list:
        if req.required_before and req.required_before < today and req.status not in ("Completed", "Expired", "Rejected"):
            req.status = "Expired"
            updated_expired = True
    if updated_expired:
        db.session.commit()

    active_requests = sum(1 for r in requests_list if r.status not in ("Completed", "Expired", "Rejected"))
    completed_donations = Donation.query.filter_by(hospital_id=hospital.id).count()
    accepted_donors = (
        RequestResponse.query.join(BloodRequest)
        .filter(BloodRequest.hospital_id == hospital.id, RequestResponse.response == "Accepted")
        .count()
    )
    unread_notifications = Notification.query.outerjoin(BloodRequest).filter(
        (Notification.user_id == current_user.id) | (BloodRequest.hospital_id == hospital.id),
        Notification.is_read.is_(False),
    ).count()

    inventory_units = (
        db.session.query(func.coalesce(func.sum(BloodInventory.units_available), 0))
        .filter(BloodInventory.hospital_id == hospital.id, BloodInventory.status.in_(["Available", "Low"]))
        .scalar()
    ) or 0

    upcoming_appointments = (
        Appointment.query.options(joinedload(Appointment.donor).joinedload(Donor.user))
        .filter(
            Appointment.hospital_id == hospital.id,
            Appointment.appointment_date >= today,
            Appointment.status.in_(["Scheduled", "Confirmed"]),
        )
        .order_by(Appointment.appointment_date.asc())
        .limit(5)
        .all()
    )

    return render_template(
        "hospital/dashboard.html",
        hospital=hospital,
        requests=requests_list,
        active_requests=active_requests,
        completed_donations=completed_donations,
        accepted_donors=accepted_donors,
        notifications=unread_notifications,
        inventory_units=inventory_units,
        upcoming_appointments=upcoming_appointments,
    )


@hospital_bp.route("/create-request", methods=["GET", "POST"])
@login_required
@hospital_approved_required
def create_request():
    hospital = Hospital.query.filter_by(user_id=current_user.id).first()

    if request.method == "POST":
        blood_group = request.form.get("blood_group", "").strip()
        units_required = request.form.get("units_required", type=int)
        city = request.form.get("city", "").strip()
        urgency = request.form.get("urgency", "Normal").strip()
        required_before_str = request.form.get("required_before", "").strip()
        patient_name = request.form.get("patient_name", "").strip()
        medical_reason = request.form.get("medical_reason", "").strip()
        emergency = request.form.get("emergency") == "on" or urgency == "Emergency"

        if not all([blood_group, units_required, city, urgency, required_before_str]):
            flash("Please fill in all required fields.", "danger")
            return redirect(url_for("hospital.create_request"))

        if blood_group not in BLOOD_GROUPS or units_required < 1 or units_required > 50:
            flash("Invalid blood group or units required (1–50).", "danger")
            return redirect(url_for("hospital.create_request"))

        try:
            required_before = datetime.strptime(required_before_str, "%Y-%m-%d").date()
            if required_before < date.today():
                flash("Required-before date cannot be in the past.", "danger")
                return redirect(url_for("hospital.create_request"))
        except ValueError:
            flash("Invalid date format.", "danger")
            return redirect(url_for("hospital.create_request"))

        # Prevent duplicate active requests from the same hospital within 1 hour
        one_hour_ago = datetime.utcnow() - timedelta(hours=1)
        duplicate = BloodRequest.query.filter(
            BloodRequest.hospital_id == hospital.id,
            BloodRequest.blood_group == blood_group,
            BloodRequest.city.ilike(city),
            BloodRequest.status.in_(["Pending", "Approved", "Accepted"]),
            BloodRequest.created_at >= one_hour_ago,
        ).first()
        if duplicate:
            flash(
                f"A similar active request ({duplicate.request_uid}) was already submitted within the last hour.",
                "warning",
            )
            return redirect(url_for("hospital.dashboard"))

        req_obj = BloodRequest(
            hospital_id=hospital.id,
            requester_user_id=current_user.id,
            patient_name=patient_name or None,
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

        # Smart Donor Matching
        compatible_groups = get_compatible_donor_groups(blood_group)
        candidates = (
            Donor.query.options(joinedload(Donor.user))
            .filter(Donor.available.is_(True), Donor.blood_group.in_(compatible_groups))
            .all()
        )
        ranked_matches = match_donors_for_request(req_obj, candidates)[:20]

        for match in ranked_matches:
            donor = match["donor"]
            create_notification(
                user_id=donor.user_id,
                donor_id=donor.id,
                request_id=req_obj.id,
                title="🚨 Emergency Blood Request" if emergency else "Blood Request Match",
                message=(
                    f"{'🚨 EMERGENCY: ' if emergency else ''}"
                    f"{blood_group} blood needed by {hospital.hospital_name} in {city} "
                    f"({units_required} unit(s)). Match score: {match['score']}%."
                ),
                notification_type="emergency_request" if emergency else "blood_request",
                link=url_for("donor.dashboard"),
            )

        log_audit("BLOOD_REQUEST_CREATED", "BloodRequest", req_obj.id, f"{req_obj.request_uid} ({blood_group})")
        db.session.commit()

        flash(
            f"Blood request {req_obj.request_uid} created! {len(ranked_matches)} compatible eligible donor(s) notified.",
            "success",
        )
        return redirect(url_for("hospital.request_matches", request_id=req_obj.id))

    return render_template("hospital/create_request.html", blood_groups=BLOOD_GROUPS, today=date.today().isoformat())


@hospital_bp.route("/request/<int:request_id>/matches")
@login_required
@hospital_approved_required
def request_matches(request_id):
    hospital = Hospital.query.filter_by(user_id=current_user.id).first()
    req_obj = BloodRequest.query.get_or_404(request_id)
    if req_obj.hospital_id != hospital.id:
        flash("Unauthorized access.", "danger")
        return redirect(url_for("hospital.dashboard"))

    compatible_groups = get_compatible_donor_groups(req_obj.blood_group)
    candidates = (
        Donor.query.options(joinedload(Donor.user))
        .filter(Donor.available.is_(True), Donor.blood_group.in_(compatible_groups))
        .all()
    )
    ranked_matches = match_donors_for_request(req_obj, candidates)
    already_sent_ids = {
        r.donor_id for r in RequestResponse.query.filter_by(request_id=req_obj.id).all()
    }

    return render_template(
        "hospital/request_matches.html",
        blood_request=req_obj,
        matches=ranked_matches,
        already_sent_ids=already_sent_ids,
        compatible_groups=compatible_groups,
    )


@hospital_bp.route("/send-donor-request/<int:donor_id>", methods=["GET", "POST"])
@login_required
@hospital_approved_required
def send_donor_request(donor_id):
    hospital = Hospital.query.filter_by(user_id=current_user.id).first()
    donor = Donor.query.get_or_404(donor_id)

    req_id = request.form.get("request_id", type=int) or request.args.get("request_id", type=int)
    if req_id:
        blood_request = BloodRequest.query.filter_by(id=req_id, hospital_id=hospital.id).first()
    else:
        blood_request = (
            BloodRequest.query.filter(
                BloodRequest.hospital_id == hospital.id,
                BloodRequest.status.in_(["Pending", "Approved", "Accepted"]),
            )
            .order_by(BloodRequest.created_at.desc())
            .first()
        )

    if blood_request is None:
        flash("Please create an active blood request before contacting a donor.", "warning")
        return redirect(url_for("hospital.create_request"))

    if donor.blood_group not in get_compatible_donor_groups(blood_request.blood_group):
        flash("This donor's blood group is not medically compatible with the request.", "warning")
        return redirect(request.referrer or url_for("main.find_blood"))

    existing = RequestResponse.query.filter_by(request_id=blood_request.id, donor_id=donor.id).first()
    if existing:
        flash("You have already contacted this donor for this request.", "info")
        return redirect(request.referrer or url_for("hospital.request_matches", request_id=blood_request.id))

    db.session.add(RequestResponse(request_id=blood_request.id, donor_id=donor.id, response="Pending"))
    create_notification(
        user_id=donor.user_id,
        donor_id=donor.id,
        request_id=blood_request.id,
        title="Direct Blood Donation Request",
        message=f"{hospital.hospital_name} in {blood_request.city} is requesting {blood_request.blood_group} blood ({blood_request.request_uid}).",
        notification_type="blood_request",
        link=url_for("donor.dashboard"),
    )
    db.session.commit()
    flash(f"Request sent to donor {donor.user.name}!", "success")
    return redirect(request.referrer or url_for("hospital.request_matches", request_id=blood_request.id))


@hospital_bp.route("/request/<int:request_id>/responses")
@login_required
@hospital_approved_required
def view_responses(request_id):
    hospital = Hospital.query.filter_by(user_id=current_user.id).first()
    req_obj = BloodRequest.query.get_or_404(request_id)
    if req_obj.hospital_id != hospital.id:
        flash("Unauthorized access.", "danger")
        return redirect(url_for("hospital.dashboard"))

    responses = (
        RequestResponse.query.options(joinedload(RequestResponse.donor).joinedload(Donor.user))
        .filter(RequestResponse.request_id == request_id)
        .all()
    )
    return render_template("hospital/view_responses.html", request=req_obj, responses=responses)


@hospital_bp.route("/complete-donation/<int:response_id>", methods=["GET", "POST"])
@login_required
@hospital_approved_required
def complete_donation(response_id):
    hospital = Hospital.query.filter_by(user_id=current_user.id).first()
    response = RequestResponse.query.get_or_404(response_id)
    request_obj = response.request
    donor = response.donor

    if request_obj.hospital_id != hospital.id:
        flash("Unauthorized access.", "danger")
        return redirect(url_for("hospital.dashboard"))

    if request.method == "GET":
        return render_template("hospital/confirm_completion.html", response=response)

    if request_obj.status == "Completed" or Donation.query.filter_by(request_id=request_obj.id, donor_id=donor.id).first():
        flash("This donation has already been recorded.", "warning")
        return redirect(url_for("hospital.view_responses", request_id=request_obj.id))

    donation = Donation(
        donor_id=donor.id,
        hospital_id=hospital.id,
        request_id=request_obj.id,
        donation_date=date.today(),
        units_donated=1,
        blood_group=donor.blood_group,
        status="Completed",
    )
    db.session.add(donation)

    request_obj.status = "Completed"
    response.response = "Completed"
    donor.last_donation_date = date.today()
    donor.donated_before = True
    donor.available = False

    # Cancel other accepted responses for this fulfilled request
    for r in RequestResponse.query.filter(
        RequestResponse.request_id == request_obj.id,
        RequestResponse.id != response.id,
        RequestResponse.response == "Accepted",
    ).all():
        r.response = "Cancelled"

    # Optionally record inventory batch if requested
    if request.form.get("add_to_inventory") == "on":
        batch = BloodInventory(
            hospital_id=hospital.id,
            blood_group=donor.blood_group,
            units_available=1,
            batch_number=generate_uid("BAT"),
            collected_date=date.today(),
            expiry_date=date.today() + timedelta(days=42),
            status="Low",
            notes=f"Collected from {donor.donor_uid or donor.id} for {request_obj.request_uid}",
        )
        db.session.add(batch)
        db.session.flush()
        db.session.add(
            InventoryTransaction(
                inventory_id=batch.id,
                hospital_id=hospital.id,
                blood_group=donor.blood_group,
                transaction_type="Collection",
                units=1,
                reference_id=request_obj.request_uid,
                performed_by=current_user.id,
            )
        )

    create_notification(
        user_id=donor.user_id,
        donor_id=donor.id,
        request_id=request_obj.id,
        title="Donation Completed",
        message=f"Your blood donation at {hospital.hospital_name} is complete. Thank you for saving a life!",
        notification_type="donation_completed",
        link=url_for("donor.history"),
    )
    log_audit("DONATION_COMPLETED", "Donation", request_obj.id, f"Donor {donor.id} at Hospital {hospital.id}")
    db.session.commit()

    flash("Donation marked as completed successfully!", "success")
    return redirect(url_for("hospital.view_responses", request_id=request_obj.id))


@hospital_bp.route("/history")
@login_required
@hospital_approved_required
def history():
    hospital = Hospital.query.filter_by(user_id=current_user.id).first()
    donations = (
        Donation.query.options(joinedload(Donation.donor).joinedload(Donor.user), joinedload(Donation.request))
        .filter_by(hospital_id=hospital.id)
        .order_by(Donation.donation_date.desc())
        .all()
    )
    return render_template("hospital/donation_history.html", donations=donations, hospital=hospital)
