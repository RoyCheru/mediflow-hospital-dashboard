"""APT-11: Today's schedule is reachable for every role that needs it.

The Amina-style fixture is a follow-up booked for 10:00 today (hospital time)
whose patient never checked in. Before the fix the dashboard widget listed it,
its link opened the Live Queue (which correctly excludes it) and All
Appointments had no way to narrow the list to today.
"""

from datetime import timedelta, timezone

import pytest

from app.common.enums import AppointmentSource, AppointmentStatus
from app.common.time import hospital_today
from app.extensions import db
from tests.helpers import auth
from tests.test_admin_views import _create_appointment, _local_datetime

# Removed when the fix lands; strict so an accidental pass is reported.
NOT_YET = pytest.mark.xfail(
    strict=True, reason="APT-11 is not implemented yet (Step 1 reproduction)"
)


def _amina(ids, today=None, hour=10, minute=0, **overrides):
    today = today or hospital_today()
    # Stored in UTC, as the application stores slots (SQLite keeps no offset).
    start = _local_datetime(today, hour, minute).astimezone(timezone.utc)
    values = {
        "scheduled_start": start,
        "scheduled_end": start + timedelta(minutes=30),
        "status": AppointmentStatus.SCHEDULED,
        "source": AppointmentSource.FOLLOW_UP,
    }
    values.update(overrides)
    return _create_appointment(ids, **values)


def _ids_of(items, key="id"):
    return {item[key] for item in items}


def test_repro_widget_lists_it_but_the_live_queue_does_not(client, tokens, ids):
    """Evidence for Problem 1: both of these are correct on their own."""
    amina = _amina(ids)
    db.session.commit()
    headers = auth(tokens["admin"])

    summary = client.get("/api/v1/admin/dashboard/summary", headers=headers).get_json()["data"]
    assert str(amina.id) in _ids_of(summary["today_schedule"])

    queue = client.get("/api/v1/admin/queue", headers=headers).get_json()["data"]
    queued = {entry["appointment_id"] for doctor in queue["doctors"] for entry in doctor["entries"]}
    assert str(amina.id) not in queued


@NOT_YET
def test_all_appointments_today_range(client, tokens, ids):
    today = hospital_today()
    amina = _amina(ids)
    yesterday = _amina(ids, today=today - timedelta(days=1), hour=11)
    tomorrow = _amina(ids, today=today + timedelta(days=1), hour=11)
    cancelled = _amina(ids, hour=12, status=AppointmentStatus.CANCELLED)
    db.session.commit()
    headers = auth(tokens["admin"])

    body = client.get("/api/v1/admin/appointments?range=today", headers=headers).get_json()
    returned = _ids_of(body["data"])
    assert str(amina.id) in returned
    assert str(yesterday.id) not in returned
    assert str(tomorrow.id) not in returned
    # Today's schedule leaves cancelled appointments out unless asked for.
    assert str(cancelled.id) not in returned
    assert body["meta"]["range"] == "today"
    assert body["meta"]["date_from"] == today.isoformat()

    everything = client.get("/api/v1/admin/appointments?range=all", headers=headers).get_json()
    assert {str(amina.id), str(yesterday.id), str(tomorrow.id), str(cancelled.id)} <= _ids_of(
        everything["data"]
    )

    asked = client.get(
        "/api/v1/admin/appointments?range=today&status=CANCELLED", headers=headers
    ).get_json()
    assert _ids_of(asked["data"]) == {str(cancelled.id)}

    assert (
        client.get("/api/v1/admin/appointments?range=someday", headers=headers).status_code == 400
    )


@NOT_YET
def test_ranges_tomorrow_this_week_and_past(client, tokens, ids):
    today = hospital_today()
    amina = _amina(ids)
    yesterday = _amina(ids, today=today - timedelta(days=1), hour=11)
    tomorrow = _amina(ids, today=today + timedelta(days=1), hour=11)
    next_month = _amina(ids, today=today + timedelta(days=30), hour=11)
    db.session.commit()
    headers = auth(tokens["admin"])

    def returned(range_name):
        response = client.get(f"/api/v1/admin/appointments?range={range_name}", headers=headers)
        assert response.status_code == 200, response.get_json()
        return _ids_of(response.get_json()["data"])

    assert returned("tomorrow") == {str(tomorrow.id)}
    past = returned("past")
    assert str(yesterday.id) in past and str(amina.id) not in past
    week = returned("this_week")
    assert str(amina.id) in week and str(next_month.id) not in week


@NOT_YET
def test_today_boundaries_around_local_midnight(client, tokens, ids):
    today = hospital_today()
    first = _amina(ids, hour=0, minute=0)
    last = _amina(ids, hour=23, minute=59)
    before = _amina(ids, today=today - timedelta(days=1), hour=23, minute=59)
    after = _amina(ids, today=today + timedelta(days=1), hour=0, minute=0)
    db.session.commit()

    body = client.get(
        "/api/v1/admin/appointments?range=today", headers=auth(tokens["admin"])
    ).get_json()
    returned = _ids_of(body["data"])
    assert {str(first.id), str(last.id)} <= returned
    assert not {str(before.id), str(after.id)} & returned


@NOT_YET
def test_widget_counts_by_status(client, tokens, ids):
    _amina(ids)
    _amina(ids, hour=11, status=AppointmentStatus.NO_SHOW)
    _create_appointment(
        ids,
        arrived_at=_local_datetime(hospital_today(), 9).astimezone(timezone.utc),
        status=AppointmentStatus.CHECKED_IN,
        source=AppointmentSource.WALK_IN,
    )
    db.session.commit()

    summary = client.get(
        "/api/v1/admin/dashboard/summary", headers=auth(tokens["admin"])
    ).get_json()["data"]
    counts = summary["today_counts"]
    assert counts["SCHEDULED"] == 1
    assert counts["CHECKED_IN"] == 1
    assert counts["NO_SHOW"] == 1
    assert counts["total"] == 3


@NOT_YET
def test_live_queue_reports_todays_appointments_when_empty(client, tokens, ids):
    _amina(ids)
    db.session.commit()

    queue = client.get("/api/v1/admin/queue", headers=auth(tokens["admin"])).get_json()["data"]
    assert queue["total_waiting"] == 0
    assert queue["today_counts"]["SCHEDULED"] == 1
    assert queue["today_counts"]["total"] == 1


@NOT_YET
def test_reception_and_doctor_can_list_today(client, tokens, ids):
    amina = _amina(ids)
    yesterday = _amina(ids, today=hospital_today() - timedelta(days=1), hour=11)
    db.session.commit()

    for role in ("reception", "doctor"):
        response = client.get("/api/v1/appointments?range=today", headers=auth(tokens[role]))
        assert response.status_code == 200, response.get_json()
        body = response.get_json()["data"]
        returned = _ids_of(body["items"])
        assert str(amina.id) in returned, role
        assert str(yesterday.id) not in returned, role
        assert body["range"] == "today"


def test_queue_is_a_subset_of_today(client, tokens, ids):
    today = hospital_today()
    amina = _amina(ids)
    waiting = _create_appointment(
        ids,
        arrived_at=_local_datetime(today, 9).astimezone(timezone.utc),
        status=AppointmentStatus.CHECKED_IN,
        source=AppointmentSource.WALK_IN,
    )
    db.session.commit()
    headers = auth(tokens["admin"])

    queue = client.get("/api/v1/admin/queue", headers=headers).get_json()["data"]
    queued = {entry["appointment_id"] for doctor in queue["doctors"] for entry in doctor["entries"]}
    schedule = client.get("/api/v1/admin/appointments?range=today", headers=headers).get_json()
    today_ids = _ids_of(schedule["data"])

    assert queued == {str(waiting.id)}
    assert queued <= today_ids
    assert today_ids - queued == {str(amina.id)}
