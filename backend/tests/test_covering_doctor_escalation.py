"""Covering doctor delegation, escalation chain, delivery failure, amendments and review."""

from datetime import timedelta
from uuid import UUID

from app.audit.models import AuditLog
from app.common.base import utcnow
from app.common.enums import NotificationStatus, Role
from app.extensions import db
from app.lab.delegation_models import DoctorDelegation, LabCriticalAlertEscalation
from app.lab.result_models import LabCriticalAlert, LabResult
from app.notifications.models import Notification, NotificationDelivery
from app.scheduling.models import Department, DoctorProfile
from tests.conftest import login, make_user
from tests.test_lab_results import (
    PASSWORD,
    _call,
    _complete,
    _enable_external_channels,
    _in_processing,
    _post,
    _release,
    _save,
)
from tests.test_lab_results import lab as _lab_fixture

globals()["lab"] = _lab_fixture


def _iso(dt):
    return dt.isoformat()


def _extra_doctor(client, ids, email, phone, license_number="LIC-EXTRA"):
    user = make_user(email, phone, PASSWORD, Role.DOCTOR, "Extra", "Doctor")
    db.session.add(
        DoctorProfile(
            user_id=user.id,
            department_id=ids["department_id"],
            specialty="GP",
            license_number=license_number,
            consultation_fee_minor=1000,
        )
    )
    db.session.commit()
    return user, login(client, email, PASSWORD)


def _delegation_body(delegator_id, delegate_id, start, end, include_sensitive=False, reason=None):
    return {
        "delegator_id": str(delegator_id),
        "delegate_id": str(delegate_id),
        "start_at": _iso(start),
        "end_at": _iso(end),
        "reason": reason or "Annual leave coverage",
        "lab_results_and_alerts": True,
        "include_sensitive_results": include_sensitive,
    }


def _create_delegation(client, actor_token, body, status=201):
    response, data = _call(client, actor_token, "post", "/lab/delegations", body)
    assert response.status_code == status, response.get_json()
    return data


def _critical_release(client, lab, k=2.1):
    t = lab["tokens"]
    _, item = _in_processing(client, lab)
    _save(
        client,
        t["technician"],
        item,
        [
            {"code": "k", "value": k, "acknowledge_delta": True},
            {"code": "creat", "value": 70},
            {"code": "strip", "value": "Negative"},
        ],
    )
    _post(client, t["technician"], f"/lab/items/{item}/submit")
    _post(
        client,
        t["technician"],
        f"/lab/items/{item}/communications",
        {
            "notified_name": "Dr Dan",
            "notified_role": "Ordering doctor",
            "method": "phone",
            "read_back_confirmed": True,
        },
        status=201,
    )
    _post(client, t["senior"], f"/lab/items/{item}/verify")
    return LabCriticalAlert.query.filter_by(item_id=UUID(item)).order_by(
        LabCriticalAlert.created_at.desc()
    ).first(), UUID(item)


def _chain(client, token, levels, **settings):
    response, data = _call(
        client,
        token,
        "patch",
        "/lab/escalation-settings",
        {"levels": levels, **settings},
    )
    assert response.status_code == 200, response.get_json()
    return data


def _level(level, rule, timeout=None, channels=None):
    return {
        "level": level,
        "recipient_rule": rule,
        "timeout_minutes": timeout,
        "channels": channels or ["in_app"],
    }


def test_delegation_access_window_scope_overlap_and_no_chain(client, lab, ids):
    doctor_token = lab["tokens"]["doctor"]
    doctor_user_id = ids["doctor_user_id"]
    delegate_user, delegate = _extra_doctor(client, ids, "delegate@test.local", "0700000041")
    delegate2_user, delegate2 = _extra_doctor(
        client, ids, "delegate2@test.local", "0700000042", "LIC-EXTRA-2"
    )
    other_user, other = _extra_doctor(
        client, ids, "otherdoc@test.local", "0700000043", "LIC-EXTRA-3"
    )
    # The order belongs to the base lab doctor.
    order, item = _in_processing(client, lab)
    prefix = f"/lab/orders/{order['id']}"
    now = utcnow()

    # Outside the window -> 404 for another doctor.
    response, _ = _call(client, delegate, "get", prefix)
    assert response.status_code == 404

    # Scheduled (not started yet) does not grant access.
    scheduled = _create_delegation(
        client,
        doctor_token,
        _delegation_body(
            doctor_user_id,
            delegate_user.id,
            now + timedelta(minutes=20),
            now + timedelta(minutes=30),
        ),
    )
    assert scheduled["status"] == "scheduled"
    assert _call(client, delegate, "get", prefix)[0].status_code == 404

    # Active delegation grants the delegate access; overlapping same scope is refused.
    active = _create_delegation(
        client,
        doctor_token,
        _delegation_body(
            doctor_user_id,
            delegate_user.id,
            now - timedelta(seconds=1),
            now + timedelta(minutes=10),
        ),
    )
    assert active["status"] == "active"
    assert _call(client, delegate, "get", prefix)[0].status_code == 200
    overlap_response, _ = _call(
        client,
        doctor_token,
        "post",
        "/lab/delegations",
        _delegation_body(doctor_user_id, delegate2_user.id, now, now + timedelta(minutes=5)),
    )
    assert overlap_response.status_code == 409
    assert overlap_response.get_json()["error"]["details"]["code"] == "DELEGATION_OVERLAP"

    # Delegate cannot create or revoke on the delegator's behalf, or access other doctors' orders.
    response, _ = _call(
        client,
        delegate,
        "post",
        "/lab/delegations",
        _delegation_body(doctor_user_id, delegate2_user.id, now, now + timedelta(minutes=20)),
    )
    assert response.status_code == 403
    response, _ = _call(
        client,
        delegate,
        "post",
        f"/lab/delegations/{active['id']}/revoke",
        {"reason": "Trying to revoke"},
    )
    assert response.status_code == 403
    assert _call(client, other, "get", prefix)[0].status_code == 404

    # No chaining A -> B -> C: B's delegation to C does not carry A's order.
    _create_delegation(
        client,
        delegate,
        _delegation_body(
            delegate_user.id,
            delegate2_user.id,
            now - timedelta(minutes=1),
            now + timedelta(minutes=10),
        ),
    )
    assert _call(client, delegate2, "get", prefix)[0].status_code == 404

    # Boundary second: moving end_at before now ends access immediately.
    delegation = db.session.get(DoctorDelegation, UUID(active["id"]))
    delegation.end_at = utcnow() - timedelta(seconds=1)
    db.session.commit()
    assert _call(client, delegate, "get", prefix)[0].status_code == 404
    from app.lab.escalation import sync_expired_delegations

    expired = sync_expired_delegations()
    assert [row.id for row in expired] == [delegation.id]
    assert AuditLog.query.filter_by(action="delegation.expire").count() == 1
    for user_id in (doctor_user_id, delegate_user.id):
        assert (
            Notification.query.filter_by(
                event_type="lab.delegation_expired", recipient_user_id=user_id
            ).count()
            == 1
        )

    # Revoked delegation also stops immediately; history remains.
    t0 = utcnow()
    active2 = _create_delegation(
        client,
        doctor_token,
        _delegation_body(
            doctor_user_id,
            other_user.id,
            t0,
            t0 + timedelta(minutes=4),
        ),
    )
    assert _call(client, other, "get", prefix)[0].status_code == 200
    response, revoked = _call(
        client,
        doctor_token,
        "post",
        f"/lab/delegations/{active2['id']}/revoke",
        {"reason": "Returned from leave"},
    )
    assert response.status_code == 200, response.get_json()
    assert revoked["status"] == "revoked"
    assert _call(client, other, "get", prefix)[0].status_code == 404
    assert DoctorDelegation.query.count() == 4
    assert AuditLog.query.filter_by(action="delegation.create").count() == 4
    assert AuditLog.query.filter_by(action="delegation.revoke").count() == 1


def test_delegation_notifications_cover_ack_share_and_sensitive_scope(client, lab, ids):
    from app.lab.result_models import LabCriticalAlert

    doctor_user_id = ids["doctor_user_id"]
    doctor = lab["tokens"]["doctor"]
    delegate_user, delegate = _extra_doctor(client, ids, "delegate@test.local", "0700000041")
    _enable_external_channels()
    now = utcnow()
    created = _create_delegation(
        client,
        doctor,
        _delegation_body(
            doctor_user_id, delegate_user.id, now - timedelta(minutes=1), now + timedelta(hours=1)
        ),
    )
    for user_id in (doctor_user_id, delegate_user.id):
        note = (
            Notification.query.filter_by(event_type="lab.delegation_created")
            .filter(Notification.recipient_user_id == user_id)
            .one()
        )
        assert note.entity_id == UUID(created["id"])
    covering = _call(
        client,
        delegate,
        "get",
        "/lab/doctors/me/covering" if False else "/lab/delegations/covering",
    )[1]["items"]
    assert [row["id"] for row in covering] == [created["id"]]

    # Delegate can acknowledge a critical alert and act on behalf of the delegator.
    _chain(
        client,
        lab["tokens"]["lab_manager"],
        [
            _level(1, "ordering_doctor", 30, ["in_app"]),
            _level(2, "role:admin", None, ["in_app"]),
        ],
        require_action_note=True,
    )
    alert, item_id = _critical_release(client, lab)
    assert alert.current_level == 1
    # Both ordering doctor and delegate were notified at level 1.
    assert (
        Notification.query.filter_by(
            event_type="lab.critical_result", recipient_user_id=doctor_user_id
        ).count()
        == 1
    )
    assert (
        Notification.query.filter_by(
            event_type="lab.critical_result", recipient_user_id=delegate_user.id
        ).count()
        == 1
    )
    response, _ = _call(
        client, delegate, "post", f"/lab/critical-alerts/{alert.id}/acknowledge", {}
    )
    assert response.status_code == 422
    response, data = _call(
        client,
        delegate,
        "post",
        f"/lab/critical-alerts/{alert.id}/acknowledge",
        {"action_taken": "Called ward and reviewed result"},
    )
    assert response.status_code == 200, response.get_json()
    assert data["acknowledged_by"] == "Extra Doctor"
    assert data["acknowledged_on_behalf"] is True
    assert data["acknowledged_on_behalf_of_name"] == "Dan Doctor"
    audit = (
        AuditLog.query.filter_by(action="lab.critical_acknowledged_on_behalf")
        .order_by(AuditLog.created_at.desc())
        .first()
    )
    assert audit.actor_user_id == delegate_user.id
    assert audit.after["on_behalf_of"] == str(doctor_user_id)
    assert audit.after["delegation_id"] == created["id"]
    # Late second acknowledgement is rejected.
    assert (
        _call(client, doctor, "post", f"/lab/critical-alerts/{alert.id}/acknowledge", {})[
            0
        ].status_code
        == 409
    )

    # Delegate can see the order/results and share/unshare the report.
    order = db.session.get(
        __import__("app.lab.order_models", fromlist=["LabOrder"]).LabOrder, alert.order_id
    )
    assert _call(client, delegate, "get", f"/lab/orders/{order.id}")[0].status_code == 200
    response, _ = _call(
        client,
        delegate,
        "post",
        f"/lab/orders/{order.id}/share",
        {"comment": "Shared by covering doctor", "critical_contact_confirmed": True},
    )
    assert response.status_code == 200, response.get_json()
    response, _ = _call(
        client,
        delegate,
        "post",
        f"/lab/orders/{order.id}/unshare",
        {"reason": "Shared in error by covering doctor"},
    )
    assert response.status_code == 200, response.get_json()
    # Patient-facing report still names the ordering doctor.
    order_data = _call(client, doctor, "get", f"/lab/orders/{order.id}")[1]
    assert order_data["ordering_doctor"] == "Dan Doctor"
    assert order_data["covering_for"] is None

    # Sensitive result is hidden/locked for a delegation without sensitive scope.
    sensitive_order, sensitive_item = _in_processing(client, lab, key="hiv")
    _complete(client, lab["tokens"]["technician"], sensitive_item, k=2.1)
    _post(client, lab["tokens"]["technician"], f"/lab/items/{sensitive_item}/submit")
    _post(
        client,
        lab["tokens"]["technician"],
        f"/lab/items/{sensitive_item}/communications",
        {
            "notified_name": "Dr Dan",
            "notified_role": "Ordering doctor",
            "method": "phone",
            "read_back_confirmed": True,
        },
        status=201,
    )
    _post(client, lab["tokens"]["senior"], f"/lab/items/{sensitive_item}/verify")
    locked_order = _call(client, delegate, "get", f"/lab/orders/{sensitive_order['id']}")[1]
    assert locked_order["items"][0]["name"] == "Restricted test"
    assert locked_order["items"][0]["results"] == []
    assert locked_order["items"][0]["critical_alert"] is None
    sensitive_alert = LabCriticalAlert.query.filter_by(item_id=UUID(sensitive_item)).one()
    alert_ids = [
        row["id"] for row in _call(client, delegate, "get", "/lab/critical-alerts")[1]["items"]
    ]
    assert str(sensitive_alert.id) not in alert_ids
    # The sensitive alert did not notify the locked delegate.
    assert (
        Notification.query.filter_by(
            event_type="lab.critical_result", recipient_user_id=delegate_user.id
        ).count()
        == 1
    )

    # A delegation with sensitive scope grants access and audits every view.
    response, _ = _call(
        client,
        doctor,
        "post",
        f"/lab/delegations/{created['id']}/revoke",
        {"reason": "Replaced with sensitive coverage"},
    )
    assert response.status_code == 200, response.get_json()
    other_delegate_user, other_delegate = _extra_doctor(
        client, ids, "sensdelegate@test.local", "0700000044", "LIC-SENS"
    )
    sens_created = _create_delegation(
        client,
        doctor,
        _delegation_body(
            doctor_user_id,
            other_delegate_user.id,
            now - timedelta(minutes=1),
            now + timedelta(hours=1),
            include_sensitive=True,
        ),
    )
    granted_order = _call(client, other_delegate, "get", f"/lab/orders/{sensitive_order['id']}")[1]
    assert granted_order["items"][0]["name"] == "Chemistry HIVX"
    assert granted_order["items"][0]["results"]
    audit_view = (
        AuditLog.query.filter_by(action="lab.sensitive_result_view")
        .order_by(AuditLog.created_at.desc())
        .first()
    )
    assert audit_view is not None
    assert audit_view.actor_user_id == other_delegate_user.id
    assert audit_view.after["on_behalf_of"] == str(doctor_user_id)
    assert audit_view.after["delegation_id"] == sens_created["id"]


def test_escalation_chain_levels_skip_unresolvable_and_ack_stops(client, lab, ids):
    manager = lab["tokens"]["lab_manager"]
    head_user, head = _extra_doctor(client, ids, "head@test.local", "0700000045", "LIC-HEAD")
    _enable_external_channels()
    _chain(
        client,
        manager,
        [
            _level(1, "ordering_doctor", 5, ["in_app", "whatsapp", "sms"]),
            _level(2, "department_head", 5, ["sms"]),
            _level(3, "role:admin", None, ["in_app"]),
        ],
        require_action_note=False,
    )
    # No department head configured: level 1 -> level 2 skipped -> level 3 admin immediately.
    alert, _ = _critical_release(client, lab)
    assert alert.current_level == 1
    assert (
        _call(client, manager, "get", "/lab/critical-alerts?filter=not_reached")[1]["items"] == []
    )
    escalated = __import__(
        "app.lab.results", fromlist=["run_critical_escalations"]
    ).run_critical_escalations(utcnow() + timedelta(minutes=6))
    assert escalated == {"escalated": 2, "minutes": 30}
    db.session.expire_all()
    alert = db.session.get(LabCriticalAlert, alert.id)
    assert alert.current_level == 3
    assert alert.escalated_at is not None
    rows = (
        LabCriticalAlertEscalation.query.filter_by(alert_id=alert.id)
        .order_by(LabCriticalAlertEscalation.created_at)
        .all()
    )
    assert any(
        row.level == 2 and row.outcome == "skipped" and "No department head" in (row.error or "")
        for row in rows
    )
    assert any(row.level == 3 and row.outcome == "notified" for row in rows)
    assert (
        Notification.query.filter_by(
            event_type="lab.critical_escalated", recipient_user_id=ids["admin_id"]
        ).count()
        == 1
    )
    assert AuditLog.query.filter_by(action="lab.critical_escalated").count() == 2
    # Each level fires once.
    assert (
        __import__(
            "app.lab.results", fromlist=["run_critical_escalations"]
        ).run_critical_escalations(utcnow() + timedelta(minutes=7))["escalated"]
        == 0
    )

    # Department head resolves; ack by recipient stops further escalation.
    dept = db.session.get(Department, ids["department_id"])
    dept.head_user_id = head_user.id
    db.session.commit()
    _chain(
        client,
        manager,
        [
            _level(1, "ordering_doctor", 1, ["in_app"]),
            _level(2, "department_head", 1, ["in_app"]),
            _level(3, "role:admin", None, ["in_app"]),
        ],
    )
    alert2, _ = _critical_release(client, lab)
    __import__("app.lab.results", fromlist=["run_critical_escalations"]).run_critical_escalations(
        utcnow() + timedelta(minutes=2)
    )
    alert2 = db.session.get(LabCriticalAlert, alert2.id)
    assert alert2.current_level == 2
    response, acked = _call(
        client,
        head,
        "post",
        f"/lab/critical-alerts/{alert2.id}/acknowledge",
        {"action_taken": "Reviewed"},
    )
    assert response.status_code == 200, response.get_json()
    assert acked["acknowledged_by"] == "Extra Doctor"
    assert (
        __import__(
            "app.lab.results", fromlist=["run_critical_escalations"]
        ).run_critical_escalations(utcnow() + timedelta(minutes=10))["escalated"]
        == 0
    )
    assert db.session.get(LabCriticalAlert, alert2.id).current_level == 2


def test_delivery_failure_escalates_immediately_and_exhausted_chain_repeats(client, lab, ids):
    manager = lab["tokens"]["lab_manager"]
    doctor_user_id = ids["doctor_user_id"]
    _enable_external_channels()
    # One-level chain with external channels and no phone -> immediate failure/exhaustion.
    _chain(
        client,
        manager,
        [_level(1, "ordering_doctor", None, ["whatsapp", "sms"])],
        repeat_interval_minutes=5,
    )
    from app.auth.models import User

    row = db.session.get(User, doctor_user_id)
    row.phone = None
    db.session.commit()
    alert, _ = _critical_release(client, lab)
    db.session.expire_all()
    alert = db.session.get(LabCriticalAlert, alert.id)
    assert alert.delivery_state == "not_reached"
    assert (
        LabCriticalAlertEscalation.query.filter_by(
            alert_id=alert.id, level=1, outcome="failed"
        ).count()
        == 1
    )
    assert Notification.query.filter_by(event_type="lab.critical_not_reached").count() == 1
    queue = _call(client, manager, "get", "/lab/critical-alerts?filter=not_reached")[1]["items"]
    assert [item["id"] for item in queue] == [str(alert.id)]
    # Repeat interval fires again once due.
    from app.lab.results import run_critical_escalations

    run_critical_escalations(utcnow() + timedelta(minutes=6))
    assert Notification.query.filter_by(event_type="lab.critical_not_reached").count() == 2
    # Empty repeat interval does not repeat.
    _chain(
        client,
        manager,
        [_level(1, "ordering_doctor", None, ["whatsapp"])],
        repeat_interval_minutes=None,
    )
    alert2, _ = _critical_release(client, lab)
    count_before = Notification.query.filter_by(event_type="lab.critical_not_reached").count()
    run_critical_escalations(utcnow() + timedelta(hours=2))
    assert (
        Notification.query.filter_by(event_type="lab.critical_not_reached").count() == count_before
    )

    # Provider/delivery permanent failure on an otherwise addressed alert escalates immediately.
    row = db.session.get(User, doctor_user_id)
    row.phone = "0700000002"
    db.session.commit()
    _chain(
        client,
        manager,
        [
            _level(1, "ordering_doctor", 30, ["whatsapp"]),
            _level(2, "role:admin", None, ["in_app"]),
        ],
    )
    alert3, _ = _critical_release(client, lab)
    delivery = (
        NotificationDelivery.query.filter(
            NotificationDelivery.template_key == "lab_critical_result"
        )
        .order_by(NotificationDelivery.created_at.desc())
        .first()
    )
    assert delivery is not None
    delivery.status = NotificationStatus.FAILED
    delivery.last_error = "Provider rejected permanently"
    db.session.commit()
    run_critical_escalations(utcnow() + timedelta(minutes=1))
    alert3 = db.session.get(LabCriticalAlert, alert3.id)
    assert alert3.current_level == 2
    assert (
        Notification.query.filter_by(
            event_type="lab.critical_escalated", recipient_user_id=ids["admin_id"]
        ).count()
        == 1
    )


def test_admin_closure_review_and_amendments_close_or_link_alerts(client, lab, ids):

    admin = lab["tokens"]["admin"]
    doctor = lab["tokens"]["doctor"]
    manager = lab["tokens"]["lab_manager"]
    _enable_external_channels()
    # Admin closure requires note and is flagged in the review list.
    alert, item_id = _critical_release(client, lab)
    response, _ = _call(client, admin, "post", f"/lab/critical-alerts/{alert.id}/acknowledge", {})
    assert response.status_code == 422
    response, closed = _call(
        client,
        admin,
        "post",
        f"/lab/critical-alerts/{alert.id}/acknowledge",
        {"note": "Doctor unavailable; admin recorded action"},
    )
    assert response.status_code == 200, response.get_json()
    assert closed["acknowledged_on_behalf"] is True
    audit = (
        AuditLog.query.filter_by(action="lab.critical_acknowledged_on_behalf")
        .order_by(AuditLog.created_at.desc())
        .first()
    )
    assert audit.after["admin_closure"] is True
    closures = _call(client, manager, "get", "/lab/critical-alerts/admin-closures")[1]["items"]
    assert [row["id"] for row in closures] == [str(alert.id)]
    # Non-head doctor is not allowed to review admin closures.
    assert _call(client, doctor, "get", "/lab/critical-alerts/admin-closures")[0].status_code == 403

    # Amendment to a non-critical value closes the old alert with the system reason.
    _chain(client, manager, [_level(1, "ordering_doctor", 30, ["in_app"])])
    alert2, item_id2 = _critical_release(client, lab)
    response, amendment = _call(
        client,
        lab["tokens"]["senior"],
        "post",
        f"/lab/items/{item_id2}/amendments",
        {
            "reason_code": "transcription_error",
            "reason": "Incorrect transcription of critical result",
        },
    )
    assert response.status_code == 201, response.get_json()
    save, _ = _call(
        client,
        lab["tokens"]["technician"],
        "put",
        f"/lab/amendments/{amendment['id']}/results",
        {"results": [{"code": "k", "value": 4.2, "acknowledge_delta": True}]},
    )
    assert save.status_code == 200, save.get_json()
    submit, _ = _call(
        client, lab["tokens"]["technician"], "post", f"/lab/amendments/{amendment['id']}/submit", {}
    )
    assert submit.status_code == 200, submit.get_json()
    verify, _ = _call(
        client, lab["tokens"]["senior2"], "post", f"/lab/amendments/{amendment['id']}/verify", {}
    )
    assert verify.status_code == 200, verify.get_json()
    db.session.expire_all()
    old = db.session.get(LabCriticalAlert, alert2.id)
    assert old.acknowledged_at is not None
    assert old.action_taken == "amended, no longer critical"
    assert LabCriticalAlert.query.filter_by(item_id=item_id2).count() == 1
    assert AuditLog.query.filter_by(action="lab.critical_alert_closed_amendment").count() == 1
    assert (
        Notification.query.filter_by(
            event_type="lab.critical_alert_closed", recipient_user_id=ids["doctor_user_id"]
        ).count()
        == 1
    )

    # Amendment remains critical -> a new linked alert is created and dedup does not suppress it.
    alert3, item_id3 = _critical_release(client, lab, k=2.05)
    response, amendment2 = _call(
        client,
        lab["tokens"]["senior"],
        "post",
        f"/lab/items/{item_id3}/amendments",
        {"reason_code": "transcription_error", "reason": "Recheck critical value transcription"},
    )
    assert response.status_code == 201, response.get_json()
    save_response, _ = _call(
        client,
        lab["tokens"]["technician"],
        "put",
        f"/lab/amendments/{amendment2['id']}/results",
        {"results": [{"code": "k", "value": 2.15, "acknowledge_delta": True}]},
    )
    assert save_response.status_code == 200, save_response.get_json()
    submit_response, _ = _call(
        client,
        lab["tokens"]["technician"],
        "post",
        f"/lab/amendments/{amendment2['id']}/submit",
        {},
    )
    assert submit_response.status_code == 200, submit_response.get_json()
    comm_response, _ = _call(
        client,
        lab["tokens"]["technician"],
        "post",
        f"/lab/amendments/{amendment2['id']}/communications",
        {
            "notified_name": "Dr Dan",
            "notified_role": "Ordering doctor",
            "method": "phone",
            "read_back_confirmed": True,
        },
    )
    assert comm_response.status_code == 201, comm_response.get_json()
    response, _ = _call(
        client, lab["tokens"]["senior2"], "post", f"/lab/amendments/{amendment2['id']}/verify", {}
    )
    assert response.status_code == 200, response.get_json()
    alerts = (
        LabCriticalAlert.query.filter_by(item_id=item_id3)
        .order_by(LabCriticalAlert.created_at)
        .all()
    )
    assert len(alerts) == 2
    assert alerts[1].previous_alert_id == alerts[0].id
    assert (
        Notification.query.filter_by(
            event_type="lab.critical_result", recipient_user_id=ids["doctor_user_id"]
        ).count()
        >= 2
    )


def test_unreviewed_results_cover_sensitive_overdue_review_and_overdue_queue(client, lab, ids):
    from app.lab.order_models import LabOrderItem

    doctor = lab["tokens"]["doctor"]
    manager = lab["tokens"]["lab_manager"]
    admin = lab["tokens"]["admin"]
    doctor_user_id = ids["doctor_user_id"]
    delegate_user, delegate = _extra_doctor(
        client, ids, "reviewcover@test.local", "0700000046", "LIC-REV"
    )
    _enable_external_channels()

    # Release an ordinary (non-critical) result.
    _, item = _in_processing(client, lab)
    _release(client, lab, item, k=4.2)

    # Configure an overdue threshold and move release into the past.
    _chain(
        client,
        manager,
        [_level(1, "ordering_doctor", 30, ["in_app"])],
        unreviewed_overdue_minutes=1,
    )
    order = db.session.get(LabOrderItem, UUID(item)).order
    old = utcnow() - timedelta(minutes=5)
    from sqlalchemy import update

    db.session.execute(
        update(LabOrderItem).where(LabOrderItem.id == UUID(item)).values(released_at=old)
    )
    db.session.execute(
        update(LabResult).where(LabResult.item_id == UUID(item)).values(released_at=old)
    )
    db.session.commit()

    response, waiting = _call(client, doctor, "get", "/lab/results/awaiting-review")
    assert response.status_code == 200
    entry = next(row for row in waiting["items"] if row["order_id"] == str(order.id))
    assert entry["overdue"] is True
    assert entry["age_minutes"] >= 5
    assert entry["is_covering"] is False
    # Overdue list for admin/lab manager.
    overdue = _call(client, admin, "get", "/lab/results/overdue-review")[1]["items"]
    assert any(row["order_id"] == str(order.id) for row in overdue)
    assert _call(client, doctor, "get", "/lab/results/overdue-review")[0].status_code == 403
    # Review action removes it from the awaiting list and is audited.
    response, reviewed = _call(
        client, doctor, "post", f"/lab/orders/{order.id}/review", {"note": "Reviewed for follow-up"}
    )
    assert response.status_code == 200, response.get_json()
    assert reviewed["reviewed_at"]
    waiting2 = _call(client, doctor, "get", "/lab/results/awaiting-review")[1]["items"]
    assert not any(row["order_id"] == str(order.id) for row in waiting2)

    # Covered doctor sees the delegator's ordinary results labelled; sensitive-only locked.
    now = utcnow()
    _create_delegation(
        client,
        doctor,
        _delegation_body(
            doctor_user_id, delegate_user.id, now - timedelta(minutes=1), now + timedelta(hours=1)
        ),
    )
    _, item2 = _in_processing(client, lab)
    _release(client, lab, item2, k=4.3)
    covered = _call(client, delegate, "get", "/lab/results/awaiting-review")[1]["items"]
    covered_row = next(row for row in covered if row["patient_id"] == lab["visit"]["patient_id"])
    assert covered_row["is_covering"] is True
    assert covered_row["covering_for"] == "Dan Doctor"

    # Sensitive-only released order is excluded for a delegate without sensitive scope.
    _, sensitive_item = _in_processing(client, lab, key="hiv")
    _release(client, lab, sensitive_item, k=3.4)
    sensitive_order = db.session.get(LabOrderItem, UUID(sensitive_item)).order
    delegate_items = _call(client, delegate, "get", "/lab/results/awaiting-review")[1]["items"]
    assert not any(row["order_id"] == str(sensitive_order.id) for row in delegate_items)
    # Review does not gate release, trends or billing: order remains readable and complete.
    assert _call(client, doctor, "get", f"/lab/orders/{order.id}")[0].status_code == 200


def test_escalation_settings_validation_and_authorization(client, lab, ids):
    manager = lab["tokens"]["lab_manager"]
    admin = lab["tokens"]["admin"]
    doctor = lab["tokens"]["doctor"]
    for token in (manager, admin):
        response, data = _call(client, token, "get", "/lab/escalation-settings")
        assert response.status_code == 200
        assert data["levels"][0]["recipient_rule"] == "ordering_doctor"
        assert data["levels"][1]["recipient_rule"] == "role:admin"
    for token in (
        doctor,
        lab["tokens"]["technician"],
        lab["tokens"]["reception"],
        lab["tokens"]["cashier"],
        lab["tokens"]["patient"],
    ):
        assert _call(client, token, "get", "/lab/escalation-settings")[0].status_code == 403
    invalid = [
        {"levels": [_level(1, "ordering_doctor", 0)]},
        {"levels": [_level(1, "ordering_doctor", 5), _level(1, "role:admin")]},
        {"levels": [_level(1, "role:patient")]},
        {"levels": [_level(1, "ordering_doctor", -1)]},
        {"levels": [_level(1, "ordering_doctor", 5, ["fax"])]},
        {"levels": [_level(1, "ordering_doctor", 5)], "require_action_note": "yes"},
    ]
    for body in invalid:
        response, _ = _call(client, manager, "patch", "/lab/escalation-settings", body)
        assert response.status_code == 422, (body, response.get_json())
    # A chain with no clinician level is accepted with a warning.
    response, data = _call(
        client,
        manager,
        "patch",
        "/lab/escalation-settings",
        {"levels": [_level(1, "role:admin", 5, ["in_app"])]},
    )
    assert response.status_code == 200
    assert data["warning"] and "clinician" in data["warning"].lower()
    assert AuditLog.query.filter_by(action="lab.critical_chain_settings.update").count() >= 1


def test_delegation_and_new_endpoint_authorization_matrix(client, lab, ids):
    t = lab["tokens"]
    everyone = {
        "doctor": t["doctor"],
        "admin": t["admin"],
        "lab_manager": t["lab_manager"],
        "senior": t["senior"],
        "technician": t["technician"],
        "reception": t["reception"],
        "cashier": t["cashier"],
        "patient": t["patient"],
    }
    matrix = [
        ("get", "/lab/delegations", {"doctor", "admin"}),
        ("post", "/lab/delegations", {"doctor", "admin"}),
        ("get", "/lab/escalation-settings", {"admin", "lab_manager"}),
        ("patch", "/lab/escalation-settings", {"admin", "lab_manager"}),
        ("get", "/lab/results/awaiting-review", {"doctor"}),
        ("get", "/lab/results/overdue-review", {"admin", "lab_manager"}),
        ("post", "/lab/orders/00000000-0000-0000-0000-000000000000/review", {"doctor"}),
        ("get", "/lab/critical-alerts/admin-closures", {"admin", "lab_manager"}),
    ]
    for method, url, allowed in matrix:
        for role, token in everyone.items():
            response = getattr(client, method)(
                f"/api/v1{url}", json={}, headers={"Authorization": f"Bearer {token}"}
            )
            if role in allowed:
                assert response.status_code != 403, (method, url, role, response.status_code)
            else:
                assert response.status_code == 403, (method, url, role, response.status_code)
        assert getattr(client, method)(f"/api/v1{url}", json={}).status_code == 401
