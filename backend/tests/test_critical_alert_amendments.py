"""Regression tests for critical-result alert lifecycle defects (fix batch 1)."""

from datetime import timedelta
from uuid import UUID

import pytest

from app.common.base import utcnow
from app.extensions import db
from app.lab.delegation_models import LabCriticalAlertEscalation
from app.lab.order_models import ItemStatus, LabOrderItem
from app.lab.report_models import AmendmentStatus, LabResultAmendment
from app.lab.result_models import LabCriticalAlert
from app.notifications.models import Notification, NotificationDelivery
from app.trends.models import Observation
from tests.test_covering_doctor_escalation import (
    _create_delegation,
    _delegation_body,
    _extra_doctor,
)
from tests.test_lab_results import (
    _call,
    _enable_external_channels,
    _in_processing,
    _link_price,
    _post,
    _save,
)
from tests.test_lab_results import (
    lab as _lab_fixture,
)

SENTINEL_TEST = "ZZ-SENTINEL-TEST"
SENTINEL_ANALYTE = "ZZ-SENTINEL-ANALYTE"
SENTINEL_UNIT = "ZZU"
SENTINEL_CRITICAL = 1.1111
SENTINEL_NORMAL = 7.7777

globals()["lab"] = _lab_fixture


def _sentinel_catalog_test(client, manager, ids):
    """Create a unique synthetic sentinel test through the catalog API."""
    response, ref = _call(client, manager, "get", "/lab/reference-data")
    assert response.status_code == 200
    dept = next(d for d in ref["departments"] if d["code"] == "BIOCHEM")
    spec = next(s for s in ref["specimen_types"] if s["code"] == "SERUM")
    test = _post(
        client,
        manager,
        "/lab/tests",
        {
            "code": "ZZSENT",
            "name": SENTINEL_TEST,
            "department_id": dept["id"],
            "specimen_type_id": spec["id"],
            "is_sensitive": False,
        },
        status=201,
    )
    _post(client, manager, "/lab/units", {"code": SENTINEL_UNIT}, status=201)
    param = _post(
        client,
        manager,
        f"/lab/tests/{test['id']}/parameters",
        {
            "code": "zzs",
            "name": SENTINEL_ANALYTE,
            "unit": SENTINEL_UNIT,
            "decimals": 4,
            "plausibility_low": 0,
            "plausibility_high": 100,
        },
        status=201,
    )
    _post(
        client,
        manager,
        f"/lab/parameters/{param['id']}/ranges",
        {
            "sex": "female",
            "age_unit": "years",
            "age_low_value": 0,
            "age_high_value": None,
            "low": 5.0,
            "high": 9.0,
            "critical_low": 2.0,
            "critical_high": 10.0,
        },
        status=201,
    )
    _post(client, manager, f"/lab/tests/{test['id']}/submit")
    _post(client, manager, f"/lab/tests/{test['id']}/approve", status=201)
    _link_price(ids, test["id"], "ZZSENT", 60000)
    return test


def _sentinel_lab(client, lab, ids):
    lab = dict(lab)
    lab["tests"] = dict(lab["tests"])
    lab["tests"]["sentinel"] = _sentinel_catalog_test(client, lab["tokens"]["lab_manager"], ids)
    return lab


def _release_sentinel_critical(client, lab, ids, value=SENTINEL_CRITICAL):
    order, item = _in_processing(client, lab, key="sentinel")
    _enable_external_channels()
    _save(client, lab["tokens"]["technician"], item, [{"code": "zzs", "value": value}])
    _post(client, lab["tokens"]["technician"], f"/lab/items/{item}/submit")
    _post(
        client,
        lab["tokens"]["technician"],
        f"/lab/items/{item}/communications",
        {
            "notified_name": "Dan Doctor",
            "notified_role": "Ordering doctor",
            "method": "phone",
            "read_back_confirmed": True,
        },
        status=201,
    )
    response, _ = _call(client, lab["tokens"]["senior"], "post", f"/lab/items/{item}/verify")
    assert response.status_code == 200, response.get_json()
    alert = (
        LabCriticalAlert.query.filter_by(item_id=UUID(item))
        .order_by(LabCriticalAlert.created_at.desc())
        .first()
    )
    assert alert is not None
    return order, item, alert


def _start_and_verify_amendment(client, lab, item, value):
    response, amendment = _call(
        client,
        lab["tokens"]["senior"],
        "post",
        f"/lab/items/{item}/amendments",
        {
            "reason_code": "transcription_error",
            "reason": "Sentinel transcription correction",
        },
    )
    assert response.status_code == 201, response.get_json()
    save, _ = _call(
        client,
        lab["tokens"]["technician"],
        "put",
        f"/lab/amendments/{amendment['id']}/results",
        {"results": [{"code": "zzs", "value": value}]},
    )
    assert save.status_code == 200, save.get_json()
    submit, _ = _call(
        client,
        lab["tokens"]["technician"],
        "post",
        f"/lab/amendments/{amendment['id']}/submit",
        {},
    )
    assert submit.status_code == 200, submit.get_json()
    return amendment["id"]


def test_critical_to_normal_amendment_closes_alert_and_captures_normal_trend(client, lab, ids):
    """D-01: critical -> normal amendment closes the open alert in Postgres/SQLite.

    Fails on current code on PostgreSQL: outcome VARCHAR(32) receives the
    34-char `closed_amended_no_longer_critical`, raising DataError and rolling
    the amendment/release/closure back.
    """
    lab = _sentinel_lab(client, lab, ids)
    doctor_user_id = ids["doctor_user_id"]
    delegate_user, _delegate = _extra_doctor(
        client, ids, "delegate.sentinel@test.local", "0700000041", "LIC-ZZ1"
    )
    now = utcnow()
    _create_delegation(
        client,
        lab["tokens"]["doctor"],
        _delegation_body(
            doctor_user_id,
            delegate_user.id,
            now - timedelta(minutes=1),
            now + timedelta(hours=1),
        ),
    )
    order, item, alert = _release_sentinel_critical(client, lab, ids)
    assert _call(client, lab["tokens"]["doctor"], "get", "/lab/critical-alerts")[1]["items"]
    assert _call(client, _delegate, "get", "/lab/critical-alerts")[1]["items"]

    amendment_id = _start_and_verify_amendment(client, lab, item, SENTINEL_NORMAL)
    try:
        verify, verify_body = _call(
            client,
            lab["tokens"]["senior2"],
            "post",
            f"/lab/amendments/{amendment_id}/verify",
            {},
        )
    except Exception as exc:  # noqa: BLE001 - reproduce the reported DataError clearly
        pytest.fail(f"critical-to-normal amendment raised {type(exc).__name__}: {exc}")
    assert verify.status_code == 200, verify_body

    db.session.expire_all()
    amendment = db.session.get(LabResultAmendment, UUID(amendment_id))
    item_row = db.session.get(LabOrderItem, UUID(item))
    assert amendment.status == AmendmentStatus.VERIFIED
    assert item_row.status == ItemStatus.AMENDED

    alerts = LabCriticalAlert.query.filter_by(item_id=UUID(item)).all()
    assert len(alerts) == 1
    closed = db.session.get(LabCriticalAlert, alert.id)
    assert closed.acknowledged_at is not None
    assert closed.action_taken == "amended, no longer critical"
    assert closed.acknowledgment_note == "amended, no longer critical"
    outcomes = [
        row.outcome for row in LabCriticalAlertEscalation.query.filter_by(alert_id=alert.id).all()
    ]
    assert "closed_amended_normal" in outcomes
    from app.audit.models import AuditLog

    assert AuditLog.query.filter_by(action="lab.critical_alert_closed_amendment").count() == 1

    from app.common.base import as_utc
    from app.lab.results import run_critical_escalations

    later = as_utc(closed.released_at) + timedelta(minutes=61)
    assert run_critical_escalations(now=later)["escalated"] == 0
    history = LabCriticalAlertEscalation.query.filter_by(alert_id=alert.id).all()
    assert not any(row.level > 1 for row in history)

    for token in (lab["tokens"]["doctor"], _delegate):
        open_items = _call(client, token, "get", "/lab/critical-alerts")[1]["items"]
        assert not open_items

    closed_notes = Notification.query.filter_by(event_type="lab.critical_alert_closed").all()
    assert {note.recipient_user_id for note in closed_notes} >= {
        doctor_user_id,
        delegate_user.id,
    }
    amended_notes = Notification.query.filter_by(event_type="lab.report_amended").all()
    assert any(note.recipient_user_id == doctor_user_id for note in amended_notes)
    for note in closed_notes + amended_notes:
        assert SENTINEL_TEST not in (note.title or "") and SENTINEL_TEST not in (note.body or "")
        assert SENTINEL_ANALYTE not in (note.body or "")
        assert str(SENTINEL_NORMAL) not in (note.body or "")
    for delivery in NotificationDelivery.query.all():
        text = f"{delivery.payload}"
        assert SENTINEL_TEST not in text and SENTINEL_ANALYTE not in text
        assert str(SENTINEL_NORMAL) not in text

    observations = (
        Observation.query.filter_by(patient_id=UUID(order["patient_id"]), display_code="zzs")
        .order_by(Observation.created_at)
        .all()
    )
    assert observations
    old_obs = [o for o in observations if o.value_numeric == pytest.approx(SENTINEL_CRITICAL)]
    new_obs = [o for o in observations if o.value_numeric == pytest.approx(SENTINEL_NORMAL)]
    assert old_obs and old_obs[0].status == "amended"
    assert new_obs and new_obs[-1].status == "final"


def test_critical_to_normal_amendment_failure_is_atomic_retryable_and_reports_stuck(
    client, lab, ids, app, monkeypatch, caplog
):
    """D-01: closure failure is atomic/retryable and the stuck report works."""
    from app.audit.models import AuditLog
    from app.notifications.service import resolve_notifications

    lab = _sentinel_lab(client, lab, ids)
    order, item, alert = _release_sentinel_critical(client, lab, ids)
    amendment_id = _start_and_verify_amendment(client, lab, item, SENTINEL_NORMAL)
    with app.app_context():
        before_notifications = (
            Notification.query.filter_by(entity_id=alert.id).order_by(Notification.created_at).all()
        )
        before_resolved = {note.id: note.resolved_at for note in before_notifications}
        before_audit = AuditLog.query.filter_by(
            action="lab.critical_alert_closed_amendment"
        ).count()

    def fail_closure(*args, **kwargs):
        raise RuntimeError("forced closure failure")

    monkeypatch.setattr("app.notifications.service.resolve_notifications", fail_closure)
    try:
        response, _ = _call(
            client,
            lab["tokens"]["senior2"],
            "post",
            f"/lab/amendments/{amendment_id}/verify",
            {},
        )
        body = response.get_json()
        assert response.status_code == 503, body
        error = body["error"]
        assert error["code"] == "LAB_CRITICAL_UPDATE_FAILED"
        assert error["details"]["retryable"] is True
        serialized = str(body)
        assert SENTINEL_TEST not in serialized
        assert SENTINEL_ANALYTE not in serialized
        assert str(SENTINEL_NORMAL) not in serialized
        assert any(
            "Critical alert update failed action=verify_amendment" in record.message
            for record in caplog.records
        )
        assert all(SENTINEL_TEST not in record.message for record in caplog.records)
        assert all(SENTINEL_ANALYTE not in record.message for record in caplog.records)
        assert all(str(SENTINEL_NORMAL) not in record.message for record in caplog.records)
    finally:
        monkeypatch.setattr(
            "app.notifications.service.resolve_notifications", resolve_notifications
        )

    db.session.expire_all()
    amendment = db.session.get(LabResultAmendment, UUID(amendment_id))
    assert amendment.status == AmendmentStatus.SUBMITTED
    assert amendment.verified_at is None
    item_row = db.session.get(LabOrderItem, UUID(item))
    assert item_row.status == ItemStatus.VERIFIED
    alert_row = db.session.get(LabCriticalAlert, alert.id)
    assert alert_row.acknowledged_at is None
    assert alert_row.action_taken is None
    history = LabCriticalAlertEscalation.query.filter_by(alert_id=alert.id).all()
    assert [row.outcome for row in history] == ["notified"]
    assert (
        AuditLog.query.filter_by(action="lab.critical_alert_closed_amendment").count()
        == before_audit
    )
    with app.app_context():
        notes = (
            Notification.query.filter_by(entity_id=alert.id).order_by(Notification.created_at).all()
        )
        assert {note.id: note.resolved_at for note in notes} == before_resolved
        assert (
            Notification.query.filter_by(
                event_type="lab.critical_alert_closed", entity_id=None
            ).count()
            == 0
        )

    # Read-only stuck-amendment report finds the failed transaction's visible
    # SUBMITTED amendment + open alert without changing anything.
    runner = app.test_cli_runner()
    report = runner.invoke(args=["report-stuck-critical-amendments"])
    assert report.exit_code == 0, report.output
    assert amendment_id in report.output
    assert str(order["id"])[:8].upper() in report.output
    assert SENTINEL_TEST not in report.output
    assert str(SENTINEL_NORMAL) not in report.output
    db.session.expire_all()
    assert (
        db.session.get(LabResultAmendment, UUID(amendment_id)).status == AmendmentStatus.SUBMITTED
    )
    assert db.session.get(LabCriticalAlert, alert.id).acknowledged_at is None

    # Once the closure fault is cleared, the same submitted amendment retries
    # cleanly and creates exactly one closure row/audit/notification set.
    response, body = _call(
        client,
        lab["tokens"]["senior2"],
        "post",
        f"/lab/amendments/{amendment_id}/verify",
        {},
    )
    assert response.status_code == 200, body
    db.session.expire_all()
    assert db.session.get(LabResultAmendment, UUID(amendment_id)).status == AmendmentStatus.VERIFIED
    assert db.session.get(LabOrderItem, UUID(item)).status == ItemStatus.AMENDED
    closed = db.session.get(LabCriticalAlert, alert.id)
    assert closed.acknowledged_at is not None
    closure_rows = [
        row
        for row in LabCriticalAlertEscalation.query.filter_by(alert_id=alert.id).all()
        if row.outcome == "closed_amended_normal"
    ]
    assert len(closure_rows) == 1
    assert AuditLog.query.filter_by(action="lab.critical_alert_closed_amendment").count() == 1
    closure_notes = Notification.query.filter_by(event_type="lab.critical_alert_closed").all()
    assert len(closure_notes) == 1
    assert SENTINEL_TEST not in (closure_notes[0].body or "")
    assert str(SENTINEL_NORMAL) not in (closure_notes[0].body or "")
