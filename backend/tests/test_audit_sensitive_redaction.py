"""Audit payload sensitivity redaction tests (fix batch 1 D-05)."""

from __future__ import annotations

import json
from uuid import UUID, uuid4

from app.audit.models import AuditLog
from app.extensions import db
from tests.test_critical_alert_amendments import (
    SENTINEL_ANALYTE,
    SENTINEL_CRITICAL,
    SENTINEL_CRITICAL_2,
    SENTINEL_NORMAL,
    SENTINEL_TEST,
    SENTINEL_UNIT,
    _sentinel_lab,
    _sentinel_order_item,
)
from tests.test_lab_results import (
    _call,
    _enable_external_channels,
    _in_processing,
    _post,
    _save,
)
from tests.test_lab_results import (
    lab as _lab_fixture,
)

globals()["lab"] = _lab_fixture

SENSITIVE_SENTINELS = (
    SENTINEL_TEST,
    SENTINEL_ANALYTE,
    SENTINEL_UNIT,
    str(SENTINEL_CRITICAL),
    str(SENTINEL_CRITICAL_2),
    str(SENTINEL_NORMAL),
)


def _payload_text(payload):
    return json.dumps(payload, default=str, ensure_ascii=False, sort_keys=True)


def _assert_no_sentinels(text, where):
    for value in SENSITIVE_SENTINELS:
        assert value not in text, (where, value)


def _release_and_amend_sentinel_sensitive(client, lab, ids):
    """Create draft, release, and amendment audit events for a sensitive sentinel."""
    lab = _sentinel_lab(client, lab, ids, sensitive=True)
    _enable_external_channels()
    order, item = _in_processing(client, lab, key="sentinel")
    _save(client, lab["tokens"]["technician"], item, [{"code": "zzs", "value": SENTINEL_NORMAL}])
    _post(client, lab["tokens"]["technician"], f"/lab/items/{item}/submit")
    response, _ = _call(client, lab["tokens"]["senior"], "post", f"/lab/items/{item}/verify")
    assert response.status_code == 200, response.get_json()
    amendment_response, amendment = _call(
        client,
        lab["tokens"]["senior"],
        "post",
        f"/lab/items/{item}/amendments",
        {"reason_code": "transcription_error", "reason": "Sentinel transcription correction"},
    )
    assert amendment_response.status_code == 201, amendment_response.get_json()
    save, _ = _call(
        client,
        lab["tokens"]["technician"],
        "put",
        f"/lab/amendments/{amendment['id']}/results",
        {"results": [{"code": "zzs", "value": SENTINEL_CRITICAL_2}]},
    )
    assert save.status_code == 200, save.get_json()
    submit, _ = _call(
        client, lab["tokens"]["technician"], "post", f"/lab/amendments/{amendment['id']}/submit", {}
    )
    assert submit.status_code == 200, submit.get_json()
    comm, _ = _call(
        client,
        lab["tokens"]["technician"],
        "post",
        f"/lab/amendments/{amendment['id']}/communications",
        {
            "notified_name": "Dan Doctor",
            "notified_role": "Ordering doctor",
            "method": "phone",
            "read_back_confirmed": True,
        },
    )
    assert comm.status_code == 201, comm.get_json()
    verify, _ = _call(
        client, lab["tokens"]["senior2"], "post", f"/lab/amendments/{amendment['id']}/verify", {}
    )
    assert verify.status_code == 200, verify.get_json()
    return lab, order, item, amendment["id"]


def test_new_sensitive_result_and_amendment_audits_have_no_sentinel_and_keep_traceability(
    client, lab, ids
):
    """D-05: sensitive lab result audit rows are value/name/analyte free but traceable."""
    lab, order, item, amendment_id = _release_and_amend_sentinel_sensitive(client, lab, ids)
    rows = AuditLog.query.filter(
        AuditLog.action.like("lab.%"),
        AuditLog.entity_type.in_(
            {
                "lab_order_item",
                "lab_result",
                "lab_result_amendment",
                "lab_order",
                "lab_critical_alert",
                "lab_report",
            }
        ),
    ).all()
    assert rows
    for row in rows:
        text = _payload_text({"before": row.before, "after": row.after})
        _assert_no_sentinels(text, row.action)

    submitted = AuditLog.query.filter_by(
        action="lab.results_submitted", entity_type="lab_order_item", entity_id=UUID(item)
    ).one()
    assert submitted.actor_user_id is not None
    assert submitted.after["results"]["zzs"]["redacted"] is True
    submitted_text = _payload_text(submitted.after)
    _assert_no_sentinels(submitted_text, "submitted")
    assert "field_names" in submitted.after["results"]["zzs"]

    released = AuditLog.query.filter_by(
        action="lab.results_released", entity_type="lab_order_item", entity_id=UUID(item)
    ).one()
    assert released.actor_user_id is not None
    assert released.after["status"] == "released"
    assert released.after["version_number"] == 1
    assert released.after["results"]["zzs"]["redacted"] is True
    _assert_no_sentinels(_payload_text(released.after), "released")

    verified = AuditLog.query.filter_by(
        action="lab.amendment_verified", entity_type="lab_result_amendment"
    ).one()
    assert verified.actor_user_id is not None
    assert verified.after["status"] == "verified"
    assert verified.after["item_id"] == str(item)
    assert verified.after["results"]["zzs"]["redacted"] is True
    assert verified.after["results"]["zzs"].get("value_changed") is True
    _assert_no_sentinels(_payload_text(verified.after), "amendment verified")


def test_legacy_sensitive_audit_row_is_redacted_on_read_for_admin_and_not_mutated(
    client, lab, ids, app
):
    """D-05: read-time sanitizer hides legacy sentinel payloads without rewriting rows."""
    lab = _sentinel_lab(client, lab, ids, sensitive=True)
    item = _sentinel_order_item(client, lab)
    legacy_payload = {
        "status": "released",
        "item_id": str(item),
        "results": {
            "zzs": {
                "value": SENTINEL_NORMAL,
                "display_value": str(SENTINEL_NORMAL),
                "test_name": SENTINEL_TEST,
                "unit": SENTINEL_UNIT,
                "parameter": {"code": "zzs", "name": SENTINEL_ANALYTE},
            }
        },
    }
    legacy = AuditLog(
        id=uuid4(),
        action="lab.results_released",
        entity_type="lab_order_item",
        entity_id=UUID(item),
        actor_user_id=ids["doctor_user_id"],
        actor_role="DOCTOR",
        before={"status": "verified", "value": SENTINEL_CRITICAL},
        after=legacy_payload,
        request_id="legacy-sensitive-fixture",
    )
    db.session.add(legacy)
    db.session.commit()
    legacy_id = legacy.id
    raw_before = _payload_text(legacy.before)
    raw_after = _payload_text(legacy.after)
    # The fixture intentionally stores sensitive legacy content; reads must not rewrite it.
    assert str(SENTINEL_NORMAL) in raw_after and SENTINEL_TEST in raw_after

    response, body = _call(
        client,
        lab["tokens"]["admin"],
        "get",
        f"/admin/audit-events?entity_id={item}&page_size=100",
    )
    assert response.status_code == 200, body
    api_text = _payload_text(body)
    _assert_no_sentinels(api_text, "admin audit API")
    legacy_item = next(row for row in body["items"] if row["id"] == str(legacy_id))
    assert legacy_item["after"]["redacted"] is True or legacy_item["after"]["status"] == "released"
    assert legacy_item["after"]["item_id"] == str(item)
    assert "[redacted]" in _payload_text(legacy_item["before"])

    # Admin dashboard recent-audit surface uses the same read redaction.
    dash_response, dash_body = _call(
        client, lab["tokens"]["admin"], "get", "/admin/dashboard/summary"
    )
    assert dash_response.status_code == 200, dash_body
    _assert_no_sentinels(_payload_text(dash_body), "admin dashboard audit")

    # Doctors and lab roles cannot read the admin audit API; response bodies leak nothing.
    for role_key in ("doctor", "technician", "senior", "lab_manager"):
        response, body = _call(client, lab["tokens"][role_key], "get", "/admin/audit-events")
        assert response.status_code == 403, (role_key, response.get_json())
        _assert_no_sentinels(_payload_text(body), f"audit API {role_key}")

    db.session.expire_all()
    stored = db.session.get(AuditLog, legacy_id)
    assert _payload_text(stored.before) == raw_before
    assert _payload_text(stored.after) == raw_after


def test_audit_api_filters_csv_notifications_and_logs_have_no_sentinel(client, lab, ids, caplog):
    """D-05: audit API, CSV, notification/delivery payloads and logs leak no sentinel."""
    import logging

    from app.lab.report_models import LabResultAmendment
    from app.lab.result_models import LabResult
    from app.notifications.models import (
        Notification,
        NotificationAttempt,
        NotificationDelivery,
    )

    caplog.set_level(logging.DEBUG)
    lab, order, item, amendment_id = _release_and_amend_sentinel_sensitive(client, lab, ids)
    _assert_no_sentinels(caplog.text, "application logs")

    # Filter/action/entity queries still return identifiers/state without payload leaks.
    admin = lab["tokens"]["admin"]
    for path in (
        f"/admin/audit-events?entity_id={item}&page_size=100",
        f"/admin/audit-events?action=lab.results_released&entity_id={item}",
        "/admin/audit-events?entity_type=lab_result_amendment&page_size=100",
    ):
        response, body = _call(client, admin, "get", path)
        assert response.status_code == 200, body
        _assert_no_sentinels(_payload_text(body), path)
        assert body["items"]
        assert any(row["entity_id"] in {item, amendment_id} for row in body["items"])

    # Searching for a sensitive value matches no action/actor/entity metadata.
    response, body = _call(client, admin, "get", "/admin/audit-events?q=7.7777&page_size=100")
    assert response.status_code == 200, body
    _assert_no_sentinels(_payload_text(body), "audit search")
    assert body["items"] == []

    # CSV export stays metadata-only and never embeds before/after payloads.
    csv_response = client.post(
        f"/api/v1/admin/audit-exports?entity_id={item}&page_size=100",
        headers={"Authorization": f"Bearer {admin}"},
    )
    assert csv_response.status_code == 200
    csv_text = csv_response.get_data(as_text=True)
    _assert_no_sentinels(csv_text, "audit CSV")
    assert "lab.results_released" in csv_text

    # Notification and delivery payload/body surfaces generated by the flow.
    notifications = Notification.query.all()
    deliveries = NotificationDelivery.query.all()
    attempts = NotificationAttempt.query.all()
    assert notifications and deliveries
    scanned = _payload_text(
        [
            {
                "title": row.title,
                "body": row.body,
                "payload": row.payload,
                "last_error": row.last_error,
            }
            for row in notifications
        ]
        + [{"payload": row.payload, "last_error": row.last_error} for row in deliveries]
        + [{"error_message": row.error_message} for row in attempts]
    )
    _assert_no_sentinels(scanned, "notification payloads")

    # Result and amendment entities exist for traceability checks.
    assert LabResult.query.filter_by(item_id=UUID(item)).count() >= 1
    assert db.session.get(LabResultAmendment, UUID(amendment_id)) is not None


def test_legacy_sensitive_audit_rows_redacted_for_result_and_amendment_entities(client, lab, ids):
    """D-05: read-time redaction covers lab_result and lab_result_amendment rows too."""
    from app.lab.report_models import LabResultAmendment
    from app.lab.result_models import LabResult

    lab, order, item, amendment_id = _release_and_amend_sentinel_sensitive(client, lab, ids)
    result = (
        LabResult.query.filter_by(item_id=UUID(item))
        .order_by(LabResult.version_number.desc())
        .first()
    )
    amendment = db.session.get(LabResultAmendment, UUID(amendment_id))
    assert result is not None and amendment is not None
    legacy_payload = {
        "status": "released",
        "value_numeric": SENTINEL_CRITICAL_2,
        "entered_value": SENTINEL_CRITICAL_2,
        "parameter": {"code": "zzs", "name": SENTINEL_ANALYTE},
        "test_name": SENTINEL_TEST,
        "unit": SENTINEL_UNIT,
    }
    fixtures = {}
    for entity_type, entity_id, action in (
        ("lab_result", result.id, "lab.result_draft_saved"),
        ("lab_result_amendment", amendment.id, "lab.amendment_verified"),
        ("lab_order_item", UUID(item), "lab.results_submitted"),
    ):
        row = AuditLog(
            id=uuid4(),
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            actor_user_id=ids["doctor_user_id"],
            actor_role="DOCTOR",
            before={"status": "entered", "value": SENTINEL_NORMAL},
            after=legacy_payload,
            request_id=f"legacy-{entity_type}",
        )
        db.session.add(row)
        fixtures[entity_type] = (row, _payload_text(row.before), _payload_text(row.after))
    db.session.commit()

    admin = lab["tokens"]["admin"]
    for entity_type, (row, raw_before, raw_after) in fixtures.items():
        response, body = _call(
            client,
            admin,
            "get",
            f"/admin/audit-events?entity_id={row.entity_id}&page_size=100",
        )
        assert response.status_code == 200, (entity_type, body)
        _assert_no_sentinels(_payload_text(body), entity_type)
        shown = next(entry for entry in body["items"] if entry["id"] == str(row.id))
        assert shown["entity_id"] == str(row.entity_id)
        assert "[redacted]" in _payload_text(shown["before"])
        db.session.expire_all()
        stored = db.session.get(AuditLog, row.id)
        assert _payload_text(stored.before) == raw_before
        assert _payload_text(stored.after) == raw_after


def test_non_sensitive_prd_before_after_values_remain(client, lab, ids):
    """D-05: non-sensitive audit values stay available for PRD AUD-1 traceability."""
    lab = _sentinel_lab(client, lab, ids, sensitive=False)
    _enable_external_channels()
    order, item = _in_processing(client, lab, key="sentinel")
    _save(client, lab["tokens"]["technician"], item, [{"code": "zzs", "value": SENTINEL_NORMAL}])
    from app.lab.result_models import LabResult

    result = LabResult.query.filter_by(item_id=UUID(item)).one()
    draft = (
        AuditLog.query.filter_by(
            action="lab.result_draft_saved",
            entity_type="lab_result",
            entity_id=result.id,
        )
        .order_by(AuditLog.created_at.desc())
        .first()
    )
    assert draft is not None
    assert draft.after["value_numeric"] == SENTINEL_NORMAL
    assert draft.after["parameter"] == "zzs"

    response, body = _call(
        client,
        lab["tokens"]["admin"],
        "get",
        "/admin/audit-events?action=lab.result_draft_saved&page_size=100",
    )
    assert response.status_code == 200, body
    shown = next(entry for entry in body["items"] if entry["id"] == str(draft.id))
    assert shown["after"]["value_numeric"] == SENTINEL_NORMAL
