from datetime import datetime
from flask_login import UserMixin
from database import db


# ===========================
# USER TABLE
# ===========================
class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, index=True)  # admin, donor, hospital, patient
    phone = db.Column(db.String(20), nullable=True)
    profile_image = db.Column(db.String(255), nullable=True)
    is_active_account = db.Column(db.Boolean, default=True, nullable=False)
    last_login = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    @property
    def is_active(self):
        return bool(self.is_active_account)

    donor = db.relationship(
        "Donor",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )

    hospital = db.relationship(
        "Hospital",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )

    notifications = db.relationship(
        "Notification",
        back_populates="user",
        foreign_keys="Notification.user_id",
        cascade="all, delete-orphan",
    )


# ===========================
# DONOR TABLE
# ===========================
class Donor(db.Model):
    __tablename__ = "donors"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, unique=True)
    donor_uid = db.Column(db.String(25), unique=True, nullable=True, index=True)
    blood_group = db.Column(db.String(5), nullable=False, index=True)
    age = db.Column(db.Integer)
    gender = db.Column(db.String(20))
    phone = db.Column(db.String(20))
    city = db.Column(db.String(100), index=True)
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    address = db.Column(db.Text)
    last_donation_date = db.Column(db.Date)
    available = db.Column(db.Boolean, default=True, index=True)
    weight = db.Column(db.Float, nullable=False)
    donated_before = db.Column(db.Boolean, nullable=False, default=False)
    is_verified = db.Column(db.Boolean, default=False, index=True)
    verification_notes = db.Column(db.Text, nullable=True)
    medical_conditions = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    user = db.relationship("User", back_populates="donor")
    notifications = db.relationship("Notification", back_populates="donor")
    donations = db.relationship("Donation", back_populates="donor")
    responses = db.relationship(
        "RequestResponse",
        back_populates="donor",
        cascade="all, delete-orphan",
    )
    appointments = db.relationship(
        "Appointment",
        back_populates="donor",
        cascade="all, delete-orphan",
    )


# ===========================
# HOSPITAL TABLE
# ===========================
class Hospital(db.Model):
    __tablename__ = "hospitals"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, unique=True)
    hospital_uid = db.Column(db.String(25), unique=True, nullable=True, index=True)
    hospital_name = db.Column(db.String(150), nullable=False)
    license_number = db.Column(db.String(100), unique=True)
    phone = db.Column(db.String(20))
    email = db.Column(db.String(120), nullable=True)
    website = db.Column(db.String(255), nullable=True)
    emergency_contact = db.Column(db.String(20), nullable=True)
    city = db.Column(db.String(100), index=True)
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    address = db.Column(db.Text)
    document = db.Column(db.String(255))
    approval_status = db.Column(db.String(20), default="Pending", nullable=False, index=True)
    is_donation_center = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    user = db.relationship("User", back_populates="hospital")
    blood_requests = db.relationship("BloodRequest", back_populates="hospital")
    inventory_items = db.relationship("BloodInventory", back_populates="hospital")
    appointments = db.relationship("Appointment", back_populates="hospital")


# ===========================
# BLOOD REQUEST TABLE
# ===========================
class BloodRequest(db.Model):
    __tablename__ = "blood_requests"

    id = db.Column(db.Integer, primary_key=True)
    request_uid = db.Column(db.String(30), unique=True, nullable=True, index=True)
    hospital_id = db.Column(db.Integer, db.ForeignKey("hospitals.id"), nullable=True, index=True)
    requester_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    patient_name = db.Column(db.String(120), nullable=True)
    patient_age = db.Column(db.Integer, nullable=True)
    hospital_name_override = db.Column(db.String(150), nullable=True)
    contact_phone = db.Column(db.String(20), nullable=True)
    medical_reason = db.Column(db.Text, nullable=True)
    required_before = db.Column(db.Date)
    blood_group = db.Column(db.String(5), nullable=False, index=True)
    units_required = db.Column(db.Integer, nullable=False)
    city = db.Column(db.String(100), nullable=False, index=True)
    urgency = db.Column(db.String(20), default="Normal", index=True)  # Normal, Urgent, Emergency
    emergency = db.Column(db.Boolean, default=False, index=True)
    status = db.Column(db.String(20), default="Pending", index=True)  # Pending, Approved, Accepted, Completed, Rejected, Expired
    admin_notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    hospital = db.relationship("Hospital", back_populates="blood_requests")
    requester = db.relationship("User", foreign_keys=[requester_user_id])
    responses = db.relationship(
        "RequestResponse",
        back_populates="request",
        cascade="all, delete-orphan",
    )

    @property
    def display_hospital_name(self):
        if self.hospital:
            return self.hospital.hospital_name
        return self.hospital_name_override or "Direct Patient Request"


# ===========================
# REQUEST RESPONSE TABLE
# ===========================
class RequestResponse(db.Model):
    __tablename__ = "request_responses"

    id = db.Column(db.Integer, primary_key=True)
    request_id = db.Column(db.Integer, db.ForeignKey("blood_requests.id"), nullable=False, index=True)
    donor_id = db.Column(db.Integer, db.ForeignKey("donors.id"), nullable=False, index=True)
    response = db.Column(db.String(20), default="Pending")
    response_time = db.Column(db.DateTime)

    request = db.relationship("BloodRequest", back_populates="responses")
    donor = db.relationship("Donor", back_populates="responses")


# ===========================
# NOTIFICATION TABLE
# ===========================
class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    donor_id = db.Column(db.Integer, db.ForeignKey("donors.id"), nullable=True, index=True)
    request_id = db.Column(db.Integer, db.ForeignKey("blood_requests.id"), nullable=True)
    title = db.Column(db.String(150), nullable=True)
    message = db.Column(db.Text)
    link = db.Column(db.String(255), nullable=True)
    is_read = db.Column(db.Boolean, default=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    notification_type = db.Column(db.String(40), nullable=False, default="system")

    user = db.relationship("User", back_populates="notifications", foreign_keys=[user_id])
    donor = db.relationship("Donor", back_populates="notifications")
    request = db.relationship("BloodRequest")


# ===========================
# DONATION TABLE
# ===========================
class Donation(db.Model):
    __tablename__ = "donations"

    id = db.Column(db.Integer, primary_key=True)
    donor_id = db.Column(db.Integer, db.ForeignKey("donors.id"), nullable=False, index=True)
    hospital_id = db.Column(db.Integer, db.ForeignKey("hospitals.id"), nullable=False, index=True)
    request_id = db.Column(db.Integer, db.ForeignKey("blood_requests.id"), nullable=True)
    appointment_id = db.Column(db.Integer, db.ForeignKey("appointments.id"), nullable=True)
    donation_date = db.Column(db.Date, index=True)
    units_donated = db.Column(db.Integer, default=1)
    blood_group = db.Column(db.String(5), nullable=True)
    status = db.Column(db.String(20), default="Completed")
    notes = db.Column(db.Text, nullable=True)

    donor = db.relationship("Donor", back_populates="donations")
    hospital = db.relationship("Hospital")
    request = db.relationship("BloodRequest")
    appointment = db.relationship("Appointment", foreign_keys=[appointment_id])


# ===========================
# BLOOD INVENTORY TABLE
# ===========================
class BloodInventory(db.Model):
    __tablename__ = "blood_inventory"

    id = db.Column(db.Integer, primary_key=True)
    hospital_id = db.Column(db.Integer, db.ForeignKey("hospitals.id"), nullable=True, index=True)
    blood_group = db.Column(db.String(5), nullable=False, index=True)
    units_available = db.Column(db.Integer, nullable=False, default=0)
    batch_number = db.Column(db.String(50), nullable=False, unique=True)
    collected_date = db.Column(db.Date, nullable=False)
    expiry_date = db.Column(db.Date, nullable=False, index=True)
    status = db.Column(db.String(20), default="Available", nullable=False, index=True)  # Available, Low, Expired, Depleted
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    hospital = db.relationship("Hospital", back_populates="inventory_items")
    transactions = db.relationship("InventoryTransaction", back_populates="inventory")


# ===========================
# INVENTORY TRANSACTION TABLE
# ===========================
class InventoryTransaction(db.Model):
    __tablename__ = "inventory_transactions"

    id = db.Column(db.Integer, primary_key=True)
    inventory_id = db.Column(db.Integer, db.ForeignKey("blood_inventory.id"), nullable=True)
    hospital_id = db.Column(db.Integer, db.ForeignKey("hospitals.id"), nullable=True, index=True)
    blood_group = db.Column(db.String(5), nullable=False, index=True)
    transaction_type = db.Column(db.String(30), nullable=False)  # Collection, Issue, Expired_Removal, Adjustment
    units = db.Column(db.Integer, nullable=False)
    reference_id = db.Column(db.String(60), nullable=True)
    performed_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    inventory = db.relationship("BloodInventory", back_populates="transactions")
    hospital = db.relationship("Hospital")
    actor = db.relationship("User")


# ===========================
# APPOINTMENT TABLE
# ===========================
class Appointment(db.Model):
    __tablename__ = "appointments"

    id = db.Column(db.Integer, primary_key=True)
    appointment_uid = db.Column(db.String(30), unique=True, nullable=False, index=True)
    donor_id = db.Column(db.Integer, db.ForeignKey("donors.id"), nullable=False, index=True)
    hospital_id = db.Column(db.Integer, db.ForeignKey("hospitals.id"), nullable=False, index=True)
    appointment_date = db.Column(db.Date, nullable=False, index=True)
    time_slot = db.Column(db.String(40), nullable=False)
    status = db.Column(db.String(20), default="Scheduled", nullable=False, index=True)  # Scheduled, Confirmed, Completed, Cancelled
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    donor = db.relationship("Donor", back_populates="appointments")
    hospital = db.relationship("Hospital", back_populates="appointments")


# ===========================
# AUDIT LOG TABLE
# ===========================
class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    action = db.Column(db.String(100), nullable=False, index=True)
    entity_type = db.Column(db.String(50), nullable=True)
    entity_id = db.Column(db.Integer, nullable=True)
    details = db.Column(db.Text, nullable=True)
    ip_address = db.Column(db.String(50), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    user = db.relationship("User")


# ===========================
# SUPPORT TICKET TABLE
# ===========================
class SupportTicket(db.Model):
    __tablename__ = "support_tickets"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), nullable=False)
    subject = db.Column(db.String(200), nullable=False)
    message = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), default="Open", nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    user = db.relationship("User")
