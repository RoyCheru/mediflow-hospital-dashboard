"""Data the Playwright specs need but the API rightly refuses to create.

A booked appointment whose slot is already in the past cannot be booked through
the API, yet it is exactly the Amina case (APT-11/12): a follow-up today whose
patient never arrived. Run against the E2E database only:

    DATABASE_URL=... python -m tests.e2e_fixtures past-due-today <LastName>

Prints the created ids as JSON. Not imported by the test suite.
"""

import json
import sys
from datetime import date, timedelta, timezone


def past_due_today(last_name):
    from app import create_app
    from app.auth.models import User
    from app.common.base import utcnow
    from app.common.enums import AppointmentSource, AppointmentStatus, Sex
    from app.common.time import hospital_day_bounds, hospital_today
    from app.extensions import db
    from app.patients.service import create_patient_profile
    from app.scheduling.models import Appointment, DoctorProfile, Service

    app = create_app()
    with app.app_context():
        doctor_user = User.query.filter_by(email="doctor@mediflow.test").one()
        doctor = DoctorProfile.query.filter_by(user_id=doctor_user.id).one()
        service = Service.query.filter_by(code="CONS-GEN").first()
        patient = create_patient_profile(
            None,
            {
                "first_name": "Amina",
                "last_name": last_name,
                "date_of_birth": date(1988, 3, 3),
                "sex": Sex.FEMALE,
                "phone": "07" + "".join(filter(str.isdigit, last_name))[-8:].rjust(8, "0"),
            },
            create_consents=False,
        )
        # Ten minutes ago, but never before today's local midnight.
        day_start, _ = hospital_day_bounds(hospital_today())
        slot = max(utcnow() - timedelta(minutes=10), day_start).astimezone(timezone.utc)
        slot = slot.replace(second=0, microsecond=0)
        appointment = Appointment(
            patient_id=patient.id,
            doctor_id=doctor.id,
            service_id=service.id if service else None,
            department_id=doctor.department_id,
            scheduled_start=slot,
            scheduled_end=slot + timedelta(minutes=30),
            status=AppointmentStatus.SCHEDULED,
            source=AppointmentSource.FOLLOW_UP,
        )
        db.session.add(appointment)
        db.session.commit()
        return {
            "appointment_id": str(appointment.id),
            "patient_id": str(patient.id),
            "patient_name": f"Amina {last_name}",
            "slot": slot.isoformat(),
        }


if __name__ == "__main__":
    command, *args = sys.argv[1:]
    if command != "past-due-today":
        raise SystemExit(f"Unknown fixture: {command}")
    print(json.dumps(past_due_today(*args)))
