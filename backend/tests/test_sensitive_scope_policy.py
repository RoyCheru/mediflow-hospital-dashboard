"""Sensitive-scope policy regression tests (fix batch 1 D-03)."""

from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import pytest

from app.audit.models import AuditLog
from app.common.base import as_utc, utcnow
from app.extensions import db
from app.lab.delegation_models import LabCriticalAlertEscalation
from app.lab.result_models import LabCriticalAlert
from app.notifications.models import Notification
from tests.test_covering_doctor_escalation import (
    _chain,
    _create_delegation,
    _delegation_body,
    _extra_doctor,
    _level,
)
from tests.test_critical_alert_amendments import (
    SENTINEL_ANALYTE,
    SENTINEL_CRITICAL,
    SENTINEL_TEST,
    _assert_no_sentinel_in_communications,
    _release_sentinel_critical,
    _sentinel_lab,
)
from tests.test_lab_results import _call
from tests.test_lab_results import lab as _lab_fixture

globals()["lab"] = _lab_fixture


def _active_delegate(client, lab, ids, *, sensitive=False, email="delegate.scope@test.local"):
    delegate_user, delegate_token = _extra_doctor(client, ids, email, "0700000044", "LIC-SCOPE")
    now = utcnow()
    _create_delegation(
        client,
        lab["tokens"]["doctor"],
        _delegation_body(
            ids["doctor_user_id"],
            delegate_user.id,
            now - timedelta(minutes=1),
            now + timedelta(hours=1),
            include_sensitive=sensitive,
        ),
    )
    return delegate_user, delegate_token


def _assert_no_ack_side_effects(alert_id):
    db.session.expire_all()
    alert = db.session.get(LabCriticalAlert, alert_id)
    assert alert is not None
    assert alert.acknowledged_at is None
    assert alert.acknowledged_by_id is None
    ack_rows = LabCriticalAlertEscalation.query.filter_by(
        alert_id=alert_id, outcome="acknowledged"
    ).all()
    assert ack_rows == []
    ack_audits = AuditLog.query.filter(
        AuditLog.action.in_(["lab.critical_acknowledged", "lab.critical_acknowledged_on_behalf"]),
        AuditLog.entity_id == alert_id,
    ).all()
    assert ack_audits == []
    unresolved = (
        Notification.query.filter_by(entity_type="lab_critical_alert", entity_id=alert_id)
        .filter(Notification.resolved_at.is_(None))
        .count()
    )
    assert unresolved >= 1


def test_no_scope_delegate_cannot_ack_sensitive_alert_and_chain_continues(client, lab, ids):
    """D-03: a no-scope user-rule recipient gets 403 and escalation timers keep running."""
    lab = _sentinel_lab(client, lab, ids, sensitive=True)
    delegate_user, delegate = _active_delegate(client, lab, ids, sensitive=False)
    _chain(
        client,
        lab["tokens"]["lab_manager"],
        [
            _level(1, f"user:{delegate_user.id}", 15, ["in_app"]),
            _level(2, "role:admin", None, ["in_app"]),
        ],
    )
    _, item, alert = _release_sentinel_critical(client, lab, ids)
    assert alert.current_level == 1
    assert alert.current_recipient_id == delegate_user.id
    # The user-rule recipient gets the value-free notification but no sensitive values.
    notes = Notification.query.filter_by(
        event_type="lab.critical_result", entity_id=alert.id, recipient_user_id=delegate_user.id
    ).all()
    assert len(notes) == 1
    _assert_no_sentinel_in_communications(SENTINEL_CRITICAL)

    response, _ = _call(
        client,
        delegate,
        "post",
        f"/lab/critical-alerts/{alert.id}/acknowledge",
        {"action_taken": "Attempted ack without sensitive scope"},
    )
    assert response.status_code == 403, response.get_json()
    _assert_no_ack_side_effects(alert.id)

    # Admin on-behalf clinical acknowledgement of a sensitive alert is also denied.
    response, _ = _call(
        client,
        lab["tokens"]["admin"],
        "post",
        f"/lab/critical-alerts/{alert.id}/acknowledge",
        {"note": "Admin closure should not bypass sensitive scope"},
    )
    assert response.status_code == 403, response.get_json()
    _assert_no_ack_side_effects(alert.id)

    from app.lab.results import run_critical_escalations

    released_at = as_utc(db.session.get(LabCriticalAlert, alert.id).released_at)
    result = run_critical_escalations(now=released_at + timedelta(minutes=16))
    assert result["escalated"] == 1
    db.session.expire_all()
    updated = db.session.get(LabCriticalAlert, alert.id)
    assert updated.current_level == 2
    assert updated.delivery_state == "delivered"
    level2_rows = LabCriticalAlertEscalation.query.filter_by(alert_id=alert.id, level=2).all()
    assert level2_rows
    assert any(row.recipient_rule == "role:admin" for row in level2_rows)
    assert (
        Notification.query.filter_by(
            event_type="lab.critical_escalated", entity_id=alert.id
        ).count()
        == 1
    )


def test_ordering_doctor_and_in_scope_delegate_ack_sensitive_alert_masked_and_audited(
    client, lab, ids
):
    """D-03: authorized sensitive acks succeed with masked response; delegate view audited."""
    lab = _sentinel_lab(client, lab, ids, sensitive=True)

    # Ordering doctor can acknowledge; response never carries the sensitive test name/value.
    _, _, alert = _release_sentinel_critical(client, lab, ids)
    response, body = _call(
        client,
        lab["tokens"]["doctor"],
        "post",
        f"/lab/critical-alerts/{alert.id}/acknowledge",
        {"action_taken": "Reviewed sensitive result"},
    )
    assert response.status_code == 200, body
    assert body["test_name"] == "Restricted test"
    serialized = str(body)
    assert SENTINEL_TEST not in serialized and SENTINEL_ANALYTE not in serialized
    assert str(SENTINEL_CRITICAL) not in serialized
    _assert_no_sentinel_in_communications(SENTINEL_CRITICAL)

    # An in-scope delegate can acknowledge, gets no test name/value, and gets a
    # delegated sensitive-view audit row with both identities.
    delegate_user, delegate = _active_delegate(
        client, lab, ids, sensitive=True, email="delegate.inscope@test.local"
    )
    _, _, alert2 = _release_sentinel_critical(client, lab, ids)
    before_views = AuditLog.query.filter_by(
        action="lab.sensitive_result_view", entity_id=alert2.id
    ).count()
    response, body = _call(
        client,
        delegate,
        "post",
        f"/lab/critical-alerts/{alert2.id}/acknowledge",
        {"action_taken": "Covering doctor reviewed sensitive result"},
    )
    assert response.status_code == 200, body
    assert body["acknowledged_on_behalf"] is True
    assert body["test_name"] == "Restricted test"
    serialized = str(body)
    assert SENTINEL_TEST not in serialized and SENTINEL_ANALYTE not in serialized
    assert str(SENTINEL_CRITICAL) not in serialized
    after_views = AuditLog.query.filter_by(
        action="lab.sensitive_result_view", entity_id=alert2.id
    ).count()
    assert after_views == before_views + 1
    view_audit = (
        AuditLog.query.filter_by(action="lab.sensitive_result_view", entity_id=alert2.id)
        .order_by(AuditLog.created_at.desc())
        .first()
    )
    assert view_audit.actor_user_id == delegate_user.id
    assert view_audit.after["on_behalf_of"] == str(ids["doctor_user_id"])
    assert view_audit.after["delegation_id"] is not None
    ack_audit = AuditLog.query.filter_by(
        action="lab.critical_acknowledged_on_behalf", entity_id=alert2.id
    ).one()
    assert ack_audit.actor_user_id == delegate_user.id
    assert ack_audit.after["on_behalf_of"] == str(ids["doctor_user_id"])
    assert ack_audit.after["delegation_id"] is not None
    _assert_no_sentinel_in_communications(SENTINEL_CRITICAL)


def test_audit_on_behalf_requires_delegation_id_unless_admin_or_chain(client, lab, ids, app):
    """D-03: delegated on-behalf audit must include delegation id; helper refuses otherwise."""
    from app.common.audit import record_audit

    with app.app_context():
        with pytest.raises(ValueError, match="on_behalf_of requires delegation_id"):
            record_audit(
                "lab.test_missing_delegation",
                "lab_critical_alert",
                uuid4(),
                after={
                    "on_behalf_of": str(uuid4()),
                    "delegation_id": None,
                },
            )
        db.session.rollback()

    # Existing allowed on-behalf acknowledgements: delegate (has delegation id),
    # admin closure and non-sensitive chain recipient (documented exceptions).
    lab = _sentinel_lab(client, lab, ids)
    delegate_user, delegate = _active_delegate(client, lab, ids, sensitive=False)
    _, _, alert = _release_sentinel_critical(client, lab, ids)
    response, _ = _call(
        client,
        delegate,
        "post",
        f"/lab/critical-alerts/{alert.id}/acknowledge",
        {"action_taken": "Covering doctor acknowledged"},
    )
    assert response.status_code == 200, response.get_json()

    _, _, alert2 = _release_sentinel_critical(client, lab, ids)
    response, _ = _call(
        client,
        lab["tokens"]["admin"],
        "post",
        f"/lab/critical-alerts/{alert2.id}/acknowledge",
        {"note": "Doctor unavailable; admin recorded action"},
    )
    assert response.status_code == 200, response.get_json()
    admin_audit = AuditLog.query.filter_by(
        action="lab.critical_acknowledged_on_behalf", entity_id=alert2.id
    ).one()
    assert admin_audit.after["admin_closure"] is True
    assert admin_audit.after["delegation_id"] is None

    # Scan all acknowledgement audits: any delegated doctor on-behalf row must
    # have delegation_id; only admin closures / chain recipients may omit it.
    for row in AuditLog.query.filter(
        AuditLog.action == "lab.critical_acknowledged_on_behalf"
    ).all():
        if row.after.get("on_behalf_of") and not row.after.get("delegation_id"):
            assert (
                row.after.get("admin_closure") is True
                or row.after.get("on_behalf_basis") == "chain_recipient"
            ), row.after
