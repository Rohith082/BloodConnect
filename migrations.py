import os
from sqlalchemy import text
from werkzeug.security import generate_password_hash
from database import db
from models import BloodRequest, Donor, Hospital, Notification, User


def run_safe_migrations():
    """Safely add new columns, relax nullable constraints, create indexes, and backfill UIDs."""
    db.create_all()

    alter_statements = [
        # Users
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS phone VARCHAR(20);",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS profile_image VARCHAR(255);",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_active_account BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login TIMESTAMP;",

        # Donors
        "ALTER TABLE donors ADD COLUMN IF NOT EXISTS donor_uid VARCHAR(25);",
        "ALTER TABLE donors ADD COLUMN IF NOT EXISTS is_verified BOOLEAN DEFAULT FALSE;",
        "ALTER TABLE donors ADD COLUMN IF NOT EXISTS verification_notes TEXT;",
        "ALTER TABLE donors ADD COLUMN IF NOT EXISTS medical_conditions TEXT;",
        "ALTER TABLE donors ADD COLUMN IF NOT EXISTS created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP;",

        # Hospitals
        "ALTER TABLE hospitals ADD COLUMN IF NOT EXISTS hospital_uid VARCHAR(25);",
        "ALTER TABLE hospitals ADD COLUMN IF NOT EXISTS email VARCHAR(120);",
        "ALTER TABLE hospitals ADD COLUMN IF NOT EXISTS website VARCHAR(255);",
        "ALTER TABLE hospitals ADD COLUMN IF NOT EXISTS emergency_contact VARCHAR(20);",
        "ALTER TABLE hospitals ADD COLUMN IF NOT EXISTS is_donation_center BOOLEAN DEFAULT TRUE;",
        "ALTER TABLE hospitals ADD COLUMN IF NOT EXISTS created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP;",

        # Blood Requests
        "ALTER TABLE blood_requests ALTER COLUMN hospital_id DROP NOT NULL;",
        "ALTER TABLE blood_requests ADD COLUMN IF NOT EXISTS request_uid VARCHAR(30);",
        "ALTER TABLE blood_requests ADD COLUMN IF NOT EXISTS requester_user_id INTEGER REFERENCES users(id);",
        "ALTER TABLE blood_requests ADD COLUMN IF NOT EXISTS patient_name VARCHAR(120);",
        "ALTER TABLE blood_requests ADD COLUMN IF NOT EXISTS patient_age INTEGER;",
        "ALTER TABLE blood_requests ADD COLUMN IF NOT EXISTS hospital_name_override VARCHAR(150);",
        "ALTER TABLE blood_requests ADD COLUMN IF NOT EXISTS contact_phone VARCHAR(20);",
        "ALTER TABLE blood_requests ADD COLUMN IF NOT EXISTS medical_reason TEXT;",
        "ALTER TABLE blood_requests ADD COLUMN IF NOT EXISTS admin_notes TEXT;",
        "ALTER TABLE blood_requests ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP;",

        # Notifications
        "ALTER TABLE notifications ALTER COLUMN donor_id DROP NOT NULL;",
        "ALTER TABLE notifications ALTER COLUMN request_id DROP NOT NULL;",
        "ALTER TABLE notifications ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id);",
        "ALTER TABLE notifications ADD COLUMN IF NOT EXISTS title VARCHAR(150);",
        "ALTER TABLE notifications ADD COLUMN IF NOT EXISTS link VARCHAR(255);",
        "ALTER TABLE notifications ALTER COLUMN notification_type TYPE VARCHAR(40);",

        # Donations
        "ALTER TABLE donations ALTER COLUMN request_id DROP NOT NULL;",
        "ALTER TABLE donations ADD COLUMN IF NOT EXISTS appointment_id INTEGER REFERENCES appointments(id);",
        "ALTER TABLE donations ADD COLUMN IF NOT EXISTS units_donated INTEGER DEFAULT 1;",
        "ALTER TABLE donations ADD COLUMN IF NOT EXISTS blood_group VARCHAR(5);",
        "ALTER TABLE donations ADD COLUMN IF NOT EXISTS notes TEXT;",

        # Indexes for performance
        "CREATE INDEX IF NOT EXISTS ix_users_role ON users(role);",
        "CREATE INDEX IF NOT EXISTS ix_donors_bg_city_avail ON donors(blood_group, city, available);",
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_donors_uid ON donors(donor_uid) WHERE donor_uid IS NOT NULL;",
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_hospitals_uid ON hospitals(hospital_uid) WHERE hospital_uid IS NOT NULL;",
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_requests_uid ON blood_requests(request_uid) WHERE request_uid IS NOT NULL;",
        "CREATE INDEX IF NOT EXISTS ix_requests_status_urgency ON blood_requests(status, urgency, created_at);",
        "CREATE INDEX IF NOT EXISTS ix_notifications_user_read ON notifications(user_id, is_read);",
        "CREATE INDEX IF NOT EXISTS ix_inventory_bg_expiry ON blood_inventory(blood_group, expiry_date, status);",
    ]

    for stmt in alter_statements:
        try:
            db.session.execute(text(stmt))
            db.session.commit()
        except Exception as exc:
            db.session.rollback()
            print(f"[Migration warning] {stmt} -> {exc}")

    # Backfill UIDs and user_ids safely
    changed = False
    for donor in Donor.query.filter(Donor.donor_uid.is_(None)).all():
        donor.donor_uid = f"DON-{donor.id:06d}"
        changed = True

    for hospital in Hospital.query.filter(Hospital.hospital_uid.is_(None)).all():
        hospital.hospital_uid = f"HSP-{hospital.id:06d}"
        changed = True

    for req in BloodRequest.query.filter(BloodRequest.request_uid.is_(None)).all():
        date_str = (req.created_at.strftime("%Y%m%d") if req.created_at else "20260101")
        req.request_uid = f"REQ-{date_str}-{req.id:04d}"
        changed = True

    for note in Notification.query.filter(Notification.user_id.is_(None)).all():
        if note.donor_id and note.donor:
            note.user_id = note.donor.user_id
            changed = True

    if changed:
        db.session.commit()

    # Seed initial admin account only if no admin exists yet (e.g. fresh cloud DB)
    if User.query.filter_by(role="admin").count() == 0:
        admin_email = os.getenv("ADMIN_EMAIL", "admin@gmail.com").strip().lower()
        admin_pw = os.getenv("ADMIN_PASSWORD", "BloodConnect@2026")
        db.session.add(
            User(
                name="Admin",
                email=admin_email,
                password=generate_password_hash(admin_pw),
                role="admin",
                is_active_account=True,
            )
        )
        db.session.commit()
