from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    session
)
from datetime import datetime,date,timedelta
from math import radians, sin, cos, sqrt, atan2
from config import Config
from sqlalchemy import func
from database import db
from geopy.geocoders import Nominatim
from models import *
from sqlalchemy import or_
from sqlalchemy.orm import aliased
from sqlalchemy import func, extract
import os

from werkzeug.utils import secure_filename
from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)

app = Flask(__name__)
app.config.from_object(Config)

db.init_app(app)

with app.app_context():
    db.create_all()
    print("[+] All tables created successfully!")



UPLOAD_FOLDER = "uploads/hospital_docs"

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
# =========================================================
# HOME
# =========================================================



# =========================================================
# AUTOMATIC CITY LOCATION
# =========================================================

def get_city_coordinates(city):

    if not city:
        return None, None

    try:
        geolocator = Nominatim(
            user_agent="BloodConnect"
        )

        location = geolocator.geocode(
            city + ", India"
        )

        if location:
            return location.latitude, location.longitude

    except Exception as e:
        print("Location error:", e)

    return None, None


# =========================================================
# HOSPITAL APPROVAL DECORATOR
# =========================================================

from functools import wraps

def hospital_approved_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):

        if "user_id" not in session:
            return redirect(url_for("login"))

        hospital = Hospital.query.filter_by(
            user_id=session["user_id"]
        ).first()

        if hospital is None:
            return redirect(url_for("hospital_profile"))

        if hospital.approval_status != "Approved":
            flash("Your hospital account is not approved.", "warning")
            session.clear()
            return redirect(url_for("login"))

        return f(*args, **kwargs)

    return decorated_function



@app.route("/")
def home():
    return render_template("index.html")

# ==========================
# ABOUT PAGE
# ==========================

@app.route("/about")
def about():
    return render_template("about.html")


# ==========================
# FIND BLOOD PAGE
# ==========================

@app.route("/find-blood")
def find_blood():

    blood_group = request.args.get("blood_group")
    city = request.args.get("city")

    donors = []

    if blood_group and city:

        # Get coordinates of searched city
        search_latitude, search_longitude = get_city_coordinates(city)

        matching_donors = Donor.query.filter(
            Donor.available == True,
            Donor.blood_group == blood_group,
            Donor.city.ilike(f"%{city}%")
        ).all()

        # Calculate distance from searched city to each donor
        for donor in matching_donors:

            donor.distance = None

            if (
                search_latitude is not None
                and search_longitude is not None
                and donor.latitude is not None
                and donor.longitude is not None
            ):

                lat1 = radians(float(search_latitude))
                lon1 = radians(float(search_longitude))

                lat2 = radians(float(donor.latitude))
                lon2 = radians(float(donor.longitude))

                dlat = lat2 - lat1
                dlon = lon2 - lon1

                a = (
                    sin(dlat / 2) ** 2
                    + cos(lat1)
                    * cos(lat2)
                    * sin(dlon / 2) ** 2
                )

                c = 2 * atan2(
                    sqrt(a),
                    sqrt(1 - a)
                )

                earth_radius = 6371

                donor.distance = earth_radius * c

        # Sort nearest donors first
        matching_donors.sort(
            key=lambda donor: (
                donor.distance is None,
                donor.distance
                if donor.distance is not None
                else float("inf")
            )
        )
        donors = matching_donors
        print(donors,"000000000000")

    return render_template(
        "find_blood.html",
        donors=donors
    )
@app.route("/send-donor-request/<int:donor_id>")
def send_donor_request(donor_id):

    # Login check
    if "user_id" not in session:
        flash("Please login first.", "warning")
        return redirect(url_for("login"))

    # Only hospital can send blood request
    if session.get("role") != "hospital":
        flash("Only hospitals can send blood requests.", "danger")
        return redirect(url_for("find_blood"))

    # Find hospital
    hospital = Hospital.query.filter_by(
        user_id=session["user_id"]
    ).first()

    if hospital is None:
        flash("Please complete your hospital profile first.", "warning")
        return redirect(url_for("hospital_profile"))

    # Find donor
    donor = Donor.query.get_or_404(donor_id)

    # Check donor availability
    if not donor.available:
        flash("This donor is currently unavailable.", "warning")
        return redirect(url_for("find_blood"))

    # Find the hospital's latest pending blood request
    blood_request = BloodRequest.query.filter_by(
        hospital_id=hospital.id,
        status="Pending"
    ).order_by(
        BloodRequest.created_at.desc()
    ).first()

    if blood_request is None:
        flash(
            "Please create a blood request before contacting a donor.",
            "warning"
        )
        return redirect(url_for("find_blood"))

    # Make sure blood group matches
    if donor.blood_group != blood_request.blood_group:
        flash(
            "This donor does not match the required blood group.",
            "warning"
        )
        return redirect(url_for("find_blood"))

    # Prevent duplicate request
    existing = RequestResponse.query.filter_by(
        request_id=blood_request.id,
        donor_id=donor.id
    ).first()

    if existing:
        flash(
            "You have already sent a request to this donor.",
            "warning"
        )
        return redirect(url_for("find_blood"))

    # Create response record
    response = RequestResponse(
        request_id=blood_request.id,
        donor_id=donor.id,
        response="Pending"
    )

    db.session.add(response)

    # Create donor notification
    notification = Notification(
        donor_id=donor.id,
        request_id=blood_request.id,
        message=(
            f"Your blood group {donor.blood_group} is required by "
            f"{hospital.hospital_name} in {blood_request.city}."
        ),
        notification_type="blood_request"
    )

    db.session.add(notification)

    db.session.commit()

    flash(
        "Blood request sent successfully to the donor!",
        "success"
    )

    return redirect(url_for("find_blood"))
# =========================================================
# REGISTER
# =========================================================

@app.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":

        name = request.form.get("name")
        email = request.form.get("email")
        password = request.form.get("password")
        confirm_password = request.form.get("confirm_password")
        role = request.form.get("role")

        # Password validation
        if password != confirm_password:
            flash("Passwords do not match!", "danger")
            return redirect(url_for("register"))

        # Email already exists?
        existing_user = User.query.filter_by(email=email).first()

        if existing_user:
            flash("Email already registered!", "danger")
            return redirect(url_for("register"))

        # Hash password
        hashed_password = generate_password_hash(password)

        # Create user
        new_user = User(
            name=name,
            email=email,
            password=hashed_password,
            role=role
        )

        db.session.add(new_user)
        db.session.commit()

        flash("Registration Successful! Please Login.", "success")

        return redirect(url_for("login"))

    return render_template("auth/register.html")


# =========================================================
# LOGIN
# =========================================================

@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        email = request.form.get("email")
        password = request.form.get("password")

        user = User.query.filter_by(email=email).first()

        # User not found
        if not user:
            flash("Invalid Email or Password!", "danger")
            return redirect(url_for("login"))

        # Password incorrect
        if not check_password_hash(user.password, password):
            flash("Invalid Email or Password!", "danger")
            return redirect(url_for("login"))

        # -----------------------------
        # DONOR
        # -----------------------------
        if user.role == "donor":

            session["user_id"] = user.id
            session["name"] = user.name
            session["role"] = user.role

            donor = Donor.query.filter_by(user_id=user.id).first()

            if donor:
                return redirect(url_for("donor_dashboard"))
            else:
                return redirect(url_for("donor_profile"))

        # -----------------------------
        # HOSPITAL
        # -----------------------------
        elif user.role == "hospital":

            hospital = Hospital.query.filter_by(
                user_id=user.id
            ).first()

            # Profile not completed
            if hospital is None:

                session["user_id"] = user.id
                session["name"] = user.name
                session["role"] = user.role

                return redirect(url_for("hospital_profile"))

            # Pending
            if hospital.approval_status == "Pending":

                flash(
                    "Your hospital account is waiting for admin approval.",
                    "warning"
                )

                return redirect(url_for("login"))

            # Rejected
            if hospital.approval_status == "Rejected":

                flash(
                    "Your hospital registration has been rejected by the admin.",
                    "danger"
                )

                return redirect(url_for("login"))

            # Approved
            session["user_id"] = user.id
            session["name"] = user.name
            session["role"] = user.role

            return redirect(url_for("hospital_dashboard"))

        # -----------------------------
        # ADMIN
        # -----------------------------
        elif user.role == "admin":

            session["user_id"] = user.id
            session["name"] = user.name
            session["role"] = user.role

            return redirect(url_for("admin_dashboard"))

    return render_template("auth/login.html")


# =========================================================
# DONOR PROFILE
# =========================================================

@app.route("/donor/profile", methods=["GET", "POST"])
def donor_profile():

    if "user_id" not in session:
        flash("Please login first.", "warning")
        return redirect(url_for("login"))

    # Get the logged-in user's donor profile
    donor = Donor.query.filter_by(
        user_id=session["user_id"]
    ).first()

    if request.method == "POST":

        blood_group = request.form.get("blood_group")
        age = request.form.get("age")
        gender = request.form.get("gender")
        weight = request.form.get("weight")
        phone = request.form.get("phone")
        city = request.form.get("city")
        address = request.form.get("address")

        donated_before = request.form.get("donated_before")
        last_donation_date = request.form.get("last_donation_date")
        available = request.form.get("available")

        # Server-side validation
        if not all([
            blood_group,
            age,
            gender,
            weight,
            phone,
            city,
            address
        ]):
            flash("Please fill all required fields.", "danger")
            return redirect(url_for("donor_profile"))

        if donated_before == "yes" and not last_donation_date:
            flash(
                "Please select your last donation date.",
                "danger"
            )
            return redirect(url_for("donor_profile"))

        # Prevent duplicate profile
        if donor:
            flash(
                "Your profile is already completed.",
                "warning"
            )
            return redirect(url_for("donor_dashboard"))

        donor = Donor(
            user_id=session["user_id"],
            blood_group=blood_group,
            age=age,
            gender=gender,
            weight=weight,
            phone=phone,
            city=city,
            address=address,
            donated_before=True if donated_before == "yes" else False,
            last_donation_date=(
                last_donation_date
                if donated_before == "yes"
                else None
            ),
            available=True if available == "yes" else False
        )

        db.session.add(donor)
        db.session.commit()

        flash(
            "Profile completed successfully!",
            "success"
        )

        return redirect(url_for("donor_dashboard"))

    # GET request
    return render_template(
        "donor/profile.html",
        donor=donor
    )
#=============================================
#EDIT DONOR_PROFILE
#==========================
@app.route("/donor/edit-profile", methods=["GET", "POST"])
def edit_donor_profile():

    if "user_id" not in session:
        flash("Please login first.", "warning")
        return redirect(url_for("login"))

    donor = Donor.query.filter_by(
        user_id=session["user_id"]
    ).first()

    if donor is None:
        flash(
            "Please complete your profile first.",
            "warning"
        )
        return redirect(url_for("donor_profile"))

    if request.method == "POST":

        donor.blood_group = request.form.get("blood_group")
        donor.age = request.form.get("age")
        donor.gender = request.form.get("gender")
        donor.weight = request.form.get("weight")
        donor.phone = request.form.get("phone")
        donor.city = request.form.get("city")
        donor.latitude, donor.longitude = get_city_coordinates(donor.city)
        donor.address = request.form.get("address")


        # Donor location coordinates
        latitude = request.form.get("latitude")
        longitude = request.form.get("longitude")

        donor.latitude = (
            float(latitude) if latitude else None
        )

        donor.longitude = (
            float(longitude) if longitude else None
        )

        donated_before = request.form.get("donated_before")

        donor.donated_before = (
            True if donated_before == "yes" else False
        )

        if donated_before == "yes":

            last_date = request.form.get("last_donation_date")

            if last_date:
                donor.last_donation_date = datetime.strptime(
                    last_date,
                    "%Y-%m-%d"
                ).date()
            else:
                donor.last_donation_date = None

        else:
            donor.last_donation_date = None

        available = request.form.get("available")

        donor.available = (
            True if available == "yes" else False
        )

        db.session.commit()

        flash(
            "Profile updated successfully.",
            "success"
        )

        return redirect(url_for("donor_dashboard"))

    return render_template(
        "donor/edit_profile.html",
        donor=donor
    )


# =========================================================
# DONOR DASHBOARD
# =========================================================
@app.route("/donor/dashboard")
def donor_dashboard():

    if "user_id" not in session:
        return redirect(url_for("login"))

    donor = Donor.query.filter_by(
        user_id=session["user_id"]
    ).first()

    if donor is None:
        flash("Please complete your donor profile first.", "warning")
        return redirect(url_for("donor_profile"))

    # Available Blood Requests
    requests = BloodRequest.query.filter(
        BloodRequest.status.notin_(["Completed", "Expired"]),
        BloodRequest.blood_group == donor.blood_group
    ).order_by(
        BloodRequest.emergency.desc(),
        BloodRequest.created_at.desc()
    ).all()

    # Statistics
    total_donations = Donation.query.filter_by(
        donor_id=donor.id
    ).count()

    unread_notifications = Notification.query.filter_by(
        donor_id=donor.id,
        is_read=False
    ).count()

    # -----------------------------------
    # DONOR ELIGIBILITY COUNTDOWN
    # -----------------------------------

    eligibility_days = 56

    days_remaining = 0
    next_eligible_date = None
    eligible_to_donate = True

    if donor.last_donation_date:

        next_eligible_date = (
            donor.last_donation_date +
            timedelta(days=eligibility_days)
        )

        days_remaining = (
            next_eligible_date - date.today()
        ).days

        if days_remaining > 0:
            eligible_to_donate = False
        else:
            days_remaining = 0
            eligible_to_donate = True

    return render_template(
        "donor/dashboard.html",
        donor=donor,
        requests=requests,
        total_donations=total_donations,
        unread_notifications=unread_notifications,
        days_remaining=days_remaining,
        next_eligible_date=next_eligible_date,
        eligible_to_donate=eligible_to_donate
    )
    # =========================================================
# LEADERBOARD
# =========================================================

@app.route("/leaderboard")
def leaderboard():

    donors = db.session.query(
        Donor,
        func.count(Donation.id).label("donation_count")
    ).outerjoin(
        Donation,
        Donor.id == Donation.donor_id
    ).group_by(
        Donor.id
    ).order_by(
        func.count(Donation.id).desc()
    ).limit(10).all()

    return render_template(
        "leaderboard.html",
        donors=donors
    )
@app.route("/donor/accept-request/<int:request_id>")
def accept_donor_request(request_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    donor = Donor.query.filter_by(
        user_id=session["user_id"]
    ).first()

    if donor is None:
        flash(
            "Please complete your donor profile first.",
            "warning"
        )
        return redirect(url_for("donor_profile"))
           


    request_obj = BloodRequest.query.get_or_404(request_id)

    # Check blood group
    if donor.blood_group != request_obj.blood_group:
        flash(
            "Your blood group does not match this request.",
            "danger"
        )
        return redirect(url_for("donor_notifications"))

    # Check availability
    if not donor.available:
        flash(
            "You are currently unavailable for donation.",
            "warning"
        )
        return redirect(url_for("donor_notifications"))

    # Check if already responded
    existing = RequestResponse.query.filter_by(
        donor_id=donor.id,
        request_id=request_id
    ).first()

    if existing:
        flash(
            "You have already responded to this request.",
            "warning"
        )
        return redirect(url_for("donor_dashboard"))

    # Create accepted response
    response = RequestResponse(
        donor_id=donor.id,
        request_id=request_id,
        response="Accepted",
        response_time=datetime.utcnow()
    )

    db.session.add(response)

    # Mark notification as read
    notification = Notification.query.filter_by(
        donor_id=donor.id,
        request_id=request_id
    ).first()

    if notification:
        notification.is_read = True

    db.session.commit()

    flash(
        "Blood request accepted successfully!",
        "success"
    )

    return redirect(url_for("donor_dashboard"))

@app.route("/donor/active-request")
@app.route("/donor/notifications")
def donor_notifications():

    if "user_id" not in session:
        return redirect(url_for("login"))

    donor = Donor.query.filter_by(
        user_id=session["user_id"]
    ).first()

    if donor is None:
        flash(
            "Please complete your donor profile first.",
            "warning"
        )
        return redirect(url_for("donor_profile"))

    notifications = Notification.query.filter_by(
        donor_id=donor.id
    ).order_by(
        Notification.created_at.desc()
    ).all()

    return render_template(
        "donor/notifications.html",
        notifications=notifications
    )
# =========================================================
# HOSPITAL PROFILE
# =========================================================
@app.route("/hospital/profile", methods=["GET", "POST"])
def hospital_profile():

    if "user_id" not in session:
        flash("Please login first.", "warning")
        return redirect(url_for("login"))

    # Check existing hospital profile
    existing_profile = Hospital.query.filter_by(
        user_id=session["user_id"]
    ).first()

    if existing_profile:

        # Waiting for admin approval
        if existing_profile.approval_status == "Pending":
            flash(
                "Your hospital account is waiting for admin approval.",
                "warning"
            )
            return redirect(url_for("login"))

        # Approved
        if existing_profile.approval_status == "Approved":
            return redirect(url_for("hospital_dashboard"))

        # Rejected
        if existing_profile.approval_status == "Rejected":
            flash(
                "Your hospital registration was rejected.",
                "danger"
            )
            return redirect(url_for("edit_hospital_profile"))

    # Save new profile
    if request.method == "POST":

        hospital_name = request.form.get("hospital_name")
        license_number = request.form.get("license_number")
        phone = request.form.get("phone")
        city = request.form.get("city")
        address = request.form.get("address")

        if not all([
            hospital_name,
            license_number,
            phone,
            city,
            address
        ]):
            flash("Please fill all required fields.", "danger")
            return render_template("hospital/profile.html")

        # Check duplicate license
        existing_license = Hospital.query.filter_by(
            license_number=license_number
        ).first()

        if existing_license:
            flash(
                "This license number is already registered.",
                "danger"
            )
            return render_template("hospital/profile.html")

        hospital = Hospital(
            user_id=session["user_id"],
            hospital_name=hospital_name,
            license_number=license_number,
            phone=phone,
            city=city,
            address=address,
            approval_status="Pending"
        )

        db.session.add(hospital)
        db.session.commit()

        flash(
            "Hospital profile submitted successfully. Please wait for admin approval.",
            "success"
        )

        return redirect(url_for("login"))

    return render_template("hospital/profile.html")


# =========================================================
# EDIT HOSPITAL PROFILE
# =========================================================
@app.route("/hospital/edit-profile", methods=["GET", "POST"])
def edit_hospital_profile():

    if "user_id" not in session:
        flash("Please login first.", "warning")
        return redirect(url_for("login"))

    hospital = Hospital.query.filter_by(
        user_id=session["user_id"]
    ).first()

    if hospital is None:
        flash(
            "Please complete your hospital profile first.",
            "warning"
        )
        return redirect(url_for("hospital_profile"))

    if request.method == "POST":

        hospital.hospital_name = request.form.get("hospital_name")
        hospital.license_number = request.form.get("license_number")
        hospital.phone = request.form.get("phone")
        hospital.city = request.form.get("city")
        hospital.latitude, hospital.longitude = get_city_coordinates(city)
        hospital.address = request.form.get("address")

        # Hospital location coordinates
        latitude = request.form.get("latitude")
        longitude = request.form.get("longitude")

        hospital.latitude = (
            float(latitude) if latitude else None
        )

        hospital.longitude = (
            float(longitude) if longitude else None
        )

        db.session.commit()

        flash(
            "Hospital profile updated successfully.",
            "success"
        )

        return redirect(url_for("hospital_dashboard"))

    return render_template(
        "hospital/edit_profile.html",
        hospital=hospital
    )


# =========================================================
# HOSPITAL DASHBOARD
# =========================================================
@app.route("/hospital/dashboard")
@hospital_approved_required
def hospital_dashboard():

    hospital = Hospital.query.filter_by(
        user_id=session["user_id"]
    ).first()

    if hospital is None:
        flash(
            "Please complete your hospital profile first.",
            "warning"
        )
        return redirect(url_for("hospital_profile"))

    requests = BloodRequest.query.filter(
        BloodRequest.hospital_id == hospital.id
    ).order_by(
        BloodRequest.created_at.desc()
    ).all()

    # Mark expired requests
    today = date.today()

    for blood_request in requests:
        if (
            blood_request.required_before
            and blood_request.required_before < today
            and blood_request.status not in ["Completed", "Expired"]
        ):
            blood_request.status = "Expired"

    db.session.commit()

    # Active requests
    active_requests = BloodRequest.query.filter(
        BloodRequest.hospital_id == hospital.id,
        BloodRequest.status.notin_(["Completed", "Expired"])
    ).count()

    # Completed donations
    completed_donations = Donation.query.filter_by(
        hospital_id=hospital.id
    ).count()

    # Accepted donors
    accepted_donors = RequestResponse.query.join(
        BloodRequest
    ).filter(
        BloodRequest.hospital_id == hospital.id,
        RequestResponse.response == "Accepted"
    ).count()

    return render_template(
        "hospital/dashboard.html",
        hospital=hospital,
        requests=requests,
        active_requests=active_requests,
        completed_donations=completed_donations,
        accepted_donors=accepted_donors
    )

@app.route("/hospital/create-request", methods=["GET", "POST"])
@hospital_approved_required
def create_request():

    if "user_id" not in session:
        return redirect(url_for("login"))

    hospital = Hospital.query.filter_by(
        user_id=session["user_id"]
    ).first()

    # Check hospital exists
    if hospital is None:
        flash(
            "Please complete your hospital profile first.",
            "warning"
        )
        return redirect(url_for("hospital_profile"))

    # Check approval
    if hospital.approval_status != "Approved":
        flash(
            "Your hospital account has not been approved yet.",
            "warning"
        )
        return redirect(url_for("login"))

    if request.method == "POST":

        blood_group = request.form.get("blood_group")
        units_required = request.form.get("units_required")
        city = request.form.get("city")
        urgency = request.form.get("urgency")
        required_before = request.form.get("required_before")

        # Emergency request
        emergency = request.form.get("emergency") == "on"

        # Validation
        if not all([
            blood_group,
            units_required,
            city,
            urgency,
            required_before
        ]):
            flash(
                "Please fill all required fields.",
                "danger"
            )
            return redirect(url_for("create_request"))

        # Create blood request
        request_obj = BloodRequest(
            hospital_id=hospital.id,
            blood_group=blood_group,
            units_required=int(units_required),
            city=city,
            urgency=urgency,
            emergency=emergency,
            required_before=required_before,
            status="Pending"
        )

        db.session.add(request_obj)
        db.session.commit()

        # -----------------------------------
        # AUTOMATIC DONOR MATCHING
        # -----------------------------------

        matching_donors = Donor.query.filter(
            Donor.blood_group == blood_group,
            Donor.city.ilike(f"%{city}%"),
            Donor.available == True
        ).all()

        # Send notification to matching donors
        for donor in matching_donors:

            notification = Notification(
                donor_id=donor.id,
                request_id=request_obj.id,
                message=(
                    f"{'🚨 EMERGENCY: ' if emergency else ''}"
                    f"Blood request: {blood_group} blood "
                    f"is required in {city}. "
                    f"Required units: {units_required}."
                ),
                is_read=False,
                notification_type="Blood Request"
            )

            db.session.add(notification)

        db.session.commit()

        flash(
            f"Blood request created successfully! "
            f"{len(matching_donors)} matching donor(s) notified.",
            "success"
        )

        return redirect(url_for("hospital_dashboard"))

    return render_template(
        "hospital/create_request.html"
    )
@app.route("/hospital/request/<int:request_id>/responses")
@hospital_approved_required
def view_responses(request_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    hospital = Hospital.query.filter_by(
        user_id=session["user_id"]
    ).first()

    if hospital is None:
        flash(
            "Please complete your hospital profile first.",
            "warning"
        )
        return redirect(url_for("hospital_profile"))

    request_obj = BloodRequest.query.get_or_404(request_id)

    # Make sure this request belongs to the logged-in hospital
    if request_obj.hospital_id != hospital.id:
        flash(
            "Unauthorized Access",
            "danger"
        )
        return redirect(url_for("hospital_dashboard"))

    responses = RequestResponse.query.filter(
        RequestResponse.request_id == request_id,
        RequestResponse.response.in_(["Accepted", "Completed"])
    ).all()

    return render_template(
        "hospital/view_responses.html",
        request=request_obj,
        responses=responses
    )
@app.route("/hospital/complete-donation/<int:response_id>", methods=["GET", "POST"])
@hospital_approved_required
def complete_donation(response_id):

    # -----------------------------
    # Login Check
    # -----------------------------
    if "user_id" not in session:
        flash("Please login first.", "warning")
        return redirect(url_for("login"))

    hospital = Hospital.query.filter_by(
        user_id=session["user_id"]
    ).first()

    if hospital is None:
        flash("Complete your hospital profile first.", "warning")
        return redirect(url_for("hospital_profile"))

    response = RequestResponse.query.get_or_404(response_id)

    request_obj = response.request

    donor = response.donor

    # -----------------------------
    # Security Check
    # -----------------------------
    if request_obj.hospital_id != hospital.id:

        flash("Unauthorized access.", "danger")
        return redirect(url_for("hospital_dashboard"))

    # -----------------------------
    # GET Request
    # -----------------------------
    if request.method == "GET":

        return render_template(
            "hospital/confirm_completion.html",
            response=response
        )

    # -----------------------------
    # Already Completed?
    # -----------------------------
    if request_obj.status == "Completed":

        flash("This donation has already been completed.", "warning")

        return redirect(
            url_for(
                "view_responses",
                request_id=request_obj.id
            )
        )

    # -----------------------------
    # Prevent Duplicate Donation Record
    # -----------------------------
    existing = Donation.query.filter_by(
        request_id=request_obj.id,
        donor_id=donor.id
    ).first()

    if existing:

        flash(
            "Donation has already been recorded.",
            "warning"
        )

        return redirect(
            url_for(
                "view_responses",
                request_id=request_obj.id
            )
        )

    # -----------------------------
    # Create Donation Record
    # -----------------------------
    donation = Donation(

        donor_id=donor.id,

        hospital_id=hospital.id,

        request_id=request_obj.id,

        donation_date=date.today(),

        status="Completed"

    )

    db.session.add(donation)

    # -----------------------------
    # Update Blood Request
    # -----------------------------
    request_obj.status = "Completed"

    # -----------------------------
    # Update Response
    # -----------------------------
    response.response = "Completed"

    # -----------------------------
    # Update Donor
    # -----------------------------
    donor.last_donation_date = date.today()

    donor.donated_before = True

    donor.available = False

    # -----------------------------
    # Cancel Other Accepted Donors
    # -----------------------------
    other_responses = RequestResponse.query.filter(
        RequestResponse.request_id == request_obj.id,
        RequestResponse.id != response.id,
        RequestResponse.response == "Accepted"
    ).all()

    for r in other_responses:
        r.response = "Cancelled"

    # -----------------------------
    # Create Notification
    # -----------------------------
    donor_notification = Notification(

        donor_id=donor.id,

        request_id=request_obj.id,

        message=f"Your blood donation at {hospital.hospital_name} has been completed successfully. Thank you for saving a life! ❤️",

        notification_type="donation_completed"

    )

    db.session.add(donor_notification)

    # -----------------------------
    # Save Changes
    # -----------------------------
    db.session.commit()

    flash(
        "Donation marked as completed successfully.",
        "success"
    )

    return redirect(
        url_for(
            "view_responses",
            request_id=request_obj.id
        )
    )



@app.route("/hospital/upload-document", methods=["GET", "POST"])
def upload_document():

    if "user_id" not in session:
        flash("Please login first.", "danger")
        return redirect(url_for("login"))

    if session.get("role") != "hospital":
        flash("Unauthorized access.", "danger")
        return redirect(url_for("login"))

    hospital = Hospital.query.filter_by(user_id=session["user_id"]).first()

    if not hospital:
        flash("Hospital profile not found.", "danger")
        return redirect(url_for("hospital_dashboard"))

    if request.method == "POST":

        file = request.files.get("document")

        if not file or file.filename == "":
            flash("Please select a file.", "warning")
            return redirect(request.url)

        filename = f"{hospital.id}_{secure_filename(file.filename)}"

        filepath = os.path.join(app.config["UPLOAD_FOLDER"], filename)

        file.save(filepath)

        hospital.document = filename

        db.session.commit()

        flash("Document uploaded successfully.", "success")

        return redirect(url_for("hospital_dashboard"))

    return render_template(
        "hospital/upload_document.html",
        hospital=hospital
    )



# =========================================================
# ADMIN DASHBOARD
# =========================================================

@app.route("/admin/dashboard")
def admin_dashboard():

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "admin":
        flash("Unauthorized Access", "danger")
        return redirect(url_for("home"))

    total_donors = Donor.query.count()

    total_hospitals = Hospital.query.count()

    active_requests = BloodRequest.query.filter(
        BloodRequest.status.notin_(["Completed", "Expired"])
    ).count()

    completed_donations = Donation.query.filter_by(
        status="Completed"
    ).count()

    blood_groups = [
        "A+", "A-", "B+", "B-",
        "AB+", "AB-", "O+", "O-"
    ]

    blood_group_counts = {}

    for blood_group in blood_groups:
        blood_group_counts[blood_group] = Donor.query.filter_by(
            blood_group=blood_group
        ).count()

    return render_template(
        "admin/dashboard.html",
        total_donors=total_donors,
        total_hospitals=total_hospitals,
        active_requests=active_requests,
        completed_donations=completed_donations,
        blood_group_counts=blood_group_counts
    )
    # =========================
    # Dashboard Statistics
    # =========================

    total_donors = Donor.query.count()

    total_hospitals = Hospital.query.count()

    total_requests = BloodRequest.query.count()

    completed_donations = Donation.query.count()

    pending_requests = BloodRequest.query.filter_by(
        status="Pending"
    ).count()

    accepted_requests = BloodRequest.query.filter_by(
        status="Accepted"
    ).count()

    available_donors = Donor.query.filter_by(
        available=True
    ).count()

    approved_hospitals = Hospital.query.filter_by(
         approval_status="Approved"
    ).count()

    # =========================
    # Recent Activity
    # =========================

    recent_requests = BloodRequest.query.order_by(
        BloodRequest.created_at.desc()
    ).limit(5).all()

    recent_donations = Donation.query.order_by(
        Donation.donation_date.desc()
    ).limit(5).all()

    recent_donors = Donor.query.order_by(
        Donor.id.desc()
    ).limit(5).all()

    # =========================
    # Blood Group Distribution
    # =========================

    blood_group_data = db.session.query(
        Donor.blood_group,
        func.count(Donor.id)
    ).group_by(
        Donor.blood_group
    ).all()

    blood_labels = [row[0] for row in blood_group_data]
    blood_counts = [row[1] for row in blood_group_data]

    # =========================
    # Monthly Donations
    # =========================

    donation_data = db.session.query(
        extract("month", Donation.donation_date),
        func.count(Donation.id)
    ).group_by(
        extract("month", Donation.donation_date)
    ).all()

    donation_months = [int(row[0]) for row in donation_data]
    donation_counts = [row[1] for row in donation_data]

    # =========================
    # Monthly Requests
    # =========================

    request_data = db.session.query(
        extract("month", BloodRequest.created_at),
        func.count(BloodRequest.id)
    ).group_by(
        extract("month", BloodRequest.created_at)
    ).all()

    request_months = [int(row[0]) for row in request_data]
    request_counts = [row[1] for row in request_data]

    return render_template(

        "admin/dashboard.html",

        total_donors=total_donors,
        total_hospitals=total_hospitals,
        total_requests=total_requests,
        completed_donations=completed_donations,

        pending_requests=pending_requests,
        accepted_requests=accepted_requests,
        available_donors=available_donors,
        approved_hospitals=approved_hospitals,

        recent_requests=recent_requests,
        recent_donations=recent_donations,
        recent_donors=recent_donors,

        blood_labels=blood_labels,
        blood_counts=blood_counts,

        donation_months=donation_months,
        donation_counts=donation_counts,

        request_months=request_months,
        request_counts=request_counts

    )


@app.route("/admin/donors")
def admin_donors():

    # ---------------------------------
    # Login Required
    # ---------------------------------
    if "user_id" not in session:
        flash("Please login first.", "warning")
        return redirect(url_for("login"))

    # ---------------------------------
    # Admin Access Only
    # ---------------------------------
    if session.get("role") != "admin":
        flash("Unauthorized Access!", "danger")
        return redirect(url_for("home"))

    # ---------------------------------
    # Search & Filter
    # ---------------------------------
    search = request.args.get("search", "").strip()
    blood_group = request.args.get("blood_group", "").strip()

    # Pagination
    page = request.args.get("page", 1, type=int)
    per_page = 10

    # ---------------------------------
    # Base Query
    # ---------------------------------
    query = Donor.query.join(User)

    # Search by name/email
    if search:
        query = query.filter(
            or_(
                User.name.ilike(f"%{search}%"),
                User.email.ilike(f"%{search}%")
            )
        )

    # Filter by blood group
    if blood_group:
        query = query.filter(Donor.blood_group == blood_group)

    # Latest donors first
    query = query.order_by(Donor.id.desc())

    # Pagination
    donors = query.paginate(
        page=page,
        per_page=per_page,
        error_out=False
    )

    blood_groups = [
        "A+",
        "A-",
        "B+",
        "B-",
        "AB+",
        "AB-",
        "O+",
        "O-"
    ]

    return render_template(
        "admin/donors.html",
        donors=donors,
        search=search,
        blood_group=blood_group,
        blood_groups=blood_groups
    )


@app.route("/admin/donor/<int:donor_id>")
def admin_view_donor(donor_id):

    # Login Check
    if "user_id" not in session:
        return redirect(url_for("login"))

    # Admin Check
    if session.get("role") != "admin":
        flash("Unauthorized Access!", "danger")
        return redirect(url_for("home"))

    donor = Donor.query.get_or_404(donor_id)

    return render_template(
        "admin/view_donor.html",
        donor=donor
    )



from flask import send_from_directory
import os

@app.route("/admin/hospital-document/<int:hospital_id>")
def view_hospital_document(hospital_id):

    if "user_id" not in session or session.get("role") != "admin":
        return redirect(url_for("login"))

    hospital = Hospital.query.get_or_404(hospital_id)

    if not hospital.document:
        flash("No document uploaded.", "warning")
        return redirect(url_for("manage_hospitals"))

    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        hospital.document
    )




@app.route("/admin/delete-donor/<int:donor_id>")
def delete_donor(donor_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "admin":
        flash("Unauthorized Access!", "danger")
        return redirect(url_for("home"))

    donor = Donor.query.get_or_404(donor_id)

    user = donor.user

    try:

        db.session.delete(donor)

        db.session.delete(user)

        db.session.commit()

        flash("Donor deleted successfully.", "success")

    except Exception as e:

        db.session.rollback()

        flash(f"Error: {e}", "danger")

    return redirect(url_for("admin_donors"))


@app.route("/admin/hospitals")
def admin_hospitals():

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "admin":
        flash("Unauthorized Access!", "danger")
        return redirect(url_for("home"))

    search = request.args.get("search", "").strip()

    page = request.args.get("page", 1, type=int)

    per_page = 10

    query = Hospital.query.join(User)

    if search:

        query = query.filter(
            or_(
                User.name.ilike(f"%{search}%"),
                User.email.ilike(f"%{search}%"),
                Hospital.hospital_name.ilike(f"%{search}%"),
                Hospital.city.ilike(f"%{search}%")
            )
        )

    hospitals = query.order_by(Hospital.id.desc()).paginate(
        page=page,
        per_page=per_page,
        error_out=False
    )

    return render_template(
        "admin/hospitals.html",
        hospitals=hospitals,
        search=search
    )


@app.route("/admin/requests")
def admin_requests():

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "admin":
        flash("Unauthorized Access!", "danger")
        return redirect(url_for("home"))

    search = request.args.get("search", "").strip()
    status = request.args.get("status", "").strip()
    blood_group = request.args.get("blood_group", "").strip()

    page = request.args.get("page", 1, type=int)

    query = BloodRequest.query.join(Hospital)

    if search:

        query = query.filter(

            Hospital.hospital_name.ilike(f"%{search}%")

        )

    if status:

        query = query.filter(
            BloodRequest.status == status
        )

    if blood_group:

        query = query.filter(
            BloodRequest.blood_group == blood_group
        )

    requests = query.order_by(

        BloodRequest.created_at.desc()

    ).paginate(
        page=page,
        per_page=10,
        error_out=False
    )

    return render_template(

        "admin/requests.html",

        requests=requests,

        search=search,

        status=status,

        blood_group=blood_group

    )

@app.route("/admin/request/<int:request_id>")
def admin_view_request(request_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "admin":
        flash("Unauthorized Access!", "danger")
        return redirect(url_for("home"))

    request_obj = BloodRequest.query.get_or_404(request_id)

    responses = RequestResponse.query.filter_by(
        request_id=request_id
    ).all()

    donation = Donation.query.filter_by(
        request_id=request_id
    ).first()

    return render_template(
        "admin/view_request.html",
        request=request_obj,
        responses=responses,
        donation=donation
    )


@app.route("/admin/delete-request/<int:request_id>")
def admin_delete_request(request_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "admin":
        flash("Unauthorized Access!", "danger")
        return redirect(url_for("home"))

    request_obj = BloodRequest.query.get_or_404(request_id)

    try:

        responses = RequestResponse.query.filter_by(
            request_id=request_id
        ).all()

        for response in responses:
            db.session.delete(response)

        donation = Donation.query.filter_by(
            request_id=request_id
        ).first()

        if donation:
            db.session.delete(donation)

        notifications = Notification.query.filter_by(
            request_id=request_id
        ).all()

        for notification in notifications:
            db.session.delete(notification)

        db.session.delete(request_obj)

        db.session.commit()

        flash("Blood request deleted successfully.", "success")

    except Exception as e:

        db.session.rollback()

        flash(f"Error deleting request: {str(e)}", "danger")

    return redirect(url_for("admin_requests"))


from sqlalchemy.orm import aliased

@app.route("/admin/donations")
def admin_donations():

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "admin":
        flash("Unauthorized Access!", "danger")
        return redirect(url_for("home"))

    search = request.args.get("search", "").strip()
    blood_group = request.args.get("blood_group", "").strip()

    page = request.args.get("page", 1, type=int)

    DonorUser = aliased(User)
    HospitalUser = aliased(User)

    query = (
        Donation.query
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
                HospitalUser.name.ilike(f"%{search}%")
            )
        )

    if blood_group:
        query = query.filter(
            Donor.blood_group == blood_group
        )

    donations = query.order_by(
        Donation.donation_date.desc()
    ).paginate(
        page=page,
        per_page=10,
        error_out=False
    )

    return render_template(
        "admin/donations.html",
        donations=donations,
        search=search,
        blood_group=blood_group
    )



@app.route("/admin/donation/<int:donation_id>")
def admin_view_donation(donation_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "admin":
        flash("Unauthorized Access!", "danger")
        return redirect(url_for("home"))

    donation = Donation.query.get_or_404(donation_id)

    return render_template(
        "admin/view_donation.html",
        donation=donation
    )



@app.route("/admin/delete-donation/<int:donation_id>")
def admin_delete_donation(donation_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "admin":
        flash("Unauthorized Access!", "danger")
        return redirect(url_for("home"))

    donation = Donation.query.get_or_404(donation_id)

    try:

        # Optional: Make donor available again
        if donation.donor:
            donation.donor.available = True

        db.session.delete(donation)

        db.session.commit()

        flash("Donation record deleted successfully.", "success")

    except Exception as e:

        db.session.rollback()

        flash(f"Error deleting donation: {str(e)}", "danger")

    return redirect(url_for("admin_donations"))




@app.context_processor
def notification_context():

    unread_count = 0
    latest_notifications = []

    if "user_id" not in session:

        return dict(
            unread_count=0,
            latest_notifications=[]
        )

    donor = Donor.query.filter_by(
        user_id=session["user_id"]
    ).first()

    if donor:

        unread_count = Notification.query.filter_by(
            donor_id=donor.id,
            is_read=False
        ).count()

        latest_notifications = (
            Notification.query.filter_by(
                donor_id=donor.id
            )
            .order_by(Notification.created_at.desc())
            .limit(5)
            .all()
        )

    else:

        hospital = Hospital.query.filter_by(
            user_id=session["user_id"]
        ).first()

        if hospital:

            latest_notifications = (
                Notification.query
                .join(BloodRequest)
                .filter(
                    BloodRequest.hospital_id == hospital.id
                )
                .order_by(Notification.created_at.desc())
                .limit(5)
                .all()
            )

            unread_count = (
                Notification.query
                .join(BloodRequest)
                .filter(
                    BloodRequest.hospital_id == hospital.id,
                    Notification.is_read == False
                )
                .count()
            )

    return dict(
        unread_count=unread_count,
        latest_notifications=latest_notifications
    )


@app.context_processor
def notification_count():

    if "user_id" not in session:

        return dict(unread_count=0)

    donor = Donor.query.filter_by(
        user_id=session["user_id"]
    ).first()

    if donor:

        count = Notification.query.filter_by(
            donor_id=donor.id,
            is_read=False
        ).count()

        return dict(unread_count=count)

    return dict(unread_count=0)


@app.route("/donor/accept-request/<int:request_id>")
def accept_request(request_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    donor = Donor.query.filter_by(
        user_id=session["user_id"]
    ).first()

    if donor is None:
        flash("Please complete your donor profile.", "warning")
        return redirect(url_for("donor_profile"))

    request_obj = BloodRequest.query.get_or_404(request_id)

    # -----------------------------
    # Check donor availability
    # -----------------------------

    if not donor.available:

        flash(
            "You are currently marked as unavailable.",
            "danger"
        )

        return redirect(url_for("donor_dashboard"))

        # -----------------------------
    # Check donation interval
    # -----------------------------

    if donor.last_donation_date:

        days = (
            date.today() - donor.last_donation_date
        ).days

        if donor.gender.lower() == "male":

            remaining = 90 - days

            if remaining > 0:

                flash(
                    f"You donated blood recently. According to blood donation guidelines, you can donate again after {remaining} more day(s). Thank you for your willingness to help! ❤️",
                    "warning"
                )

                return redirect(url_for("donor_dashboard"))

        else:

            remaining = 120 - days

            if remaining > 0:

                flash(
                    f"You donated blood recently. According to blood donation guidelines, you can donate again after {remaining} more day(s). Thank you for your willingness to help! ❤️",
                    "warning"
                )

                return redirect(url_for("donor_dashboard"))
      # -----------------------------
    # Already accepted THIS request?
    # -----------------------------

    existing = RequestResponse.query.filter_by(
        donor_id=donor.id,
        request_id=request_id
    ).first()

    if existing:

        if existing.response == "Accepted":
            flash(
                "You have already accepted this request.",
                "warning"
            )

            return redirect(url_for("donor_dashboard"))

        existing.response = "Accepted"
        existing.response_time = datetime.utcnow()

        db.session.commit()

        flash(
            "Blood request accepted successfully!",
            "success"
        )

        return redirect(url_for("donor_dashboard"))

    # -----------------------------
    # Already handling another request?
    # -----------------------------
    active = (
        db.session.query(RequestResponse)
        .join(
            BloodRequest,
            RequestResponse.request_id == BloodRequest.id
        )
        .filter(
            RequestResponse.donor_id == donor.id,
            RequestResponse.response == "Accepted",
            BloodRequest.status != "Completed"
        )
        .first()
    )

    if active:

        flash(
            "Please complete your current donation before accepting another request.",
            "warning"
        )

        return redirect(url_for("donor_dashboard"))

    # -----------------------------
    # Save response
    # -----------------------------

    response = RequestResponse(

        donor_id=donor.id,

        request_id=request_obj.id,

        response="Accepted",

        response_time=datetime.utcnow()

    )

    db.session.add(response)

    # -----------------------------
    # Update request status
    # -----------------------------

    request_obj.status = "Accepted"

    # -----------------------------
    # Notification
    # -----------------------------

    notification = Notification(

        donor_id=donor.id,

        request_id=request_obj.id,

        message=f"{session['name']} has accepted your blood request.",
        notification_type="accepted_request"
        

    )

    db.session.add(notification)


    db.session.commit()

    return render_template(

        "donor/request_accepted.html",

        request=request_obj,

        hospital=request_obj.hospital

    )

@app.route("/notifications")
def notifications():

    if "user_id" not in session:
        flash("Please login first.", "warning")
        return redirect(url_for("login"))

    # ---------------- DONOR ----------------
    donor = Donor.query.filter_by(
        user_id=session["user_id"]
    ).first()

    if donor:

        notifications = (
            Notification.query
            .filter_by(donor_id=donor.id)
            .order_by(Notification.created_at.desc())
            .all()
        )

        # Mark notifications as read
        for note in notifications:
            note.is_read = True

        db.session.commit()

        return render_template(
            "donor/notifications.html",
            notifications=notifications
        )

    # ---------------- HOSPITAL ----------------
    hospital = Hospital.query.filter_by(
        user_id=session["user_id"]
    ).first()

    if hospital:

        notifications = (
            Notification.query
            .join(BloodRequest)
            .filter(BloodRequest.hospital_id == hospital.id)
            .order_by(Notification.created_at.desc())
            .all()
        )

        for note in notifications:
            note.is_read = True

        db.session.commit()

        return render_template(
            "hospital/notifications.html",
            notifications=notifications
        )

    flash("Invalid user.", "danger")
    return redirect(url_for("home"))



@app.route("/donor/history")
def donation_history():

    if "user_id" not in session:
        return redirect(url_for("login"))

    donor = Donor.query.filter_by(
        user_id=session["user_id"]
    ).first()

    if donor is None:

        flash(
            "Please complete your donor profile first.",
            "warning"
        )

        return redirect(url_for("donor_profile"))

    donations = (
        Donation.query
        .filter_by(donor_id=donor.id)
        .order_by(Donation.donation_date.desc())
        .all()
    )

    return render_template(
        "donor/donation_history.html",
        donations=donations
    )


@app.route("/hospital/history")
def hospital_history():

    if "user_id" not in session:
        return redirect(url_for("login"))

    hospital = Hospital.query.filter_by(
        user_id=session["user_id"]
    ).first()

    if hospital is None:

        flash(
            "Please complete your hospital profile first.",
            "warning"
        )

        return redirect(url_for("hospital_profile"))

    donations = (
        Donation.query
        .filter_by(hospital_id=hospital.id)
        .order_by(Donation.donation_date.desc())
        .all()
    )

    return render_template(
        "hospital/donation_history.html",
        donations=donations
    )

@app.route("/admin/hospital-approvals")
def admin_hospital_approvals():

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "admin":
        flash("Unauthorized Access!", "danger")
        return redirect(url_for("home"))

    pending_hospitals = Hospital.query.filter_by(
        approval_status="Pending"
    ).order_by(Hospital.id.desc()).all()

    return render_template(
        "admin/hospital_approvals.html",
        hospitals=pending_hospitals
    )


@app.route("/admin/hospital/<int:hospital_id>/approve")
def approve_hospital(hospital_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "admin":
        flash("Unauthorized Access!", "danger")
        return redirect(url_for("home"))

    hospital = Hospital.query.get_or_404(hospital_id)

    hospital.approval_status = "Approved"

    db.session.commit()

    flash(
        f"{hospital.hospital_name} has been approved successfully.",
        "success"
    )

    return redirect(url_for("admin_hospital_approvals"))




@app.route("/admin/hospital/<int:hospital_id>/reject")
def reject_hospital(hospital_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "admin":
        flash("Unauthorized Access!", "danger")
        return redirect(url_for("home"))

    hospital = Hospital.query.get_or_404(hospital_id)

    hospital.approval_status = "Rejected"

    db.session.commit()

    flash(
        f"{hospital.hospital_name} has been rejected.",
        "warning"
    )

    return redirect(url_for("admin_hospital_approvals"))



# =========================================================
# LOGOUT
# =========================================================

@app.route("/logout")
def logout():

    session.clear()

    flash("Logged out successfully.", "success")

    return redirect(url_for("login"))


# =========================================================



if __name__ == "__main__":
    app.run(debug=True)