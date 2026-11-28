from datetime import datetime, timedelta, timezone

from app.common.base import as_utc, utcnow
from app.common.enums import AppointmentStatus, Role, UserStatus
from app.common.time import hospital_day_bounds, hospital_today
from app.extensions import db
from app.tasks.celery_app import celery


@celery.task(name="app.tasks.notifications.dispatch_due")
def dispatch_due():
    from app.notifications.service import dispatch_due_deliveries

    return {"dispatched": dispatch_due_deliveries()}


@celery.task(name="app.tasks.notifications.dispatch_one")
def dispatch_one(notification_id):
    from app.notifications.service import dispatch

    item = dispatch(notification_id)
    return {"notification_id": str(item.id), "status": item.status.value}


@celery.task(name="app.tasks.notifications.queue_wait_scan")
def queue_wait_scan():
    from app.auth.models import User
    from app.notifications import service
    from app.notifications.emitters import notify
    from app.notifications.models import NotificationRule
    from app.scheduling.models import Appointment

    warning_rule = NotificationRule.query.filter_by(event_type="queue.wait_warning").first()
    escalation_rule = NotificationRule.query.filter_by(event_type="queue.wait_escalation").first()
    warning = int(
        warning_rule.threshold_minutes
        if warning_rule and warning_rule.threshold_minutes is not None
        else (service.get_setting("queue_warning_minutes", 10) or 10)
    )
    escalation = int(
        escalation_rule.threshold_minutes
        if escalation_rule and escalation_rule.escalation_minutes is not None
        else (service.get_setting("queue_escalation_minutes", 20) or 20)
    )
    today = hospital_today()
    start, end = hospital_day_bounds(today)
    appointments = Appointment.query.filter(
        Appointment.status == AppointmentStatus.CHECKED_IN
    ).all()
    staff = User.query.filter(
        User.role.in_([Role.RECEPTIONIST, Role.ADMIN]),
        User.status == UserStatus.ACTIVE,
    ).all()
    reception_admin_ids = [user.id for user in staff]
    created = 0
    now = utcnow()
    for appointment in appointments:
        reference = appointment.arrived_at or appointment.checked_in_at
        if reference is None:
            continue
        reference = as_utc(reference)
        if reference < start or reference >= end:
            continue
        waited = int((now - reference).total_seconds() // 60)
        patient = appointment.patient
        doctor_user_id = appointment.doctor.user_id if appointment.doctor else None
        context = {
            "entity_type": "appointment",
            "entity_id": str(appointment.id),
            "patient_id": str(appointment.patient_id),
            "patient_name": f"{patient.first_name} {patient.last_name}".strip()
            if patient
            else "Patient",
            "patient_number": patient.patient_number if patient else "",
            "waiting_minutes": waited,
            "severity": "WARNING",
        }
        if waited >= warning:
            created += len(
                notify(
                    "queue.wait_warning",
                    appointment,
                    {
                        **context,
                        "threshold": "warning",
                        "recipient_user_ids": [
                            value
                            for value in ([doctor_user_id] if doctor_user_id else [])
                            + reception_admin_ids
                            if value is not None
                        ],
                        "dedupe_key": f"queue.wait_warning:{appointment.id}",
                    },
                )
            )
        if waited >= escalation:
            created += len(
                notify(
                    "queue.wait_escalation",
                    appointment,
                    {
                        **context,
                        "threshold": "escalation",
                        "recipient_user_ids": reception_admin_ids,
                        "dedupe_key": f"queue.wait_escalation:{appointment.id}",
                    },
                )
            )

    cleared = 0
    for appointment in Appointment.query.filter(
        Appointment.status.in_(
            [
                AppointmentStatus.IN_CONSULTATION,
                AppointmentStatus.COMPLETED,
                AppointmentStatus.CANCELLED,
                AppointmentStatus.NO_SHOW,
            ]
        )
    ).all():
        cleared += service.resolve_notifications(
            "appointment", appointment.id, event_prefix="queue.wait"
        )
    db.session.commit()
    return {"created": created, "cleared": cleared, "checked_in": len(appointments)}


@celery.task(name="app.tasks.notifications.appointment_reminders")
def appointment_reminders():
    from app.common.enums import AppointmentSource, AppointmentStatus
    from app.notifications import service
    from app.notifications.emitters import notify
    from app.notifications.models import NotificationRule
    from app.scheduling.models import Appointment

    now = utcnow()
    rule_offsets = []
    for rule in NotificationRule.query.filter(
        NotificationRule.event_type.like("patient.appointment_reminder%")
    ).all():
        rule_offsets.extend(rule.reminder_offsets or [])
    offsets = sorted(
        {
            int(value)
            for value in (rule_offsets or (service.get_setting("reminder_offsets", []) or []))
        }
        or {24, 2}
    )
    created = 0
    for offset in offsets:
        target = now + timedelta(hours=int(offset))
        appointments = Appointment.query.filter(
            Appointment.status == AppointmentStatus.SCHEDULED,
            Appointment.source != AppointmentSource.WALK_IN,
            Appointment.scheduled_start >= target,
            Appointment.scheduled_start < target + timedelta(minutes=5),
        ).all()
        for appointment in appointments:
            context = {
                "entity_type": "appointment",
                "entity_id": str(appointment.id),
                "patient_id": str(appointment.patient_id),
                "patient_name": f"{appointment.patient.first_name} "
                f"{appointment.patient.last_name}".strip(),
                "doctor_name": appointment.doctor.user.full_name
                if appointment.doctor and appointment.doctor.user
                else "your doctor",
                "scheduled_start": appointment.scheduled_start.isoformat(),
                "patient_notify": True,
                "dedupe_key": f"patient.appointment_reminder_{offset}h:{appointment.id}",
            }
            created += len(
                notify(
                    f"patient.appointment_reminder_{offset}h",
                    appointment,
                    context,
                )
            )
    return {"created": created}


@celery.task(name="app.tasks.notifications.archive_old")
def archive_old():
    from app.notifications import service
    from app.notifications.models import Notification

    days = int(service.get_setting("retention_days", 90) or 90)
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    count = Notification.query.filter(
        Notification.created_at < cutoff,
        Notification.read_at.isnot(None),
    ).delete(synchronize_session=False)
    db.session.commit()
    return {"archived": count}


@celery.task(name="app.tasks.notifications.cash_reconciliation_check")
def cash_reconciliation_check():
    from app.billing.models import CashReconciliation
    from app.common.enums import CashReconciliationStatus
    from app.notifications.emitters import cash_variance

    item = CashReconciliation.query.filter_by(
        business_date=hospital_today(),
        status=CashReconciliationStatus.DISCREPANCY,
    ).first()
    if item is None:
        return {"created": 0}
    return {"created": len(cash_variance(item))}
