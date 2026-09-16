import time
import json
from urllib.parse import quote
from urllib.request import Request, urlopen

from app import app, db
from models import Donor, Hospital


# ---------------------------------------------------------
# GET COORDINATES AUTOMATICALLY FROM CITY NAME
# ---------------------------------------------------------

def get_coordinates(city):

    if not city:
        return None, None

    city = city.strip()

    # First try Telangana + India
    queries = [
        f"{city}, Telangana, India",
        f"{city}, India"
    ]

    for query in queries:

        try:

            url = (
                "https://nominatim.openstreetmap.org/search"
                f"?q={quote(query)}"
                "&format=json"
                "&limit=1"
            )

            request = Request(
                url,
                headers={
                    "User-Agent": "BloodConnect/1.0"
                }
            )

            with urlopen(request, timeout=15) as response:

                data = json.loads(
                    response.read().decode("utf-8")
                )

            if data:

                latitude = float(data[0]["lat"])
                longitude = float(data[0]["lon"])

                print(
                    f"FOUND: {city} -> "
                    f"{latitude}, {longitude}"
                )

                return latitude, longitude

            print(
                f"NOT FOUND: {query}"
            )

        except Exception as e:

            print(
                f"ERROR searching {city}: {e}"
            )

        # Wait before next request
        time.sleep(1)

    return None, None


# ---------------------------------------------------------
# UPDATE DONORS
# ---------------------------------------------------------

def update_donors():

    print("\n================================")
    print("UPDATING DONORS")
    print("================================")

    donors = Donor.query.all()

    for donor in donors:

        # Skip if coordinates already exist
        if (
            donor.latitude is not None
            and donor.longitude is not None
        ):
            print(
                f"SKIP DONOR {donor.id}: "
                f"{donor.city} already has coordinates"
            )
            continue

        print(
            f"\nSearching donor {donor.id}: "
            f"{donor.city}"
        )

        latitude, longitude = get_coordinates(
            donor.city
        )

        if latitude is not None and longitude is not None:

            donor.latitude = latitude
            donor.longitude = longitude

            print(
                f"UPDATED DONOR {donor.id}: "
                f"{donor.city}"
            )

        else:

            print(
                f"FAILED DONOR {donor.id}: "
                f"{donor.city}"
            )

        db.session.commit()

        # Respect geocoder rate limit
        time.sleep(1)


# ---------------------------------------------------------
# UPDATE HOSPITALS
# ---------------------------------------------------------

def update_hospitals():

    print("\n================================")
    print("UPDATING HOSPITALS")
    print("================================")

    hospitals = Hospital.query.all()

    for hospital in hospitals:

        # Skip if coordinates already exist
        if (
            hospital.latitude is not None
            and hospital.longitude is not None
        ):
            print(
                f"SKIP HOSPITAL {hospital.id}: "
                f"{hospital.city} already has coordinates"
            )
            continue

        print(
            f"\nSearching hospital {hospital.id}: "
            f"{hospital.city}"
        )

        latitude, longitude = get_coordinates(
            hospital.city
        )

        if latitude is not None and longitude is not None:

            hospital.latitude = latitude
            hospital.longitude = longitude

            print(
                f"UPDATED HOSPITAL {hospital.id}: "
                f"{hospital.city}"
            )

        else:

            print(
                f"FAILED HOSPITAL {hospital.id}: "
                f"{hospital.city}"
            )

        db.session.commit()

        # Respect geocoder rate limit
        time.sleep(1)


# ---------------------------------------------------------
# MAIN
# ---------------------------------------------------------

with app.app_context():

    print("\n================================")
    print("BLOODCONNECT COORDINATE UPDATER")
    print("================================")

    update_donors()

    update_hospitals()

    print("\n================================")
    print("FINISHED")
    print("================================")

    print("\nCurrent Donor Coordinates:")

    for donor in Donor.query.all():

        print(
            f"ID: {donor.id} | "
            f"City: {donor.city} | "
            f"Lat: {donor.latitude} | "
            f"Lon: {donor.longitude}"
        )

    print("\nCurrent Hospital Coordinates:")

    for hospital in Hospital.query.all():

        print(
            f"ID: {hospital.id} | "
            f"City: {hospital.city} | "
            f"Lat: {hospital.latitude} | "
            f"Lon: {hospital.longitude}"
        )