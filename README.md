# 🩸 BloodConnect - Blood Donation Management System

BloodConnect is a web-based platform built with **Flask** and **PostgreSQL** that connects blood donors with hospitals and recipients during critical situations. The system manages donor profiles, hospital approvals, emergency blood requests, real-time notifications, and donation history tracking.

---

## 🚀 Features

### 👨‍⚖️ Admin Panel
- **Hospital Approvals**: Verify and approve/reject hospital registration documents & licenses.
- **User & Donor Management**: Overview of registered donors, hospitals, and pending requests.
- **Analytics & Logs**: Track total donations, active requests, and platform statistics.

### 🏥 Hospital Portal
- **Registration & Verification**: Register with license details and upload official documents for admin verification.
- **Emergency Blood Requests**: Post urgent blood requests with required blood group, units, city, and deadline.
- **Donor Matching & Notifications**: Notify eligible, available donors in the matching city and blood group.
- **Donation Tracking**: Confirm completed donations and update request fulfillment status.

### 🩸 Donor Portal
- **Donor Profile**: Manage personal details, weight, blood group, location, and availability status.
- **Notification Inbox**: Receive alerts for urgent blood requests nearby.
- **Request Responses**: Accept or decline blood donation requests.
- **Donation History**: Track past donations and eligible donation intervals.

---

## 🛠️ Tech Stack

- **Backend**: Python 3.10+, Flask, Flask-SQLAlchemy, Werkzeug
- **Database**: PostgreSQL (via SQLAlchemy ORM)
- **Frontend**: HTML5, Vanilla CSS, JavaScript, Jinja2 Templating
- **Environment Management**: `python-dotenv`

---

## 📁 Project Structure

```text
BloodConnect-main/
│
├── app.py                      # Application entry point & configuration
├── config.py                   # Environment configuration loader
├── database.py                 # SQLAlchemy database instance
├── models.py                   # Database models (User, Donor, Hospital, BloodRequest, etc.)
├── requirements.txt            # Python package dependencies
├── .env                        # Environment variables configuration (Create locally)
│
├── routes/                     # Application Blueprints & Routes
│   ├── admin.py                # Admin management routes
│   ├── auth.py                 # Authentication (Login/Register/Logout)
│   ├── donor.py                # Donor dashboard & responses
│   └── hospital.py             # Hospital management & blood requests
│
├── static/                     # Static assets
│   ├── css/                    # Custom CSS stylesheets
│   ├── js/                     # Client-side JavaScript scripts
│   └── images/                 # App assets & logos
│
├── templates/                  # Jinja2 HTML Templates
│   ├── admin/                  # Admin dashboard views
│   ├── donor/                  # Donor dashboard views
│   ├── hospital/               # Hospital views
│   └── auth/                   # Login/Register templates
│
└── uploads/                    # Secure folder for uploaded hospital documents
```

---

## ⚙️ Installation & Setup Guide

### 1. Prerequisites
- Python 3.10+ installed
- PostgreSQL installed and running locally or remotely

### 2. Clone the Repository
```bash
git clone https://github.com/your-username/BloodConnect.git
cd BloodConnect-main
```

### 3. Create & Activate Virtual Environment

**Windows (PowerShell/CMD):**
```cmd
python -m venv venv
.\venv\Scripts\activate
```

**Linux / macOS:**
```bash
python3 -m venv venv
source venv/bin/activate
```

### 4. Install Dependencies
```bash
pip install -r requirements.txt
```

### 5. Configure Environment Variables (`.env`)
Create a `.env` file in the root directory:
```env
SECRET_KEY=your_super_secret_key_here
DB_USER=postgres
DB_PASSWORD=your_db_password
DB_HOST=localhost
DB_PORT=5432
DB_NAME=bloodconnect_db
```

> **Note**: Ensure the database `bloodconnect_db` is created in PostgreSQL before starting the server.

### 6. Run the Application
```bash
python app.py
```

Open your browser and navigate to:
```text
http://127.0.0.1:5000
```

---

## 🗄️ Database Schemas Overview

- **`User`**: Base user table containing email, hashed password, and role (`admin`, `donor`, `hospital`).
- **`Donor`**: Extended profile storing blood group, age, weight, city, last donation date, and availability status.
- **`Hospital`**: Hospital info, license number, document attachment, and admin approval status (`Pending`, `Approved`, `Rejected`).
- **`BloodRequest`**: Urgency, units required, blood group, target city, and status (`Pending`, `Fulfilled`).
- **`RequestResponse`**: Tracks donor responses (`Accepted`, `Declined`) to specific hospital requests.
- **`Notification`**: Direct alerts sent to eligible donors.
- **`Donation`**: Historical log of completed blood donations.

---

## 🤝 Contributing

Contributions, issues, and feature requests are welcome!
Feel free to fork the repository and submit a pull request.

---

## 📜 License

This project is open-source and available under the [MIT License](LICENSE).
