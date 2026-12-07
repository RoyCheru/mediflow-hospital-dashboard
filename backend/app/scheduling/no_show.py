"""Automatic no-show (APT-12) and audited overrides (APT-13).

The job is stateless: each run marks every appointment that is past due at
``now``, so a restart or a missed run catches up on the next one. It is a single
conditional UPDATE, so it never overwrites a check-in that landed first, and a
check-in that arrives after it sees NO_SHOW under its row lock and is refused.
"""

from datetime import timedelta

from sqlalchemy import update

from app.common.audit import record_audit
from app.common.base import as_utc, utcnow
from app.common.enums import AppointmentSource, AppointmentStatus, Role
from app.common.errors import conflict, forbidden, not_found, unprocessable
from app.common.locking import lock_row
from app.common.outbox import enqueue_event
from app.common.time import hospital_day_bounds, hospital_today, hospital_tz
from app.extensions import db
from app.scheduling.models import Appointment, AppointmentStatusHistory
from app.scheduling.settings import get_appointment_settings

SYSTEM = "system"
USER = "user"
OVERRIDE_TARGETS = {AppointmentStatus.CHECKED_IN, AppointmentStatus.SCHEDULED}
REASON_MIN_LENGTH = 10


def record_status_change(appointment_id, from_status, to_status, actor=None, reason=None):
    """Append one status-history row. ``actor=None`` means the system acted."""
    row = AppointmentStatusHistory(
        appointment_id=appointment_id,
        from_status=getattr(from_status, "value", from_status),
        to_status=getattr(to_status, "value", to_status),
        actor_user_id=getattr(actor, "id", None),
        actor_type=USER if actor is not None else SYSTEM,
        reason=reason,
    )
    db.session.add(row)
    return row


def serialize_status_history(row):
    actor = row.actor
    role = getattr(actor, "role", None) if actor is not None else None
    created = as_utc(row.created_at)
    return {
        "id": str(row.id),
        "appointment_id": str(row.appointment_id),
        "from_status": row.from_status,
        "to_status": row.to_status,
        "actor_type": row.actor_type,
        "actor_user_id": str(row.actor_user_id) if row.actor_user_id else None,
        "actor_name": actor.full_name if actor is not None else None,
        "actor_role": getattr(role, "value", role),
        "reason": row.reason,
        "created_at": created.isoformat() if created else None,
    }


def status_history(appointment_id):
    return (
        AppointmentStatusHistory.query.filter_by(appointment_id=appointment_id)
        .order_by(AppointmentStatusHistory.created_at, AppointmentStatusHistory.id)
        .all()
    )


# --- the automatic transition -------------------------------------------------


def mark_due_no_shows(now=None):
    """Move past-due SCHEDULED appointments to NO_SHOW; return their ids.

    Due means: a booked slot (walk-ins have none) whose start plus the grace
    period is not after ``now``, and no earlier override. Idempotent.
    """
    settings = get_appointment_settings()
    if not settings["no_show_auto_enabled"]:
        return []
    now = as_utc(now) if now is not None else utcnow()
    grace = int(settings["no_show_grace_minutes"])
    cutoff = now - timedelta(minutes=grace)

    statement = (
        update(Appointment)
        .where(
            Appointment.status == AppointmentStatus.SCHEDULED,
            Appointment.source != AppointmentSource.WALK_IN,
            Appointment.scheduled_start.isnot(None),
            Appointment.scheduled_start <= cutoff,
            Appointment.no_show_overridden_at.is_(None),
        )
        .values(status=AppointmentStatus.NO_SHOW, updated_at=now)
        .returning(Appointment.id, Appointment.scheduled_start)
        .execution_options(synchronize_session=False)
    )
    try:
        marked = db.session.execute(statement).all()
        for appointment_id, slot in marked:
            _after_auto_no_show(appointment_id, as_utc(slot), grace)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    # Objects already loaded in this session still hold the old status.
    db.session.expire_all()
    ids = [appointment_id for appointment_id, _ in marked]
    for appointment_id in ids:
        _notify_no_show(appointment_id, grace)
    return ids


def _after_auto_no_show(appointment_id, slot, grace):
    from app.billing.service import void_open_draft
    from app.notifications.service import resolve_notifications

    record_status_change(appointment_id, AppointmentStatus.SCHEDULED, AppointmentStatus.NO_SHOW)
    record_audit(
        "appointment.no_show_auto",
        "appointment",
        appointment_id,
        actor_role="SYSTEM",
        after={
            "from": AppointmentStatus.SCHEDULED.value,
            "to": AppointmentStatus.NO_SHOW.value,
            "slot": slot.isoformat(),
            "slot_local": slot.astimezone(hospital_tz()).isoformat(),
            "grace_minutes": grace,
        },
    )
    # Drafts start at check-in, so a scheduled appointment rarely has one; if it
    # does, it can never become payable.
    appointment = db.session.get(Appointment, appointment_id)
    void_open_draft(appointment, None, "Appointment no_show")
    resolve_notifications("appointment", appointment_id, event_prefix="queue.wait")
    enqueue_event(
        "appointment.status_changed",
        "appointment",
        appointment_id,
        {"appointment_id": str(appointment_id), "status": AppointmentStatus.NO_SHOW.value},
    )


def _notify_no_show(appointment_id, grace):
    from app.notifications.service import notify

    appointment = db.session.get(Appointment, appointment_id)
    if appointment is None:
        return
    slot = as_utc(appointment.scheduled_start)
    doctor_user = appointment.doctor.user if appointment.doctor else None
    try:
        notify(
            "appointment.no_show",
            appointment,
            {
                "entity_type": "appointment",
                "entity_id": str(appointment.id),
                "doctor_name": doctor_user.full_name if doctor_user else "the doctor",
                "slot_time": slot.astimezone(hospital_tz()).strftime("%H:%M") if slot else "",
                "grace_minutes": grace,
                "severity": "INFO",
                "dedupe_key": f"appointment.no_show:{appointment.id}",
            },
        )
    except Exception:  # an alert must never undo the transition
        db.session.rollback()


# --- manual override ------------------------------------------------------------


def _parse_target(value):
    if isinstance(value, str):
        normalized = value.strip().upper().replace("-", "_")
        try:
            target = AppointmentStatus(normalized)
        except ValueError:
            target = None
        if target in OVERRIDE_TARGETS:
            return target
    raise unprocessable(
        "Invalid target status",
        {"target_status": ["Use CHECKED_IN (checked-in) or SCHEDULED"]},
    )


def _parse_reason(value):
    reason = value.strip() if isinstance(value, str) else ""
    if len(reason) < REASON_MIN_LENGTH:
        raise unprocessable(
            "A reason is required",
            {"reason": [f"Give a reason of at least {REASON_MIN_LENGTH} characters"]},
        )
    return reason


def _is_today(appointment):
    start, end = hospital_day_bounds(hospital_today())
    moment = as_utc(appointment.scheduled_start or appointment.arrived_at)
    return moment is not None and start <= moment < end


def override_no_show(appointment_id, payload, actor):
    """Undo a no-show with a reason, as one transaction.

    Rules (may be tightened, never loosened):
    * reception: target CHECKED_IN, for today's appointments only;
    * admin: target SCHEDULED for any date, CHECKED_IN for today's only (a past
      day's appointment cannot join today's queue, which is per hospital day).
    """
    target = _parse_target(payload.get("target_status"))
    reason = _parse_reason(payload.get("reason"))
    appointment = db.session.get(Appointment, appointment_id)
    if appointment is None:
        raise not_found("Appointment not found")

    try:
        lock_row(Appointment, appointment.id)
        db.session.refresh(appointment)
        if appointment.status != AppointmentStatus.NO_SHOW:
            raise conflict(
                "Only a no-show appointment can be overridden",
                {"status": appointment.status.value},
            )
        today = _is_today(appointment)
        if actor.role == Role.RECEPTIONIST:
            if target != AppointmentStatus.CHECKED_IN:
                raise forbidden("Only an admin can restore a no-show to scheduled")
            if not today:
                raise forbidden("Reception can override only today's no-shows")
        elif actor.role != Role.ADMIN:
            raise forbidden()
        if target == AppointmentStatus.CHECKED_IN and not today:
            raise conflict(
                "Only today's appointments can be checked in; restore it to scheduled "
                "and reschedule instead"
            )

        now = utcnow()
        before = appointment.status
        appointment.status = target
        appointment.no_show_overridden_at = now
        appointment.no_show_overridden_by_id = actor.id
        if target == AppointmentStatus.CHECKED_IN:
            appointment.checked_in_at = now
            appointment.arrived_at = now
            from app.billing.service import ensure_draft_invoice_for_appointment

            ensure_draft_invoice_for_appointment(appointment, actor, commit=False)
        record_status_change(appointment.id, before, target, actor=actor, reason=reason)
        record_audit(
            "appointment.no_show_override",
            "appointment",
            appointment.id,
            actor=actor,
            after={"from": before.value, "to": target.value, "reason": reason},
        )
        enqueue_event(
            "appointment.status_changed",
            "appointment",
            appointment.id,
            {"appointment_id": str(appointment.id), "status": target.value},
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    if target == AppointmentStatus.CHECKED_IN:
        from app.claims.service import ensure_check_in_eligibility
        from app.notifications.emitters import queue_checked_in

        ensure_check_in_eligibility(appointment, actor)
        queue_checked_in(appointment)
    return appointment
