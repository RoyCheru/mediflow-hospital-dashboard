"""Sensitive-scope policy regression tests (fix batch 1 D-03)."""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID, uuid4

import pytest

from app.audit.models import AuditLog
from app.auth.models import User
from app.common.base import as_utc, utcnow
from app.common.enums import Role
from app.extensions import db
from app.lab.delegation_models import DoctorDelegation, LabCriticalAlertEscalation
from app.lab.order_models import LabOrder, LabOrderItem
from app.lab.report_models import LabReport, LabReportShare
from app.lab.result_models import LabCriticalAlert
from app.notifications.models import Notification
from tests.conftest import login, make_user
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
    _sentinel_order_item,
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


# --- D-04: review, unshare, resend and role x action x item-type matrix -----------------


def _review_fields(order_id):
    db.session.expire_all()
    order = db.session.get(LabOrder, UUID(order_id))
    return (
        order.reviewed_at,
        order.reviewed_by_id,
        order.reviewed_on_behalf_of_id,
        order.review_note,
    )


def _active_shares(order_id):
    return (
        LabReportShare.query.filter_by(order_id=UUID(order_id), revoked_at=None)
        .order_by(LabReportShare.shared_at)
        .all()
    )


def _revoke_active_shares(order_id):
    now = utcnow()
    for share in _active_shares(order_id):
        share.revoked_at = now
        share.revoked_by_id = None
        share.revoke_reason = "test cleanup"
    db.session.commit()


def _share_body(item_id, item_type):
    body = {
        "comment": "Matrix share",
        "critical_contact_confirmed": True,
        "reason": "Matrix admin share reason",
    }
    if item_type == "sensitive":
        body["sensitive_item_ids"] = [str(item_id)]
    return body


def _ensure_active_share(client, lab, order_id, item_id, item_type):
    active = _active_shares(order_id)
    if active:
        return active[-1]
    response, body = _call(
        client,
        lab["tokens"]["doctor"],
        "post",
        f"/lab/orders/{order_id}/share",
        _share_body(item_id, item_type),
    )
    assert response.status_code == 200, body
    db.session.expire_all()
    return _active_shares(order_id)[-1]


def test_no_scope_delegate_cannot_review_sensitive_order(client, lab, ids):
    """D-04: no-scope delegate review is denied; order stays awaiting for scoped clinician."""
    lab = _sentinel_lab(client, lab, ids, sensitive=True)
    _delegate_user, delegate = _active_delegate(
        client, lab, ids, sensitive=False, email="delegate.review-no@test.local"
    )
    order, item, _alert = _release_sentinel_critical(client, lab, ids)
    awaiting = _call(client, lab["tokens"]["doctor"], "get", "/lab/results/awaiting-review")[1][
        "items"
    ]
    assert any(row["order_id"] == order["id"] for row in awaiting)

    response, _ = _call(
        client,
        delegate,
        "post",
        f"/lab/orders/{order['id']}/review",
        {"note": "Should not review sensitive order"},
    )
    assert response.status_code == 403, response.get_json()
    assert _review_fields(order["id"]) == (None, None, None, None)
    assert AuditLog.query.filter_by(action="lab.result_reviewed").count() == 0
    awaiting_after = _call(client, lab["tokens"]["doctor"], "get", "/lab/results/awaiting-review")[
        1
    ]["items"]
    assert any(row["order_id"] == order["id"] for row in awaiting_after)


def test_in_scope_delegate_can_review_sensitive_order_with_audit(client, lab, ids):
    """D-04: in-scope delegate reviews covered sensitive order and records both identities."""
    lab = _sentinel_lab(client, lab, ids, sensitive=True)
    delegate_user, delegate = _active_delegate(
        client, lab, ids, sensitive=True, email="delegate.review-in@test.local"
    )
    order, item, _alert = _release_sentinel_critical(client, lab, ids)
    awaiting = _call(client, delegate, "get", "/lab/results/awaiting-review")[1]["items"]
    assert any(row["order_id"] == order["id"] for row in awaiting)
    response, body = _call(
        client,
        delegate,
        "post",
        f"/lab/orders/{order['id']}/review",
        {"note": "Covering doctor reviewed sensitive result"},
    )
    assert response.status_code == 200, body
    db.session.expire_all()
    row = db.session.get(LabOrder, UUID(order["id"]))
    assert row.reviewed_at is not None
    assert row.reviewed_by_id == delegate_user.id
    assert row.reviewed_on_behalf_of_id == ids["doctor_user_id"]
    assert row.review_note == "Covering doctor reviewed sensitive result"
    audit = AuditLog.query.filter_by(
        action="lab.result_reviewed", entity_id=UUID(order["id"])
    ).one()
    assert audit.actor_user_id == delegate_user.id
    assert audit.after["on_behalf_of"] == str(ids["doctor_user_id"])
    assert audit.after["delegation_id"] is not None
    remaining = _call(client, delegate, "get", "/lab/results/awaiting-review")[1]["items"]
    assert not any(item_row["order_id"] == order["id"] for item_row in remaining)


def test_unshare_and_resend_sensitive_share_scope_and_audit(client, lab, ids):
    """D-04: sensitive unshare/resend allowed only ordering doctor or in-scope delegate."""
    lab = _sentinel_lab(client, lab, ids, sensitive=True)
    no_scope_user, no_scope = _active_delegate(
        client, lab, ids, sensitive=False, email="delegate.share-no@test.local"
    )
    item = _sentinel_order_item(client, lab)
    item_row = db.session.get(LabOrderItem, UUID(item))
    order_id = str(item_row.order_id)
    item_id = item_row.id
    share = _ensure_active_share(client, lab, order_id, item_id, "sensitive")
    share.last_notified_at = utcnow() - timedelta(seconds=120)
    db.session.commit()

    for actor_label, token in (("no_scope", no_scope), ("admin", lab["tokens"]["admin"])):
        before_audit = AuditLog.query.count()
        before_share = (
            share.revoked_at,
            share.last_notified_at,
        )
        response, _ = _call(
            client,
            token,
            "post",
            f"/lab/orders/{order_id}/unshare",
            {"reason": "Matrix forbidden unshare"},
        )
        assert response.status_code == 403, (actor_label, response.get_json())
        db.session.expire_all()
        assert _active_shares(order_id)
        assert (share.revoked_at, share.last_notified_at) == before_share
        assert AuditLog.query.count() == before_audit

        response, _ = _call(
            client,
            token,
            "post",
            f"/lab/orders/{order_id}/report/resend",
            {},
        )
        assert response.status_code == 403, (actor_label, response.get_json())
        db.session.expire_all()
        share_now = db.session.get(LabReportShare, share.id)
        assert (share_now.revoked_at, share_now.last_notified_at) == before_share
        assert AuditLog.query.count() == before_audit

    # In-scope delegate can resend (with audit) and unshare (with both identities).
    prior = DoctorDelegation.query.filter_by(delegate_id=no_scope_user.id).one()
    revoke, _ = _call(
        client,
        lab["tokens"]["doctor"],
        "post",
        f"/lab/delegations/{prior.id}/revoke",
        {"reason": "Swap to in-scope delegate for matrix"},
    )
    assert revoke.status_code == 200, revoke.get_json()

    in_scope_user, in_scope = _extra_doctor(
        client, ids, "delegate.share-in@test.local", "0700000047", "LIC-D04N"
    )
    now = utcnow()
    _create_delegation(
        client,
        lab["tokens"]["doctor"],
        _delegation_body(
            ids["doctor_user_id"],
            in_scope_user.id,
            now - timedelta(minutes=1),
            now + timedelta(hours=1),
            include_sensitive=True,
        ),
    )
    before_audit = AuditLog.query.count()
    response, _ = _call(client, in_scope, "post", f"/lab/orders/{order_id}/report/resend", {})
    assert response.status_code == 200, response.get_json()
    db.session.expire_all()
    assert AuditLog.query.count() > before_audit
    response, _ = _call(
        client,
        in_scope,
        "post",
        f"/lab/orders/{order_id}/unshare",
        {"reason": "Covering doctor withdrew sensitive share"},
    )
    assert response.status_code == 200, response.get_json()
    assert _active_shares(order_id) == []
    audit = (
        AuditLog.query.filter_by(action="lab.report_unshared", entity_id=UUID(order_id))
        .order_by(AuditLog.created_at.desc())
        .first()
    )
    assert audit.actor_user_id == in_scope_user.id
    assert audit.after["on_behalf_of"] == str(ids["doctor_user_id"])
    assert audit.after["delegation_id"] is not None


MATRIX_ROLES = (
    "ordering_doctor",
    "in_scope_delegate",
    "no_scope_delegate",
    "unrelated_doctor",
    "admin",
    "lab_technician",
    "senior_lab_technologist",
    "lab_manager",
    "receptionist",
    "cashier",
    "pharmacist",
    "patient",
    "unauthenticated",
)
MATRIX_ACTIONS = (
    "view",
    "review",
    "add_note",
    "share",
    "unshare",
    "resend",
    "print",
    "export",
    "acknowledge",
)


def _matrix_actor(client, lab, ids, role_key):
    if role_key == "unauthenticated":
        return None
    if role_key == "ordering_doctor":
        return lab["tokens"]["doctor"]
    if role_key == "in_scope_delegate":
        _user, token = _active_delegate(
            client, lab, ids, sensitive=True, email="delegate.matrix-in@test.local"
        )
        return token
    if role_key == "no_scope_delegate":
        _user, token = _active_delegate(
            client, lab, ids, sensitive=False, email="delegate.matrix-no@test.local"
        )
        return token
    if role_key == "unrelated_doctor":
        _user, token = _extra_doctor(
            client, ids, "doctor.matrix-unrelated@test.local", "0700000045", "LIC-MXU"
        )
        return token
    if role_key == "admin":
        return lab["tokens"]["admin"]
    if role_key == "lab_technician":
        return lab["tokens"]["technician"]
    if role_key == "senior_lab_technologist":
        return lab["tokens"]["senior"]
    if role_key == "lab_manager":
        return lab["tokens"]["lab_manager"]
    if role_key == "receptionist":
        return lab["tokens"]["reception"]
    if role_key == "cashier":
        return lab["tokens"]["cashier"]
    if role_key == "pharmacist":
        make_user(
            "pharmacist.matrix@test.local",
            "0700000098",
            "Pharmacist12345!",
            Role.PHARMACIST,
            "Pat",
            "Pharmacy",
        )
        db.session.commit()
        return login(client, "pharmacist.matrix@test.local", "Pharmacist12345!")
    if role_key == "patient":
        return lab["tokens"]["patient"]
    raise AssertionError(role_key)


def _matrix_expected(role_key, action, item_type):
    if role_key == "unauthenticated":
        return 401
    if role_key == "unrelated_doctor":
        return 404
    if role_key in {
        "receptionist",
        "cashier",
        "pharmacist",
        "patient",
    }:
        return 403
    if role_key in {"lab_technician", "senior_lab_technologist", "lab_manager"}:
        return 200 if action in {"view", "print", "export"} else 403
    if role_key == "admin":
        if action in {"view"}:
            return 200
        if action in {"review", "add_note"}:
            return 403
        return 200 if item_type == "normal" else 403
    if role_key == "no_scope_delegate":
        if item_type == "sensitive" and action != "view":
            return 403
        return 200
    # ordering_doctor, in_scope_delegate
    return 200


def _matrix_request(client, method, url, token, body=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    if method == "get":
        return client.get(f"/api/v1{url}", headers=headers)
    return client.post(f"/api/v1{url}", json=body or {}, headers=headers)


def _matrix_snapshot(order_id, alert_id, item_type):
    db.session.expire_all()
    order = db.session.get(LabOrder, UUID(order_id))
    alert = db.session.get(LabCriticalAlert, alert_id)
    shares = [
        (str(share.id), share.revoked_at, share.last_notified_at)
        for share in _active_shares(order_id)
    ]
    return {
        "review": (
            order.reviewed_at,
            order.reviewed_by_id,
            order.reviewed_on_behalf_of_id,
            order.review_note,
        ),
        "alert": (
            alert.acknowledged_at,
            alert.acknowledged_by_id,
            alert.acknowledged_on_behalf,
            alert.action_taken,
            alert.delivery_state,
        ),
        "shares": shares,
        "audit_count": AuditLog.query.count(),
        "notification_count": Notification.query.count(),
    }


def _reset_review(order_id):
    order = db.session.get(LabOrder, UUID(order_id))
    order.reviewed_at = None
    order.reviewed_by_id = None
    order.reviewed_on_behalf_of_id = None
    order.review_note = None
    db.session.commit()


@pytest.mark.parametrize("item_type", ("normal", "sensitive"))
@pytest.mark.parametrize("role_key", MATRIX_ROLES)
def test_sensitive_scope_matrix_roles_actions_item_types(client, lab, ids, role_key, item_type):
    """D-04: role x action x item-type HTTP matrix; denied calls change nothing."""
    lab = _sentinel_lab(client, lab, ids, sensitive=(item_type == "sensitive"))
    token = _matrix_actor(client, lab, ids, role_key)
    if role_key == "no_scope_delegate":
        delegate_user = User.query.filter_by(email="delegate.matrix-no@test.local").one()
        _chain(
            client,
            lab["tokens"]["lab_manager"],
            [
                _level(1, f"user:{delegate_user.id}", 15, ["in_app"]),
                _level(2, "role:admin", None, ["in_app"]),
            ],
        )
    order, item_id, alert = _release_sentinel_critical(client, lab, ids)
    order_id = order["id"]
    db.session.expire_all()
    report = (
        LabReport.query.filter_by(order_id=UUID(order_id))
        .order_by(LabReport.version_number.desc())
        .first()
    )
    assert report is not None
    for action in MATRIX_ACTIONS:
        expected = _matrix_expected(role_key, action, item_type)
        # Prepare an appropriate resource state for stateful actions.
        if action in {"review", "add_note"}:
            _reset_review(order_id)
        elif action == "share":
            _revoke_active_shares(order_id)
        elif action in {"unshare", "resend"}:
            share = _ensure_active_share(client, lab, order_id, item_id, item_type)
            if action == "resend":
                share.last_notified_at = utcnow() - timedelta(seconds=120)
                db.session.commit()
        before = _matrix_snapshot(order_id, alert.id, item_type)

        if action == "view":
            response = _matrix_request(client, "get", f"/lab/orders/{order_id}", token)
        elif action == "review":
            response = _matrix_request(
                client,
                "post",
                f"/lab/orders/{order_id}/review",
                token,
                {"note": "Matrix review"},
            )
        elif action == "add_note":
            response = _matrix_request(
                client,
                "post",
                f"/lab/orders/{order_id}/review",
                token,
                {"note": "Matrix add note"},
            )
        elif action == "share":
            response = _matrix_request(
                client,
                "post",
                f"/lab/orders/{order_id}/share",
                token,
                _share_body(item_id, item_type),
            )
        elif action == "unshare":
            response = _matrix_request(
                client,
                "post",
                f"/lab/orders/{order_id}/unshare",
                token,
                {"reason": "Matrix unshare reason"},
            )
        elif action == "resend":
            response = _matrix_request(
                client, "post", f"/lab/orders/{order_id}/report/resend", token, {}
            )
        elif action == "print":
            response = _matrix_request(client, "get", f"/lab/orders/{order_id}/report/pdf", token)
        elif action == "export":
            response = _matrix_request(client, "get", f"/lab/reports/{report.id}/pdf", token)
        else:  # acknowledge
            body = (
                {"note": "Matrix admin closure"}
                if role_key == "admin"
                else {"action_taken": "Matrix acknowledgement"}
            )
            response = _matrix_request(
                client,
                "post",
                f"/lab/critical-alerts/{alert.id}/acknowledge",
                token,
                body,
            )
        assert response.status_code == expected, (
            role_key,
            action,
            item_type,
            response.status_code,
            expected,
            response.get_json(silent=True),
        )
        if expected != 200:
            after = _matrix_snapshot(order_id, alert.id, item_type)
            assert after == before, (role_key, action, item_type, before, after)
        # If an allowed review happened, reset the order so later actions in this
        # test start from an unreviewed resource with a meaningful snapshot.
        if expected == 200 and action in {"review", "add_note"}:
            _reset_review(order_id)
