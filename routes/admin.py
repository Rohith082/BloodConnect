import io
from datetime import date, datetime

from flask import (
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    send_from_directory,
    url_for,
)
from flask_login import current_user, login_required
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import extract, func, or_
from sqlalchemy.orm import aliased, joinedload

from database import db
from models import (
    AuditLog,
    BloodInventory,
    BloodRequest,
    Donation,
    Donor,
    Hospital,
    Notification,
    RequestResponse,
    SupportTicket,
    User,
)
from utils import BLOOD_GROUPS, create_notification, log_audit, role_required

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/dashboard")
@login_required
@role_required("admin")
def dashboard():
    total_donors = Donor.query.count()
    total_hospitals = Hospital.query.count()
    pending_hospitals = Hospital.query.filter_by(approval_status="Pending").count()
    total_requests = BloodRequest.query.count()
    pending_requests_count = BloodRequest.query.filter_by(status="Pending").count()
    completed_donations = Donation.query.filter_by(status="Completed").count()
    emergency_requests_count = BloodRequest.query.filter(
        BloodRequest.emergency.is_(True),
        BloodRequest.status.notin_(["Completed", "Expired", "Rejected"]),
    ).count()

    available_units = (
        db.session.query(func.coalesce(func.sum(BloodInventory.units_available), 0))
        .filter(BloodInventory.expiry_date >= date.today(), BloodInventory.units_available > 0)
        .scalar()
    ) or 0

    recent_requests = (
        BloodRequest.query.options(joinedload(BloodRequest.hospital))
        .order_by(BloodRequest.created_at.desc())
        .limit(6)
        .all()
    )
    recent_audits = (
        AuditLog.query.options(joinedload(AuditLog.user))
        .order_by(AuditLog.created_at.desc())
        .limit(6)
        .all()
    )

    # Blood Group Distribution
    bg_rows = db.session.query(Donor.blood_group, func.count(Donor.id)).group_by(Donor.blood_group).all()
    bg_map = {bg: 0 for bg in BLOOD_GROUPS}
    for bg, cnt in bg_rows:
        if bg in bg_map:
            bg_map[bg] = cnt

    # Monthly Donations & Requests (Current Year)
    current_year = datetime.utcnow().year
    month_names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    donation_by_month = [0] * 12
    request_by_month = [0] * 12

    for m, cnt in (
        db.session.query(extract("month", Donation.donation_date), func.count(Donation.id))
        .filter(extract("year", Donation.donation_date) == current_year)
        .group_by(extract("month", Donation.donation_date))
        .all()
    ):
        if m:
            donation_by_month[int(m) - 1] = cnt

    for m, cnt in (
        db.session.query(extract("month", BloodRequest.created_at), func.count(BloodRequest.id))
        .filter(extract("year", BloodRequest.created_at) == current_year)
        .group_by(extract("month", BloodRequest.created_at))
        .all()
    ):
        if m:
            request_by_month[int(m) - 1] = cnt

    return render_template(
        "admin/dashboard.html",
        total_donors=total_donors,
        total_hospitals=total_hospitals,
        pending_hospitals=pending_hospitals,
        total_requests=total_requests,
        pending_requests_count=pending_requests_count,
        completed_donations=completed_donations,
        emergency_requests_count=emergency_requests_count,
        available_units=available_units,
        recent_requests=recent_requests,
        recent_audits=recent_audits,
        blood_labels=list(bg_map.keys()),
        blood_counts=list(bg_map.values()),
        month_labels=month_names,
        donation_series=donation_by_month,
        request_series=request_by_month,
    )


@admin_bp.route("/donors")
@login_required
@role_required("admin")
def donors():
    search = request.args.get("search", "").strip()
    blood_group = request.args.get("blood_group", "").strip()
    verified = request.args.get("verified", "").strip()
    page = request.args.get("page", 1, type=int)

    query = Donor.query.options(joinedload(Donor.user)).join(User)
    if search:
        query = query.filter(
            or_(
                User.name.ilike(f"%{search}%"),
                User.email.ilike(f"%{search}%"),
                Donor.city.ilike(f"%{search}%"),
                Donor.donor_uid.ilike(f"%{search}%"),
            )
        )
    if blood_group:
        query = query.filter(Donor.blood_group == blood_group)
    if verified == "1":
        query = query.filter(Donor.is_verified.is_(True))
    elif verified == "0":
        query = query.filter(Donor.is_verified.is_(False))

    donors_page = query.order_by(Donor.id.desc()).paginate(page=page, per_page=10, error_out=False)
    return render_template(
        "admin/donors.html",
        donors=donors_page,
        search=search,
        blood_group=blood_group,
        verified=verified,
        blood_groups=BLOOD_GROUPS,
    )


@admin_bp.route("/donor/<int:donor_id>")
@login_required
@role_required("admin")
def view_donor(donor_id):
    donor = Donor.query.options(joinedload(Donor.user)).get_or_404(donor_id)
    return render_template("admin/view_donor.html", donor=donor)


@admin_bp.route("/donor/<int:donor_id>/verify", methods=["POST"])
@login_required
@role_required("admin")
def verify_donor(donor_id):
    donor = Donor.query.get_or_404(donor_id)
    donor.is_verified = not donor.is_verified
    donor.verification_notes = request.form.get("notes", "").strip() or donor.verification_notes

    status_txt = "verified" if donor.is_verified else "unverified"
    create_notification(
        user_id=donor.user_id,
        donor_id=donor.id,
        title="Donor Verification Update",
        message=f"Your donor profile ({donor.donor_uid}) has been marked as {status_txt} by the administrator.",
        notification_type="account_update",
        link=url_for("donor.dashboard"),
    )
    log_audit("DONOR_VERIFICATION_UPDATED", "Donor", donor.id, f"is_verified={donor.is_verified}")
    db.session.commit()

    flash(f"Donor {donor.user.name} marked as {status_txt}.", "success")
    return redirect(request.referrer or url_for("admin.donors"))


@admin_bp.route("/delete-donor/<int:donor_id>", methods=["POST"])
@login_required
@role_required("admin")
def delete_donor(donor_id):
    donor = Donor.query.get_or_404(donor_id)
    user = donor.user
    try:
        log_audit("DONOR_DELETED", "Donor", donor_id, f"Email: {user.email}")
        db.session.delete(donor)
        db.session.delete(user)
        db.session.commit()
        flash("Donor deleted successfully.", "success")
    except Exception as exc:
        db.session.rollback()
        flash(f"Error deleting donor: {exc}", "danger")
    return redirect(url_for("admin.donors"))


@admin_bp.route("/hospitals")
@login_required
@role_required("admin")
def hospitals():
    search = request.args.get("search", "").strip()
    status = request.args.get("status", "").strip()
    page = request.args.get("page", 1, type=int)

    query = Hospital.query.options(joinedload(Hospital.user)).join(User)
    if search:
        query = query.filter(
            or_(
                User.name.ilike(f"%{search}%"),
                User.email.ilike(f"%{search}%"),
                Hospital.hospital_name.ilike(f"%{search}%"),
                Hospital.city.ilike(f"%{search}%"),
                Hospital.hospital_uid.ilike(f"%{search}%"),
            )
        )
    if status:
        query = query.filter(Hospital.approval_status == status)

    hospitals_page = query.order_by(Hospital.id.desc()).paginate(page=page, per_page=10, error_out=False)
    return render_template("admin/hospitals.html", hospitals=hospitals_page, search=search, status=status)


@admin_bp.route("/hospital-approvals")
@login_required
@role_required("admin")
def hospital_approvals():
    pending_hospitals = (
        Hospital.query.options(joinedload(Hospital.user))
        .filter_by(approval_status="Pending")
        .order_by(Hospital.id.desc())
        .all()
    )
    return render_template("admin/hospital_approvals.html", hospitals=pending_hospitals)


@admin_bp.route("/hospital/<int:hospital_id>/approve", methods=["POST"])
@login_required
@role_required("admin")
def approve_hospital(hospital_id):
    hospital = Hospital.query.get_or_404(hospital_id)
    hospital.approval_status = "Approved"
    create_notification(
        user_id=hospital.user_id,
        title="Hospital Approved",
        message=f"Congratulations! {hospital.hospital_name} has been approved by the administrator.",
        notification_type="account_update",
        link=url_for("hospital.dashboard"),
    )
    log_audit("HOSPITAL_APPROVED", "Hospital", hospital.id, hospital.hospital_name)
    db.session.commit()
    flash(f"{hospital.hospital_name} has been approved.", "success")
    return redirect(request.referrer or url_for("admin.hospital_approvals"))


@admin_bp.route("/hospital/<int:hospital_id>/reject", methods=["POST"])
@login_required
@role_required("admin")
def reject_hospital(hospital_id):
    hospital = Hospital.query.get_or_404(hospital_id)
    hospital.approval_status = "Rejected"
    create_notification(
        user_id=hospital.user_id,
        title="Hospital Registration Rejected",
        message=f"Your registration for {hospital.hospital_name} was rejected. Contact support for details.",
        notification_type="account_update",
    )
    log_audit("HOSPITAL_REJECTED", "Hospital", hospital.id, hospital.hospital_name)
    db.session.commit()
    flash(f"{hospital.hospital_name} has been rejected.", "warning")
    return redirect(request.referrer or url_for("admin.hospital_approvals"))


@admin_bp.route("/hospital-document/<int:hospital_id>")
@login_required
@role_required("admin")
def view_hospital_document(hospital_id):
    hospital = Hospital.query.get_or_404(hospital_id)
    if not hospital.document:
        flash("No document uploaded for this hospital.", "warning")
        return redirect(url_for("admin.hospitals"))
    return send_from_directory(current_app.config["UPLOAD_FOLDER"], hospital.document)


@admin_bp.route("/requests")
@login_required
@role_required("admin")
def requests():
    search = request.args.get("search", "").strip()
    status = request.args.get("status", "").strip()
    blood_group = request.args.get("blood_group", "").strip()
    page = request.args.get("page", 1, type=int)

    query = BloodRequest.query.options(joinedload(BloodRequest.hospital)).outerjoin(Hospital)
    if search:
        query = query.filter(
            or_(
                Hospital.hospital_name.ilike(f"%{search}%"),
                BloodRequest.patient_name.ilike(f"%{search}%"),
                BloodRequest.request_uid.ilike(f"%{search}%"),
                BloodRequest.city.ilike(f"%{search}%"),
            )
        )
    if status:
        query = query.filter(BloodRequest.status == status)
    if blood_group:
        query = query.filter(BloodRequest.blood_group == blood_group)

    requests_page = query.order_by(BloodRequest.created_at.desc()).paginate(page=page, per_page=10, error_out=False)
    return render_template(
        "admin/requests.html",
        requests=requests_page,
        search=search,
        status=status,
        blood_group=blood_group,
        blood_groups=BLOOD_GROUPS,
    )


@admin_bp.route("/request/<int:request_id>")
@login_required
@role_required("admin")
def view_request(request_id):
    req_obj = BloodRequest.query.options(joinedload(BloodRequest.hospital)).get_or_404(request_id)
    responses = RequestResponse.query.options(joinedload(RequestResponse.donor).joinedload(Donor.user)).filter_by(request_id=request_id).all()
    donation = Donation.query.filter_by(request_id=request_id).first()
    return render_template("admin/view_request.html", request=req_obj, responses=responses, donation=donation)


@admin_bp.route("/request/<int:request_id>/status", methods=["POST"])
@login_required
@role_required("admin")
def update_request_status(request_id):
    req_obj = BloodRequest.query.get_or_404(request_id)
    new_status = request.form.get("status", "").strip()
    admin_notes = request.form.get("admin_notes", "").strip()

    if new_status not in {"Pending", "Approved", "Rejected", "Completed"}:
        flash("Invalid request status.", "danger")
        return redirect(url_for("admin.view_request", request_id=request_id))

    req_obj.status = new_status
    if admin_notes:
        req_obj.admin_notes = admin_notes

    target_user_id = req_obj.requester_user_id or (req_obj.hospital.user_id if req_obj.hospital else None)
    if target_user_id:
        create_notification(
            user_id=target_user_id,
            request_id=req_obj.id,
            title=f"Blood Request {new_status}",
            message=f"Your blood request {req_obj.request_uid} ({req_obj.blood_group}) has been updated to '{new_status}'.",
            notification_type="request_update",
        )

    log_audit("REQUEST_STATUS_UPDATED", "BloodRequest", req_obj.id, f"{req_obj.request_uid} -> {new_status}")
    db.session.commit()
    flash(f"Request {req_obj.request_uid} updated to {new_status}.", "success")
    return redirect(request.referrer or url_for("admin.requests"))


@admin_bp.route("/delete-request/<int:request_id>", methods=["POST"])
@login_required
@role_required("admin")
def delete_request(request_id):
    req_obj = BloodRequest.query.get_or_404(request_id)
    try:
        RequestResponse.query.filter_by(request_id=request_id).delete()
        Donation.query.filter_by(request_id=request_id).delete()
        Notification.query.filter_by(request_id=request_id).delete()
        log_audit("REQUEST_DELETED", "BloodRequest", request_id, req_obj.request_uid)
        db.session.delete(req_obj)
        db.session.commit()
        flash("Blood request deleted successfully.", "success")
    except Exception as exc:
        db.session.rollback()
        flash(f"Error deleting request: {exc}", "danger")
    return redirect(url_for("admin.requests"))


@admin_bp.route("/donations")
@login_required
@role_required("admin")
def donations():
    search = request.args.get("search", "").strip()
    blood_group = request.args.get("blood_group", "").strip()
    page = request.args.get("page", 1, type=int)

    DonorUser = aliased(User)
    HospitalUser = aliased(User)

    query = (
        Donation.query.options(
            joinedload(Donation.donor).joinedload(Donor.user),
            joinedload(Donation.hospital),
        )
        .join(Donation.donor)
        .join(Donor.user.of_type(DonorUser))
        .join(Donation.hospital)
        .join(Hospital.user.of_type(HospitalUser))
    )
    if search:
        query = query.filter(
            or_(
                DonorUser.name.ilike(f"%{search}%"),
                Hospital.hospital_name.ilike(f"%{search}%"),
                HospitalUser.name.ilike(f"%{search}%"),
            )
        )
    if blood_group:
        query = query.filter(Donor.blood_group == blood_group)

    donations_page = query.order_by(Donation.donation_date.desc()).paginate(page=page, per_page=10, error_out=False)
    return render_template(
        "admin/donations.html",
        donations=donations_page,
        search=search,
        blood_group=blood_group,
        blood_groups=BLOOD_GROUPS,
    )


@admin_bp.route("/donation/<int:donation_id>")
@login_required
@role_required("admin")
def view_donation(donation_id):
    donation = Donation.query.get_or_404(donation_id)
    return render_template("admin/view_donation.html", donation=donation)


@admin_bp.route("/delete-donation/<int:donation_id>", methods=["POST"])
@login_required
@role_required("admin")
def delete_donation(donation_id):
    donation = Donation.query.get_or_404(donation_id)
    try:
        if donation.donor:
            donation.donor.available = True
        log_audit("DONATION_DELETED", "Donation", donation_id)
        db.session.delete(donation)
        db.session.commit()
        flash("Donation record deleted successfully.", "success")
    except Exception as exc:
        db.session.rollback()
        flash(f"Error deleting donation: {exc}", "danger")
    return redirect(url_for("admin.donations"))


@admin_bp.route("/users")
@login_required
@role_required("admin")
def users():
    role_filter = request.args.get("role", "").strip()
    search = request.args.get("search", "").strip()
    page = request.args.get("page", 1, type=int)

    q = User.query
    if role_filter:
        q = q.filter(User.role == role_filter)
    if search:
        q = q.filter(or_(User.name.ilike(f"%{search}%"), User.email.ilike(f"%{search}%")))

    users_page = q.order_by(User.created_at.desc()).paginate(page=page, per_page=12, error_out=False)
    return render_template("admin/users.html", users=users_page, role_filter=role_filter, search=search)


@admin_bp.route("/user/<int:user_id>/toggle-active", methods=["POST"])
@login_required
@role_required("admin")
def toggle_user_active(user_id):
    user = User.query.get_or_404(user_id)
    if user.id == current_user.id:
        flash("You cannot suspend your own administrator account.", "warning")
        return redirect(url_for("admin.users"))

    user.is_active_account = not user.is_active_account
    state = "activated" if user.is_active_account else "suspended"
    log_audit("USER_STATUS_CHANGED", "User", user.id, f"{user.email} -> {state}")
    db.session.commit()
    flash(f"User {user.email} has been {state}.", "success")
    return redirect(url_for("admin.users"))


@admin_bp.route("/reports")
@login_required
@role_required("admin")
def reports():
    # Inventory summary
    stock_rows = (
        db.session.query(BloodInventory.blood_group, func.coalesce(func.sum(BloodInventory.units_available), 0))
        .filter(BloodInventory.expiry_date >= date.today(), BloodInventory.units_available > 0)
        .group_by(BloodInventory.blood_group)
        .all()
    )
    stock_map = {bg: 0 for bg in BLOOD_GROUPS}
    for bg, units in stock_rows:
        stock_map[bg] = int(units)

    # Hospital-wise requests
    hosp_stats = (
        db.session.query(Hospital.hospital_name, func.count(BloodRequest.id))
        .join(BloodRequest, Hospital.id == BloodRequest.hospital_id)
        .group_by(Hospital.hospital_name)
        .order_by(func.count(BloodRequest.id).desc())
        .all()
    )

    # Request status breakdown
    status_stats = (
        db.session.query(BloodRequest.status, func.count(BloodRequest.id))
        .group_by(BloodRequest.status)
        .all()
    )

    return render_template(
        "admin/reports.html",
        stock_map=stock_map,
        hosp_stats=hosp_stats,
        status_stats=status_stats,
        blood_groups=BLOOD_GROUPS,
    )


@admin_bp.route("/reports/export/excel")
@login_required
@role_required("admin")
def export_excel():
    wb = Workbook()
    header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    # Sheet 1: Blood Requests
    ws1 = wb.active
    ws1.title = "Blood Requests"
    headers1 = ["Request UID", "Blood Group", "Units", "City", "Urgency", "Status", "Hospital/Patient", "Created At"]
    ws1.append(headers1)
    for cell in ws1[1]:
        cell.fill = header_fill
        cell.font = header_font
    for r in BloodRequest.query.options(joinedload(BloodRequest.hospital)).order_by(BloodRequest.created_at.desc()).all():
        ws1.append([
            r.request_uid or str(r.id),
            r.blood_group,
            r.units_required,
            r.city,
            r.urgency,
            r.status,
            r.display_hospital_name,
            r.created_at.strftime("%Y-%m-%d %H:%M") if r.created_at else "",
        ])

    # Sheet 2: Inventory
    ws2 = wb.create_sheet("Blood Inventory")
    headers2 = ["Batch Number", "Blood Group", "Units Available", "Collected", "Expiry", "Status"]
    ws2.append(headers2)
    for cell in ws2[1]:
        cell.fill = header_fill
        cell.font = header_font
    for item in BloodInventory.query.order_by(BloodInventory.expiry_date.asc()).all():
        ws2.append([
            item.batch_number,
            item.blood_group,
            item.units_available,
            item.collected_date.isoformat(),
            item.expiry_date.isoformat(),
            item.status,
        ])

    # Sheet 3: Donations
    ws3 = wb.create_sheet("Donations")
    headers3 = ["ID", "Donor", "Blood Group", "Hospital", "Units", "Date", "Status"]
    ws3.append(headers3)
    for cell in ws3[1]:
        cell.fill = header_fill
        cell.font = header_font
    for d in Donation.query.options(joinedload(Donation.donor).joinedload(Donor.user), joinedload(Donation.hospital)).all():
        ws3.append([
            d.id,
            d.donor.user.name if d.donor and d.donor.user else "N/A",
            d.blood_group or (d.donor.blood_group if d.donor else ""),
            d.hospital.hospital_name if d.hospital else "N/A",
            d.units_donated,
            d.donation_date.isoformat() if d.donation_date else "",
            d.status,
        ])

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    log_audit("REPORT_EXPORTED_EXCEL", "Report")
    db.session.commit()
    return send_file(
        output,
        as_attachment=True,
        download_name=f"BloodConnect_Report_{date.today().isoformat()}.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@admin_bp.route("/reports/export/pdf")
@login_required
@role_required("admin")
def export_pdf():
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter)
    styles = getSampleStyleSheet()
    elements = [
        Paragraph("BloodConnect - System Analytics & Inventory Report", styles["Title"]),
        Paragraph(f"Generated on: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}", styles["Normal"]),
        Spacer(1, 16),
    ]

    summary_data = [
        ["Metric", "Value"],
        ["Total Donors", str(Donor.query.count())],
        ["Total Hospitals", str(Hospital.query.count())],
        ["Total Blood Requests", str(BloodRequest.query.count())],
        ["Completed Donations", str(Donation.query.filter_by(status="Completed").count())],
    ]
    t1 = Table(summary_data, colWidths=[240, 160])
    t1.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("PADDING", (0, 0), (-1, -1), 8),
        ])
    )
    elements.extend([t1, Spacer(1, 20), Paragraph("Blood Stock Summary", styles["Heading2"]), Spacer(1, 8)])

    stock_rows = (
        db.session.query(BloodInventory.blood_group, func.coalesce(func.sum(BloodInventory.units_available), 0))
        .filter(BloodInventory.expiry_date >= date.today(), BloodInventory.units_available > 0)
        .group_by(BloodInventory.blood_group)
        .all()
    )
    stock_map = {bg: 0 for bg in BLOOD_GROUPS}
    for bg, units in stock_rows:
        stock_map[bg] = int(units)

    inv_data = [["Blood Group", "Available Units"]] + [[bg, str(qty)] for bg, qty in stock_map.items()]
    t2 = Table(inv_data, colWidths=[200, 200])
    t2.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DC2626")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("PADDING", (0, 0), (-1, -1), 6),
        ])
    )
    elements.append(t2)
    doc.build(elements)
    buffer.seek(0)

    log_audit("REPORT_EXPORTED_PDF", "Report")
    db.session.commit()
    return send_file(
        buffer,
        as_attachment=True,
        download_name=f"BloodConnect_Report_{date.today().isoformat()}.pdf",
        mimetype="application/pdf",
    )


@admin_bp.route("/audit-logs")
@login_required
@role_required("admin")
def audit_logs():
    page = request.args.get("page", 1, type=int)
    logs_page = (
        AuditLog.query.options(joinedload(AuditLog.user))
        .order_by(AuditLog.created_at.desc())
        .paginate(page=page, per_page=20, error_out=False)
    )
    return render_template("admin/audit_logs.html", logs=logs_page)


@admin_bp.route("/support-tickets")
@login_required
@role_required("admin")
def support_tickets():
    page = request.args.get("page", 1, type=int)
    tickets_page = SupportTicket.query.order_by(SupportTicket.created_at.desc()).paginate(
        page=page, per_page=15, error_out=False
    )
    return render_template("admin/support_tickets.html", tickets=tickets_page)


@admin_bp.route("/support-tickets/<int:ticket_id>/resolve", methods=["POST"])
@login_required
@role_required("admin")
def resolve_ticket(ticket_id):
    ticket = SupportTicket.query.get_or_404(ticket_id)
    ticket.status = "Resolved"
    log_audit("SUPPORT_TICKET_RESOLVED", "SupportTicket", ticket.id)
    db.session.commit()
    flash("Support ticket marked as resolved.", "success")
    return redirect(url_for("admin.support_tickets"))
