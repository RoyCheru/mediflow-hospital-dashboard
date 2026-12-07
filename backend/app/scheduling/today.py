"""Today's schedule (APT-11): the hospital day, decided on the server.

Three views stay distinct:

* Today's schedule: every appointment on the hospital's current day, any status
  except cancelled unless a status filter asks for it.
* Live queue: today's CHECKED_IN and IN_CONSULTATION appointments only
  (``app.scheduling.service.queue``).
* All appointments: any date, filterable.

An appointment belongs to the day of its slot; a walk-in (no slot) belongs to
the day it arrived. The queue uses the same rule, so every queue entry is also
in today's schedule.
"""

from datetime import timedelta

from sqlalchemy import and_, func, or_

from app.common.enums import AppointmentSource, AppointmentStatus
from app.common.errors import bad_request
from app.common.time import hospital_day_bounds, hospital_today
from app.extensions import db

RANGES = ("today", "tomorrow", "this_week", "past", "all")
COUNTED_STATUSES = (
    AppointmentStatus.SCHEDULED,
    AppointmentStatus.CHECKED_IN,
    AppointmentStatus.IN_CONSULTATION,
    AppointmentStatus.COMPLETED,
    AppointmentStatus.NO_SHOW,
)


def effective_time_between(start=None, end=None):
    """SQL clause: the appointment's slot (or a walk-in's arrival) is in [start, end)."""
    from app.scheduling.models import Appointment

    booked = [Appointment.source != AppointmentSource.WALK_IN]
    walk_in = [Appointment.source == AppointmentSource.WALK_IN]
    if start is not None:
        booked.append(Appointment.scheduled_start >= start)
        walk_in.append(Appointment.arrived_at >= start)
    if end is not None:
        booked.append(Appointment.scheduled_start < end)
        walk_in.append(Appointment.arrived_at < end)
    return or_(and_(*booked), and_(*walk_in))


def parse_range(value):
    """The validated range name, or None when the parameter is absent."""
    if value in (None, ""):
        return None
    if value not in RANGES:
        raise bad_request("Invalid range", {"range": [f"Use one of: {', '.join(RANGES)}"]})
    return value


def range_dates(name, today=None):
    """(first_day, last_day) of a named range, inclusive; None for an open end."""
    today = today or hospital_today()
    if name == "today":
        return today, today
    if name == "tomorrow":
        tomorrow = today + timedelta(days=1)
        return tomorrow, tomorrow
    if name == "this_week":
        monday = today - timedelta(days=today.weekday())
        return monday, monday + timedelta(days=6)
    if name == "past":
        return None, today - timedelta(days=1)
    return None, None


def range_clause(name, today=None):
    """SQL clause for a named range, or None for "all"."""
    first, last = range_dates(name, today)
    if first is None and last is None:
        return None
    start = hospital_day_bounds(first)[0] if first is not None else None
    end = hospital_day_bounds(last)[1] if last is not None else None
    return effective_time_between(start, end)


def apply_range(query, name, status_filtered=False, today=None):
    """Narrow an Appointment query to a range. Today hides cancelled rows unless
    the caller filters by status."""
    from app.scheduling.models import Appointment

    if name is None:
        return query
    clause = range_clause(name, today)
    if clause is not None:
        query = query.filter(clause)
    if name == "today" and not status_filtered:
        query = query.filter(Appointment.status != AppointmentStatus.CANCELLED)
    return query


def range_meta(name, today=None):
    first, last = range_dates(name, today) if name else (None, None)
    return {
        "range": name,
        "date_from": first.isoformat() if first else None,
        "date_to": last.isoformat() if last else None,
    }


def today_counts(doctor_id=None, department_id=None, today=None):
    """Today's appointments per status (cancelled left out), plus the total."""
    from app.scheduling.models import Appointment

    query = db.session.query(Appointment.status, func.count(Appointment.id)).filter(
        range_clause("today", today),
        Appointment.status != AppointmentStatus.CANCELLED,
    )
    if doctor_id is not None:
        query = query.filter(Appointment.doctor_id == doctor_id)
    if department_id is not None:
        query = query.filter(Appointment.department_id == department_id)
    found = dict(query.group_by(Appointment.status).all())
    counts = {status.value: int(found.get(status, 0)) for status in COUNTED_STATUSES}
    counts["total"] = sum(counts.values())
    return counts
