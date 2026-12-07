"""APT-12 and APT-13: automatic no-show after a grace period, and audited overrides.

The job is driven with an injected clock (``mark_due_no_shows(now=...)``), so no
test depends on the wall clock except the same-day rules, which use the real
hospital day on purpose.
"""

import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from app.common.enums import AppointmentSource, AppointmentStatus, InvoiceStatus
from app.common.time import hospital_today
from app.extensions import db
from tests.helpers import auth
from tests.test_admin_views import _create_appointment, _local_datetime

# 10:00 on Monday 7 January 2030 in Nairobi (UTC+3), which is 07:00 UTC.
SLOT = datetime(2030, 1, 7, 10, 0, tzinfo=ZoneInfo("Africa/Nairobi"))


def _booked(ids, start=SLOT, **overrides):
    # Stored in UTC, as the application stores slots (SQLite keeps no offset).
    start = start.astimezone(timezone.utc)
    values = {
        "scheduled_start": start,
        "scheduled_end": start + timedelta(minutes=30),
        "status": AppointmentStatus.SCHEDULED,
        "source": AppointmentSource.FOLLOW_UP,
    }
    values.update(overrides)
    appointment = _create_appointment(ids, **values)
    db.session.commit()
    return appointment


def _queued(queue):
    return {entry["appointment_id"] for doctor in queue["doctors"] for entry in doctor["entries"]}


def _run(now):
    from app.scheduling.no_show import mark_due_no_shows

    return mark_due_no_shows(now=now)


def _status(appointment_id):
    from app.scheduling.models import Appointment

    db.session.expire_all()
    return db.session.get(Appointment, appointment_id).status


def _history(appointment_id):
    from app.scheduling.models import AppointmentStatusHistory

    return (
        AppointmentStatusHistory.query.filter_by(appointment_id=appointment_id)
        .order_by(AppointmentStatusHistory.created_at)
        .all()
    )


def _set(client, tokens, **values):
    response = client.patch(
        "/api/v1/admin/appointment-settings", json=values, headers=auth(tokens["admin"])
    )
    assert response.status_code == 200, response.get_json()
    return response.get_json()["data"]


# --- the automatic transition -------------------------------------------------


def test_flips_exactly_at_slot_plus_grace(ids):
    appointment = _booked(ids)

    assert _run(SLOT + timedelta(minutes=29)) == []
    assert _status(appointment.id) == AppointmentStatus.SCHEDULED

    assert _run(SLOT + timedelta(minutes=30)) == [appointment.id]
    assert _status(appointment.id) == AppointmentStatus.NO_SHOW


def test_writes_system_history_and_audit(ids):
    from app.audit.models import AuditLog

    appointment = _booked(ids)
    _run(SLOT + timedelta(minutes=45))

    [row] = _history(appointment.id)
    assert row.from_status == "SCHEDULED" and row.to_status == "NO_SHOW"
    assert row.actor_type == "system" and row.actor_user_id is None and row.reason is None

    entry = AuditLog.query.filter_by(
        action="appointment.no_show_auto", entity_id=appointment.id
    ).one()
    assert entry.actor_user_id is None
    assert entry.after["grace_minutes"] == 30
    assert entry.after["slot"] == SLOT.astimezone(timezone.utc).isoformat()
    assert entry.after["from"] == "SCHEDULED" and entry.after["to"] == "NO_SHOW"


def test_skips_arrived_finished_and_walk_in_appointments(ids):
    late = SLOT + timedelta(hours=3)
    skipped = [
        _booked(ids, status=AppointmentStatus.CHECKED_IN, arrived_at=SLOT),
        _booked(ids, status=AppointmentStatus.IN_CONSULTATION, arrived_at=SLOT),
        _booked(ids, status=AppointmentStatus.COMPLETED, arrived_at=SLOT),
        _booked(ids, status=AppointmentStatus.CANCELLED),
        _create_appointment(
            ids,
            arrived_at=SLOT,
            status=AppointmentStatus.CHECKED_IN,
            source=AppointmentSource.WALK_IN,
        ),
    ]
    db.session.commit()
    before = {item.id: item.status for item in skipped}

    assert _run(late) == []
    for item in skipped:
        assert _status(item.id) == before[item.id]


def test_idempotent(ids):
    appointment = _booked(ids)
    assert _run(SLOT + timedelta(hours=1)) == [appointment.id]
    assert _run(SLOT + timedelta(hours=2)) == []
    assert len(_history(appointment.id)) == 1


def test_a_stale_check_in_never_overwrites_the_no_show(client, tokens, ids):
    from app.scheduling.models import Appointment

    appointment = _booked(ids, start=_local_datetime(hospital_today(), 0, 0))
    # The desk loaded the row as SCHEDULED; the job wins before the check-in lands.
    stale = db.session.get(Appointment, appointment.id)
    assert stale.status == AppointmentStatus.SCHEDULED
    from app.scheduling.no_show import mark_due_no_shows

    mark_due_no_shows(now=stale.scheduled_start + timedelta(hours=1))
    response = client.post(
        f"/api/v1/appointments/{appointment.id}/check-in", headers=auth(tokens["reception"])
    )
    assert response.status_code == 409, response.get_json()
    assert _status(appointment.id) == AppointmentStatus.NO_SHOW
    assert len(_history(appointment.id)) == 1


def test_check_in_first_wins(client, tokens, ids):
    appointment = _booked(ids, start=_local_datetime(hospital_today(), 0, 0))
    response = client.post(
        f"/api/v1/appointments/{appointment.id}/check-in", headers=auth(tokens["reception"])
    )
    assert response.status_code == 200
    assert _run(appointment.scheduled_start + timedelta(hours=1)) == []
    assert _status(appointment.id) == AppointmentStatus.CHECKED_IN


def test_grace_setting_applies_on_the_next_run(client, tokens, ids):
    appointment = _booked(ids)
    _set(client, tokens, no_show_grace_minutes=60)
    assert _run(SLOT + timedelta(minutes=59)) == []
    assert _run(SLOT + timedelta(minutes=60)) == [appointment.id]


def test_disabled_toggle_stops_the_job(client, tokens, ids):
    appointment = _booked(ids)
    _set(client, tokens, no_show_auto_enabled=False)
    assert _run(SLOT + timedelta(hours=5)) == []
    assert _status(appointment.id) == AppointmentStatus.SCHEDULED
    _set(client, tokens, no_show_auto_enabled=True)
    assert _run(SLOT + timedelta(hours=5)) == [appointment.id]


def test_overridden_appointments_are_never_re_marked(client, tokens, ids):
    appointment = _booked(ids)
    _run(SLOT + timedelta(hours=1))
    response = client.post(
        f"/api/v1/appointments/{appointment.id}/no-show-override",
        json={"target_status": "SCHEDULED", "reason": "Patient phoned; clinic was closed"},
        headers=auth(tokens["admin"]),
    )
    assert response.status_code == 200, response.get_json()
    assert _run(SLOT + timedelta(days=2)) == []
    assert _status(appointment.id) == AppointmentStatus.SCHEDULED


def test_the_slot_is_an_instant_in_hospital_time(ids):
    # 10:00 in Nairobi is 07:00 UTC; with 30 minutes' grace it flips at 07:30 UTC.
    appointment = _booked(ids)
    assert SLOT.astimezone(timezone.utc).hour == 7
    assert _run(datetime(2030, 1, 7, 7, 29, tzinfo=timezone.utc)) == []
    assert _run(datetime(2030, 1, 7, 7, 30, tzinfo=timezone.utc)) == [appointment.id]


def test_side_effects(client, tokens, ids):
    from app.admin.staff_service import admin_queue
    from app.billing.models import Invoice
    from app.billing.service import ensure_draft_invoice_for_appointment
    from app.notifications.models import Notification
    from app.tasks.notifications import appointment_reminders, queue_wait_scan

    appointment = _booked(ids, start=_local_datetime(hospital_today(), 0, 0))
    draft = ensure_draft_invoice_for_appointment(appointment)
    assert draft.status == InvoiceStatus.DRAFT
    _run(appointment.scheduled_start + timedelta(hours=1))

    db.session.expire_all()
    assert db.session.get(Invoice, draft.id).status == InvoiceStatus.VOIDED
    queued = _queued(admin_queue())
    assert str(appointment.id) not in queued

    appointment_reminders.run()
    queue_wait_scan.run()
    events = {
        item.event_type for item in Notification.query.filter_by(entity_id=appointment.id).all()
    }
    assert not {event for event in events if "reminder" in event or "queue.wait" in event}

    alerts = Notification.query.filter_by(event_type="appointment.no_show").all()
    recipients = {item.recipient_user_id for item in alerts}
    assert {ids["reception_id"], ids["admin_id"]} <= recipients
    assert ids["doctor_user_id"] not in recipients
    assert {item.severity for item in alerts} == {"INFO"}


def test_a_deferred_reminder_is_not_sent_after_a_no_show(ids):
    from app.common.enums import NotificationChannel, NotificationStatus
    from app.notifications.models import NotificationDelivery
    from app.notifications.service import dispatch_delivery

    appointment = _booked(ids)
    delivery = NotificationDelivery(
        patient_id=ids["patient_id"],
        channel=NotificationChannel.SMS,
        template_key="appointment_reminder_2h",
        recipient_address="0700000005",
        payload={"entity_type": "appointment", "entity_id": str(appointment.id)},
        status=NotificationStatus.QUEUED,
        dedupe_key=f"reminder-test:{appointment.id}",
    )
    db.session.add(delivery)
    db.session.commit()
    _run(SLOT + timedelta(hours=1))

    result = dispatch_delivery(delivery.id)
    assert result.status == NotificationStatus.CANCELLED
    assert result.attempts == 0


def test_risk_score_counts_automatic_no_shows(client, tokens, ids):
    _booked(ids)
    _run(SLOT + timedelta(hours=1))
    response = client.get(
        f"/api/v1/patients/{ids['patient_id']}/no-show-risk", headers=auth(tokens["admin"])
    )
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["data"]["score"] > 0


# --- manual override ------------------------------------------------------------


def _no_show_today(ids, hour=0):
    appointment = _booked(ids, start=_local_datetime(hospital_today(), hour, 0))
    _run(appointment.scheduled_start + timedelta(hours=1))
    assert _status(appointment.id) == AppointmentStatus.NO_SHOW
    return appointment


def _override(client, token, appointment_id, target="CHECKED_IN", reason="Arrived late, traffic"):
    return client.post(
        f"/api/v1/appointments/{appointment_id}/no-show-override",
        json={"target_status": target, "reason": reason},
        headers=auth(token),
    )


def test_reception_checks_in_a_same_day_no_show(client, tokens, ids):
    from app.admin.staff_service import admin_queue
    from app.audit.models import AuditLog

    appointment = _no_show_today(ids)
    response = _override(client, tokens["reception"], appointment.id)
    assert response.status_code == 200, response.get_json()
    body = response.get_json()["data"]
    assert body["status"] == "CHECKED_IN"
    assert body["arrived_at"] is not None
    assert body["no_show_overridden_at"] is not None

    queued = _queued(admin_queue())
    assert str(appointment.id) in queued

    rows = _history(appointment.id)
    assert [(row.from_status, row.to_status, row.actor_type) for row in rows] == [
        ("SCHEDULED", "NO_SHOW", "system"),
        ("NO_SHOW", "CHECKED_IN", "user"),
    ]
    assert rows[1].actor_user_id == ids["reception_id"]
    assert rows[1].reason == "Arrived late, traffic"

    entry = AuditLog.query.filter_by(
        action="appointment.no_show_override", entity_id=appointment.id
    ).one()
    assert entry.actor_user_id == ids["reception_id"]
    assert entry.actor_role == "RECEPTIONIST"
    assert entry.after == {
        "from": "NO_SHOW",
        "to": "CHECKED_IN",
        "reason": "Arrived late, traffic",
    }


def test_reception_cannot_override_another_day_or_restore(client, tokens, ids):
    past = _booked(ids)
    _run(SLOT + timedelta(hours=1))
    assert _override(client, tokens["reception"], past.id).status_code == 403

    today = _no_show_today(ids)
    restored = _override(client, tokens["reception"], today.id, target="SCHEDULED")
    assert restored.status_code == 403
    assert _status(today.id) == AppointmentStatus.NO_SHOW


def test_admin_restores_any_date_but_checks_in_same_day_only(client, tokens, ids):
    past = _booked(ids)
    _run(SLOT + timedelta(hours=1))
    # Tightened: a past day's appointment cannot join today's queue.
    assert _override(client, tokens["admin"], past.id).status_code == 409
    restored = _override(client, tokens["admin"], past.id, target="SCHEDULED")
    assert restored.status_code == 200, restored.get_json()
    assert _status(past.id) == AppointmentStatus.SCHEDULED

    today = _no_show_today(ids)
    assert _override(client, tokens["admin"], today.id).status_code == 200


@pytest.mark.parametrize("role", ["doctor", "cashier", "patient"])
def test_other_roles_are_forbidden(client, tokens, ids, role):
    appointment = _no_show_today(ids)
    assert _override(client, tokens[role], appointment.id).status_code == 403
    assert _status(appointment.id) == AppointmentStatus.NO_SHOW


@pytest.mark.parametrize("reason", [None, "", "          ", "  short   ", "123456789"])
def test_reason_is_required(client, tokens, ids, reason):
    appointment = _no_show_today(ids)
    payload = {"target_status": "CHECKED_IN"}
    if reason is not None:
        payload["reason"] = reason
    response = client.post(
        f"/api/v1/appointments/{appointment.id}/no-show-override",
        json=payload,
        headers=auth(tokens["reception"]),
    )
    assert response.status_code == 422, response.get_json()
    assert _status(appointment.id) == AppointmentStatus.NO_SHOW


def test_only_no_show_can_be_overridden(client, tokens, ids):
    appointment = _booked(ids, start=_local_datetime(hospital_today(), 0, 0))
    assert _override(client, tokens["admin"], appointment.id).status_code == 409
    assert _override(client, tokens["admin"], appointment.id, target="COMPLETED").status_code == 422


def test_override_rolls_back_as_one(client, tokens, ids, monkeypatch):
    appointment = _no_show_today(ids)

    def boom(*args, **kwargs):
        raise RuntimeError("audit store unavailable")

    monkeypatch.setattr("app.scheduling.no_show.record_audit", boom)
    # Under TESTING the app re-raises unexpected errors instead of returning 500.
    with pytest.raises(RuntimeError, match="audit store unavailable"):
        _override(client, tokens["reception"], appointment.id)
    db.session.rollback()
    assert _status(appointment.id) == AppointmentStatus.NO_SHOW
    assert len(_history(appointment.id)) == 1


def test_status_history_endpoint(client, tokens, ids):
    appointment = _no_show_today(ids)
    _override(client, tokens["reception"], appointment.id)
    for role in ("admin", "reception", "doctor"):
        response = client.get(
            f"/api/v1/appointments/{appointment.id}/status-history", headers=auth(tokens[role])
        )
        assert response.status_code == 200, (role, response.get_json())
        items = response.get_json()["data"]["items"]
        assert [item["to_status"] for item in items] == ["NO_SHOW", "CHECKED_IN"]
        assert items[0]["actor_type"] == "system" and items[0]["actor_name"] is None
        assert items[1]["actor_name"] and items[1]["reason"] == "Arrived late, traffic"
    for role in ("cashier", "patient"):
        response = client.get(
            f"/api/v1/appointments/{appointment.id}/status-history", headers=auth(tokens[role])
        )
        assert response.status_code == 403, role


# --- settings -------------------------------------------------------------------


def test_settings_defaults_validation_and_audit(client, tokens):
    from app.audit.models import AuditLog

    headers = auth(tokens["admin"])
    current = client.get("/api/v1/admin/appointment-settings", headers=headers).get_json()["data"]
    assert current == {"no_show_auto_enabled": True, "no_show_grace_minutes": 30}

    for bad in (4, 241, "thirty", None, True):
        response = client.patch(
            "/api/v1/admin/appointment-settings",
            json={"no_show_grace_minutes": bad},
            headers=headers,
        )
        assert response.status_code == 422, bad
    assert (
        client.patch(
            "/api/v1/admin/appointment-settings", json={"unknown": 1}, headers=headers
        ).status_code
        == 422
    )

    _set(client, tokens, no_show_grace_minutes=45)
    entry = AuditLog.query.filter_by(action="appointment_settings.update").one()
    assert entry.before == {"no_show_grace_minutes": 30}
    assert entry.after == {"no_show_grace_minutes": 45}


@pytest.mark.parametrize("role", ["reception", "doctor", "cashier", "patient"])
def test_settings_are_admin_only(client, tokens, role):
    headers = auth(tokens[role])
    assert client.get("/api/v1/admin/appointment-settings", headers=headers).status_code == 403
    assert (
        client.patch(
            "/api/v1/admin/appointment-settings",
            json={"no_show_grace_minutes": 60},
            headers=headers,
        ).status_code
        == 403
    )


# --- append-only audit and history ------------------------------------------------


def _first_audit_id():
    from app.common.audit import record_audit

    entry = record_audit("test.entry", "test", None)
    db.session.commit()
    return entry.id


def _assert_refused(statement, params):
    with pytest.raises(Exception) as caught:
        db.session.execute(text(statement), params)
        db.session.flush()
    db.session.rollback()
    assert "append-only" in str(caught.value)


def test_audit_rows_cannot_be_updated_or_deleted_by_sql(app):
    audit_id = _first_audit_id()
    params = {"id": audit_id.hex if db.engine.dialect.name == "sqlite" else audit_id}
    _assert_refused("UPDATE audit_logs SET action = 'tampered' WHERE id = :id", params)
    _assert_refused("DELETE FROM audit_logs WHERE id = :id", params)

    from app.audit.models import AuditLog

    assert AuditLog.query.filter_by(id=audit_id).one().action == "test.entry"


def test_status_history_rows_cannot_be_updated_or_deleted_by_sql(ids):
    from app.scheduling.models import AppointmentStatusHistory

    appointment = _booked(ids)
    _run(SLOT + timedelta(hours=1))
    [row] = _history(appointment.id)
    params = {"id": row.id.hex if db.engine.dialect.name == "sqlite" else row.id}
    _assert_refused("UPDATE appointment_status_history SET reason = 'x' WHERE id = :id", params)
    _assert_refused("DELETE FROM appointment_status_history WHERE id = :id", params)
    assert AppointmentStatusHistory.query.filter_by(id=row.id).one().reason is None


@pytest.mark.skipif(
    "postgresql" not in os.getenv("MEDIFLOW_TEST_DATABASE_URL", ""),
    reason="TRUNCATE triggers exist only on Postgres",
)
def test_audit_table_cannot_be_truncated(app):
    _first_audit_id()
    with pytest.raises(Exception) as caught:
        db.session.execute(text("TRUNCATE audit_logs"))
    db.session.rollback()
    assert "append-only" in str(caught.value)


def test_existing_audit_writes_still_work(client, tokens, ids):
    from app.audit.models import AuditLog

    appointment = _booked(ids, start=_local_datetime(hospital_today(), 0, 0))
    before = AuditLog.query.count()
    response = client.post(
        f"/api/v1/appointments/{appointment.id}/check-in", headers=auth(tokens["reception"])
    )
    assert response.status_code == 200
    assert AuditLog.query.count() > before


@pytest.mark.skipif(
    "postgresql" not in os.getenv("MEDIFLOW_TEST_DATABASE_URL", ""),
    reason="row locks and concurrent transactions need Postgres",
)
@pytest.mark.parametrize("first", ["check_in", "job"])
def test_concurrent_check_in_and_job_stay_consistent(app, ids, first):
    """Whichever write wins, status and history agree and nothing is overwritten."""
    import threading

    from app.auth.models import User
    from app.common.locking import lock_row
    from app.scheduling.models import Appointment
    from app.scheduling.service import transition

    appointment = _booked(ids, start=_local_datetime(hospital_today(), 0, 0))
    appointment_id = appointment.id
    due = appointment.scheduled_start.astimezone(timezone.utc)
    reception_id = User.query.filter_by(email="reception@test.local").one().id
    db.session.remove()

    holding = threading.Event()
    outcomes = {}

    def check_in():
        from app.common.errors import ApiError

        with app.app_context():
            try:
                row = db.session.get(Appointment, appointment_id)
                if first == "check_in":
                    lock_row(Appointment, appointment_id)
                    holding.set()
                    threading.Event().wait(0.5)  # the job's UPDATE now waits on this lock
                else:
                    holding.wait()
                    threading.Event().wait(0.5)
                transition(row, AppointmentStatus.CHECKED_IN, db.session.get(User, reception_id))
                outcomes["check_in"] = "ok"
            except ApiError as error:
                outcomes["check_in"] = error.status_code
            finally:
                db.session.remove()

    def job():
        from app.scheduling.no_show import mark_due_no_shows

        with app.app_context():
            try:
                if first == "check_in":
                    holding.wait()
                    outcomes["job"] = mark_due_no_shows(now=due + timedelta(hours=1))
                else:
                    outcomes["job"] = mark_due_no_shows(now=due + timedelta(hours=1))
                    holding.set()
            finally:
                db.session.remove()

    threads = [threading.Thread(target=check_in), threading.Thread(target=job)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    final = _status(appointment_id)
    history = [(row.from_status, row.to_status) for row in _history(appointment_id)]
    if first == "check_in":
        assert outcomes == {"check_in": "ok", "job": []}
        assert final == AppointmentStatus.CHECKED_IN
        assert history == [("SCHEDULED", "CHECKED_IN")]
    else:
        assert outcomes == {"check_in": 409, "job": [appointment_id]}
        assert final == AppointmentStatus.NO_SHOW
        assert history == [("SCHEDULED", "NO_SHOW")]
