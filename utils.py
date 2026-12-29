import os
import time
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta
from functools import wraps
from math import atan2, cos, radians, sin, sqrt

from flask import current_app, flash, redirect, request, url_for
from flask_login import current_user
from geopy.geocoders import Nominatim
from PIL import Image
from werkzeug.utils import secure_filename

from database import db
from models import AuditLog, Hospital, Notification

BLOOD_GROUPS = ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"]

# Medically validated RBC compatibility: recipient -> compatible donor blood groups
BLOOD_COMPATIBILITY = {
    "O-": ["O-"],
    "O+": ["O-", "O+"],
    "A-": ["O-", "A-"],
    "A+": ["O-", "O+", "A-", "A+"],
    "B-": ["O-", "B-"],
    "B+": ["O-", "O+", "B-", "B+"],
    "AB-": ["O-", "A-", "B-", "AB-"],
    "AB+": ["O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"],
}

# Simple in-memory geocode cache: city_lower -> (lat, lon)
_GEOCODE_CACHE = {}

# Simple in-memory rate limiter: (ip, endpoint) -> list of timestamps
_RATE_LIMIT_BUCKETS = defaultdict(list)


def get_compatible_donor_groups(recipient_blood_group):
    """Return medically compatible donor blood groups for a given recipient blood group."""
    return BLOOD_COMPATIBILITY.get(recipient_blood_group, [recipient_blood_group])


def haversine_km(lat1, lon1, lat2, lon2):
    """Calculate distance in kilometers between two lat/lon coordinates."""
    if None in (lat1, lon1, lat2, lon2):
        return None
    r_lat1, r_lon1 = radians(float(lat1)), radians(float(lon1))
    r_lat2, r_lon2 = radians(float(lat2)), radians(float(lon2))
    dlat = r_lat2 - r_lat1
    dlon = r_lon2 - r_lon1
    a = sin(dlat / 2) ** 2 + cos(r_lat1) * cos(r_lat2) * sin(dlon / 2) ** 2
    c = 2 * atan2(sqrt(a), sqrt(1 - a))
    return round(6371.0 * c, 2)


def get_city_coordinates(city):
    """Geocode a city name with in-memory caching."""
    if not city:
        return None, None
    key = city.strip().lower()
    if key in _GEOCODE_CACHE:
        return _GEOCODE_CACHE[key]
    try:
        geolocator = Nominatim(user_agent="BloodConnect/2.0", timeout=5)
        location = geolocator.geocode(f"{city.strip()}, India")
        if location:
            coords = (location.latitude, location.longitude)
            _GEOCODE_CACHE[key] = coords
            return coords
    except Exception as exc:
        print(f"[Geocode warning] {city}: {exc}")
    _GEOCODE_CACHE[key] = (None, None)
    return None, None


def check_donor_eligibility(donor):
    """Evaluate medical eligibility for blood donation.

    Returns dict: {eligible: bool, reasons: list[str], days_remaining: int, next_eligible_date: date|None}
    """
    reasons = []
    days_remaining = 0
    next_eligible_date = None

    if not donor.available:
        reasons.append("Donor is currently marked as unavailable.")

    if donor.age is not None and (donor.age < 18 or donor.age > 65):
        reasons.append("Donor age must be between 18 and 65 years.")

    if donor.weight is not None and donor.weight < 50:
        reasons.append("Donor weight must be at least 50 kg.")

    if donor.last_donation_date:
        interval_days = 90 if (donor.gender or "").lower() == "male" else 120
        next_eligible_date = donor.last_donation_date + timedelta(days=interval_days)
        remaining = (next_eligible_date - date.today()).days
        if remaining > 0:
            days_remaining = remaining
            reasons.append(f"Cooling period active ({remaining} day(s) remaining until {next_eligible_date.strftime('%d %b %Y')}).")

    return {
        "eligible": len(reasons) == 0,
        "reasons": reasons,
        "days_remaining": days_remaining,
        "next_eligible_date": next_eligible_date,
    }


def match_donors_for_request(blood_request, candidates):
    """Score and rank compatible donors for a blood request based on compatibility, eligibility, and proximity."""
    compatible_groups = get_compatible_donor_groups(blood_request.blood_group)

    req_lat, req_lon = None, None
    if blood_request.hospital and blood_request.hospital.latitude is not None:
        req_lat = blood_request.hospital.latitude
        req_lon = blood_request.hospital.longitude
    elif blood_request.city:
        req_lat, req_lon = get_city_coordinates(blood_request.city)

    ranked = []
    for donor in candidates:
        if donor.blood_group not in compatible_groups:
            continue
        elig = check_donor_eligibility(donor)
        if not elig["eligible"]:
            continue

        score = 0
        # Exact vs compatible blood group
        is_exact = donor.blood_group == blood_request.blood_group
        score += 35 if is_exact else 15

        # Verification bonus
        if donor.is_verified:
            score += 20

        # City match bonus
        city_match = bool(
            donor.city
            and blood_request.city
            and blood_request.city.strip().lower() in donor.city.strip().lower()
        )
        if city_match:
            score += 25

        # Distance score
        dist = haversine_km(req_lat, req_lon, donor.latitude, donor.longitude)
        if dist is not None:
            if dist <= 10:
                score += 25
            elif dist <= 30:
                score += 18
            elif dist <= 75:
                score += 10
            elif dist <= 150:
                score += 5

        ranked.append({
            "donor": donor,
            "score": min(score, 100),
            "distance": dist,
            "is_exact": is_exact,
            "city_match": city_match,
            "eligibility": elig,
        })

    ranked.sort(key=lambda item: (-item["score"], item["distance"] if item["distance"] is not None else float("inf")))
    return ranked


def rate_limit(max_calls=15, period_seconds=60):
    """Simple sliding-window rate limiter decorator."""
    def decorator(f):
        @wraps(f)
        def wrapped(*args, **kwargs):
            now = time.time()
            key = (request.remote_addr or "local", request.endpoint or f.__name__)
            bucket = _RATE_LIMIT_BUCKETS[key]
            _RATE_LIMIT_BUCKETS[key] = [t for t in bucket if now - t < period_seconds]
            if len(_RATE_LIMIT_BUCKETS[key]) >= max_calls:
                flash("Too many requests. Please wait a moment and try again.", "warning")
                return redirect(request.referrer or url_for("main.home"))
            _RATE_LIMIT_BUCKETS[key].append(now)
            return f(*args, **kwargs)
        return wrapped
    return decorator


def role_required(*roles):
    """Ensure the authenticated user has one of the permitted roles."""
    def decorator(f):
        @wraps(f)
        def wrapped(*args, **kwargs):
            if not current_user.is_authenticated:
                flash("Please login to continue.", "warning")
                return redirect(url_for("auth.login"))
            if current_user.role not in roles:
                flash("Unauthorized access. You do not have permission for this page.", "danger")
                return redirect(url_for("main.home"))
            return f(*args, **kwargs)
        return wrapped
    return decorator


def hospital_approved_required(f):
    """Ensure logged-in hospital has a profile and is Admin-approved."""
    @wraps(f)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            flash("Please login to continue.", "warning")
            return redirect(url_for("auth.login"))
        if current_user.role != "hospital":
            flash("Hospital account required.", "danger")
            return redirect(url_for("main.home"))
        hospital = Hospital.query.filter_by(user_id=current_user.id).first()
        if hospital is None:
            return redirect(url_for("hospital.profile"))
        if hospital.approval_status != "Approved":
            flash(f"Your hospital account status is '{hospital.approval_status}'. Admin approval is required.", "warning")
            return redirect(url_for("hospital.profile"))
        return f(*args, **kwargs)
    return wrapped


def save_uploaded_file(file_storage, folder, allowed_extensions, prefix="", validate_image=False):
    """Validate and save an uploaded file safely. Returns filename or None."""
    if not file_storage or not file_storage.filename:
        return None
    filename = secure_filename(file_storage.filename)
    if "." not in filename:
        return None
    ext = filename.rsplit(".", 1)[1].lower()
    if ext not in allowed_extensions:
        return None

    os.makedirs(folder, exist_ok=True)
    unique_name = f"{prefix}{uuid.uuid4().hex[:12]}.{ext}"
    dest = os.path.join(folder, unique_name)
    file_storage.save(dest)

    if validate_image:
        try:
            with Image.open(dest) as img:
                img.verify()
        except Exception:
            if os.path.exists(dest):
                os.remove(dest)
            return None

    return unique_name


def create_notification(user_id, message, notification_type="system", title=None, link=None, donor_id=None, request_id=None):
    """Create an in-app notification (and optionally trigger email if configured)."""
    if not user_id and not donor_id:
        return None
    note = Notification(
        user_id=user_id,
        donor_id=donor_id,
        request_id=request_id,
        title=title or notification_type.replace("_", " ").title(),
        message=message,
        link=link,
        notification_type=notification_type,
        is_read=False,
    )
    db.session.add(note)
    return note


def log_audit(action, entity_type=None, entity_id=None, details=None, user_id=None):
    """Record an administrative or security audit event."""
    uid = user_id if user_id is not None else (current_user.id if current_user.is_authenticated else None)
    entry = AuditLog(
        user_id=uid,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details,
        ip_address=request.remote_addr if request else None,
    )
    db.session.add(entry)
    return entry


def generate_uid(prefix, number=None):
    """Generate a readable unique identifier."""
    if number is not None:
        return f"{prefix}-{datetime.utcnow().strftime('%Y%m%d')}-{number:04d}"
    return f"{prefix}-{datetime.utcnow().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
