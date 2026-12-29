from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import func
from sqlalchemy.orm import joinedload, selectinload

from database import db
from models import (
    BloodInventory,
    BloodRequest,
    Donation,
    Donor,
    Hospital,
    Notification,
    SupportTicket,
)
from utils import (
    BLOOD_GROUPS,
    check_donor_eligibility,
    get_city_coordinates,
    get_compatible_donor_groups,
    haversine_km,
)

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def home():
    total_donors = Donor.query.count()
    approved_hospitals = Hospital.query.filter_by(approval_status="Approved").count()
    completed_donations = Donation.query.filter_by(status="Completed").count()
    active_requests_count = BloodRequest.query.filter(
        BloodRequest.status.notin_(["Completed", "Expired", "Rejected"])
    ).count()

    emergency_requests = (
        BloodRequest.query.options(joinedload(BloodRequest.hospital))
        .filter(
            BloodRequest.emergency.is_(True),
            BloodRequest.status.notin_(["Completed", "Expired", "Rejected"]),
        )
        .order_by(BloodRequest.created_at.desc())
        .limit(4)
        .all()
    )

    available_units = (
        db.session.query(func.coalesce(func.sum(BloodInventory.units_available), 0))
        .filter(BloodInventory.status.in_(["Available", "Low"]))
        .scalar()
    ) or 0

    return render_template(
        "index.html",
        total_donors=total_donors,
        approved_hospitals=approved_hospitals,
        completed_donations=completed_donations,
        active_requests_count=active_requests_count,
        emergency_requests=emergency_requests,
        available_units=available_units,
    )


@main_bp.route("/about")
def about():
    return render_template("about.html")


@main_bp.route("/emergency-requests")
def emergency_requests():
    blood_group = request.args.get("blood_group", "").strip()
    city = request.args.get("city", "").strip()
    page = request.args.get("page", 1, type=int)

    query = BloodRequest.query.options(joinedload(BloodRequest.hospital)).filter(
        BloodRequest.status.notin_(["Completed", "Expired", "Rejected"])
    )
    if blood_group:
        query = query.filter(BloodRequest.blood_group == blood_group)
    if city:
        query = query.filter(BloodRequest.city.ilike(f"%{city}%"))

    requests_page = query.order_by(
        BloodRequest.emergency.desc(),
        BloodRequest.created_at.desc(),
    ).paginate(page=page, per_page=9, error_out=False)

    return render_template(
        "emergency_requests.html",
        requests_page=requests_page,
        blood_groups=BLOOD_GROUPS,
        blood_group=blood_group,
        city=city,
    )


@main_bp.route("/find-blood")
def find_blood():
    blood_group = request.args.get("blood_group", "").strip()
    city = request.args.get("city", "").strip()
    include_compatible = request.args.get("compatible", "1") == "1"

    donors_ranked = []

    if blood_group and city:
        search_lat, search_lon = get_city_coordinates(city)
        target_groups = (
            get_compatible_donor_groups(blood_group) if include_compatible else [blood_group]
        )

        matching_donors = (
            Donor.query.options(joinedload(Donor.user))
            .filter(
                Donor.available.is_(True),
                Donor.blood_group.in_(target_groups),
                Donor.city.ilike(f"%{city}%"),
            )
            .all()
        )

        for donor in matching_donors:
            elig = check_donor_eligibility(donor)
            dist = haversine_km(search_lat, search_lon, donor.latitude, donor.longitude)
            donors_ranked.append({
                "donor": donor,
                "distance": dist,
                "is_exact": donor.blood_group == blood_group,
                "eligible": elig["eligible"],
                "eligibility_reasons": elig["reasons"],
            })

        donors_ranked.sort(
            key=lambda x: (
                not x["eligible"],
                not x["is_exact"],
                x["distance"] is None,
                x["distance"] if x["distance"] is not None else float("inf"),
            )
        )

    return render_template(
        "find_blood.html",
        donors=donors_ranked,
        blood_groups=BLOOD_GROUPS,
        include_compatible=include_compatible,
    )


@main_bp.route("/leaderboard")
def leaderboard():
    donors = (
        db.session.query(Donor, func.count(Donation.id).label("donation_count"))
        .options(selectinload(Donor.user))
        .outerjoin(Donation, Donor.id == Donation.donor_id)
        .group_by(Donor.id)
        .order_by(func.count(Donation.id).desc())
        .limit(15)
        .all()
    )
    return render_template("leaderboard.html", donors=donors)


@main_bp.route("/faq")
def faq():
    return render_template("faq.html")


@main_bp.route("/contact", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        subject = request.form.get("subject", "").strip()
        message = request.form.get("message", "").strip()

        if not all([name, email, subject, message]):
            flash("Please fill out all fields in the support form.", "danger")
            return redirect(url_for("main.contact"))

        ticket = SupportTicket(
            user_id=current_user.id if current_user.is_authenticated else None,
            name=name,
            email=email,
            subject=subject,
            message=message,
        )
        db.session.add(ticket)
        db.session.commit()
        flash("Your message has been submitted! Our support team will respond shortly.", "success")
        return redirect(url_for("main.contact"))

    return render_template("contact.html")


@main_bp.route("/privacy")
def privacy():
    return render_template("privacy.html")


@main_bp.route("/terms")
def terms():
    return render_template("terms.html")


@main_bp.route("/notifications")
@login_required
def notifications():
    page = request.args.get("page", 1, type=int)

    if current_user.role == "donor" and current_user.donor:
        query = Notification.query.filter(
            (Notification.user_id == current_user.id)
            | (Notification.donor_id == current_user.donor.id)
        )
    elif current_user.role == "hospital" and current_user.hospital:
        query = Notification.query.outerjoin(BloodRequest).filter(
            (Notification.user_id == current_user.id)
            | (BloodRequest.hospital_id == current_user.hospital.id)
        )
    else:
        query = Notification.query.filter(Notification.user_id == current_user.id)

    notes_page = query.order_by(Notification.created_at.desc()).paginate(
        page=page, per_page=15, error_out=False
    )

    # Mark current page notifications as read
    for note in notes_page.items:
        note.is_read = True
    db.session.commit()

    return render_template("notifications.html", notifications=notes_page)


@main_bp.route("/notifications/mark-all-read", methods=["POST"])
@login_required
def mark_all_notifications_read():
    if current_user.role == "donor" and current_user.donor:
        notes = Notification.query.filter(
            (Notification.user_id == current_user.id)
            | (Notification.donor_id == current_user.donor.id),
            Notification.is_read.is_(False),
        ).all()
    else:
        notes = Notification.query.filter_by(user_id=current_user.id, is_read=False).all()

    for n in notes:
        n.is_read = True
    db.session.commit()
    flash("All notifications marked as read.", "success")
    return redirect(request.referrer or url_for("main.notifications"))
