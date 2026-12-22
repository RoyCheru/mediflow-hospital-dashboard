"""Sensitive lab-result audit payload sanitizer (fix batch 1 D-05).

One allowlist-based sanitiser is used at write time (new audit rows) and at
read time (legacy rows already stored before the fix, which stay immutable).
It preserves identifiers, state transitions, timestamps and field names while
removing result values, test names, analytes, units, free-text notes and
interpretations for any audit event attached to a sensitive lab order/item.
"""

from __future__ import annotations

import re
from uuid import UUID

from app.extensions import db

REDACTED = "[redacted]"
_SAFE_CODE = re.compile(r"^[a-z0-9_]{1,40}$")

# Keys whose values are identifiers, state transitions or metadata (never
# clinical result content). Lists for these keys contain IDs/status tokens.
SAFE_KEYS = frozenset(
    {
        "id",
        "status",
        "from_status",
        "to_status",
        "previous_status",
        "status_from",
        "status_to",
        "value_changed",
        "value_present",
        "flag_changed",
        "field_names",
        "fields_changed",
        "version_number",
        "from_version",
        "to_version",
        "self_verified",
        "amendment",
        "amended",
        "source",
        "outcome",
        "reference",
        "version",
        "items",
        "sensitive_items",
        "kind",
        "sha256",
        "bytes",
        "pages",
        "sensitive",
        "triggered_by",
        "type",
        "recipient_rule",
        "recipient_rule_label",
        "channels",
        "method",
        "read_back_confirmed",
        "level",
        "current_level",
        "delivery_state",
        "severity",
        "event_type",
        "action",
        "entity_type",
        "entity_id",
        "parameter_code",
        "reason_code",
        "attachment_id",
        "delegation_id",
        "admin_closure",
        "acknowledged_on_behalf",
        "on_behalf",
        "on_behalf_of",
        "on_behalf_of_name",
        "on_behalf_basis",
        "recipients",
        "recipient_roles",
        "recipient_user_ids",
        "recipient_user_id",
        "shares",
        "escalated_to",
        "notified_name",
        "notified_role",
        "notified_at",
        "released_at",
        "verified_at",
        "submitted_at",
        "created_at",
        "updated_at",
        "reviewed_at",
        "acknowledged_at",
        "last_notified_at",
        "escalated_at",
        "at",
        "started_at",
        "cancelled_at",
        "revoked_at",
        "expires_at",
        "changed_at",
        "effective_at",
        "returned_at",
        "returned_count",
        "redacted",
        "verified",
    }
)

SAFE_SUFFIXES = (
    "_id",
    "_ids",
    "_at",
    "_by",
    "_count",
    "_version",
    "_number",
    "_reference",
)


def _as_uuid(value):
    if isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except (TypeError, ValueError):
        return None


def _get_model(model, uid):
    """Read one row without autoflush, falling back to pending session objects."""
    with db.session.no_autoflush:
        found = db.session.get(model, uid)
        if found is not None:
            return found
        for obj in db.session.new:
            if isinstance(obj, model) and getattr(obj, "id", None) == uid:
                return obj
    return None


def _resolve_order_id(entity_type, entity_id):
    """Find the lab order id owning an audit entity, without flushing pending state."""
    from app.lab.order_models import LabOrderItem, Specimen
    from app.lab.report_models import LabReport, LabReportShare, LabResultAmendment
    from app.lab.result_models import LabCriticalAlert, LabResult

    if not entity_type or entity_id is None:
        return None
    uid = _as_uuid(entity_id)
    if uid is None:
        return None
    with db.session.no_autoflush:
        if entity_type == "lab_order":
            return uid
        if entity_type == "lab_order_item":
            item = _get_model(LabOrderItem, uid)
            return item.order_id if item is not None else None
        if entity_type == "lab_result":
            result = _get_model(LabResult, uid)
            return result.order_id if result is not None else None
        if entity_type == "lab_result_amendment":
            amendment = _get_model(LabResultAmendment, uid)
            if amendment is None:
                return None
            item = db.session.get(LabOrderItem, amendment.item_id)
            return item.order_id if item is not None else None
        if entity_type == "lab_critical_alert":
            alert = _get_model(LabCriticalAlert, uid)
            return alert.order_id if alert is not None else None
        if entity_type == "lab_report":
            report = _get_model(LabReport, uid)
            return report.order_id if report is not None else None
        if entity_type == "lab_report_share":
            share = _get_model(LabReportShare, uid)
            return share.order_id if share is not None else None
        if entity_type == "lab_specimen":
            specimen = _get_model(Specimen, uid)
            return specimen.order_id if specimen is not None else None
    return None


def _resolve_order(entity_type, entity_id):
    from app.lab.order_models import LabOrder

    order_id = _resolve_order_id(entity_type, entity_id)
    if order_id is None:
        return None
    uid = _as_uuid(order_id)
    if uid is None:
        return None
    with db.session.no_autoflush:
        return db.session.get(LabOrder, uid)


def audit_context_is_sensitive(entity_type, entity_id):
    from app.lab.order_models import LabOrderItem

    order_id = _resolve_order_id(entity_type, entity_id)
    uid = _as_uuid(order_id) if order_id is not None else None
    if uid is None:
        return False
    with db.session.no_autoflush:
        if (
            db.session.query(LabOrderItem.id)
            .filter(
                LabOrderItem.order_id == uid,
                LabOrderItem.is_sensitive.is_(True),
            )
            .first()
            is not None
        ):
            return True
        return any(
            isinstance(obj, LabOrderItem) and obj.order_id == uid and bool(obj.is_sensitive)
            for obj in db.session.new
        )


def viewer_can_see_sensitive(viewer, entity_type, entity_id):
    if viewer is None:
        return False
    order = _resolve_order(entity_type, entity_id)
    if order is None:
        return False
    from app.lab.access import can_act_for_order

    return can_act_for_order(viewer, order, "sensitive")


def _sanitize_safe_value(value, action=None):
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return _sanitize_dict(value, action)
    if isinstance(value, list):
        return [_sanitize_safe_value(item, action) for item in value]
    return REDACTED


def _redact_results_map(value, action=None):
    if not isinstance(value, dict):
        return {"redacted": True}
    amendment_event = (action or "") in {
        "lab.amendment_verified",
        "lab.amendment_submitted",
        "lab.amendment_draft_saved",
        "lab.amendment_started",
    }
    out = {}
    for code, snapshot in value.items():
        summary = {"redacted": True}
        if isinstance(snapshot, dict):
            summary["field_names"] = sorted(str(key) for key in snapshot.keys())
            if snapshot.get("version_number") is not None:
                summary["version_number"] = snapshot["version_number"]
            if any(
                key in snapshot for key in ("value", "value_numeric", "value_text", "entered_value")
            ):
                if amendment_event:
                    summary["value_changed"] = True
                else:
                    summary["value_present"] = True
            amendment = snapshot.get("amendment")
            if isinstance(amendment, dict) and amendment.get("id"):
                summary["amendment_id"] = str(amendment["id"])
        out[str(code)] = summary
    return out


def _sanitize_dict(value, action=None):
    out = {}
    for key, item in value.items():
        key_str = str(key)
        if key_str == "results":
            out[key_str] = _redact_results_map(item, action)
        elif key_str == "parameter":
            if isinstance(item, dict):
                out[key_str] = {
                    "code": item.get("code"),
                    "result_type": item.get("result_type"),
                    "redacted": True,
                }
            elif isinstance(item, str) and _SAFE_CODE.match(item):
                out[key_str] = item
            elif item is None:
                out[key_str] = None
            else:
                out[key_str] = REDACTED
        elif key_str in SAFE_KEYS or key_str.endswith(SAFE_SUFFIXES):
            out[key_str] = _sanitize_safe_value(item, action)
        elif isinstance(item, dict):
            out[key_str] = {
                "redacted": True,
                "field_names": sorted(str(name) for name in item.keys()),
            }
        elif isinstance(item, list):
            out[key_str] = {"redacted": True, "item_count": len(item)}
        elif item is None:
            out[key_str] = None
        else:
            out[key_str] = REDACTED
    return out


def sanitize_sensitive_payload(payload, action=None):
    """Remove all sensitive result content from one before/after payload."""
    if payload is None:
        return None
    if isinstance(payload, dict):
        sanitized = _sanitize_dict(payload, action)
        sanitized["redacted"] = True
        return sanitized
    if isinstance(payload, list):
        return {"redacted": True, "item_count": len(payload)}
    return REDACTED


def sanitize_for_write(action, entity_type, entity_id, payload):
    if payload is None:
        return None
    if not audit_context_is_sensitive(entity_type, entity_id):
        return payload
    return sanitize_sensitive_payload(payload, action=action)


def redact_for_viewer(action, entity_type, entity_id, payload, viewer):
    if payload is None:
        return None
    if not audit_context_is_sensitive(entity_type, entity_id):
        return payload
    if viewer_can_see_sensitive(viewer, entity_type, entity_id):
        return payload
    return sanitize_sensitive_payload(payload, action=action)
