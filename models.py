from database import db
from datetime import datetime


# ===========================
# USER TABLE
# ===========================
class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)

    name = db.Column(db.String(100), nullable=False)

    email = db.Column(db.String(120), unique=True, nullable=False)

    password = db.Column(db.String(255), nullable=False)

    role = db.Column(db.String(20), nullable=False)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    donor = db.relationship(
        "Donor",
        back_populates="user",
        uselist=False
    )

    hospital = db.relationship(
        "Hospital",
        back_populates="user",
        uselist=False
    )


# ===========================
# DONOR TABLE
# ===========================
class Donor(db.Model):
    __tablename__ = "donors"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=False
    )

    blood_group = db.Column(db.String(5), nullable=False)

    age = db.Column(db.Integer)

    gender = db.Column(db.String(20))

    phone = db.Column(db.String(15))

    city = db.Column(db.String(100))
    latitude = db.Column(db.Float, nullable=True)

    longitude = db.Column(db.Float, nullable=True)

    latitude = db.Column(db.Float)

    longitude = db.Column(db.Float)

    address = db.Column(db.Text)

    last_donation_date = db.Column(db.Date)

    available = db.Column(db.Boolean, default=True)

    weight = db.Column(db.Float, nullable=False)

    donated_before = db.Column(
        db.Boolean,
        nullable=False,
        default=False
    )

    user = db.relationship(
        "User",
        back_populates="donor"
    )

    notifications = db.relationship(
        "Notification",
        back_populates="donor"
    )

    donations = db.relationship(
        "Donation",
        back_populates="donor"
    )

    responses = db.relationship(
        "RequestResponse",
        back_populates="donor",
        cascade="all, delete-orphan"
    )

# ===========================
# HOSPITAL TABLE
# ===========================
class Hospital(db.Model):
    __tablename__ = "hospitals"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=False
    )

    hospital_name = db.Column(db.String(150), nullable=False)

    license_number = db.Column(
        db.String(100),
        unique=True
    )

    phone = db.Column(db.String(15))

    city = db.Column(db.String(100))

    latitude = db.Column(db.Float, nullable=True)

    longitude = db.Column(db.Float, nullable=True)

    address = db.Column(db.Text)

    document = db.Column(db.String(255))

    approval_status = db.Column(
        db.String(20),
        default="Pending",
        nullable=False
    )

    user = db.relationship(
        "User",
        back_populates="hospital"
    )

    blood_requests = db.relationship(
        "BloodRequest",
        back_populates="hospital"
    )


# ===========================
# BLOOD REQUEST TABLE
# ===========================
class BloodRequest(db.Model):
    __tablename__ = "blood_requests"

    id = db.Column(db.Integer, primary_key=True)

    hospital_id = db.Column(
        db.Integer,
        db.ForeignKey("hospitals.id"),
        nullable=False
    )

    required_before = db.Column(db.Date)

    blood_group = db.Column(
        db.String(5),
        nullable=False
    )

    units_required = db.Column(
        db.Integer,
        nullable=False
    )

    city = db.Column(
        db.String(100),
        nullable=False
    )

    urgency = db.Column(
        db.String(20)
    )

    # Emergency blood request
    emergency = db.Column(
        db.Boolean,
        default=False
    )

    status = db.Column(
        db.String(20),
        default="Pending"
    )

    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow
    )

    hospital = db.relationship(
        "Hospital",
        back_populates="blood_requests"
    )

    responses = db.relationship(
        "RequestResponse",
        back_populates="request",
        cascade="all, delete-orphan"
    )
    

# ===========================
# REQUEST RESPONSE TABLE
# ===========================
class RequestResponse(db.Model):
    __tablename__ = "request_responses"

    id = db.Column(db.Integer, primary_key=True)

    request_id = db.Column(
        db.Integer,
        db.ForeignKey("blood_requests.id"),
        nullable=False
    )

    donor_id = db.Column(
        db.Integer,
        db.ForeignKey("donors.id"),
        nullable=False
    )

    response = db.Column(
        db.String(20),
        default="Pending"
    )

    response_time = db.Column(db.DateTime)

    request = db.relationship(
        "BloodRequest",
        back_populates="responses"
    )

    donor = db.relationship(
        "Donor",
        back_populates="responses"
    )


# ===========================
# NOTIFICATION TABLE
# ===========================
class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)

    donor_id = db.Column(
        db.Integer,
        db.ForeignKey("donors.id"),
        nullable=False
    )

    request_id = db.Column(
        db.Integer,
        db.ForeignKey("blood_requests.id"),
        nullable=False
    )

    message = db.Column(db.Text)

    is_read = db.Column(
        db.Boolean,
        default=False
    )

    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow
    )

    donor = db.relationship(
        "Donor",
        back_populates="notifications"
    )
    request = db.relationship("BloodRequest")
    
    notification_type = db.Column(
    db.String(30),
    nullable=False
)

# ===========================
# DONATION TABLE
# ===========================
class Donation(db.Model):
    __tablename__ = "donations"

    id = db.Column(db.Integer, primary_key=True)

    donor_id = db.Column(
        db.Integer,
        db.ForeignKey("donors.id"),
        nullable=False
    )

    hospital_id = db.Column(
        db.Integer,
        db.ForeignKey("hospitals.id"),
        nullable=False
    )

    request_id = db.Column(
        db.Integer,
        db.ForeignKey("blood_requests.id"),
        nullable=False
    )

    donation_date = db.Column(db.Date)

    status = db.Column(
        db.String(20),
        default="Completed"
    )

    donor = db.relationship(
        "Donor",
        back_populates="donations"
    )

    hospital = db.relationship("Hospital")

    request = db.relationship("BloodRequest")