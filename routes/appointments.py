from datetime import date, datetime

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy.orm import joinedload

from database import db
from models import Appointment, Donation, Donor, Hospital
from utils import check_donor_eligibility, create_notification, generate_uid, log_audit, role_required

appointments_bp = Blueprint("appointments", __name__, url_prefix="/appointments")

TIME_SLOTS = [
    "09:00 AM - 10:00 AM",
    "10:00 AM - 11:00 AM",
    "11:00 AM - 12:00 PM",
    "02:00 PM - 03:00 PM",
    "03:00 PM - 04:00 PM",
    "04:00 PM - 05:00 PM",
]


@appointments_bp.route("/")
@login_required
@role_required("donor", "hospital", "admin")
def index():
    page = request.args.get("page", 1, type=int)
    q = Appointment.query.options(
        joinedload(Appointment.donor).joinedload(Donor.user),
        joinedload(Appointment.hospital),
    )

    if current_user.role == "donor":
        donor = Donor.query.filter_by(user_id=current_user.id).first()
        if not donor:
            flash("Please complete your donor profile first.", "warning")
            return redirect(url_for("donor.profile"))
        q = q.filter(Appointment.donor_id == donor.id)
    elif current_user.role == "hospital":
        hospital = Hospital.query.filter_by(user_id=current_user.id, approval_status="Approved").first()
        if not hospital:
            flash("Approved hospital account required.", "warning")
            return redirect(url_for("hospital.profile"))
        q = q.filter(Appointment.hospital_id == hospital.id)

    appointments_page = q.order_by(Appointment.appointment_date.desc(), Appointment.created_at.desc()).paginate(
        page=page, per_page=10, error_out=False
    )

    centers = Hospital.query.filter_by(approval_status="Approved", is_donation_center=True).order_by(Hospital.hospital_name.asc()).all()
    return render_template(
        "appointments/index.html",
        appointments=appointments_page,
        centers=centers,
        time_slots=TIME_SLOTS,
        today=date.today().isoformat(),
    )


@appointments_bp.route("/book", methods=["POST"])
@login_required
@role_required("donor")
def book():
    donor = Donor.query.filter_by(user_id=current_user.id).first()
    if not donor:
        flash("Please complete your donor profile first.", "warning")
        return redirect(url_for("donor.profile"))

    elig = check_donor_eligibility(donor)
    if not elig["eligible"]:
        flash("You are currently not eligible to book a donation: " + " ".join(elig["reasons"]), "warning")
        return redirect(url_for("appointments.index"))

    hospital_id = request.form.get("hospital_id", type=int)
    apt_date_str = request.form.get("appointment_date", "").strip()
    time_slot = request.form.get("time_slot", "").strip()
    notes = request.form.get("notes", "").strip()

    if not all([hospital_id, apt_date_str, time_slot]) or time_slot not in TIME_SLOTS:
        flash("Please select a valid donation center, date, and time slot.", "danger")
        return redirect(url_for("appointments.index"))

    hospital = Hospital.query.filter_by(id=hospital_id, approval_status="Approved").first()
    if not hospital:
        flash("Selected donation center is not available.", "danger")
        return redirect(url_for("appointments.index"))

    try:
        apt_date = datetime.strptime(apt_date_str, "%Y-%m-%d").date()
        if apt_date < date.today():
            flash("Appointment date cannot be in the past.", "danger")
            return redirect(url_for("appointments.index"))
    except ValueError:
        flash("Invalid date format.", "danger")
        return redirect(url_for("appointments.index"))

    # Prevent double booking: same hospital, date, and slot
    slot_taken = Appointment.query.filter(
        Appointment.hospital_id == hospital.id,
        Appointment.appointment_date == apt_date,
        Appointment.time_slot == time_slot,
        Appointment.status.in_(["Scheduled", "Confirmed"]),
    ).first()
    if slot_taken:
        flash("This time slot is already booked at the selected center. Please choose another slot.", "warning")
        return redirect(url_for("appointments.index"))

    # Prevent donor double booking on the same day
    donor_booked = Appointment.query.filter(
        Appointment.donor_id == donor.id,
        Appointment.appointment_date == apt_date,
        Appointment.status.in_(["Scheduled", "Confirmed"]),
    ).first()
    if donor_booked:
        flash("You already have an active appointment scheduled on this date.", "warning")
        return redirect(url_for("appointments.index"))

    apt = Appointment(
        appointment_uid=generate_uid("APT"),
        donor_id=donor.id,
        hospital_id=hospital.id,
        appointment_date=apt_date,
        time_slot=time_slot,
        status="Scheduled",
        notes=notes or None,
    )
    db.session.add(apt)

    create_notification(
        user_id=hospital.user_id,
        title="New Donation Appointment",
        message=f"Donor {current_user.name} ({donor.blood_group}) booked an appointment on {apt_date.strftime('%d %b %Y')} ({time_slot}).",
        notification_type="appointment",
        link=url_for("appointments.index"),
    )
    create_notification(
        user_id=current_user.id,
        donor_id=donor.id,
        title="Appointment Scheduled",
        message=f"Your donation appointment {apt.appointment_uid} at {hospital.hospital_name} is scheduled for {apt_date.strftime('%d %b %Y')} ({time_slot}).",
        notification_type="appointment",
        link=url_for("appointments.index"),
    )
    db.session.commit()

    flash(f"Appointment {apt.appointment_uid} booked successfully!", "success")
    return redirect(url_for("appointments.index"))


@appointments_bp.route("/<int:apt_id>/reschedule", methods=["POST"])
@login_required
@role_required("donor", "hospital", "admin")
def reschedule(apt_id):
    apt = Appointment.query.get_or_404(apt_id)
    if current_user.role == "donor" and apt.donor.user_id != current_user.id:
        flash("Unauthorized access.", "danger")
        return redirect(url_for("appointments.index"))

    new_date_str = request.form.get("appointment_date", "").strip()
    new_slot = request.form.get("time_slot", "").strip()

    try:
        new_date = datetime.strptime(new_date_str, "%Y-%m-%d").date()
        if new_date < date.today() or new_slot not in TIME_SLOTS:
            raise ValueError("Invalid date or slot")
    except ValueError:
        flash("Please provide a valid future date and time slot.", "danger")
        return redirect(url_for("appointments.index"))

    conflict = Appointment.query.filter(
        Appointment.id != apt.id,
        Appointment.hospital_id == apt.hospital_id,
        Appointment.appointment_date == new_date,
        Appointment.time_slot == new_slot,
        Appointment.status.in_(["Scheduled", "Confirmed"]),
    ).first()
    if conflict:
        flash("Selected slot is already taken.", "warning")
        return redirect(url_for("appointments.index"))

    apt.appointment_date = new_date
    apt.time_slot = new_slot
    apt.status = "Scheduled"

    create_notification(
        user_id=apt.donor.user_id,
        donor_id=apt.donor_id,
        title="Appointment Rescheduled",
        message=f"Appointment {apt.appointment_uid} moved to {new_date.strftime('%d %b %Y')} ({new_slot}).",
        notification_type="appointment",
        link=url_for("appointments.index"),
    )
    db.session.commit()
    flash("Appointment rescheduled successfully.", "success")
    return redirect(url_for("appointments.index"))


@appointments_bp.route("/<int:apt_id>/status", methods=["POST"])
@login_required
@role_required("donor", "hospital", "admin")
def update_status(apt_id):
    apt = Appointment.query.get_or_404(apt_id)
    new_status = request.form.get("status", "").strip()

    if current_user.role == "donor":
        if apt.donor.user_id != current_user.id or new_status != "Cancelled":
            flash("Donors can only cancel their own appointments.", "danger")
            return redirect(url_for("appointments.index"))

    if current_user.role == "hospital":
        hospital = Hospital.query.filter_by(user_id=current_user.id).first()
        if not hospital or apt.hospital_id != hospital.id:
            flash("Unauthorized access.", "danger")
            return redirect(url_for("appointments.index"))

    if new_status not in {"Confirmed", "Completed", "Cancelled"}:
        flash("Invalid status.", "danger")
        return redirect(url_for("appointments.index"))

    apt.status = new_status

    if new_status == "Completed":
        existing_donation = Donation.query.filter_by(appointment_id=apt.id).first()
        if not existing_donation:
            db.session.add(
                Donation(
                    donor_id=apt.donor_id,
                    hospital_id=apt.hospital_id,
                    appointment_id=apt.id,
                    donation_date=date.today(),
                    units_donated=1,
                    blood_group=apt.donor.blood_group,
                    status="Completed",
                    notes=f"Completed via appointment {apt.appointment_uid}",
                )
            )
            apt.donor.last_donation_date = date.today()
            apt.donor.donated_before = True
            apt.donor.available = False

    create_notification(
        user_id=apt.donor.user_id,
        donor_id=apt.donor_id,
        title=f"Appointment {new_status}",
        message=f"Your appointment {apt.appointment_uid} at {apt.hospital.hospital_name} is now {new_status}.",
        notification_type="appointment",
        link=url_for("appointments.index"),
    )
    log_audit("APPOINTMENT_STATUS_UPDATED", "Appointment", apt.id, f"{apt.appointment_uid} -> {new_status}")
    db.session.commit()

    flash(f"Appointment {apt.appointment_uid} marked as {new_status}.", "success")
    return redirect(url_for("appointments.index"))
