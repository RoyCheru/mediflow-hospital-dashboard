from datetime import date

from flask import Blueprint, request
from sqlalchemy import String, and_, cast, func, or_

from app.common.base import utcnow
from app.common.decorators import auth_required, current_user
from app.common.enums import AppointmentSource, AppointmentStatus, Role
from app.common.errors import bad_request, forbidden, not_found
from app.common.idempotency import idempotent_create
from app.common.pagination import paginated
from app.common.permissions import patient_profile_for_user
from app.common.responses import created, ok
from app.extensions import db
from app.scheduling import service
from app.scheduling.models import (
    Appointment,
    AvailabilityException,
    AvailabilityRule,
    Department,
    DoctorProfile,
    Service,
)
from app.scheduling.schemas import (
    AppointmentAdminUpdateSchema,
    AppointmentCreateSchema,
    AvailabilityExceptionSchema,
    AvailabilityRuleSchema,
    CancelSchema,
    DepartmentSchema,
    DepartmentUpdateSchema,
    DoctorUpdateSchema,
    RescheduleSchema,
    ServicePriceSchema,
    ServiceSchema,
    ServiceUpdateSchema,
    WalkInSchema,
)

bp = Blueprint("scheduling", __name__)


def _doctor_for_user(user):
    doctor = DoctorProfile.query.filter_by(user_id=user.id).first()
    if doctor is None:
        raise not_found("Doctor profile not found")
    return doctor


def _patient_id_from_request(user, data):
    if user.role == Role.PATIENT:
        profile = patient_profile_for_user(user)
        if profile is None:
            raise not_found("Patient profile not found")
        return profile.id
    if not data.get("patient_id"):
        raise bad_request("patient_id is required for staff bookings")
    return data["patient_id"]


@bp.get("/departments")
@auth_required()
def list_departments():
    query = Department.query.order_by(Department.name)
    return ok({"items": [service.serialize_department(item) for item in query.all()]})


@bp.post("/admin/departments")
@auth_required(Role.ADMIN)
def create_department():
    data = DepartmentSchema().load(request.get_json(silent=True) or {})
    return created(service.serialize_department(service.create_department(data, current_user())))


@bp.patch("/admin/departments/<uuid:department_id>")
@auth_required(Role.ADMIN)
def update_department(department_id):
    department = Department.query.get(department_id)
    if department is None:
        raise not_found("Department not found")
    data = DepartmentUpdateSchema().load(request.get_json(silent=True) or {})
    return ok(
        service.serialize_department(service.update_department(department, data, current_user()))
    )


@bp.get("/services")
@auth_required()
def list_services():
    department_id = request.args.get("department_id")
    query = Service.query
    if department_id:
        query = query.filter_by(department_id=department_id)
    if request.args.get("exclude_lab") in ("1", "true"):
        # The encounter bill's picker: lab tests and panels are ordered from the
        # Lab orders section and billed on their own invoice (LAB-6).
        from app.lab.service import lab_service_ids

        lab_ids = lab_service_ids()
        if lab_ids:
            query = query.filter(Service.id.notin_(lab_ids))
    return ok(
        {"items": [service.serialize_service(item) for item in query.order_by(Service.name).all()]}
    )


@bp.post("/admin/services")
@auth_required(Role.ADMIN)
def create_service():
    data = ServiceSchema().load(request.get_json(silent=True) or {})
    return created(service.serialize_service(service.create_service(data, current_user())))


@bp.patch("/admin/services/<uuid:service_id>")
@auth_required(Role.ADMIN)
def update_service(service_id):
    item = Service.query.get(service_id)
    if item is None:
        raise not_found("Service not found")
    data = ServiceUpdateSchema().load(request.get_json(silent=True) or {})
    return ok(service.serialize_service(service.update_service(item, data, current_user())))


@bp.post("/admin/services/<uuid:service_id>/prices")
@auth_required(Role.ADMIN)
def add_service_price(service_id):
    item = Service.query.get(service_id)
    if item is None:
        raise not_found("Service not found")
    data = ServicePriceSchema().load(request.get_json(silent=True) or {})
    price = service.add_service_price(item, data, current_user())
    return created(
        {
            "id": str(price.id),
            "amount_minor": price.amount_minor,
            "effective_from": price.effective_from.isoformat(),
        }
    )


@bp.get("/doctors")
@auth_required()
def list_doctors():
    query = DoctorProfile.query.filter_by(is_accepting_appointments=True)
    if request.args.get("department_id"):
        query = query.filter_by(department_id=request.args["department_id"])
    return ok({"items": [service.serialize_doctor(item) for item in query.all()]})


@bp.get("/doctors/<uuid:doctor_id>")
@auth_required()
def get_doctor(doctor_id):
    return ok(service.serialize_doctor(service.get_doctor_or_404(doctor_id)))


@bp.patch("/admin/doctors/<uuid:doctor_id>")
@auth_required(Role.ADMIN)
def update_doctor(doctor_id):
    doctor = service.get_doctor_or_404(doctor_id)
    data = DoctorUpdateSchema().load(request.get_json(silent=True) or {})
    return ok(service.serialize_doctor(service.update_doctor(doctor, data, current_user())))


@bp.get("/doctors/me/availability")
@auth_required(Role.DOCTOR)
def my_availability():
    doctor = _doctor_for_user(current_user())
    rules = AvailabilityRule.query.filter_by(doctor_id=doctor.id).order_by(
        AvailabilityRule.weekday, AvailabilityRule.start_time
    )
    exceptions = AvailabilityException.query.filter(
        AvailabilityException.doctor_id == doctor.id,
        AvailabilityException.end_at >= utcnow(),
    ).order_by(AvailabilityException.start_at)
    return ok(
        {
            "rules": [service.serialize_rule(item) for item in rules.all()],
            "exceptions": [service.serialize_exception(item) for item in exceptions.all()],
        }
    )


@bp.post("/doctors/me/availability")
@auth_required(Role.DOCTOR)
def create_availability():
    doctor = _doctor_for_user(current_user())
    data = AvailabilityRuleSchema().load(request.get_json(silent=True) or {})
    return created(service.serialize_rule(service.create_rule(doctor, data, actor=current_user())))


@bp.delete("/doctors/me/availability/<uuid:rule_id>")
@auth_required(Role.DOCTOR)
def delete_availability(rule_id):
    doctor = _doctor_for_user(current_user())
    return ok(service.serialize_rule(service.delete_rule(rule_id, doctor, actor=current_user())))


@bp.post("/doctors/me/exceptions")
@auth_required(Role.DOCTOR, Role.ADMIN)
def create_exception():
    doctor = _doctor_for_user(current_user()) if current_user().role == Role.DOCTOR else None
    payload = request.get_json(silent=True) or {}
    if doctor is None:
        doctor = service.get_doctor_or_404(payload.get("doctor_id"))
    data = AvailabilityExceptionSchema().load(payload)
    return created(
        service.serialize_exception(service.create_exception(doctor, data, actor=current_user()))
    )


@bp.delete("/doctors/me/exceptions/<uuid:exception_id>")
@auth_required(Role.DOCTOR)
def delete_my_exception(exception_id):
    doctor = _doctor_for_user(current_user())
    item = AvailabilityException.query.filter_by(id=exception_id, doctor_id=doctor.id).first()
    if item is None:
        raise not_found("Availability exception not found")
    service.delete_exception(item, actor=current_user())
    return ok({"deleted": True})


@bp.get("/availability")
@auth_required()
def get_availability():
    doctor_id = request.args.get("doctor_id")
    if not doctor_id:
        raise bad_request("doctor_id is required")
    date_value = request.args.get("date")
    target_date = date.fromisoformat(date_value) if date_value else date.today()
    return ok(
        {
            "doctor_id": doctor_id,
            "date": target_date.isoformat(),
            "slots": service.availability(doctor_id, target_date),
        }
    )


@bp.post("/appointments")
@auth_required(Role.PATIENT, Role.RECEPTIONIST, Role.ADMIN)
def create_appointment():
    user = current_user()
    data = AppointmentCreateSchema().load(request.get_json(silent=True) or {})
    patient_id = _patient_id_from_request(user, data)
    source = AppointmentSource.ONLINE if user.role == Role.PATIENT else AppointmentSource.RECEPTION

    def produce():
        appointment = service.create_appointment(data, user, patient_id, source=source)
        from app.notifications.emitters import appointment_event

        appointment_event("appointment.booked", appointment)
        return service.serialize_appointment(appointment)

    return idempotent_create(f"appointments.create:{user.id}", data, produce)


@bp.post("/appointments/walk-in")
@auth_required(Role.RECEPTIONIST, Role.ADMIN)
def create_walk_in():
    from app.patients.service import serialize_patient_brief

    data = WalkInSchema().load(request.get_json(silent=True) or {})
    user = current_user()

    from app.claims.service import (
        ensure_check_in_eligibility,
        payer_summaries_for_appointments,
    )

    def produce():
        appointment, position, duplicates = service.create_walk_in_appointment(data, user)
        ensure_check_in_eligibility(appointment, user)
        from app.notifications.emitters import queue_checked_in, urgent

        queue_checked_in(appointment)
        if appointment.urgency.value != "ROUTINE":
            urgent(appointment)
        payer = payer_summaries_for_appointments([appointment]).get(str(appointment.id))
        payload = service.serialize_appointment(appointment, payer=payer)
        payload["queue_position"] = position
        payload["potential_duplicates"] = [serialize_patient_brief(item) for item in duplicates]
        return payload

    return idempotent_create(f"appointments.walk_in:{user.id}", data, produce)


@bp.get("/appointments")
@auth_required(Role.PATIENT, Role.DOCTOR, Role.RECEPTIONIST, Role.ADMIN)
def list_appointments():
    user = current_user()
    query = Appointment.query
    if user.role == Role.PATIENT:
        profile = patient_profile_for_user(user)
        if profile is None:
            raise not_found("Patient profile not found")
        query = query.filter_by(patient_id=profile.id)
    elif user.role == Role.DOCTOR:
        query = query.filter_by(doctor_id=_doctor_for_user(user).id)
    if request.args.get("status"):
        query = query.filter(Appointment.status == AppointmentStatus(request.args["status"]))
    if request.args.get("source"):
        query = query.filter(Appointment.source == AppointmentSource(request.args["source"]))
    if request.args.get("doctor_id"):
        from uuid import UUID

        query = query.filter(Appointment.doctor_id == UUID(request.args["doctor_id"]))
    if request.args.get("department_id"):
        from uuid import UUID

        query = query.filter(Appointment.department_id == UUID(request.args["department_id"]))
    if request.args.get("date"):
        from app.common.time import hospital_day_bounds

        try:
            target = date.fromisoformat(request.args["date"])
        except ValueError as exc:
            raise bad_request("Invalid date") from exc
        # The hospital business day, not the UTC day (matches the queue).
        start, end = hospital_day_bounds(target)
        query = query.filter(
            or_(
                and_(
                    Appointment.source != AppointmentSource.WALK_IN,
                    Appointment.scheduled_start >= start,
                    Appointment.scheduled_start < end,
                ),
                and_(
                    Appointment.source == AppointmentSource.WALK_IN,
                    Appointment.arrived_at >= start,
                    Appointment.arrived_at < end,
                ),
            )
        )
    from app.scheduling.today import apply_range, parse_range, range_meta

    range_name = parse_range(request.args.get("range"))
    query = apply_range(query, range_name, status_filtered=bool(request.args.get("status")))
    if request.args.get("q"):
        from app.patients.models import PatientProfile

        like = f"%{request.args['q'].strip()}%"
        query = query.filter(
            or_(
                Appointment.patient.has(
                    or_(
                        PatientProfile.first_name.ilike(like),
                        PatientProfile.last_name.ilike(like),
                        PatientProfile.patient_number.ilike(like),
                        PatientProfile.phone.ilike(like),
                    )
                ),
                Appointment.notes.ilike(like),
                cast(Appointment.id, String).ilike(like),
            )
        )
    sort = request.args.get("sort") or "-scheduled_start"
    descending = sort.startswith("-")
    sort_field = sort.lstrip("-")
    effective_time = func.coalesce(
        Appointment.scheduled_start,
        Appointment.arrived_at,
        Appointment.created_at,
    )
    sort_map = {
        "scheduled_start": effective_time,
        "arrived_at": func.coalesce(
            Appointment.arrived_at,
            Appointment.scheduled_start,
            Appointment.created_at,
        ),
        "created_at": Appointment.created_at,
        "status": Appointment.status,
    }
    column = sort_map.get(sort_field, effective_time)
    query = query.order_by(column.desc() if descending else column.asc())
    result = paginated(query, service.serialize_appointment)
    if range_name is not None:
        result.update(range_meta(range_name))
    return ok(result)


@bp.get("/appointments/<uuid:appointment_id>")
@auth_required(Role.PATIENT, Role.DOCTOR, Role.RECEPTIONIST, Role.ADMIN)
def get_appointment(appointment_id):
    appointment = Appointment.query.get(appointment_id)
    if appointment is None:
        raise not_found("Appointment not found")
    user = current_user()
    if user.role == Role.PATIENT:
        profile = patient_profile_for_user(user)
        if profile is None or appointment.patient_id != profile.id:
            raise forbidden()
    if user.role == Role.DOCTOR and appointment.doctor_id != _doctor_for_user(user).id:
        raise forbidden()
    visit_links = service.visit_links_for_appointments([appointment])
    payer = None
    if user.role != Role.PATIENT:
        from app.claims.service import payer_summaries_for_appointments

        payer = payer_summaries_for_appointments([appointment]).get(str(appointment.id))
    return ok(service.serialize_appointment(appointment, payer=payer, visit_links=visit_links))


@bp.patch("/appointments/<uuid:appointment_id>")
@auth_required(Role.ADMIN)
def update_appointment(appointment_id):
    appointment = Appointment.query.get(appointment_id)
    if appointment is None:
        raise not_found("Appointment not found")
    data = AppointmentAdminUpdateSchema().load(request.get_json(silent=True) or {})
    if "urgency" in data:
        appointment.urgency = data["urgency"]
    if "notes" in data:
        appointment.notes = data["notes"]
    if "status" in data and data["status"] != appointment.status:
        service.transition(appointment, data["status"], current_user())
    db.session.commit()
    from app.notifications.emitters import urgent

    if appointment.urgency.value != "ROUTINE":
        urgent(appointment)
    return ok(service.serialize_appointment(appointment))


@bp.post("/appointments/<uuid:appointment_id>/check-in")
@auth_required(Role.RECEPTIONIST, Role.ADMIN)
def check_in(appointment_id):
    appointment = Appointment.query.get(appointment_id)
    if appointment is None:
        raise not_found("Appointment not found")
    appointment = service.transition(appointment, AppointmentStatus.CHECKED_IN, current_user())

    from app.billing.service import ensure_draft_invoice_for_appointment
    from app.claims.service import (
        ensure_check_in_eligibility,
        payer_summaries_for_appointments,
    )

    ensure_draft_invoice_for_appointment(appointment, current_user())
    ensure_check_in_eligibility(appointment, current_user())
    payer = payer_summaries_for_appointments([appointment]).get(str(appointment.id))
    from app.notifications.emitters import queue_checked_in, urgent

    queue_checked_in(appointment)
    if appointment.urgency.value != "ROUTINE":
        urgent(appointment)
    return ok(service.serialize_appointment(appointment, payer=payer))


@bp.post("/appointments/<uuid:appointment_id>/no-show")
@auth_required(Role.RECEPTIONIST, Role.ADMIN, Role.DOCTOR)
def mark_no_show(appointment_id):
    appointment = Appointment.query.get(appointment_id)
    if appointment is None:
        raise not_found("Appointment not found")
    if (
        current_user().role == Role.DOCTOR
        and appointment.doctor_id != _doctor_for_user(current_user()).id
    ):
        raise forbidden()
    appointment = service.transition(appointment, AppointmentStatus.NO_SHOW, current_user())
    return ok(service.serialize_appointment(appointment))


@bp.post("/appointments/<uuid:appointment_id>/cancel")
@auth_required(Role.PATIENT, Role.RECEPTIONIST, Role.ADMIN)
def cancel_appointment(appointment_id):
    appointment = Appointment.query.get(appointment_id)
    if appointment is None:
        raise not_found("Appointment not found")
    user = current_user()
    if user.role == Role.PATIENT:
        profile = patient_profile_for_user(user)
        if profile is None or appointment.patient_id != profile.id:
            raise forbidden()
    data = CancelSchema().load(request.get_json(silent=True) or {})
    appointment = service.cancel(appointment, user, data.get("reason"), user.role)
    from app.notifications.emitters import appointment_event

    appointment_event("appointment.cancelled", appointment)
    return ok(service.serialize_appointment(appointment))


@bp.post("/appointments/<uuid:appointment_id>/reschedule")
@auth_required(Role.PATIENT, Role.RECEPTIONIST, Role.ADMIN)
def reschedule_appointment(appointment_id):
    appointment = Appointment.query.get(appointment_id)
    if appointment is None:
        raise not_found("Appointment not found")
    user = current_user()
    if user.role == Role.PATIENT:
        profile = patient_profile_for_user(user)
        if profile is None or appointment.patient_id != profile.id:
            raise forbidden()
    data = RescheduleSchema().load(request.get_json(silent=True) or {})
    replacement = service.reschedule(appointment, data["scheduled_start"], user, data.get("reason"))
    from app.notifications.emitters import appointment_event

    appointment_event("appointment.rescheduled", replacement)
    return created(service.serialize_appointment(replacement))


@bp.get("/queue")
@auth_required(Role.DOCTOR, Role.RECEPTIONIST, Role.ADMIN)
def get_queue():
    user = current_user()
    doctor_id = request.args.get("doctor_id")
    if user.role == Role.DOCTOR:
        doctor_id = str(_doctor_for_user(user).id)
    target_date = None
    if request.args.get("date"):
        try:
            target_date = date.fromisoformat(request.args["date"])
        except ValueError as exc:
            raise bad_request("Invalid date") from exc
    # No date means today in hospital time (the service default), not the server's date.
    items = service.queue(doctor_id=doctor_id, target_date=target_date)

    from app.claims.service import payer_summaries_for_appointments

    payers = payer_summaries_for_appointments(items)
    visit_links = service.visit_links_for_appointments(items)
    return ok(
        {
            "items": [
                service.serialize_appointment(
                    item, payer=payers.get(str(item.id)), visit_links=visit_links
                )
                for item in items
            ]
        }
    )


@bp.post("/appointments/<uuid:appointment_id>/no-show-override")
@auth_required(Role.RECEPTIONIST, Role.ADMIN)
def override_no_show(appointment_id):
    from app.scheduling.no_show import override_no_show as override

    payload = request.get_json(silent=True) or {}
    appointment = override(appointment_id, payload, current_user())
    from app.claims.service import payer_summaries_for_appointments

    payer = payer_summaries_for_appointments([appointment]).get(str(appointment.id))
    return ok(service.serialize_appointment(appointment, payer=payer))


@bp.get("/appointments/<uuid:appointment_id>/status-history")
@auth_required(Role.RECEPTIONIST, Role.ADMIN, Role.DOCTOR)
def appointment_status_history(appointment_id):
    from app.scheduling.no_show import serialize_status_history, status_history

    appointment = Appointment.query.get(appointment_id)
    if appointment is None:
        raise not_found("Appointment not found")
    user = current_user()
    if user.role == Role.DOCTOR and appointment.doctor_id != _doctor_for_user(user).id:
        raise forbidden()
    return ok({"items": [serialize_status_history(row) for row in status_history(appointment.id)]})


@bp.get("/admin/appointment-settings")
@auth_required(Role.ADMIN)
def get_appointment_settings():
    from app.scheduling.settings import get_appointment_settings as read

    return ok(read())


@bp.patch("/admin/appointment-settings")
@auth_required(Role.ADMIN)
def update_appointment_settings():
    from app.scheduling.settings import update_appointment_settings as update

    return ok(update(request.get_json(silent=True), current_user()))
