from datetime import date, datetime, timedelta

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import func
from sqlalchemy.orm import joinedload

from database import db
from models import BloodInventory, Hospital, InventoryTransaction, User
from utils import BLOOD_GROUPS, create_notification, generate_uid, log_audit, role_required

inventory_bp = Blueprint("inventory", __name__, url_prefix="/inventory")


def _get_hospital_for_user():
    if current_user.role == "hospital":
        return Hospital.query.filter_by(user_id=current_user.id, approval_status="Approved").first()
    return None


def _sync_inventory_statuses(items):
    today = date.today()
    threshold = current_app.config.get("LOW_STOCK_THRESHOLD", 5)
    changed = False
    for item in items:
        if item.units_available <= 0:
            new_status = "Depleted"
        elif item.expiry_date < today:
            new_status = "Expired"
        elif item.units_available <= threshold:
            new_status = "Low"
        else:
            new_status = "Available"
        if item.status != new_status:
            item.status = new_status
            changed = True
    if changed:
        db.session.commit()


@inventory_bp.route("/")
@login_required
@role_required("admin", "hospital")
def index():
    hospital = _get_hospital_for_user()
    if current_user.role == "hospital" and not hospital:
        flash("Approved hospital profile required to manage inventory.", "warning")
        return redirect(url_for("hospital.profile"))

    blood_group = request.args.get("blood_group", "").strip()
    status_filter = request.args.get("status", "").strip()
    page = request.args.get("page", 1, type=int)

    base_query = BloodInventory.query.options(joinedload(BloodInventory.hospital))
    if hospital:
        base_query = base_query.filter(BloodInventory.hospital_id == hospital.id)

    # Sync expiry/low statuses
    _sync_inventory_statuses(base_query.all())

    # Blood group totals (non-expired, available/low)
    today = date.today()
    summary_q = db.session.query(
        BloodInventory.blood_group,
        func.coalesce(func.sum(BloodInventory.units_available), 0),
    ).filter(BloodInventory.expiry_date >= today, BloodInventory.units_available > 0)
    if hospital:
        summary_q = summary_q.filter(BloodInventory.hospital_id == hospital.id)
    summary_rows = summary_q.group_by(BloodInventory.blood_group).all()
    stock_by_group = {bg: 0 for bg in BLOOD_GROUPS}
    for bg, total in summary_rows:
        stock_by_group[bg] = int(total)

    threshold = current_app.config.get("LOW_STOCK_THRESHOLD", 5)
    low_stock_groups = [bg for bg, qty in stock_by_group.items() if qty <= threshold]

    expiring_soon_q = BloodInventory.query.filter(
        BloodInventory.expiry_date >= today,
        BloodInventory.expiry_date <= today + timedelta(days=7),
        BloodInventory.units_available > 0,
    )
    expired_q = BloodInventory.query.filter(
        BloodInventory.expiry_date < today,
        BloodInventory.units_available > 0,
    )
    if hospital:
        expiring_soon_q = expiring_soon_q.filter(BloodInventory.hospital_id == hospital.id)
        expired_q = expired_q.filter(BloodInventory.hospital_id == hospital.id)

    expiring_soon_count = expiring_soon_q.count()
    expired_count = expired_q.count()

    filtered_q = base_query
    if blood_group:
        filtered_q = filtered_q.filter(BloodInventory.blood_group == blood_group)
    if status_filter:
        filtered_q = filtered_q.filter(BloodInventory.status == status_filter)

    items_page = filtered_q.order_by(BloodInventory.expiry_date.asc()).paginate(
        page=page, per_page=10, error_out=False
    )

    hospitals = Hospital.query.filter_by(approval_status="Approved").all() if current_user.role == "admin" else []

    return render_template(
        "inventory/index.html",
        items=items_page,
        stock_by_group=stock_by_group,
        low_stock_groups=low_stock_groups,
        expiring_soon_count=expiring_soon_count,
        expired_count=expired_count,
        blood_groups=BLOOD_GROUPS,
        blood_group=blood_group,
        status_filter=status_filter,
        hospitals=hospitals,
        hospital=hospital,
        threshold=threshold,
        today=today.isoformat(),
    )


@inventory_bp.route("/add", methods=["POST"])
@login_required
@role_required("admin", "hospital")
def add_stock():
    hospital = _get_hospital_for_user()
    if current_user.role == "hospital" and not hospital:
        flash("Approved hospital account required.", "danger")
        return redirect(url_for("hospital.profile"))

    target_hospital_id = hospital.id if hospital else request.form.get("hospital_id", type=int)
    blood_group = request.form.get("blood_group", "").strip()
    units = request.form.get("units", type=int)
    batch_number = request.form.get("batch_number", "").strip() or generate_uid("BAT")
    collected_str = request.form.get("collected_date", "").strip()
    expiry_str = request.form.get("expiry_date", "").strip()
    notes = request.form.get("notes", "").strip()

    if blood_group not in BLOOD_GROUPS or not units or units < 1:
        flash("Valid blood group and positive units are required.", "danger")
        return redirect(url_for("inventory.index"))

    try:
        collected_date = datetime.strptime(collected_str, "%Y-%m-%d").date() if collected_str else date.today()
        expiry_date = datetime.strptime(expiry_str, "%Y-%m-%d").date() if expiry_str else (collected_date + timedelta(days=42))
    except ValueError:
        flash("Invalid date format.", "danger")
        return redirect(url_for("inventory.index"))

    if expiry_date <= collected_date:
        flash("Expiry date must be after collection date.", "danger")
        return redirect(url_for("inventory.index"))

    if BloodInventory.query.filter_by(batch_number=batch_number).first():
        flash(f"Batch number {batch_number} already exists.", "danger")
        return redirect(url_for("inventory.index"))

    threshold = current_app.config.get("LOW_STOCK_THRESHOLD", 5)
    status = "Expired" if expiry_date < date.today() else ("Low" if units <= threshold else "Available")

    item = BloodInventory(
        hospital_id=target_hospital_id,
        blood_group=blood_group,
        units_available=units,
        batch_number=batch_number,
        collected_date=collected_date,
        expiry_date=expiry_date,
        status=status,
        notes=notes or None,
    )
    db.session.add(item)
    db.session.flush()

    db.session.add(
        InventoryTransaction(
            inventory_id=item.id,
            hospital_id=target_hospital_id,
            blood_group=blood_group,
            transaction_type="Collection",
            units=units,
            reference_id=batch_number,
            performed_by=current_user.id,
            notes=notes or "Added blood stock batch",
        )
    )
    log_audit("INVENTORY_ADDED", "BloodInventory", item.id, f"{batch_number}: +{units} {blood_group}")
    db.session.commit()

    flash(f"Added {units} unit(s) of {blood_group} (Batch {batch_number}).", "success")
    return redirect(url_for("inventory.index"))


@inventory_bp.route("/<int:item_id>/issue", methods=["POST"])
@login_required
@role_required("admin", "hospital")
def issue_stock(item_id):
    hospital = _get_hospital_for_user()
    item = BloodInventory.query.get_or_404(item_id)
    if hospital and item.hospital_id != hospital.id:
        flash("Unauthorized access.", "danger")
        return redirect(url_for("inventory.index"))

    units = request.form.get("units", type=int) or 1
    reference_id = request.form.get("reference_id", "").strip()
    notes = request.form.get("notes", "").strip()

    if item.expiry_date < date.today():
        flash("Cannot issue expired blood stock! Please mark it as expired removal.", "danger")
        return redirect(url_for("inventory.index"))

    if units < 1 or units > item.units_available:
        flash(f"Invalid units to issue. Available: {item.units_available}.", "danger")
        return redirect(url_for("inventory.index"))

    item.units_available -= units
    threshold = current_app.config.get("LOW_STOCK_THRESHOLD", 5)
    if item.units_available == 0:
        item.status = "Depleted"
    elif item.units_available <= threshold:
        item.status = "Low"

    db.session.add(
        InventoryTransaction(
            inventory_id=item.id,
            hospital_id=item.hospital_id,
            blood_group=item.blood_group,
            transaction_type="Issue",
            units=units,
            reference_id=reference_id or item.batch_number,
            performed_by=current_user.id,
            notes=notes or "Issued for transfusion",
        )
    )

    if item.units_available <= threshold:
        admins = User.query.filter_by(role="admin").all()
        for admin in admins:
            create_notification(
                user_id=admin.id,
                title="⚠️ Low Blood Stock Alert",
                message=f"Batch {item.batch_number} ({item.blood_group}) is low ({item.units_available} unit(s) left).",
                notification_type="low_stock",
                link=url_for("inventory.index"),
            )

    log_audit("INVENTORY_ISSUED", "BloodInventory", item.id, f"{item.batch_number}: -{units} {item.blood_group}")
    db.session.commit()

    flash(f"Issued {units} unit(s) of {item.blood_group} from batch {item.batch_number}.", "success")
    return redirect(url_for("inventory.index"))


@inventory_bp.route("/<int:item_id>/expire", methods=["POST"])
@login_required
@role_required("admin", "hospital")
def remove_expired(item_id):
    hospital = _get_hospital_for_user()
    item = BloodInventory.query.get_or_404(item_id)
    if hospital and item.hospital_id != hospital.id:
        flash("Unauthorized access.", "danger")
        return redirect(url_for("inventory.index"))

    removed_units = item.units_available
    item.units_available = 0
    item.status = "Expired"

    db.session.add(
        InventoryTransaction(
            inventory_id=item.id,
            hospital_id=item.hospital_id,
            blood_group=item.blood_group,
            transaction_type="Expired_Removal",
            units=removed_units,
            reference_id=item.batch_number,
            performed_by=current_user.id,
            notes="Expired stock safely discarded",
        )
    )
    log_audit("INVENTORY_EXPIRED_REMOVED", "BloodInventory", item.id, f"{item.batch_number}: {removed_units} units")
    db.session.commit()

    flash(f"Expired batch {item.batch_number} ({removed_units} unit(s)) removed from active stock.", "warning")
    return redirect(url_for("inventory.index"))


@inventory_bp.route("/transactions")
@login_required
@role_required("admin", "hospital")
def transactions():
    hospital = _get_hospital_for_user()
    page = request.args.get("page", 1, type=int)

    q = InventoryTransaction.query.options(
        joinedload(InventoryTransaction.hospital),
        joinedload(InventoryTransaction.actor),
    )
    if hospital:
        q = q.filter(InventoryTransaction.hospital_id == hospital.id)

    tx_page = q.order_by(InventoryTransaction.created_at.desc()).paginate(page=page, per_page=15, error_out=False)
    return render_template("inventory/transactions.html", transactions=tx_page)
