"""Lab results: entry, safeguards, verification, release, critical values (phase 3).

LAB-10 to LAB-14. Everything a result is checked against comes from the
catalog version the item was ordered under (``item.catalog_version_id``), never
from the live catalog: ranges and critical limits (approved ranges only),
plausibility limits, delta rules, the differential, alternative units and their
factors, formulas and interpretation rules. The Phase 1 engine does the work
(``resolve_range``, ``classify``, ``compute_formula``, ``evaluate``, ``convert``).

Flow: a technician saves draft values while the item is ``in_processing``
(``save_results``), then submits (``submit_item``), which locks entry. A senior
lab technologist verifies and releases (``verify_items``) or returns the item
with a reason (``return_item``), which reopens entry. Release stores an
immutable snapshot on every result and is the only thing that makes values
visible to clinicians. A critical result cannot be released until a
communication record exists; once released, the ordering doctor must
acknowledge it, and an unacknowledged alert escalates after the configured
time (``run_critical_escalations``).
"""

import ast
import hashlib
import json
import os
import re
from datetime import timedelta
from uuid import uuid4

from flask import current_app

from app.common.audit import record_audit
from app.common.base import as_utc, utcnow
from app.common.enums import Role
from app.common.errors import ApiError, conflict, forbidden, not_found, unprocessable
from app.common.time import hospital_tz
from app.extensions import db
from app.lab import engine
from app.lab import permissions as P
from app.lab.alert_constants import (
    AlertDeliveryState,
    CriticalAlertReason,
    EscalationOutcome,
    EscalationRecipientRule,
)
from app.lab.models import LabCatalogVersion, LabCoagCalibration
from app.lab.order_models import ItemStatus, LabOrder, LabOrderItem, Specimen
from app.lab.orders import (
    RESTRICTED_NAME,
    _iso,
    _lock_order,
    _safe_notify,
    _set_item_status,
    _user_name,
    _uuid,
    can_see_sensitive,
    get_order_for,
    refresh_order_status,
)
from app.lab.report_models import AMENDMENT_REASONS, AmendmentStatus, LabResultAmendment
from app.lab.result_models import (
    CommunicationMethod,
    Flag,
    LabCriticalAlert,
    LabCriticalCommunication,
    LabResult,
    LabResultAttachment,
    ResultStatus,
)
from app.lab.stage_constants import Stage
from app.lab.stage_events import record_stage_event

MIN_REASON = 5
TITRE = re.compile(r"^[<>]?1:\d{1,6}$")
MAX_TEXT = 500
# Attachments: type and size limits; the extension, the declared MIME type and
# the file's own leading bytes must all agree.
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
ATTACHMENT_TYPES = {
    ".pdf": ("application/pdf", (b"%PDF-",)),
    ".png": ("image/png", (b"\x89PNG\r\n\x1a\n",)),
    ".jpg": ("image/jpeg", (b"\xff\xd8\xff",)),
    ".jpeg": ("image/jpeg", (b"\xff\xd8\xff",)),
}
NOT_FLAGGED = (Flag.NORMAL, Flag.NONE)


def _error(status, code, message, details=None):
    return ApiError(status, code, message, details)


def _text(value, limit=2000):
    if value is None:
        return None
    if not isinstance(value, str):
        raise unprocessable("Invalid text", {"text": ["Must be text"]})
    value = value.strip()
    return value[:limit] or None


def _reason(data, field, minimum=MIN_REASON):
    value = data.get(field)
    value = value.strip() if isinstance(value, str) else ""
    if len(value) < minimum:
        raise unprocessable(
            f"A {field.replace('_', ' ')} is required",
            {field: [f"Write at least {minimum} characters"]},
        )
    return value


# --- loading and access ---------------------------------------------------------------


def get_item_or_404(item_id):
    item = db.session.get(LabOrderItem, _uuid(item_id))
    if item is None:
        raise not_found("Lab test not found")
    return item


def get_item_for(item_id, user):
    """The item, if this user may open it (doctors: their own orders only)."""
    item = get_item_or_404(item_id)
    get_order_for(item.order_id, user)  # 404 for another doctor's order
    return item


def _require_sensitive_access(item, user):
    if item.is_sensitive and not can_see_sensitive(item.order, user):
        raise forbidden("This test is restricted to the lab and the ordering doctor")


def _version_snapshot(item):
    version = db.session.get(LabCatalogVersion, item.catalog_version_id)
    return (version.snapshot or {}) if version is not None else {}


def _parameters(snapshot):
    return sorted(
        (p for p in snapshot.get("parameters", []) if p.get("is_active", True)),
        key=lambda p: (p.get("display_order", 0), p["code"]),
    )


def _results(item, version=None):
    """Current rows for the item, or the requested result version.

    Phase 4 keeps every released version. Without an explicit version the
    highest version is the current one; an amendment draft is therefore the
    editable version while its parent item remains released.
    """
    query = LabResult.query.filter_by(item_id=item.id)
    if version is not None:
        query = query.filter_by(version_number=version)
    rows = query.order_by(LabResult.version_number).all()
    if not rows:
        return {}
    if version is None:
        latest = max((row.version_number or 1) for row in rows)
        rows = [row for row in rows if (row.version_number or 1) == latest]
    return {row.parameter_code: row for row in rows}


def _specimen(item):
    return db.session.get(Specimen, item.specimen_id) if item.specimen_id else None


def _patient_context(item):
    """Sex and age for range selection: age at collection (today if not collected)."""
    patient = item.order.patient
    raw_sex = getattr(getattr(patient, "sex", None), "value", None) or ""
    sex = raw_sex.lower() if raw_sex in ("MALE", "FEMALE") else "unknown"
    specimen = _specimen(item)
    moment = as_utc(specimen.collected_at) if specimen and specimen.collected_at else utcnow()
    on_date = moment.astimezone(hospital_tz()).date()
    birth = patient.date_of_birth
    if birth is None or birth > on_date:
        age = None
        age_years = None
    else:
        age = engine.age_parts(birth, on_date)
        age_years = age["days"] / 365.25
    # UAT round 2: the order's pregnancy status, for female patients in the
    # pregnancy age band only. Anything else is not applicable (never pregnant).
    if engine.pregnancy_applicable(sex, age["years"] if age else None):
        pregnancy = item.pregnancy_status if item.pregnancy_status in ("yes", "no") else "unknown"
    else:
        pregnancy = engine.PREGNANCY_NOT_APPLICABLE
    return {
        "sex": sex,
        "age": age,
        "age_years": age_years,
        "on_date": on_date,
        "pregnancy": pregnancy,
    }


def _active_lot():
    return (
        LabCoagCalibration.query.filter_by(is_active=True)
        .order_by(LabCoagCalibration.created_at.desc())
        .first()
    )


# --- computation (live flags, ranges, calculated fields, interpretation) ---------------


PREGNANCY_LABEL = engine.CONTEXT_LABELS["pregnant"]


def _range_for(parameter, ctx):
    """yes selects the "Pregnant" ranges, no the others; unknown on a parameter
    with a pregnancy-specific range waits for the status (never guesses)."""
    if ctx["age"] is None:
        return {"status": "no_range", "reason": "Date of birth unknown"}
    if ctx.get("pregnancy") == "unknown" and engine.has_pregnancy_range(parameter):
        return {
            "status": "awaiting_inputs",
            "reason": f"Awaiting inputs: {PREGNANCY_LABEL}",
            "missing": [PREGNANCY_LABEL],
        }
    return engine.resolve_range(
        parameter.get("ranges", []),
        ctx["sex"],
        ctx["age"],
        condition="pregnant" if ctx.get("pregnancy") == "yes" else None,
        on_date=ctx["on_date"],
        approved_only=True,
    )


def _flag(parameter, value, range_):
    if value is None:
        return Flag.NONE
    flag = engine.classify(value, range_, parameter["result_type"], parameter.get("value_set"))
    return flag if flag in Flag.ALL else Flag.NONE


def _value_of(row):
    if row is None or row.not_performed_reason:
        return None
    return row.value_numeric if row.value_numeric is not None else row.value_text


def _rule_targets(rule, codes):
    """Parameter codes a rule names (``x`` or ``flag_x``)."""
    try:
        tree = engine.validate_expression(rule["condition"])
    except engine.ExpressionError:
        return set()
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    return {name[5:] if name.startswith("flag_") else name for name in names} & codes


def _recompute(item, actor=None, rows=None, version=None, amendment=None):
    """Calculated fields, flags, ranges and system interpretation for every row."""
    snapshot = _version_snapshot(item)
    parameters = _parameters(snapshot)
    ctx = _patient_context(item)
    rows = rows if rows is not None else _results(item, version=version)
    # ``pregnant`` comes from the order's pregnancy status: unknown stays None,
    # so a formula reading it waits for input instead of assuming "no".
    context = engine.context_variables(
        ctx["age_years"],
        ctx["sex"],
        condition="pregnant" if ctx["pregnancy"] == "yes" else None,
        pregnancy_known=ctx["pregnancy"] != "unknown",
    )
    lot = _active_lot()
    settings = {"isi": lot.isi, "mean_normal_pt": lot.mean_normal_pt} if lot else {}
    values = {code: _value_of(row) for code, row in rows.items() if _value_of(row) is not None}
    numeric = {k: v for k, v in values.items() if isinstance(v, (int, float))}
    calculated = [p for p in parameters if p["result_type"] == "calculated" and p.get("formula")]
    # Calculated fields may depend on each other: two passes, as the editor preview.
    outcomes = {}
    for _ in range(2):
        for parameter in calculated:
            if rows.get(parameter["code"]) and rows[parameter["code"]].not_performed_reason:
                continue
            outcome = engine.compute_formula(parameter["formula"], numeric, context, settings)
            outcomes[parameter["code"]] = outcome
            if outcome["status"] == "ok":
                numeric[parameter["code"]] = outcome["value"]
            else:
                numeric.pop(parameter["code"], None)
    for parameter in calculated:
        code = parameter["code"]
        if code not in outcomes:
            continue
        row = rows.get(code) or _new_row(
            item, parameter, snapshot, version=version, amendment=amendment
        )
        rows[code] = row
        outcome = outcomes[code]
        formula = parameter["formula"]
        used = {name: settings.get(name) for name in formula.get("required_settings") or []}
        row.value_numeric = outcome.get("value") if outcome["status"] == "ok" else None
        row.unit = formula.get("output_unit") or parameter.get("unit")
        row.calculation = {
            "status": outcome["status"],
            "reason": None if outcome["status"] == "ok" else outcome["reason"],
            "missing": outcome.get("missing"),
            "formula_version": formula.get("version"),
            "method": formula.get("method"),
            "expression": formula.get("expression"),
            "inputs": formula.get("inputs") or [],
            "settings_used": used or None,
            "lot": {
                "analyzer": lot.analyzer,
                "reagent": lot.reagent,
                "reagent_lot": lot.reagent_lot,
                "isi": lot.isi,
                "mean_normal_pt": lot.mean_normal_pt,
            }
            if used and lot
            else None,
        }
    flags = {}
    for parameter in parameters:
        row = rows.get(parameter["code"])
        if row is None:
            continue
        resolved = _range_for(parameter, ctx)
        range_ = resolved.get("range")
        value = _value_of(row)
        row.flag = _flag(parameter, value, range_)
        row.range_applied = {
            "status": resolved["status"],
            "reason": resolved.get("reason"),
            "missing": resolved.get("missing"),
            "range": _range_view(range_) if range_ else None,
        }
        flags[parameter["code"]] = row.flag
    # Interpretation rules: a rule naming one parameter belongs to that result;
    # the others describe the whole test.
    codes = {p["code"] for p in parameters}
    variables = {
        **context,
        **{k: v for k, v in values.items()},
        **numeric,
        **{f"flag_{code}": flag for code, flag in flags.items()},
    }
    per_result, per_item = {}, []
    for rule in sorted(snapshot.get("rules", []), key=lambda r: r.get("rule_order", 0)):
        if not rule.get("is_active", True):
            continue
        try:
            matched = engine.evaluate(
                rule["condition"], variables, set(variables) | engine.rule_names_for(codes)
            )
        except (engine.NotCalculable, engine.ExpressionError):
            continue
        if not matched:
            continue
        targets = _rule_targets(rule, codes)
        if len(targets) == 1:
            per_result.setdefault(next(iter(targets)), []).append(rule["text"])
        else:
            per_item.append(rule["text"])
    for code, row in rows.items():
        row.interpretation_system = " ".join(per_result.get(code, [])) or None
    item.interpretation_system = " ".join(per_item) or None
    return rows


def _range_view(range_):
    low, high = range_.get("low"), range_.get("high")
    if range_.get("normal_text"):
        text = range_["normal_text"]
    elif low is not None and high is not None:
        text = f"{low:g} – {high:g}"
    elif low is not None:
        text = f"≥ {low:g}"
    elif high is not None:
        text = f"≤ {high:g}"
    else:
        text = None
    return {
        "id": range_.get("id"),
        "sex": range_.get("sex"),
        "condition": range_.get("condition"),
        "age_unit": range_.get("age_unit"),
        "age_low_value": range_.get("age_low_value"),
        "age_high_value": range_.get("age_high_value"),
        "low": low,
        "high": high,
        "critical_low": range_.get("critical_low"),
        "critical_high": range_.get("critical_high"),
        "normal_text": range_.get("normal_text"),
        "text": text,
    }


def _new_row(item, parameter, snapshot, version=None, amendment=None):
    row = LabResult(
        item_id=item.id,
        order_id=item.order_id,
        specimen_id=item.specimen_id,
        patient_id=item.order.patient_id,
        test_id=item.test_id,
        catalog_version_id=item.catalog_version_id,
        parameter_id=_uuid(parameter["id"]) if parameter.get("id") else None,
        parameter_code=parameter["code"],
        parameter_name=parameter["name"],
        result_type=parameter["result_type"],
        display_order=parameter.get("display_order", 0),
        unit=parameter.get("unit"),
        status=ResultStatus.ENTERED,
        flag=Flag.NONE,
        version_number=version or 1,
        amendment_id=amendment.id if amendment is not None else None,
    )
    db.session.add(row)
    return row


# --- entry (LAB-10, LAB-11) -------------------------------------------------------------


def _require_entry_open(item, amendment=None):
    if amendment is not None:
        if amendment.status != AmendmentStatus.DRAFT:
            raise conflict(
                "Only a draft amendment accepts changes",
                {"code": "LAB_AMENDMENT_LOCKED", "status": amendment.status},
            )
        if item.status not in (ItemStatus.VERIFIED, ItemStatus.AMENDED):
            raise conflict(
                "Only a released result can be amended",
                {"code": "LAB_RESULTS_NOT_RELEASED", "status": item.status},
            )
        return
    if item.status != ItemStatus.IN_PROCESSING:
        raise conflict(
            "Results can be entered only while the sample is in processing"
            + (
                "; this test was submitted for verification"
                if item.status == ItemStatus.RESULTS_ENTERED
                else ""
            ),
            {"code": "LAB_RESULTS_LOCKED", "status": item.status},
        )


def _parse_value(parameter, raw, unit):
    """(value_numeric, value_text, entered_value, entered_unit) or a 422."""
    code = parameter["code"]
    kind = parameter["result_type"]
    if kind == "calculated":
        if raw is None:  # clearing a "not performed": the formula fills it again
            return None, None, None, None
        raise unprocessable(
            "Calculated fields are read-only", {code: ["Computed from the approved formula"]}
        )
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None, None, None, None
    if kind == "numeric":
        if isinstance(raw, bool):
            raise unprocessable("Enter a number", {code: ["Enter a number"]})
        try:
            number = float(raw.strip()) if isinstance(raw, str) else float(raw)
        except (TypeError, ValueError) as exc:
            raise unprocessable("Enter a number", {code: ["Enter a number"]}) from exc
        if number != number or number in (float("inf"), float("-inf")):
            raise unprocessable("Enter a number", {code: ["Enter a number"]})
        base = parameter.get("unit")
        if unit in (None, "", base):
            return number, None, None, None
        allowed = {entry["unit"]: entry for entry in parameter.get("alternate_units") or []}
        if unit not in allowed:
            raise unprocessable(
                "Unit not allowed",
                {code: [f"Use {base or 'the parameter unit'} or an approved alternative unit"]},
            )
        converted = engine.convert(
            number,
            unit,
            base,
            [{**allowed[unit], "from_unit": unit, "to_unit": base, "analyte": ""}],
        )
        decimals = int(parameter.get("decimals", 1))
        return round(converted, max(decimals, 0) + 2), None, number, unit
    if unit not in (None, "", parameter.get("unit")):
        raise unprocessable("Unit not allowed", {code: ["This result type has no unit choice"]})
    if not isinstance(raw, str):
        raise unprocessable("Enter text", {code: ["Enter a value"]})
    text = raw.strip()
    if kind in ("coded", "semi_quantitative"):
        options = {
            str(o.get("value")).lower(): o.get("value") for o in parameter.get("value_set") or []
        }
        if text.lower() not in options:
            raise unprocessable("Choose one of the listed values", {code: list(options.values())})
        return None, options[text.lower()], None, None
    if kind == "titre":
        if not TITRE.match(text):
            raise unprocessable("Enter a titre such as 1:160", {code: ["Format 1:N"]})
        return None, text, None, None
    if len(text) > MAX_TEXT:
        raise unprocessable("Text is too long", {code: [f"At most {MAX_TEXT} characters"]})
    return None, text, None, None


def _previous_released(item, parameter, now):
    window = parameter.get("delta_window_hours")
    query = LabResult.query.filter(
        LabResult.patient_id == item.order.patient_id,
        LabResult.test_id == item.test_id,
        LabResult.parameter_code == parameter["code"],
        LabResult.status == ResultStatus.RELEASED,
        LabResult.item_id != item.id,
        LabResult.value_numeric.isnot(None),
    )
    if window:
        query = query.filter(LabResult.released_at >= now - timedelta(hours=window))
    return query.order_by(LabResult.released_at.desc()).first()


def _delta(item, parameter, value, now):
    """{"failed": bool, "previous": {...}} against the last released result."""
    mode, limit = parameter.get("delta_mode"), parameter.get("delta_value")
    if mode not in ("percent", "absolute") or limit is None or value is None:
        return {"failed": False, "previous": None}
    previous = _previous_released(item, parameter, now)
    if previous is None:
        return {"failed": False, "previous": None}
    change = abs(value - previous.value_numeric)
    if mode == "absolute":
        failed = change > limit
        size = change
    else:
        base = abs(previous.value_numeric)
        size = (change / base * 100) if base else None
        failed = size is None or size > limit
    return {
        "failed": failed,
        "previous": {
            "result_id": str(previous.id),
            "value": previous.value_numeric,
            "unit": previous.unit,
            "released_at": _iso(previous.released_at),
            "change": round(size, 2) if size is not None else None,
            "mode": mode,
            "limit": limit,
        },
    }


def _entry_snapshot(row):
    return {
        "value_numeric": row.value_numeric,
        "value_text": row.value_text,
        "entered_value": row.entered_value,
        "entered_unit": row.entered_unit,
        "not_performed_reason": row.not_performed_reason,
        "flag": row.flag,
        "version_number": row.version_number or 1,
        "interpretation_text": row.interpretation_text,
        "technician_comment": row.technician_comment,
    }


def save_results(item, data, actor, amendment=None):
    """Autosave of draft values. Validates everything before changing anything."""
    entries = data.get("results") or []
    if not isinstance(entries, list):
        raise unprocessable("Invalid results", {"results": ["A list of parameter entries"]})
    _lock_order(item.order)
    db.session.refresh(item)
    if amendment is not None:
        db.session.refresh(amendment)
    _require_entry_open(item, amendment)
    snapshot = _version_snapshot(item)
    parameters = {p["code"]: p for p in _parameters(snapshot)}
    now = utcnow()
    version = amendment.to_version if amendment is not None else None
    existing = _results(item, version=version)
    seen, plan = set(), []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("code") not in parameters:
            raise unprocessable("Unknown parameter", {"code": [str(entry)[:80]]})
        code = entry["code"]
        if code in seen:
            raise unprocessable("Duplicate parameter", {code: ["Sent more than once"]})
        seen.add(code)
        parameter = parameters[code]
        change = {"code": code, "parameter": parameter, "fields": {}}
        if "not_performed_reason" in entry and entry["not_performed_reason"] is not None:
            change["fields"]["not_performed_reason"] = _reason(entry, "not_performed_reason")
            change["fields"]["value"] = (None, None, None, None)
        elif "value" in entry:
            parsed = _parse_value(parameter, entry.get("value"), entry.get("unit"))
            change["fields"]["value"] = parsed
            change["fields"]["not_performed_reason"] = None
            number = parsed[0]
            current = existing.get(code)
            already_confirmed = (
                current is not None
                and current.plausibility_override_reason
                and current.value_numeric == number
            )
            if (
                parameter["result_type"] == "numeric"
                and number is not None
                and not engine.plausible(number, parameter)
                and not already_confirmed
            ):
                reason = entry.get("plausibility_reason")
                if not (isinstance(reason, str) and len(reason.strip()) >= MIN_REASON):
                    raise _error(
                        409,
                        "LAB_IMPLAUSIBLE",
                        f"{parameter['name']}: {number:g} is outside the plausible range "
                        f"({_limit(parameter.get('plausibility_low'))} to "
                        f"{_limit(parameter.get('plausibility_high'))}). Re-enter it, or "
                        "confirm it with a reason.",
                        {
                            "parameter": code,
                            "value": number,
                            "low": parameter.get("plausibility_low"),
                            "high": parameter.get("plausibility_high"),
                        },
                    )
                change["plausibility_reason"] = reason.strip()
        for field in ("interpretation_text", "technician_comment"):
            if field in entry:
                change["fields"][field] = _text(entry.get(field))
        if entry.get("acknowledge_delta") is True:
            change["acknowledge_delta"] = True
        plan.append(change)
    rows = existing
    for change in plan:
        parameter = change["parameter"]
        row = rows.get(change["code"]) or _new_row(
            item, parameter, snapshot, version=version, amendment=amendment
        )
        rows[change["code"]] = row
        before = _entry_snapshot(row)
        fields = change["fields"]
        value_changed = False
        if "value" in fields:
            number, text, entered, entered_unit = fields["value"]
            value_changed = (number, text) != (row.value_numeric, row.value_text)
            row.value_numeric, row.value_text = number, text
            row.entered_value, row.entered_unit = entered, entered_unit
            row.unit = parameter.get("unit")
        if "not_performed_reason" in fields:
            value_changed = (
                value_changed or fields["not_performed_reason"] != row.not_performed_reason
            )
            row.not_performed_reason = fields["not_performed_reason"]
        if value_changed:
            row.performed_by_id = actor.id
            row.performed_at = now
            # A new value needs its own safeguard decisions.
            row.plausibility_override_reason = None
            row.plausibility_override_by_id = None
            row.plausibility_override_at = None
            row.delta_acknowledged_by_id = None
            row.delta_acknowledged_at = None
            delta = _delta(item, parameter, row.value_numeric, now)
            row.delta_failed = delta["failed"]
            row.delta_previous = delta["previous"]
        if change.get("plausibility_reason"):
            row.plausibility_override_reason = change["plausibility_reason"]
            row.plausibility_override_by_id = actor.id
            row.plausibility_override_at = now
            db.session.flush()
            record_audit(
                "lab.result_plausibility_override",
                "lab_result",
                row.id,
                actor=actor,
                after={
                    "parameter": row.parameter_code,
                    "value": row.value_numeric,
                    "low": parameter.get("plausibility_low"),
                    "high": parameter.get("plausibility_high"),
                    "reason": row.plausibility_override_reason,
                },
            )
        if change.get("acknowledge_delta") and row.delta_failed and not row.delta_acknowledged_at:
            row.delta_acknowledged_by_id = actor.id
            row.delta_acknowledged_at = now
            db.session.flush()
            record_audit(
                "lab.result_delta_acknowledged",
                "lab_result",
                row.id,
                actor=actor,
                after={
                    "parameter": row.parameter_code,
                    "value": row.value_numeric,
                    "previous": row.delta_previous,
                },
            )
        if "interpretation_text" in fields:
            row.interpretation_text = fields["interpretation_text"]
        if "technician_comment" in fields:
            row.technician_comment = fields["technician_comment"]
        change["row"], change["before"] = row, before
    item_before = {
        "technician_comment": item.technician_comment,
        "interpretation_text": item.interpretation_text,
    }
    if "technician_comment" in data:
        item.technician_comment = _text(data.get("technician_comment"))
    if "interpretation_text" in data:
        item.interpretation_text = _text(data.get("interpretation_text"))
    db.session.flush()
    _recompute(item, actor, rows=rows, version=version, amendment=amendment)
    db.session.flush()
    for change in plan:
        row = change["row"]
        after = _entry_snapshot(row)
        if after != change["before"]:
            record_audit(
                "lab.result_draft_saved",
                "lab_result",
                row.id,
                actor=actor,
                before={**change["before"], "parameter": row.parameter_code},
                after={
                    **after,
                    "parameter": row.parameter_code,
                    "interpretation_system": row.interpretation_system,
                },
            )
    item_after = {
        "technician_comment": item.technician_comment,
        "interpretation_text": item.interpretation_text,
    }
    if item_after != item_before:
        record_audit(
            "lab.amendment_draft_saved" if amendment else "lab.item_draft_saved",
            "lab_order_item",
            item.id,
            actor=actor,
            before=item_before,
            after={
                **item_after,
                "interpretation_system": item.interpretation_system,
                **({"amendment_id": str(amendment.id)} if amendment else {}),
            },
        )
    db.session.commit()
    return item


def _limit(value):
    return "no limit" if value is None else f"{value:g}"


def _differential_state(snapshot, rows):
    config = snapshot.get("differential")
    if not config:
        return None
    values = [_value_of(rows.get(code)) for code in config["codes"]]
    skipped = [
        code for code in config["codes"] if rows.get(code) and rows[code].not_performed_reason
    ]
    numbers = [v for v in values if isinstance(v, (int, float))]
    total = round(sum(numbers), 4)
    complete = len(numbers) == len(config["codes"])
    within = abs(total - config["total"]) <= config["tolerance"]
    return {
        "codes": config["codes"],
        "expected": config["total"],
        "tolerance": config["tolerance"],
        "sum": total,
        "complete": complete,
        "skipped": skipped,
        "ok": within if complete else None,
    }


def _validate_for_submission(item, rows):
    snapshot = _version_snapshot(item)
    missing = [
        p["code"]
        for p in _parameters(snapshot)
        if p["result_type"] != "calculated"
        and (
            rows.get(p["code"]) is None
            or (_value_of(rows[p["code"]]) is None and not rows[p["code"]].not_performed_reason)
        )
    ]
    if missing:
        raise conflict(
            "Every parameter needs a value or a reason it was not performed",
            {"code": "LAB_RESULTS_INCOMPLETE", "missing": missing},
        )
    awaiting = {}
    for p in _parameters(snapshot):
        row = rows.get(p["code"])
        if row is None or row.not_performed_reason:
            continue
        absent = []
        calculation = row.calculation or {}
        if p["result_type"] == "calculated" and calculation.get("status") == "awaiting_inputs":
            absent += calculation.get("missing") or []
        applied = row.range_applied or {}
        if applied.get("status") == "awaiting_inputs":
            absent += applied.get("missing") or []
        if absent or (
            p["result_type"] == "calculated" and calculation.get("status") == "awaiting_inputs"
        ):
            awaiting[p["code"]] = list(dict.fromkeys(absent))
    if awaiting:
        labels = sorted({label for names in awaiting.values() for label in names})
        raise conflict(
            "A calculated result is awaiting inputs"
            + (f" ({', '.join(labels)})" if labels else "")
            + ": correct the patient record or the missing value, or mark it not performed",
            {"code": "LAB_RESULTS_AWAITING_INPUTS", "parameters": awaiting},
        )
    unacknowledged = [
        code for code, row in rows.items() if row.delta_failed and not row.delta_acknowledged_at
    ]
    if unacknowledged:
        raise conflict(
            "Acknowledge the delta check warnings first",
            {"code": "LAB_DELTA_UNACKNOWLEDGED", "parameters": unacknowledged},
        )
    differential = _differential_state(snapshot, rows)
    if differential and differential["complete"] and not differential["ok"]:
        raise conflict(
            f"The differential adds up to {differential['sum']:g}, not "
            f"{differential['expected']:g} (± {differential['tolerance']:g})",
            {"code": "LAB_DIFFERENTIAL_TOTAL", **differential},
        )
    return differential


def submit_item(item, actor):
    _lock_order(item.order)
    db.session.refresh(item)
    _require_entry_open(item)
    rows = _recompute(item, actor)
    differential = _validate_for_submission(item, rows)
    now = utcnow()
    _set_item_status(item, ItemStatus.RESULTS_ENTERED, actor=actor, when=now)
    item.submitted_by_id = actor.id
    refresh_order_status(item.order)
    record_audit(
        "lab.results_submitted",
        "lab_order_item",
        item.id,
        actor=actor,
        after={
            "results": {code: _entry_snapshot(row) for code, row in rows.items()},
            "interpretation_system": item.interpretation_system,
            "interpretation_text": item.interpretation_text,
            "differential": differential,
        },
    )
    db.session.commit()
    return item


# --- phase 4: amendments (LAB-16) --------------------------------------------------------


def get_amendment_or_404(amendment_id):
    item = db.session.get(LabResultAmendment, _uuid(amendment_id))
    if item is None:
        raise not_found("Lab amendment not found")
    return item


def get_amendment_for(amendment_id, user):
    amendment = get_amendment_or_404(amendment_id)
    get_order_for(amendment.item.order_id, user)
    return amendment


def _clone_result(row, amendment, now):
    return LabResult(
        item_id=row.item_id,
        order_id=row.order_id,
        specimen_id=row.specimen_id,
        patient_id=row.patient_id,
        test_id=row.test_id,
        catalog_version_id=row.catalog_version_id,
        parameter_id=row.parameter_id,
        parameter_code=row.parameter_code,
        parameter_name=row.parameter_name,
        result_type=row.result_type,
        display_order=row.display_order,
        value_numeric=row.value_numeric,
        value_text=row.value_text,
        unit=row.unit,
        entered_value=row.entered_value,
        entered_unit=row.entered_unit,
        not_performed_reason=row.not_performed_reason,
        flag=row.flag,
        range_applied=row.range_applied,
        calculation=row.calculation,
        interpretation_system=row.interpretation_system,
        interpretation_text=row.interpretation_text,
        technician_comment=row.technician_comment,
        delta_failed=False,
        delta_previous=row.delta_previous,
        status=ResultStatus.ENTERED,
        version_number=amendment.to_version,
        amendment_id=amendment.id,
    )


def start_amendment(item, data, actor):
    from app.common.enums import Role

    if actor.role != Role.SENIOR_LAB_TECHNOLOGIST:
        raise forbidden("Only a senior lab technologist can start an amendment")
    reason_code = data.get("reason_code")
    if reason_code not in AMENDMENT_REASONS:
        raise unprocessable(
            "Choose a reason for the amendment", {"reason_code": list(AMENDMENT_REASONS)}
        )
    reason = _reason(data, "reason", 10)
    _lock_order(item.order)
    db.session.refresh(item)
    if item.status not in (ItemStatus.VERIFIED, ItemStatus.AMENDED):
        raise conflict(
            "Only a released result can be amended",
            {"code": "LAB_RESULTS_NOT_RELEASED", "status": item.status},
        )
    active = (
        LabResultAmendment.query.filter(
            LabResultAmendment.item_id == item.id,
            LabResultAmendment.status.in_([AmendmentStatus.DRAFT, AmendmentStatus.SUBMITTED]),
        )
        .order_by(LabResultAmendment.created_at.desc())
        .first()
    )
    if active is not None:
        raise conflict(
            "This result already has an amendment in progress",
            {"code": "LAB_AMENDMENT_EXISTS", "amendment_id": str(active.id)},
        )
    current_rows = {
        row.parameter_code: row
        for row in LabResult.query.filter_by(item_id=item.id, status=ResultStatus.RELEASED).all()
        if row.version_number
        == max(
            candidate.version_number
            for candidate in LabResult.query.filter_by(
                item_id=item.id,
                status=ResultStatus.RELEASED,
                parameter_code=row.parameter_code,
            ).all()
        )
    }
    if not current_rows:
        raise conflict("The result has not been released", {"code": "LAB_RESULTS_NOT_RELEASED"})
    from_version = max(row.version_number or 1 for row in current_rows.values())
    amendment = LabResultAmendment(
        item_id=item.id,
        from_version=from_version,
        to_version=from_version + 1,
        reason_code=reason_code,
        reason=reason,
        status=AmendmentStatus.DRAFT,
        started_by_id=actor.id,
        started_at=utcnow(),
    )
    db.session.add(amendment)
    db.session.flush()
    for row in current_rows.values():
        db.session.add(_clone_result(row, amendment, amendment.started_at))
    record_audit(
        "lab.amendment_started",
        "lab_result_amendment",
        amendment.id,
        actor=actor,
        after={
            "item_id": str(item.id),
            "from_version": amendment.from_version,
            "to_version": amendment.to_version,
            "reason_code": reason_code,
            "reason": reason,
        },
    )
    record_stage_event(item, Stage.AMENDMENT_STARTED, occurred_at=amendment.started_at, actor=actor)
    db.session.commit()
    return amendment


def amendment_worksheet(amendment, user):
    if amendment.status == AmendmentStatus.CANCELLED:
        raise conflict("This amendment was cancelled", {"code": "LAB_AMENDMENT_CANCELLED"})
    sheet = worksheet(amendment.item, user, amendment=amendment)
    sheet["amendment"] = serialize_amendment(amendment)
    sheet["can_enter"] = user.role in P.RESULT_ENTER and amendment.status == AmendmentStatus.DRAFT
    performers = _performers(amendment.item, _results(amendment.item, amendment.to_version))
    sheet["can_verify"] = (
        user.role in P.RESULT_VERIFY
        and amendment.status == AmendmentStatus.SUBMITTED
        and user.id not in performers
        and user.id != amendment.started_by_id
        and user.id != amendment.submitted_by_id
    )
    return sheet


def save_amendment(amendment, data, actor):
    _lock_order(amendment.item.order)
    db.session.refresh(amendment)
    if amendment.status != AmendmentStatus.DRAFT:
        raise conflict(
            "This amendment is not open for entry",
            {"code": "LAB_AMENDMENT_LOCKED", "status": amendment.status},
        )
    save_results(amendment.item, data, actor, amendment=amendment)
    return amendment


def submit_amendment(amendment, actor):
    _lock_order(amendment.item.order)
    db.session.refresh(amendment)
    if amendment.status != AmendmentStatus.DRAFT:
        raise conflict(
            "Only a draft amendment can be submitted",
            {"code": "LAB_AMENDMENT_LOCKED", "status": amendment.status},
        )
    rows = _recompute(
        amendment.item,
        actor,
        rows=_results(amendment.item, amendment.to_version),
        version=amendment.to_version,
        amendment=amendment,
    )
    differential = _validate_for_submission(amendment.item, rows)
    amendment.status = AmendmentStatus.SUBMITTED
    amendment.submitted_by_id = actor.id
    amendment.submitted_at = utcnow()
    record_audit(
        "lab.amendment_submitted",
        "lab_result_amendment",
        amendment.id,
        actor=actor,
        after={
            "to_version": amendment.to_version,
            "results": {code: _entry_snapshot(row) for code, row in rows.items()},
            "differential": differential,
        },
    )
    record_stage_event(
        amendment.item,
        Stage.AMENDMENT_SUBMITTED,
        occurred_at=amendment.submitted_at,
        actor=actor,
    )
    db.session.commit()
    return amendment


def cancel_amendment(amendment, data, actor):
    reason = _reason(data, "reason", 5)
    _lock_order(amendment.item.order)
    db.session.refresh(amendment)
    if amendment.status not in (AmendmentStatus.DRAFT, AmendmentStatus.SUBMITTED):
        raise conflict(
            "Only an open amendment can be cancelled",
            {"code": "LAB_AMENDMENT_LOCKED", "status": amendment.status},
        )
    LabResult.query.filter_by(
        item_id=amendment.item_id,
        version_number=amendment.to_version,
        status=ResultStatus.ENTERED,
    ).delete(synchronize_session=False)
    amendment.status = AmendmentStatus.CANCELLED
    amendment.cancelled_by_id = actor.id
    amendment.cancelled_at = utcnow()
    amendment.cancel_reason = reason
    record_audit(
        "lab.amendment_cancelled",
        "lab_result_amendment",
        amendment.id,
        actor=actor,
        after={"reason": reason},
    )
    record_stage_event(
        amendment.item,
        Stage.AMENDMENT_CANCELLED,
        occurred_at=amendment.cancelled_at,
        actor=actor,
    )
    db.session.commit()
    return amendment


def serialize_amendment(amendment):
    item = amendment.item
    return {
        "id": str(amendment.id),
        "item_id": str(amendment.item_id),
        "test_name": item.name if item else None,
        "patient_name": (
            f"{item.order.patient.first_name} {item.order.patient.last_name}".strip()
            if item and item.order and item.order.patient
            else None
        ),
        "from_version": amendment.from_version,
        "to_version": amendment.to_version,
        "reason_code": amendment.reason_code,
        "reason_label": AMENDMENT_REASONS.get(amendment.reason_code),
        "reason": amendment.reason,
        "status": amendment.status,
        "started_by": _user_name(amendment.started_by_id),
        "started_at": _iso(amendment.started_at),
        "submitted_by": _user_name(amendment.submitted_by_id),
        "submitted_at": _iso(amendment.submitted_at),
        "verified_by": _user_name(amendment.verified_by_id),
        "verified_at": _iso(amendment.verified_at),
        "cancelled_by": _user_name(amendment.cancelled_by_id),
        "cancelled_at": _iso(amendment.cancelled_at),
        "cancel_reason": amendment.cancel_reason,
    }


def result_versions(item, user):
    _require_sensitive_access(item, user)
    rows = (
        LabResult.query.filter_by(item_id=item.id, status=ResultStatus.RELEASED)
        .order_by(LabResult.version_number.desc(), LabResult.parameter_code)
        .all()
    )
    amendments = {
        amendment.to_version: amendment
        for amendment in LabResultAmendment.query.filter_by(item_id=item.id).all()
    }
    grouped = {}
    for row in rows:
        grouped.setdefault(row.version_number, []).append(row)
    versions = []
    for number in sorted(grouped, reverse=True):
        amendment = amendments.get(number)
        versions.append(
            {
                "version_number": number,
                "amendment": serialize_amendment(amendment) if amendment else None,
                "released_at": _iso(max(row.released_at for row in grouped[number])),
                "verified_by": _user_name(grouped[number][0].verified_by_id),
                "self_verified": grouped[number][0].self_verified,
                "results": [
                    row.snapshot
                    for row in sorted(
                        grouped[number], key=lambda row: (row.display_order, row.parameter_code)
                    )
                    if row.snapshot
                ],
            }
        )
    return versions


# --- verification and release (LAB-1, LAB-12, LAB-13, LAB-14) -------------------------


def _performers(item, rows):
    people = {row.performed_by_id for row in rows.values() if row.performed_by_id}
    if item.submitted_by_id:
        people.add(item.submitted_by_id)
    return people


def item_flags(item, rows=None):
    rows = rows if rows is not None else _results(item)
    return {
        "critical": any(row.flag in Flag.CRITICAL for row in rows.values()),
        "abnormal": any(row.flag not in NOT_FLAGGED for row in rows.values()),
        "delta": any(row.delta_failed for row in rows.values()),
        "plausibility": any(row.plausibility_override_reason for row in rows.values()),
        "resubmitted": (item.return_count or 0) > 0,
    }


def _communications(item, amendment_id=None):
    query = LabCriticalCommunication.query.filter_by(item_id=item.id)
    if amendment_id is None:
        query = query.filter(LabCriticalCommunication.amendment_id.is_(None))
    else:
        query = query.filter(LabCriticalCommunication.amendment_id == amendment_id)
    return query.order_by(LabCriticalCommunication.created_at).all()


def _amendment_performers(amendment, rows):
    people = {row.performed_by_id for row in rows.values() if row.performed_by_id}
    people.add(amendment.started_by_id)
    if amendment.submitted_by_id:
        people.add(amendment.submitted_by_id)
    return people


def _check_verifiable(item, actor, settings, amendment=None):
    if amendment is not None:
        if amendment.status != AmendmentStatus.SUBMITTED:
            raise conflict(
                "Only a submitted amendment can be verified",
                {
                    "code": "LAB_AMENDMENT_LOCKED",
                    "from": amendment.status,
                    "to": AmendmentStatus.VERIFIED,
                },
            )
        rows = _results(item, amendment.to_version)
        performers = _amendment_performers(amendment, rows)
        if actor.id in performers:
            raise _error(
                403,
                "LAB_SELF_VERIFICATION",
                "An amended result must be verified by a different user from the one who "
                "entered the amendment",
            )
        if item_flags(item, rows)["critical"] and not _communications(item, amendment.id):
            raise conflict(
                "Record who was told about the amended critical result before release",
                {
                    "code": "LAB_CRITICAL_NOT_COMMUNICATED",
                    "item_id": str(item.id),
                    "amendment_id": str(amendment.id),
                },
            )
        return rows, False
    if item.status != ItemStatus.RESULTS_ENTERED:
        raise conflict(
            "Only submitted results can be verified",
            {"code": "INVALID_LAB_TRANSITION", "from": item.status, "to": ItemStatus.VERIFIED},
        )
    rows = _results(item)
    self_verified = actor.id in _performers(item, rows)
    if self_verified and settings["require_separate_verifier"]:
        raise _error(
            403,
            "LAB_SELF_VERIFICATION",
            "A different user must verify results you entered (lab setting: separate "
            "verifier required)",
        )
    if item_flags(item, rows)["critical"] and not _communications(item):
        raise conflict(
            "Record who was told about the critical result before release",
            {"code": "LAB_CRITICAL_NOT_COMMUNICATED", "item_id": str(item.id)},
        )
    return rows, self_verified


def _user_ref(user_id):
    return {"id": str(user_id), "name": _user_name(user_id)} if user_id else None


def _display(row, parameter):
    if row.not_performed_reason:
        return None
    if row.value_numeric is not None:
        decimals = int(parameter.get("decimals", 1)) if parameter else 1
        if row.result_type == "calculated" and parameter and parameter.get("formula"):
            decimals = int(parameter["formula"].get("output_decimals", decimals))
        return f"{row.value_numeric:.{decimals}f}"
    return row.value_text


def _release_snapshot(
    item, row, parameter, ctx, version, when, actor, self_verified, amendment=None
):
    applied = row.range_applied or {}
    range_ = applied.get("range") or {}
    return {
        "version_number": row.version_number,
        "amendment": {
            "id": str(amendment.id),
            "reason_code": amendment.reason_code,
            "reason": amendment.reason,
            "from_version": amendment.from_version,
        }
        if amendment is not None
        else None,
        "parameter": {
            "code": row.parameter_code,
            "name": row.parameter_name,
            "result_type": row.result_type,
            "display_order": row.display_order,
            "visibility": (parameter or {}).get("visibility", "printed"),
            "loinc_code": (parameter or {}).get("loinc_code"),
        },
        "value": row.value_numeric if row.value_numeric is not None else row.value_text,
        "display_value": _display(row, parameter),
        "unit": row.unit,
        "entered": {"value": row.entered_value, "unit": row.entered_unit}
        if row.entered_unit
        else None,
        "not_performed_reason": row.not_performed_reason,
        "flag": row.flag,
        "range_status": applied.get("status"),
        "range": {
            key: range_.get(key)
            for key in (
                "low",
                "high",
                "normal_text",
                "text",
                "sex",
                "condition",
                "age_unit",
                "age_low_value",
                "age_high_value",
            )
        }
        if range_
        else None,
        "critical": {"low": range_.get("critical_low"), "high": range_.get("critical_high")}
        if range_
        else None,
        "patient": {
            "sex": ctx["sex"],
            "age_years": round(ctx["age_years"], 2) if ctx["age_years"] is not None else None,
            "on_date": ctx["on_date"].isoformat(),
            # LAB-14: the pregnancy status the result was computed with.
            "pregnancy_status": ctx["pregnancy"],
        },
        "catalog": {
            "version_id": str(item.catalog_version_id),
            "version_number": item.version_number,
            "test_code": item.code,
            "test_name": item.name,
            "approved_at": _iso(version.approved_at) if version else None,
        },
        "formula": row.calculation,
        "interpretation": row.interpretation_text
        if row.interpretation_text is not None
        else row.interpretation_system,
        "interpretation_system": row.interpretation_system,
        "item_interpretation": item.interpretation_text
        if item.interpretation_text is not None
        else item.interpretation_system,
        "technician_comment": row.technician_comment,
        "item_comment": item.technician_comment,
        "safeguards": {
            "plausibility_override_reason": row.plausibility_override_reason,
            "delta_failed": row.delta_failed,
            "delta_previous": row.delta_previous,
            "delta_acknowledged_at": _iso(row.delta_acknowledged_at),
        },
        "performed_by": _user_ref(row.performed_by_id),
        "performed_at": _iso(row.performed_at),
        "verified_by": _user_ref(actor.id),
        "verified_at": _iso(when),
        "released_at": _iso(when),
        "self_verified": self_verified,
    }


def _release(item, rows, actor, self_verified, when, amendment=None):
    version = db.session.get(LabCatalogVersion, item.catalog_version_id)
    parameters = {p["code"]: p for p in _parameters(_version_snapshot(item))}
    ctx = _patient_context(item)
    before = {code: row.status for code, row in rows.items()}
    for row in rows.values():
        row.status = ResultStatus.VERIFIED
        row.verified_by_id = actor.id
        row.verified_at = when
        row.self_verified = self_verified
    db.session.flush()
    record_audit(
        "lab.results_verified",
        "lab_order_item",
        item.id,
        actor=actor,
        before={"status": before},
        after={
            "status": ResultStatus.VERIFIED,
            "self_verified": self_verified,
            **({"amendment_id": str(amendment.id)} if amendment else {}),
        },
    )
    if self_verified:
        record_audit(
            "lab.results_self_verified",
            "lab_order_item",
            item.id,
            actor=actor,
            after={"reason": "Separate verifier not required (lab setting)"},
        )
    for code, row in rows.items():
        row.snapshot = _release_snapshot(
            item,
            row,
            parameters.get(code),
            ctx,
            version,
            when,
            actor,
            self_verified,
            amendment=amendment,
        )
        row.status = ResultStatus.RELEASED
        row.released_at = when
    from app.trends.service import capture_lab_release

    capture_lab_release(item, rows, actor, amendment=amendment is not None)
    target_status = ItemStatus.AMENDED if amendment else ItemStatus.VERIFIED
    if item.status != target_status:
        _set_item_status(item, target_status, actor=actor, when=when)
    item.verified_by_id = actor.id
    item.self_verified = self_verified
    item.released_at = when
    db.session.flush()
    record_audit(
        "lab.amendment_verified" if amendment else "lab.results_released",
        "lab_result_amendment" if amendment else "lab_order_item",
        amendment.id if amendment else item.id,
        actor=actor,
        before={"status": AmendmentStatus.SUBMITTED if amendment else ResultStatus.VERIFIED},
        after={
            "status": AmendmentStatus.VERIFIED if amendment else ResultStatus.RELEASED,
            "item_id": str(item.id),
            "released_at": _iso(when),
            "version_number": rows[next(iter(rows))].version_number if rows else None,
            "results": {code: row.snapshot for code, row in rows.items()},
        },
    )
    record_stage_event(item, Stage.VERIFIED, occurred_at=when, actor=actor)
    record_stage_event(item, Stage.RELEASED, occurred_at=when, actor=actor)
    if item_flags(item, rows)["critical"]:
        from app.lab.alert_constants import CriticalAlertSource
        from app.lab.alert_lifecycle import open_critical_alert

        previous = (
            LabCriticalAlert.query.filter_by(item_id=item.id)
            .order_by(LabCriticalAlert.created_at.desc())
            .first()
        )
        return open_critical_alert(
            item,
            CriticalAlertSource.AMENDMENT if amendment else CriticalAlertSource.RELEASE,
            linked_alert=previous if amendment else None,
            amendment=amendment,
            actor=actor,
            when=when,
            commit=False,
        )
    if amendment is not None:
        _close_amended_critical_alerts(item, amendment, actor, when)
    return None


def _close_amended_critical_alerts(item, amendment, actor, when):
    from app.lab.delegation_models import LabCriticalAlertEscalation
    from app.notifications.service import resolve_notifications

    alerts = (
        LabCriticalAlert.query.filter_by(item_id=item.id, acknowledged_at=None)
        .order_by(LabCriticalAlert.created_at)
        .all()
    )
    for alert in alerts:
        alert.acknowledged_at = when
        alert.action_taken = CriticalAlertReason.AMENDED_NO_LONGER_CRITICAL
        alert.acknowledgment_note = CriticalAlertReason.AMENDED_NO_LONGER_CRITICAL
        alert.delivery_state = AlertDeliveryState.DELIVERED
        db.session.add(
            LabCriticalAlertEscalation(
                alert_id=alert.id,
                level=alert.current_level,
                recipient_user_id=None,
                recipient_rule=EscalationRecipientRule.SYSTEM,
                channels=[],
                notified_at=when,
                outcome=EscalationOutcome.CLOSED_AMENDED_NORMAL,
                error=None,
            )
        )
        resolve_notifications("lab_critical_alert", alert.id)
        record_audit(
            "lab.critical_alert_closed_amendment",
            "lab_critical_alert",
            alert.id,
            actor=actor,
            after={
                "reason": CriticalAlertReason.AMENDED_NO_LONGER_CRITICAL,
                "amendment_id": str(amendment.id),
            },
        )


def _notify_amended_alert_closed(item, amendment, actor):
    from app.lab.access import active_delegates_for_order
    from app.lab.delegation_models import LabCriticalAlertEscalation
    from app.notifications.service import notify

    order = item.order
    when = as_utc(amendment.verified_at)
    alerts = LabCriticalAlert.query.filter_by(
        item_id=item.id,
        acknowledged_at=when,
        action_taken=CriticalAlertReason.AMENDED_NO_LONGER_CRITICAL,
    ).all()
    for alert in alerts:
        recipients = set()
        if order.doctor is not None and order.doctor.user_id is not None:
            recipients.add(str(order.doctor.user_id))
        action = "sensitive" if item.is_sensitive else "view"
        recipients.update(str(user.id) for user in active_delegates_for_order(order, action))
        for row in LabCriticalAlertEscalation.query.filter_by(alert_id=alert.id).all():
            if row.recipient_user_id is not None:
                recipients.add(str(row.recipient_user_id))
        if not recipients:
            continue
        try:
            notify(
                "lab.critical_alert_closed",
                order,
                {
                    "entity_type": "lab_critical_alert",
                    "entity_id": str(alert.id),
                    "patient_id": str(order.patient_id),
                    "order_reference": str(order.id)[:8].upper(),
                    "recipient_user_ids": sorted(recipients),
                    "actor_name": actor.full_name if actor else "System",
                    "staff_external": False,
                    "severity": "INFO",
                    "dedupe_key": f"lab.critical_alert_closed:{alert.id}",
                },
            )
        except Exception as exc:  # noqa: BLE001 - notifications must not undo an amendment
            current_app.logger.error(
                "Critical alert closure notification failed action=notify_amended_alert_closed "
                "alert_id=%s error_type=%s",
                alert.id,
                type(exc).__name__,
            )
            db.session.rollback()


def verify_items(items, actor, require_unflagged=False):
    """Verify and release, all or nothing. ``require_unflagged`` for bulk verify."""
    from app.lab.service import get_settings

    if not items:
        raise unprocessable("Choose results to verify", {"item_ids": ["At least one"]})
    settings = get_settings()
    for order in {item.order for item in items}:
        _lock_order(order)
    checked = []
    for item in items:
        db.session.refresh(item)
        rows, self_verified = _check_verifiable(item, actor, settings)
        if require_unflagged and any(item_flags(item, rows).values()):
            raise conflict(
                "Bulk verify is only for results with no flags at all; open flagged ones "
                "one by one",
                {"code": "LAB_BULK_HAS_FLAGS", "item_id": str(item.id)},
            )
        checked.append((item, rows, self_verified))
    now = utcnow()
    for item, rows, self_verified in checked:
        _release(item, rows, actor, self_verified, now)
    orders = {item.order for item in items}
    for order in orders:
        refresh_order_status(order)
    from app.lab import reports

    for order in orders:
        reports.generate_for_order(order, actor)
    db.session.commit()
    _notify_released(items)
    return items


def verify_amendment(amendment, actor):
    """Verify and release an amendment; the actor must not have entered it."""
    from app.lab import reports
    from app.lab.service import get_settings

    _lock_order(amendment.item.order)
    db.session.refresh(amendment)
    settings = get_settings()
    rows, self_verified = _check_verifiable(amendment.item, actor, settings, amendment=amendment)
    now = utcnow()
    try:
        _release(amendment.item, rows, actor, self_verified, now, amendment=amendment)
        amendment.status = AmendmentStatus.VERIFIED
        amendment.verified_by_id = actor.id
        amendment.verified_at = now
        refresh_order_status(amendment.item.order)
        report = reports.generate_for_order(amendment.item.order, actor, amendment=amendment)
        db.session.commit()
    except ApiError:
        db.session.rollback()
        raise
    except Exception as exc:  # noqa: BLE001 - fail safe on the critical-alert safety path
        db.session.rollback()
        current_app.logger.error(
            "Critical alert update failed action=verify_amendment amendment_id=%s error_type=%s",
            amendment.id,
            type(exc).__name__,
        )
        raise ApiError(
            503,
            "LAB_CRITICAL_UPDATE_FAILED",
            "The critical alert could not be updated. Nothing was changed; retry the amendment.",
            {"retryable": True},
        ) from exc
    try:
        reports.notify_amended(amendment.item.order, report)
    except Exception as exc:  # noqa: BLE001 - a notification must not undo a release
        current_app.logger.error(
            "Critical alert report notification failed action=notify_amended "
            "amendment_id=%s error_type=%s",
            amendment.id,
            type(exc).__name__,
        )
        db.session.rollback()
    _notify_amended_alert_closed(amendment.item, amendment, actor)
    return amendment


def return_item(item, data, actor):
    reason = _reason(data, "reason")
    _lock_order(item.order)
    db.session.refresh(item)
    if item.status != ItemStatus.RESULTS_ENTERED:
        raise conflict(
            "Only submitted results can be returned",
            {"code": "INVALID_LAB_TRANSITION", "from": item.status, "to": ItemStatus.IN_PROCESSING},
        )
    now = utcnow()
    _set_item_status(item, ItemStatus.IN_PROCESSING, actor=actor, when=now, stamp=False)
    item.return_count = (item.return_count or 0) + 1
    item.return_reason = reason
    item.returned_at = now
    item.returned_by_id = actor.id
    refresh_order_status(item.order)
    record_audit(
        "lab.results_returned",
        "lab_order_item",
        item.id,
        actor=actor,
        after={"reason": reason, "returned_count": item.return_count},
    )
    db.session.commit()
    rows = _results(item)
    recipients = {str(user_id) for user_id in _performers(item, rows) if user_id != actor.id}
    if recipients:
        specimen = _specimen(item)
        _safe_notify(
            "lab.results_returned",
            item.order,
            {
                "entity_type": "lab_order_item",
                "entity_id": str(item.id),
                "patient_id": str(item.order.patient_id),
                "order_reference": str(item.order_id)[:8].upper(),
                "accession_id": specimen.accession_id if specimen else "",
                "reason": reason,
                "actor_name": actor.full_name,
                "recipient_user_ids": sorted(recipients),
                "severity": "WARNING",
                "dedupe_key": f"lab.results_returned:{item.id}:{item.return_count}",
            },
        )
    return item


# --- critical values (LAB-13) -------------------------------------------------------------


def record_communication(item, data, actor, amendment=None):
    from datetime import datetime

    name = _reason(data, "notified_name", 2)
    role = _reason(data, "notified_role", 2)
    method = data.get("method")
    if method not in CommunicationMethod.ALL:
        raise unprocessable("Choose how they were told", {"method": list(CommunicationMethod.ALL)})
    read_back = data.get("read_back_confirmed")
    if not isinstance(read_back, bool):
        raise unprocessable(
            "Say whether read-back was confirmed", {"read_back_confirmed": ["true or false"]}
        )
    when = utcnow()
    if data.get("notified_at"):
        try:
            when = as_utc(datetime.fromisoformat(str(data["notified_at"]).replace("Z", "+00:00")))
        except ValueError as exc:
            raise unprocessable("Invalid time", {"notified_at": ["ISO date and time"]}) from exc
        if when > utcnow() + timedelta(minutes=1):
            raise unprocessable("Invalid time", {"notified_at": ["Not in the future"]})
    _lock_order(item.order)
    if amendment is not None:
        db.session.refresh(amendment)
        if amendment.status not in (AmendmentStatus.DRAFT, AmendmentStatus.SUBMITTED):
            raise conflict(
                "This amendment is not open for a communication record",
                {"code": "LAB_AMENDMENT_LOCKED", "status": amendment.status},
            )
        if item.status not in (ItemStatus.VERIFIED, ItemStatus.AMENDED):
            raise conflict("There is no result to communicate yet", {"code": "LAB_NO_RESULTS"})
        rows = _results(item, amendment.to_version)
    else:
        if item.status not in (
            ItemStatus.IN_PROCESSING,
            ItemStatus.RESULTS_ENTERED,
            ItemStatus.VERIFIED,
        ):
            raise conflict("There is no result to communicate yet", {"code": "LAB_NO_RESULTS"})
        rows = None
    if not item_flags(item, rows)["critical"]:
        raise conflict("This test has no critical result", {"code": "LAB_NOT_CRITICAL"})
    record = LabCriticalCommunication(
        item_id=item.id,
        amendment_id=amendment.id if amendment else None,
        notified_name=name[:160],
        notified_role=role[:80],
        notified_at=when,
        method=method,
        read_back_confirmed=read_back,
        recorded_by_id=actor.id,
        note=_text(data.get("note")),
    )
    db.session.add(record)
    db.session.flush()
    record_audit(
        "lab.critical_communication",
        "lab_order_item",
        item.id,
        actor=actor,
        after={
            **serialize_communication(record),
            **({"amendment_id": str(amendment.id)} if amendment else {}),
        },
    )
    db.session.commit()
    return record


def serialize_communication(record):
    return {
        "id": str(record.id),
        "notified_name": record.notified_name,
        "notified_role": record.notified_role,
        "notified_at": _iso(record.notified_at),
        "method": record.method,
        "read_back_confirmed": record.read_back_confirmed,
        "recorded_by": _user_name(record.recorded_by_id),
        "note": record.note,
        "amendment_id": str(record.amendment_id) if record.amendment_id else None,
        "created_at": _iso(record.created_at),
    }


def get_alert_for(alert_id, user):
    alert = db.session.get(LabCriticalAlert, _uuid(alert_id))
    if alert is None:
        raise not_found("Critical alert not found")
    if user.role == Role.DOCTOR and not _can_access_alert(alert, user):
        raise not_found("Critical alert not found")
    if user.role not in (Role.DOCTOR, Role.ADMIN):
        raise forbidden()
    return alert


def acknowledge_alert(alert, data, actor):
    from app.common.locking import lock_row
    from app.lab.access import (
        audit_sensitive_delegated_view,
        can_act_for_order,
        delegation_acting_for,
    )
    from app.lab.delegation_models import LabCriticalAlertEscalation
    from app.lab.escalation import get_chain_settings
    from app.lab.order_models import LabOrder

    lock_row(LabCriticalAlert, alert.id)
    db.session.refresh(alert)
    if alert.acknowledged_at is not None:
        raise conflict("Already acknowledged", {"code": "LAB_ALREADY_ACKNOWLEDGED"})
    order = db.session.get(LabOrder, alert.order_id)
    item = db.session.get(LabOrderItem, alert.item_id)
    if item is not None and item.is_sensitive:
        if order is None or not can_act_for_order(actor, order, "acknowledge"):
            raise forbidden(
                "Only the ordering doctor or a covering doctor with sensitive-results "
                "scope can acknowledge this critical alert"
            )
    settings = get_chain_settings()
    action_taken = _text(data.get("action_taken"), 2000)
    note = _text(data.get("note"), 2000)
    if actor.role == Role.ADMIN:
        note = _reason(data, "note")
    if settings.get("require_action_note") and not action_taken:
        raise unprocessable(
            "Record the action taken for this critical result",
            {"action_taken": ["Required by escalation settings"]},
        )
    now = utcnow()
    on_behalf = actor.role == Role.ADMIN or actor.id != alert.doctor_user_id
    delegation = (
        delegation_acting_for(
            actor, order, "sensitive" if item is not None and item.is_sensitive else "view"
        )
        if actor.role == Role.DOCTOR and order is not None
        else None
    )
    on_behalf_basis = None
    if on_behalf:
        if actor.role == Role.ADMIN:
            on_behalf_basis = "admin_closure"
        elif delegation is not None:
            on_behalf_basis = "delegation"
        else:
            on_behalf_basis = "chain_recipient"
    if item is not None and item.is_sensitive and actor.role == Role.DOCTOR and order is not None:
        audit_sensitive_delegated_view(
            actor,
            order,
            entity_type="lab_critical_alert",
            entity_id=alert.id,
            commit=False,
        )
    alert.acknowledged_at = now
    alert.acknowledged_by_id = actor.id
    alert.acknowledged_on_behalf = on_behalf
    alert.acknowledged_on_behalf_of = alert.doctor_user_id if on_behalf else None
    alert.acknowledgment_note = note
    alert.action_taken = action_taken or note
    alert.delivery_state = (
        AlertDeliveryState.DELIVERED
        if alert.delivery_state != AlertDeliveryState.NOT_REACHED
        else AlertDeliveryState.NOT_REACHED
    )
    db.session.add(
        LabCriticalAlertEscalation(
            alert_id=alert.id,
            level=alert.current_level or 1,
            recipient_user_id=actor.id,
            recipient_rule=EscalationRecipientRule.ACKNOWLEDGED,
            channels=["in_app"],
            notified_at=now,
            outcome=EscalationOutcome.ACKNOWLEDGED,
            error=None,
        )
    )
    from app.notifications.service import resolve_notifications

    resolve_notifications("lab_critical_alert", alert.id)
    record_audit(
        "lab.critical_acknowledged_on_behalf" if on_behalf else "lab.critical_acknowledged",
        "lab_critical_alert",
        alert.id,
        actor=actor,
        after={
            "acknowledged_at": _iso(alert.acknowledged_at),
            "on_behalf_of": str(alert.doctor_user_id)
            if on_behalf and alert.doctor_user_id
            else None,
            "on_behalf_of_name": _user_name(alert.doctor_user_id) if on_behalf else None,
            "delegation_id": str(delegation.id) if delegation else None,
            "on_behalf_basis": on_behalf_basis,
            "admin_closure": actor.role == Role.ADMIN,
            "current_level": alert.current_level,
            "action_taken": alert.action_taken,
            "note": note,
            "acknowledged_on_behalf": alert.acknowledged_on_behalf,
        },
    )
    if item is not None:
        record_stage_event(
            item,
            Stage.CRITICAL_ACKNOWLEDGED,
            occurred_at=now,
            actor=actor,
            alert_id=alert.id,
        )
    db.session.commit()
    return alert


def run_critical_escalations(now=None):
    from app.lab.escalation import run_critical_escalations as run_chain

    return run_chain(now=now)


def _released_items_for_review(order):
    return [
        item
        for item in order.items
        if item.status in (ItemStatus.VERIFIED, ItemStatus.AMENDED) and item.released_at is not None
    ]


def _order_visible_for_review(order, user, now=None, *, delegations=None):
    from app.lab.access import can_act_for_order

    if not can_act_for_order(user, order, "view", now=now, delegations=delegations):
        return False, False
    sensitive_ok = can_act_for_order(user, order, "sensitive", now=now, delegations=delegations)
    return True, sensitive_ok


def _in_id_chunks(values, size=500):
    for index in range(0, len(values), size):
        yield values[index : index + size]


def _alerts_by_item(item_ids):
    alerts = {}
    for chunk in _in_id_chunks(item_ids):
        rows = (
            db.session.query(LabCriticalAlert.item_id, LabCriticalAlert.acknowledged_at)
            .filter(LabCriticalAlert.item_id.in_(chunk))
            .all()
        )
        for item_id, acknowledged_at in rows:
            alerts.setdefault(item_id, []).append(acknowledged_at)
    return alerts


def _released_snapshots_by_item(items):
    """Batch equivalent of released_results(item), keyed by item id."""
    if not items:
        return {}
    latest = {}
    for chunk in _in_id_chunks([item.id for item in items]):
        rows = (
            db.session.query(
                LabResult.item_id,
                LabResult.parameter_code,
                LabResult.version_number,
                LabResult.snapshot,
            )
            .filter(LabResult.item_id.in_(chunk), LabResult.status == ResultStatus.RELEASED)
            .order_by(LabResult.version_number)
            .all()
        )
        for item_id, code, version_number, snapshot in rows:
            item_latest = latest.setdefault(item_id, {})
            current = item_latest.get(code)
            if current is None or (version_number or 1) >= (current[0] or 1):
                item_latest[code] = (version_number, snapshot)
    snapshots = {}
    for item in items:
        if item.status not in (ItemStatus.VERIFIED, ItemStatus.AMENDED):
            snapshots[item.id] = []
            continue
        shown = [
            snapshot
            for _, snapshot in latest.get(item.id, {}).values()
            if snapshot and snapshot["parameter"].get("visibility", "printed") == "printed"
        ]
        snapshots[item.id] = sorted(
            shown,
            key=lambda value: (
                value["parameter"].get("display_order", 0),
                value["parameter"]["code"],
            ),
        )
    return snapshots


def _unreviewed_row(
    order,
    user,
    now,
    threshold,
    *,
    delegations=None,
    alerts_by_item=None,
    snapshots_by_item=None,
    ordering_doctor_name=None,
):

    released_items = _released_items_for_review(order)
    if not released_items:
        return None
    visible, sensitive_ok = _order_visible_for_review(order, user, now=now, delegations=delegations)
    if not visible:
        return None
    if not sensitive_ok and all(item.is_sensitive for item in released_items):
        return None
    if alerts_by_item is not None:
        alert_rows = [
            acknowledged
            for item in released_items
            for acknowledged in alerts_by_item.get(item.id, [])
        ]
        every_item_alerted = all(bool(alerts_by_item.get(item.id)) for item in released_items)
    else:
        rows = LabCriticalAlert.query.filter(
            LabCriticalAlert.item_id.in_([item.id for item in released_items])
        ).all()
        alert_rows = [alert.acknowledged_at for alert in rows]
        every_item_alerted = all(
            any(alert.item_id == item.id for alert in rows) for item in released_items
        )
    latest_released = max(as_utc(item.released_at) for item in released_items)
    reviewed = order.reviewed_at is not None and as_utc(order.reviewed_at) >= latest_released
    if reviewed:
        return None
    if alert_rows and all(acknowledged is not None for acknowledged in alert_rows):
        if every_item_alerted:
            return None
    ordering_user_id = order.doctor.user_id if order.doctor is not None else None
    doctor_name = (
        ordering_doctor_name if ordering_doctor_name is not None else _user_name(ordering_user_id)
    )
    covering_for = ordering_user_id and ordering_user_id != user.id and doctor_name or None
    visible_items = [item for item in released_items if sensitive_ok or not item.is_sensitive]
    if snapshots_by_item is not None:
        snapshots = [
            snapshot for item in visible_items for snapshot in snapshots_by_item.get(item.id, [])
        ]
    else:
        snapshots = [snapshot for item in visible_items for snapshot in released_results(item)]
    age_minutes = max(int((now - latest_released).total_seconds() // 60), 0)
    patient = order.patient
    return {
        "order_id": str(order.id),
        "order_reference": str(order.id)[:8].upper(),
        "visit_id": str(order.visit_id),
        "patient_id": str(order.patient_id),
        "patient_name": f"{patient.first_name} {patient.last_name}".strip(),
        "patient_number": patient.patient_number,
        "ordering_doctor": doctor_name,
        "ordering_doctor_id": str(ordering_user_id) if ordering_user_id else None,
        "covering_for": covering_for,
        "is_covering": covering_for is not None,
        "tests": [
            RESTRICTED_NAME if item.is_sensitive and not sensitive_ok else item.name
            for item in released_items
        ],
        "flags": _flag_summary(snapshots),
        "released_at": _iso(latest_released),
        "age_minutes": age_minutes,
        "age_hours": round(age_minutes / 60, 1),
        "sensitive_locked": any(item.is_sensitive for item in released_items) and not sensitive_ok,
        "overdue": threshold is not None and age_minutes >= int(threshold),
        "overdue_threshold_minutes": threshold,
        "reviewed_at": _iso(order.reviewed_at),
    }


def unreviewed_results(user, now=None):
    from types import SimpleNamespace

    from app.auth.models import User
    from app.lab.access import (
        active_delegation_index,
        audit_sensitive_delegated_view,
        can_act_for_order,
    )
    from app.lab.escalation import get_chain_settings
    from app.patients.models import PatientProfile
    from app.scheduling.models import DoctorProfile

    if user is None or user.role != Role.DOCTOR:
        raise forbidden()
    now = as_utc(now or utcnow())
    threshold = get_chain_settings().get("unreviewed_overdue_minutes")
    order_rows = (
        db.session.query(
            LabOrder.id,
            LabOrder.visit_id,
            LabOrder.patient_id,
            LabOrder.ordering_doctor_id,
            LabOrder.reviewed_at,
            PatientProfile.first_name,
            PatientProfile.last_name,
            PatientProfile.patient_number,
            DoctorProfile.user_id,
            User.first_name,
            User.last_name,
        )
        .outerjoin(PatientProfile, PatientProfile.id == LabOrder.patient_id)
        .outerjoin(DoctorProfile, DoctorProfile.id == LabOrder.ordering_doctor_id)
        .outerjoin(User, User.id == DoctorProfile.user_id)
        .order_by(LabOrder.created_at.desc())
        .limit(1000)
        .all()
    )
    order_ids = [row[0] for row in order_rows]
    item_rows = []
    for chunk in _in_id_chunks(order_ids):
        item_rows.extend(
            db.session.query(
                LabOrderItem.id,
                LabOrderItem.order_id,
                LabOrderItem.status,
                LabOrderItem.released_at,
                LabOrderItem.is_sensitive,
                LabOrderItem.name,
                LabOrderItem.specimen_id,
                LabOrderItem.created_at,
            )
            .filter(
                LabOrderItem.order_id.in_(chunk),
                LabOrderItem.status.in_([ItemStatus.VERIFIED, ItemStatus.AMENDED]),
                LabOrderItem.released_at.isnot(None),
            )
            .all()
        )
    items_by_order = {}
    for row in sorted(item_rows, key=lambda value: value[7] or now):
        items_by_order.setdefault(row[1], []).append(
            SimpleNamespace(
                id=row[0],
                order_id=row[1],
                status=row[2],
                released_at=row[3],
                is_sensitive=row[4],
                name=row[5],
                specimen_id=row[6],
            )
        )
    released_items = [item for items in items_by_order.values() for item in items]
    alerts_by_item = _alerts_by_item([item.id for item in released_items])
    snapshots_by_item = _released_snapshots_by_item(released_items)
    delegations = active_delegation_index(user.id, now=now)
    rows = []
    audited = False
    for row in order_rows:
        order_id = row[0]
        doctor_user_id = row[8]
        doctor_name = " ".join(part for part in (row[9], row[10]) if part) or None
        items = items_by_order.get(order_id, [])
        order = SimpleNamespace(
            id=order_id,
            visit_id=row[1],
            patient_id=row[2],
            reviewed_at=row[4],
            patient=SimpleNamespace(
                first_name=row[5] or "",
                last_name=row[6] or "",
                patient_number=row[7],
            ),
            doctor=SimpleNamespace(user_id=doctor_user_id),
            items=items,
        )
        result = _unreviewed_row(
            order,
            user,
            now,
            threshold,
            delegations=delegations,
            alerts_by_item=alerts_by_item,
            snapshots_by_item=snapshots_by_item,
            ordering_doctor_name=doctor_name,
        )
        if result is not None:
            rows.append(result)
            if can_act_for_order(
                user, order, "sensitive", now=now, delegations=delegations
            ) and any(
                item.is_sensitive and item.status in (ItemStatus.VERIFIED, ItemStatus.AMENDED)
                for item in items
            ):
                if audit_sensitive_delegated_view(user, order, delegations=delegations) is not None:
                    audited = True
    if audited:
        db.session.commit()
    rows.sort(key=lambda row: (row["age_minutes"] * -1, row["order_reference"]))
    return {"items": rows, "overdue_threshold_minutes": threshold}


def overdue_unreviewed_results(user, now=None):
    from app.lab.escalation import get_chain_settings

    if user is None or user.role not in (Role.ADMIN, Role.LAB_MANAGER):
        raise forbidden()
    now = as_utc(now or utcnow())
    threshold = get_chain_settings().get("unreviewed_overdue_minutes")
    if threshold is None:
        return {"items": [], "overdue_threshold_minutes": None}
    orders = LabOrder.query.order_by(LabOrder.created_at.desc()).limit(1000).all()
    rows = []
    for order in orders:
        released_items = [
            item
            for item in order.items
            if item.status in (ItemStatus.VERIFIED, ItemStatus.AMENDED)
            and item.released_at is not None
        ]
        if not released_items:
            continue
        latest_released = max(as_utc(item.released_at) for item in released_items)
        if order.reviewed_at is not None and as_utc(order.reviewed_at) >= latest_released:
            continue
        age_minutes = max(int((now - latest_released).total_seconds() // 60), 0)
        if age_minutes < int(threshold):
            continue
        patient = order.patient
        ordering_user_id = order.doctor.user_id if order.doctor is not None else None
        show = can_see_sensitive(order, user)
        rows.append(
            {
                "order_id": str(order.id),
                "order_reference": str(order.id)[:8].upper(),
                "patient_id": str(order.patient_id),
                "patient_name": f"{patient.first_name} {patient.last_name}".strip(),
                "patient_number": patient.patient_number,
                "ordering_doctor": _user_name(ordering_user_id),
                "ordering_doctor_id": str(ordering_user_id) if ordering_user_id else None,
                "tests": [
                    RESTRICTED_NAME if item.is_sensitive and not show else item.name
                    for item in released_items
                ],
                "released_at": _iso(latest_released),
                "age_minutes": age_minutes,
                "age_hours": round(age_minutes / 60, 1),
                "overdue_threshold_minutes": threshold,
            }
        )
    rows.sort(key=lambda row: -row["age_minutes"])
    return {"items": rows, "overdue_threshold_minutes": threshold}


def review_order(order_id, data, actor):
    from app.common.locking import lock_row
    from app.lab.access import can_act_for_order, delegation_acting_for
    from app.lab.order_models import LabOrder

    if actor is None or actor.role != Role.DOCTOR:
        raise forbidden()
    order = get_order_for(order_id, actor, "view")
    lock_row(LabOrder, order.id)
    db.session.refresh(order)
    note = _text(data.get("note"), 1000)
    if not can_act_for_order(actor, order, "review"):
        raise forbidden(
            "Only the ordering doctor or a covering doctor with sensitive-results "
            "scope can review this result"
        )
    if note and not can_act_for_order(actor, order, "add_note"):
        raise forbidden(
            "Only the ordering doctor or a covering doctor with sensitive-results "
            "scope can add a review note"
        )
    now = utcnow()
    delegation = delegation_acting_for(actor, order, "review")
    order.reviewed_at = now
    order.reviewed_by_id = actor.id
    order.reviewed_on_behalf_of_id = delegation.delegator_id if delegation else None
    order.review_note = note
    record_audit(
        "lab.result_reviewed",
        "lab_order",
        order.id,
        actor=actor,
        after={
            "reviewed_at": _iso(now),
            "review_note": note,
            "on_behalf_of": str(delegation.delegator_id) if delegation else None,
            "delegation_id": str(delegation.id) if delegation else None,
        },
    )
    for item in order.items:
        if item.status in (ItemStatus.VERIFIED, ItemStatus.AMENDED) and item.released_at:
            record_stage_event(item, Stage.REVIEWED, occurred_at=now, actor=actor)
    db.session.commit()
    return order


FLAG_GROUPS = (
    ("critical", {"critical_low", "critical_high"}),
    ("abnormal", {"high", "low", "abnormal"}),
    ("normal", {"normal"}),
)


def _flag_summary(snapshots):
    """Counts per flag group, critical first; unclassified results are not counted."""
    summary = {}
    for group, flags in FLAG_GROUPS:
        count = sum(1 for snapshot in snapshots if snapshot.get("flag") in flags)
        if count:
            summary[group] = count
    return summary


def recent_released(user, limit=8):
    """Released results visible to a doctor: own and actively covered orders."""
    from app.lab.access import can_act_for_order

    if user.role != Role.DOCTOR:
        return []
    rows_all = (
        LabOrderItem.query.join(LabOrder, LabOrderItem.order_id == LabOrder.id)
        .filter(
            LabOrderItem.status.in_([ItemStatus.VERIFIED, ItemStatus.AMENDED]),
            LabOrderItem.released_at.isnot(None),
        )
        .order_by(LabOrderItem.released_at.desc())
        .limit(500)
        .all()
    )
    by_order = {}
    for item in rows_all:
        order = item.order
        if not can_act_for_order(user, order, "view"):
            continue
        if item.order_id not in by_order and len(by_order) >= limit:
            continue
        by_order.setdefault(item.order_id, []).append(item)
    alerts = {
        alert.item_id: alert
        for alert in LabCriticalAlert.query.filter(
            LabCriticalAlert.item_id.in_(
                [i.id for items in by_order.values() for i in items] or [None]
            ),
            LabCriticalAlert.acknowledged_at.is_(None),
        ).order_by(LabCriticalAlert.created_at)
    }
    rows = []
    for order_items in by_order.values():
        order = order_items[0].order
        patient = order.patient
        show = can_see_sensitive(order, user)
        visible_items = [item for item in order_items if show or not item.is_sensitive]
        if any(item.is_sensitive for item in visible_items):
            from app.lab.access import audit_sensitive_delegated_view

            audit_sensitive_delegated_view(user, order, commit=True)
        snapshots = [snapshot for item in visible_items for snapshot in released_results(item)]
        ordering_user_id = order.doctor.user_id if order.doctor is not None else None
        covering_for = None
        if ordering_user_id and ordering_user_id != user.id:
            covering_for = _user_name(ordering_user_id)
        rows.append(
            {
                "order_id": str(order.id),
                "order_reference": str(order.id)[:8].upper(),
                "visit_id": str(order.visit_id),
                "patient_id": str(order.patient_id),
                "patient_name": f"{patient.first_name} {patient.last_name}".strip(),
                "patient_number": patient.patient_number,
                "tests": [
                    RESTRICTED_NAME if item.is_sensitive and not show else item.name
                    for item in order_items
                ],
                "flags": _flag_summary(snapshots),
                "released_at": _iso(max(as_utc(item.released_at) for item in order_items)),
                "unacknowledged_critical": any(
                    item.id in alerts and alerts[item.id].acknowledged_at is None
                    for item in visible_items
                ),
                "covering_for": covering_for,
                "is_covering": covering_for is not None,
            }
        )
    return rows


def _escalation_history(alert):
    from app.lab.delegation_models import LabCriticalAlertEscalation

    rows = (
        LabCriticalAlertEscalation.query.filter_by(alert_id=alert.id)
        .order_by(LabCriticalAlertEscalation.created_at, LabCriticalAlertEscalation.id)
        .all()
    )
    return [
        {
            "id": str(row.id),
            "level": row.level,
            "recipient_user_id": str(row.recipient_user_id) if row.recipient_user_id else None,
            "recipient_name": _user_name(row.recipient_user_id),
            "recipient_rule": row.recipient_rule,
            "channels": row.channels or [],
            "notified_at": _iso(row.notified_at),
            "outcome": row.outcome,
            "error": row.error,
        }
        for row in rows
    ]


def _can_access_alert(alert, user, now=None):
    from app.lab.access import can_act_for_order
    from app.lab.delegation_models import LabCriticalAlertEscalation

    if user is None:
        return False
    if user.role == Role.ADMIN or user.role in (
        Role.LAB_TECHNICIAN,
        Role.SENIOR_LAB_TECHNOLOGIST,
        Role.LAB_MANAGER,
    ):
        return True
    if user.role != Role.DOCTOR:
        return False
    order = db.session.get(LabOrder, alert.order_id)
    item = db.session.get(LabOrderItem, alert.item_id)
    if order is None:
        return False
    action = "sensitive" if item is not None and item.is_sensitive else "view"
    if can_act_for_order(user, order, action, now=now):
        return True
    # Configured chain recipients (department head/user rule) can act on alerts
    # they were notified about at the current level, without inheriting delegation.
    rows = LabCriticalAlertEscalation.query.filter_by(
        alert_id=alert.id, level=alert.current_level, recipient_user_id=user.id
    ).all()
    return any(row.recipient_rule not in ("ordering_doctor", "covering_doctor") for row in rows)


def serialize_alert(alert, user, *, mask_sensitive=False):
    item = db.session.get(LabOrderItem, alert.item_id)
    order = item.order
    patient = order.patient
    from app.lab.access import delegation_acting_for

    show = False if mask_sensitive and item.is_sensitive else can_see_sensitive(order, user)
    now = utcnow()
    delegator_name = None
    if alert.acknowledged_on_behalf_of:
        delegator_name = _user_name(alert.acknowledged_on_behalf_of)
    action = "sensitive" if item is not None and item.is_sensitive else "view"
    delegation = (
        delegation_acting_for(user, order, action, now=now)
        if user is not None and user.role == Role.DOCTOR
        else None
    )
    covering_for = _user_name(delegation.delegator_id) if delegation else None
    return {
        "id": str(alert.id),
        "item_id": str(item.id),
        "order_id": str(order.id),
        "visit_id": str(order.visit_id),
        "order_reference": str(order.id)[:8].upper(),
        "test_name": RESTRICTED_NAME if item.is_sensitive and not show else item.name,
        "is_sensitive": bool(item.is_sensitive),
        "patient_name": f"{patient.first_name} {patient.last_name}".strip(),
        "patient_number": patient.patient_number,
        "ordering_doctor": _user_name(alert.doctor_user_id),
        "ordering_doctor_id": str(alert.doctor_user_id) if alert.doctor_user_id else None,
        "covering_for": covering_for,
        "is_covering": covering_for is not None,
        "released_at": _iso(alert.released_at),
        "age_minutes": int((now - as_utc(alert.released_at)).total_seconds() // 60),
        "current_level": alert.current_level or 1,
        "current_recipient_id": str(alert.current_recipient_id)
        if alert.current_recipient_id
        else None,
        "current_recipient": _user_name(alert.current_recipient_id),
        "delivery_state": alert.delivery_state or "pending",
        "last_notified_at": _iso(alert.last_notified_at),
        "escalated_at": _iso(alert.escalated_at),
        "escalated_to": [str(value) for value in (alert.escalated_to or [])],
        "acknowledged_at": _iso(alert.acknowledged_at),
        "acknowledged_by": _user_name(alert.acknowledged_by_id),
        "acknowledged_by_id": str(alert.acknowledged_by_id) if alert.acknowledged_by_id else None,
        "acknowledged_on_behalf": alert.acknowledged_on_behalf,
        "acknowledged_on_behalf_of": str(alert.acknowledged_on_behalf_of)
        if alert.acknowledged_on_behalf_of
        else None,
        "acknowledged_on_behalf_of_name": delegator_name,
        "action_taken": alert.action_taken,
        "acknowledgment_note": alert.acknowledgment_note,
        "previous_alert_id": str(alert.previous_alert_id) if alert.previous_alert_id else None,
        "escalation_history": _escalation_history(alert),
    }


def list_alerts(user, include_acknowledged=False, filter_name=None, delivery_state=None):

    query = LabCriticalAlert.query
    now = utcnow()
    if filter_name == "admin_closures":
        query = query.filter(LabCriticalAlert.acknowledged_at.isnot(None))
    elif not include_acknowledged:
        query = query.filter(LabCriticalAlert.acknowledged_at.is_(None))
    if filter_name == "not_reached" or delivery_state == "not_reached":
        query = query.filter(LabCriticalAlert.delivery_state == "not_reached")
    if delivery_state and delivery_state != "not_reached":
        query = query.filter(LabCriticalAlert.delivery_state == delivery_state)
    alerts = query.order_by(LabCriticalAlert.released_at).limit(500).all()
    alerts = [alert for alert in alerts if _can_access_alert(alert, user, now=now)]
    if filter_name == "admin_closures":
        from app.auth.models import User

        closures = []
        for alert in alerts:
            if not alert.acknowledged_by_id:
                continue
            actor = db.session.get(User, alert.acknowledged_by_id)
            if actor is not None and actor.role == Role.ADMIN:
                closures.append(alert)
        alerts = closures
    audited = False
    if user is not None and user.role == Role.DOCTOR:
        from app.lab.access import audit_sensitive_delegated_view

        for alert in alerts:
            item = db.session.get(LabOrderItem, alert.item_id)
            order = db.session.get(LabOrder, alert.order_id)
            if item is not None and item.is_sensitive and order is not None:
                if (
                    audit_sensitive_delegated_view(
                        user, order, entity_type="lab_critical_alert", entity_id=alert.id
                    )
                    is not None
                ):
                    audited = True
        if audited:
            db.session.commit()
    alerts.sort(
        key=lambda alert: (
            0 if alert.delivery_state == "not_reached" else 1,
            as_utc(alert.released_at),
        )
    )
    return [serialize_alert(alert, user) for alert in alerts]


# --- notifications (central service; never values, never test names) -------------------


def _notify_released(items):
    from app.lab.access import active_delegates_for_order

    by_order = {}
    for item in items:
        by_order.setdefault(item.order_id, []).append(item)
    for order_items in by_order.values():
        order = order_items[0].order
        if order.doctor is None or order.doctor.user_id is None:
            continue
        recipients = [str(order.doctor.user_id)]
        action = "sensitive" if any(item.is_sensitive for item in order_items) else "view"
        recipients.extend(str(user.id) for user in active_delegates_for_order(order, action))
        key = ",".join(sorted(str(item.id) for item in order_items))
        _safe_notify(
            "lab.results_released",
            order,
            {
                "entity_type": "lab_order",
                "entity_id": str(order.id),
                "patient_id": str(order.patient_id),
                "order_reference": str(order.id)[:8].upper(),
                "recipient_user_ids": sorted(set(recipients)),
                "staff_external": True,
                "dedupe_key": "lab.results_released:"
                + hashlib.sha256(key.encode()).hexdigest()[:32],
            },
        )


# --- attachments (MinIO) ------------------------------------------------------------------


def add_attachment(item, file_storage, result_code, actor):
    from app.integrations.object_storage import get_object_storage

    _require_entry_open(item)
    if file_storage is None:
        raise unprocessable("Choose a file", {"file": ["Required"]})
    name = os.path.basename(file_storage.filename or "")
    extension = os.path.splitext(name)[1].lower()
    declared = (file_storage.mimetype or "").lower()
    allowed = ATTACHMENT_TYPES.get(extension)
    if allowed is None:
        raise unprocessable(
            "Only PDF, JPG and PNG files are accepted", {"file": ["Unsupported file type"]}
        )
    if declared != allowed[0]:
        raise unprocessable(
            "The file type does not match its extension", {"file": [f"Expected {allowed[0]}"]}
        )
    data = file_storage.read(MAX_ATTACHMENT_BYTES + 1)
    if not data:
        raise unprocessable("The file is empty", {"file": ["Empty file"]})
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise unprocessable("The file is larger than 10 MB", {"file": ["At most 10 MB"]})
    if not any(data.startswith(magic) for magic in allowed[1]):
        raise unprocessable(
            "The file content does not match its type", {"file": ["Content check failed"]}
        )
    result = None
    if result_code:
        result = LabResult.query.filter_by(item_id=item.id, parameter_code=result_code).first()
        if result is None:
            raise unprocessable("Unknown result", {"result_code": ["Save a value first"]})
    suffix = ".jpg" if extension == ".jpeg" else extension
    key = f"lab/{item.order_id}/{item.id}/{uuid4().hex}{suffix}"
    get_object_storage().put(key, data, allowed[0])
    attachment = LabResultAttachment(
        item_id=item.id,
        result_id=result.id if result else None,
        storage_key=key,
        file_name=name[:255] or f"attachment{extension}",
        content_type=allowed[0],
        byte_size=len(data),
        checksum_sha256=hashlib.sha256(data).hexdigest(),
        uploaded_by_id=actor.id,
    )
    db.session.add(attachment)
    db.session.flush()
    record_audit(
        "lab.result_attachment_added",
        "lab_order_item",
        item.id,
        actor=actor,
        after={
            "attachment_id": str(attachment.id),
            "file_name": attachment.file_name,
            "content_type": attachment.content_type,
            "bytes": attachment.byte_size,
            "result": result_code,
        },
    )
    db.session.commit()
    return attachment


def serialize_attachment(attachment):
    return {
        "id": str(attachment.id),
        "item_id": str(attachment.item_id),
        "result_id": str(attachment.result_id) if attachment.result_id else None,
        "file_name": attachment.file_name,
        "content_type": attachment.content_type,
        "byte_size": attachment.byte_size,
        "uploaded_by": _user_name(attachment.uploaded_by_id),
        "created_at": _iso(attachment.created_at),
    }


def attachment_for(attachment_id, user):
    """The attachment and its bytes, if this user may read them."""
    from app.integrations.object_storage import get_object_storage

    attachment = db.session.get(LabResultAttachment, _uuid(attachment_id))
    if attachment is None:
        raise not_found("Attachment not found")
    item = get_item_for(attachment.item_id, user)
    _require_sensitive_access(item, user)
    if user.role not in P.RESULT_VIEW_UNRELEASED and item.status != ItemStatus.VERIFIED:
        raise not_found("Attachment not found")
    if user.role == Role.ADMIN and item.status != ItemStatus.VERIFIED:
        record_audit(
            "lab.results_audit_view",
            "lab_order_item",
            item.id,
            actor=user,
            after={"attachment_id": str(attachment.id)},
        )
        db.session.commit()
    return attachment, get_object_storage().get(attachment.storage_key)


# --- reading ---------------------------------------------------------------------------------


def _row_view(parameter, row, item):
    view = {
        "code": parameter["code"],
        "name": parameter["name"],
        "result_type": parameter["result_type"],
        "unit": parameter.get("unit"),
        "alternate_units": parameter.get("alternate_units") or [],
        "decimals": parameter.get("decimals", 1),
        "value_set": parameter.get("value_set"),
        "visibility": parameter.get("visibility", "printed"),
        "required": parameter["result_type"] != "calculated",
        "plausibility_low": parameter.get("plausibility_low"),
        "plausibility_high": parameter.get("plausibility_high"),
        "delta_rule": {
            "mode": parameter.get("delta_mode"),
            "value": parameter.get("delta_value"),
            "window_hours": parameter.get("delta_window_hours"),
        }
        if parameter.get("delta_mode")
        else None,
        "formula": {
            "version": parameter["formula"].get("version"),
            "method": parameter["formula"].get("method"),
            "inputs": parameter["formula"].get("inputs") or [],
        }
        if parameter.get("formula")
        else None,
    }
    if row is None:
        resolved = _range_for(parameter, _patient_context(item))
        range_ = resolved.get("range")
        return {
            **view,
            "result_id": None,
            "value": None,
            "display_value": None,
            "flag": Flag.NONE,
            "range_status": resolved["status"],
            "range_missing": resolved.get("missing"),
            "range": _range_view(range_) if range_ else None,
            "calculation": {"status": "awaiting_inputs", "reason": "Awaiting inputs"}
            if parameter["result_type"] == "calculated"
            else None,
        }
    applied = row.range_applied or {}
    return {
        **view,
        "result_id": str(row.id),
        "version_number": row.version_number or 1,
        "amendment_id": str(row.amendment_id) if row.amendment_id else None,
        "status": row.status,
        "value": row.value_numeric if row.value_numeric is not None else row.value_text,
        "display_value": _display(row, parameter),
        "entered_value": row.entered_value,
        "entered_unit": row.entered_unit,
        "not_performed_reason": row.not_performed_reason,
        "flag": row.flag,
        "range_status": applied.get("status"),
        "range_missing": applied.get("missing"),
        "range": applied.get("range"),
        "calculation": row.calculation,
        "interpretation_system": row.interpretation_system,
        "interpretation_text": row.interpretation_text,
        "technician_comment": row.technician_comment,
        "plausibility_override_reason": row.plausibility_override_reason,
        "plausibility_override_by": _user_name(row.plausibility_override_by_id),
        "delta_failed": row.delta_failed,
        "delta_previous": row.delta_previous,
        "delta_acknowledged_at": _iso(row.delta_acknowledged_at),
        "delta_acknowledged_by": _user_name(row.delta_acknowledged_by_id),
        "performed_by": _user_name(row.performed_by_id),
        "performed_by_id": str(row.performed_by_id) if row.performed_by_id else None,
        "performed_at": _iso(row.performed_at),
        "verified_by": _user_name(row.verified_by_id),
        "released_at": _iso(row.released_at),
        "self_verified": row.self_verified,
    }


def _computed_state(item, rows):
    """What a recompute can change: calculated values, flags, ranges, interpretation."""
    state = {
        code: json.dumps(
            [
                row.value_numeric,
                row.calculation,
                row.flag,
                row.range_applied,
                row.interpretation_system,
            ],
            sort_keys=True,
            default=str,
        )
        for code, row in rows.items()
    }
    state[""] = item.interpretation_system or ""
    return state


def _refresh_from_patient(item, actor):
    """UAT round 2: while entry is open, recompute calculated fields, ranges and
    flags from the current patient record (and the order's pregnancy status) when
    the worksheet opens, so a corrected sex or date of birth is picked up without
    a save. "Not performed" choices are left as they are. Submitted and released
    results are never recomputed here."""
    if item.status != ItemStatus.IN_PROCESSING or not _results(item):
        return
    _lock_order(item.order)
    db.session.refresh(item)
    if item.status != ItemStatus.IN_PROCESSING:
        db.session.rollback()
        return
    rows = _results(item)
    before = _computed_state(item, rows)
    rows = _recompute(item, actor)
    after = _computed_state(item, rows)
    changed = sorted(code for code in after if before.get(code) != after[code] and code)
    if not changed and before.get("") == after.get(""):
        db.session.rollback()
        return
    record_audit(
        "lab.results_recomputed",
        "lab_order_item",
        item.id,
        actor=actor,
        before={code: json.loads(before[code]) for code in changed if code in before},
        after={
            "reason": "Patient record changed",
            "results": {code: json.loads(after[code]) for code in changed},
        },
    )
    db.session.commit()


def worksheet(item, user, amendment=None):
    """Everything the entry and verification screens show (lab roles; admin audit view)."""
    from app.lab.service import get_settings

    _require_sensitive_access(item, user)
    if user.role == Role.ADMIN and (item.status != ItemStatus.VERIFIED or amendment):
        record_audit("lab.results_audit_view", "lab_order_item", item.id, actor=user)
        db.session.commit()
    if amendment is None:
        _refresh_from_patient(item, user)
    snapshot = _version_snapshot(item)
    rows = _results(item, amendment.to_version) if amendment is not None else _results(item)
    order = item.order
    patient = order.patient
    ctx = _patient_context(item)
    specimen = _specimen(item)
    settings = get_settings()
    flags = item_flags(item, rows)
    performers = (
        _amendment_performers(amendment, rows) if amendment is not None else _performers(item, rows)
    )
    amendment_id = amendment.id if amendment is not None else None
    return {
        "item": {
            "id": str(item.id),
            "code": item.code,
            "name": item.name,
            "is_sensitive": item.is_sensitive,
            "status": item.status,
            "version_number": item.version_number,
            "technician_comment": item.technician_comment,
            "interpretation_system": item.interpretation_system,
            "interpretation_text": item.interpretation_text,
            "results_entered_at": _iso(item.results_entered_at),
            "submitted_by": _user_name(item.submitted_by_id),
            "return_count": item.return_count or 0,
            "return_reason": item.return_reason,
            "returned_at": _iso(item.returned_at),
            "returned_by": _user_name(item.returned_by_id),
            "verified_at": _iso(item.verified_at),
            "verified_by": _user_name(item.verified_by_id),
            "released_at": _iso(item.released_at),
            "self_verified": item.self_verified,
        },
        "order": {
            "id": str(order.id),
            "reference": str(order.id)[:8].upper(),
            "priority": order.priority,
            "clinical_notes": order.clinical_notes,
            "ordering_doctor": order.doctor.user.full_name
            if order.doctor is not None and order.doctor.user is not None
            else None,
            "visit_id": str(order.visit_id),
        },
        "patient": {
            "name": f"{patient.first_name} {patient.last_name}".strip(),
            "patient_number": patient.patient_number,
            "sex": ctx["sex"],
            "age_years": round(ctx["age_years"], 1) if ctx["age_years"] is not None else None,
            "date_of_birth": patient.date_of_birth.isoformat() if patient.date_of_birth else None,
            # Set by the ordering doctor; the lab sees it but cannot change it.
            "pregnancy_status": ctx["pregnancy"],
        },
        "specimen": {
            "id": str(specimen.id),
            "accession_id": specimen.accession_id,
            "specimen_type": specimen.specimen_type_name,
            "collected_at": _iso(specimen.collected_at),
            "received_at": _iso(specimen.received_at),
        }
        if specimen
        else None,
        "rows": [_row_view(p, rows.get(p["code"]), item) for p in _parameters(snapshot)],
        "differential": _differential_state(snapshot, rows),
        "flags": flags,
        "communications": [serialize_communication(c) for c in _communications(item, amendment_id)],
        "communication_required": flags["critical"] and not _communications(item, amendment_id),
        "attachments": [
            serialize_attachment(a)
            for a in LabResultAttachment.query.filter_by(item_id=item.id)
            .order_by(LabResultAttachment.created_at)
            .all()
        ],
        "separation": {
            "require_separate_verifier": settings["require_separate_verifier"],
            "you_performed": user.id in performers,
        },
        "can_enter": (
            user.role in P.RESULT_ENTER
            and (
                (amendment is not None and amendment.status == AmendmentStatus.DRAFT)
                or (amendment is None and item.status == ItemStatus.IN_PROCESSING)
            )
        ),
        "can_verify": (
            user.role in P.RESULT_VERIFY
            and (
                (
                    amendment is not None
                    and amendment.status == AmendmentStatus.SUBMITTED
                    and user.id not in performers
                    and user.id != amendment.started_by_id
                    and user.id != amendment.submitted_by_id
                )
                or (
                    amendment is None
                    and item.status == ItemStatus.RESULTS_ENTERED
                    and not (user.id in performers and settings["require_separate_verifier"])
                )
            )
        ),
        "can_communicate": user.role in P.CRITICAL_COMMUNICATE and flags["critical"],
        **({"amendment": serialize_amendment(amendment)} if amendment is not None else {}),
    }


def _current_released_rows(item):
    """The newest released version of each parameter (drafts are ignored)."""
    rows = (
        LabResult.query.filter_by(item_id=item.id, status=ResultStatus.RELEASED)
        .order_by(LabResult.version_number)
        .all()
    )
    latest = {}
    for row in rows:
        current = latest.get(row.parameter_code)
        if current is None or (row.version_number or 1) >= (current.version_number or 1):
            latest[row.parameter_code] = row
    return latest


def released_results(item):
    """What clinicians see: the release snapshots only (printed parameters)."""
    if item.status not in (ItemStatus.VERIFIED, ItemStatus.AMENDED):
        return []
    rows = _current_released_rows(item).values()
    shown = [
        row.snapshot
        for row in rows
        if row.snapshot and row.snapshot["parameter"].get("visibility", "printed") == "printed"
    ]
    return sorted(
        shown, key=lambda s: (s["parameter"].get("display_order", 0), s["parameter"]["code"])
    )


def result_state(item):
    if item.status == ItemStatus.CANCELLED:
        return "cancelled"
    if item.status == ItemStatus.AMENDED:
        return "amended"
    if item.status == ItemStatus.VERIFIED:
        return "released"
    if item.status == ItemStatus.RESULTS_ENTERED:
        return "awaiting_verification"
    if item.status in (ItemStatus.ORDERED, ItemStatus.CLEARED_FOR_LAB):
        return "pending"
    return "in_lab"


def clinician_view(item, show_sensitive):
    """Extra fields for the order serializer: state, released results, critical alert."""
    hidden = item.is_sensitive and not show_sensitive
    alert = (
        LabCriticalAlert.query.filter_by(item_id=item.id)
        .order_by(LabCriticalAlert.created_at.desc())
        .first()
        if not hidden and item.status in (ItemStatus.VERIFIED, ItemStatus.AMENDED)
        else None
    )
    return {
        "result_state": result_state(item),
        "released_at": _iso(item.released_at),
        "results": [] if hidden else released_results(item),
        "critical_alert": {
            "id": str(alert.id),
            "acknowledged_at": _iso(alert.acknowledged_at),
            "acknowledged_by": _user_name(alert.acknowledged_by_id),
        }
        if alert is not None
        else None,
    }


# --- worklist (LAB-18 tabs 3 and 4, alert bar) --------------------------------------------


def _row_base(item, user):
    order = item.order
    patient = order.patient
    specimen = _specimen(item)
    show = can_see_sensitive(order, user)
    return {
        "item_id": str(item.id),
        "order_id": str(order.id),
        "order_reference": str(order.id)[:8].upper(),
        "priority": order.priority,
        "test_name": RESTRICTED_NAME if item.is_sensitive and not show else item.name,
        "is_sensitive": item.is_sensitive,
        "patient_name": f"{patient.first_name} {patient.last_name}".strip(),
        "patient_number": patient.patient_number,
        "accession_id": specimen.accession_id if specimen else None,
        "specimen_type": item.specimen_type_name,
    }


def verification_queue(user, filter_=None):
    items = (
        LabOrderItem.query.filter(LabOrderItem.status == ItemStatus.RESULTS_ENTERED)
        .order_by(LabOrderItem.results_entered_at)
        .limit(500)
        .all()
    )
    rows = []
    for item in items:
        if filter_ == "stat" and item.order.priority != "stat":
            continue
        flags = item_flags(item)
        rows.append(
            {
                **_row_base(item, user),
                "technician": _user_name(item.submitted_by_id),
                "submitted_at": _iso(item.results_entered_at),
                "flags": flags,
                "communication_recorded": bool(_communications(item))
                if flags["critical"]
                else None,
            }
        )
    amendments = (
        LabResultAmendment.query.filter(LabResultAmendment.status == AmendmentStatus.SUBMITTED)
        .order_by(LabResultAmendment.submitted_at)
        .limit(500)
        .all()
    )
    for amendment in amendments:
        item = amendment.item
        if filter_ == "stat" and item.order.priority != "stat":
            continue
        amendment_rows = _results(item, amendment.to_version)
        flags = item_flags(item, amendment_rows)
        rows.append(
            {
                **_row_base(item, user),
                "amendment_id": str(amendment.id),
                "amendment_version": amendment.to_version,
                "amendment_reason": amendment.reason,
                "technician": _user_name(amendment.submitted_by_id),
                "submitted_at": _iso(amendment.submitted_at),
                "flags": flags,
                "communication_recorded": bool(_communications(item, amendment.id))
                if flags["critical"]
                else None,
            }
        )
    rows.sort(
        key=lambda row: (
            not row["flags"]["critical"],
            not row["flags"]["delta"],
            not row["flags"]["plausibility"],
            not row["flags"]["resubmitted"],
            row["priority"] != "stat",
            row["submitted_at"] or "",
        )
    )
    return rows


def completed(user):
    from app.lab import reports

    items = (
        LabOrderItem.query.filter(
            LabOrderItem.status.in_([ItemStatus.VERIFIED, ItemStatus.AMENDED])
        )
        .order_by(LabOrderItem.released_at.desc())
        .limit(200)
        .all()
    )
    rows = []
    for item in items:
        alert = (
            LabCriticalAlert.query.filter_by(item_id=item.id)
            .order_by(LabCriticalAlert.created_at.desc())
            .first()
        )
        report = reports.latest_report(item.order_id)
        rows.append(
            {
                **_row_base(item, user),
                "released_at": _iso(item.released_at),
                "verified_by": _user_name(item.verified_by_id),
                "self_verified": item.self_verified,
                "amended": item.status == ItemStatus.AMENDED,
                "critical": alert is not None,
                "acknowledged_at": _iso(alert.acknowledged_at) if alert else None,
                "report": reports.serialize_report(report) if report else None,
                "share": reports.serialize_share(reports.share_for_order(item.order)),
            }
        )
    return rows


def pending_verification_count():
    submitted = LabOrderItem.query.filter(LabOrderItem.status == ItemStatus.RESULTS_ENTERED).count()
    amendments = LabResultAmendment.query.filter(
        LabResultAmendment.status == AmendmentStatus.SUBMITTED
    ).count()
    return submitted + amendments


def open_alert_count():
    return LabCriticalAlert.query.filter(LabCriticalAlert.acknowledged_at.is_(None)).count()


def discard_drafts_for_rejection(items, actor):
    """A rejected specimen's unsubmitted draft values are void (audited)."""
    for item in items:
        for row in LabResult.query.filter_by(item_id=item.id).all():
            record_audit(
                "lab.result_draft_discarded",
                "lab_result",
                row.id,
                actor=actor,
                before={**_entry_snapshot(row), "parameter": row.parameter_code},
                after={"reason": "Specimen rejected"},
            )
            LabResultAttachment.query.filter_by(result_id=row.id).update(
                {"result_id": None}, synchronize_session=False
            )
            db.session.delete(row)
        item.interpretation_system = None
