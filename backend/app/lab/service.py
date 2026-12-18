"""Lab catalog service (LAB-2 to LAB-5): working copy, validation, approval.

Every mutation writes an audit entry with before and after values and marks
the item as a draft. Approval turns the working copy into an immutable
``LabCatalogVersion`` snapshot; ``active_snapshot`` and ``get_version`` are
what later phases read, so past orders and results keep their definitions.
"""

import re
from datetime import date

from sqlalchemy import or_

from app.common.audit import record_audit
from app.common.base import utcnow
from app.common.errors import ApiError, bad_request, conflict, not_found, unprocessable
from app.common.locking import lock_row
from app.extensions import db
from app.lab import engine
from app.lab.models import (
    LabCatalogVersion,
    LabCoagCalibration,
    LabDepartment,
    LabFormula,
    LabFormulaTestCase,
    LabInterpretationRule,
    LabPanel,
    LabPanelTest,
    LabParameter,
    LabReferenceRange,
    LabSpecimenType,
    LabTest,
    LoincStatus,
    LoincTerm,
    ResultType,
    WorkflowStatus,
)

SETTINGS_DEFAULTS = {
    "require_separate_verifier": True,
    "ldl_method": "friedewald",
    # LAB-13: minutes an unacknowledged critical result waits before escalation.
    "critical_escalation_minutes": 30,
}
# LAB-1: the admin may change only the self-verification setting.
ADMIN_SETTINGS = ("require_separate_verifier",)
LDL_METHODS = ("friedewald",)
CONTEXT_NAMES = {"age", "female", "male", "pregnant"}
INR_SETTINGS = ("mean_normal_pt", "isi")
SEX = ("any", "male", "female")
AGE_UNITS = ("days", "months", "years")
DELTA_MODES = ("percent", "absolute")
# Characters a unit may use: Latin letters, digits, the micro sign, the
# multiplication sign, superscript digits and the usual symbols.
_UNIT_ALLOWED = re.compile(r"^[A-Za-z0-9µ×⁰¹²³⁴⁵⁶⁷⁸⁹/%^.*\-\[\]{}() ]+$")
# A digit 0 or 1 straight after a letter and not part of a number (mmo1/L), or a
# letter O next to a digit (1O^9/L): look-alikes for l and 0.
_UNIT_LOOKALIKE = re.compile(r"[A-Za-z][01](?![0-9.^⁰¹²³⁴⁵⁶⁷⁸⁹])|[0-9][Oo]|[Oo][0-9]")
# Look-alike folding used to catch near-duplicates of an existing unit.
_UNIT_FOLD = str.maketrans({"1": "l", "0": "o", "I": "l", "μ": "u", "µ": "u", "×": "x"})


def _error(status, code, message, details=None):
    return ApiError(status, code, message, details)


def _uuid(value, field="id"):
    from uuid import UUID

    if isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise unprocessable("Invalid identifier", {field: ["Not a valid id"]}) from exc


def _iso(value):
    """ISO text; datetimes normalized to UTC so snapshots compare equal after a
    database round trip (SQLite drops the offset)."""
    from datetime import datetime

    from app.common.base import as_utc

    if isinstance(value, datetime):
        return as_utc(value).isoformat()
    return value.isoformat() if value else None


def _text(data, field, required=False, max_length=200):
    value = data.get(field)
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise unprocessable("Missing field", {field: ["Required"]})
        return None
    if not isinstance(value, str) or len(value.strip()) > max_length:
        raise unprocessable("Invalid field", {field: [f"Text up to {max_length} characters"]})
    return value.strip()


def _int(data, field, minimum=None, maximum=None, required=False):
    value = data.get(field)
    if value is None:
        if required:
            raise unprocessable("Missing field", {field: ["Required"]})
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise unprocessable("Invalid field", {field: ["Use a whole number"]})
    if (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
        raise unprocessable("Invalid field", {field: [f"Use {minimum} to {maximum}"]})
    return value


def _float(data, field):
    value = data.get(field)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise unprocessable("Invalid field", {field: ["Use a number"]})
    return float(value)


def _bool(data, field):
    value = data.get(field)
    if value is None:
        return None
    if not isinstance(value, bool):
        raise unprocessable("Invalid field", {field: ["Use true or false"]})
    return value


# --- serialization --------------------------------------------------------------


def serialize_range(item):
    return {
        "id": str(item.id),
        "parameter_id": str(item.parameter_id),
        "sex": item.sex,
        "age_unit": item.age_unit,
        "age_low_value": item.age_low_value,
        "age_high_value": item.age_high_value,
        "age_low_days": item.age_low_days,
        "age_high_days": item.age_high_days,
        "condition": item.condition,
        "low": item.low,
        "high": item.high,
        "critical_low": item.critical_low,
        "critical_high": item.critical_high,
        "normal_text": item.normal_text,
        "valid_from": _iso(item.valid_from),
        "status": item.status,
        "source_note": item.source_note,
        "approved_at": _iso(item.approved_at),
        "is_active": item.is_active,
    }


def serialize_formula(formula):
    if formula is None:
        return None
    return {
        "id": str(formula.id),
        "parameter_id": str(formula.parameter_id),
        "method": formula.method,
        "expression": formula.expression,
        "inputs": formula.inputs or [],
        "applicability": formula.applicability,
        "applicability_message": formula.applicability_message,
        "required_settings": formula.required_settings or [],
        "output_unit": formula.output_unit,
        "output_decimals": formula.output_decimals,
        "version": formula.version,
        "status": formula.status,
        "test_cases": [
            {
                "id": str(case.id),
                "description": case.description,
                "inputs": case.inputs,
                "expected": case.expected,
                "tolerance": case.tolerance,
            }
            for case in formula.test_cases
            if case.is_active
        ],
    }


def serialize_parameter(parameter):
    return {
        "id": str(parameter.id),
        "test_id": str(parameter.test_id),
        "code": parameter.code,
        "name": parameter.name,
        "unit": parameter.unit,
        "ucum": parameter.ucum,
        "decimals": parameter.decimals,
        "display_order": parameter.display_order,
        "result_type": parameter.result_type,
        "value_set": parameter.value_set,
        "loinc_code": parameter.loinc_code,
        "loinc_status": parameter.loinc_status,
        "loinc_hint": parameter.loinc_hint,
        "plausibility_low": parameter.plausibility_low,
        "plausibility_high": parameter.plausibility_high,
        "delta_mode": parameter.delta_mode,
        "delta_value": parameter.delta_value,
        "delta_window_hours": parameter.delta_window_hours,
        "better_direction": getattr(parameter, "better_direction", "none") or "none",
        "needs_formula": (
            parameter.result_type == ResultType.CALCULATED and parameter.formula is None
        ),
        "visibility": parameter.visibility,
        "alternate_units": parameter.alternate_units or [],
        "is_active": parameter.is_active,
        "ranges": [serialize_range(item) for item in parameter.ranges if item.is_active],
        "formula": serialize_formula(parameter.formula),
    }


def serialize_rule(rule):
    return {
        "id": str(rule.id),
        "rule_order": rule.rule_order,
        "condition": rule.condition,
        "text": rule.text,
        "severity": rule.severity,
        "is_active": rule.is_active,
    }


def _rules_for(item_type, item_id):
    column = (
        LabInterpretationRule.test_id if item_type == "test" else LabInterpretationRule.panel_id
    )
    return (
        LabInterpretationRule.query.filter(column == item_id)
        .order_by(LabInterpretationRule.rule_order)
        .all()
    )


def _active_parameters(test):
    return [item for item in test.parameters if item.is_active]


def badges(test):
    numeric = {ResultType.NUMERIC, ResultType.CALCULATED}
    range_required = any(
        parameter.result_type in numeric
        and parameter.visibility == "printed"
        and not any(item.is_active for item in parameter.ranges)
        for parameter in _active_parameters(test)
    )
    loinc_pending = test.loinc_status in (LoincStatus.PENDING, LoincStatus.AMBIGUOUS) or any(
        parameter.loinc_status in (LoincStatus.PENDING, LoincStatus.AMBIGUOUS)
        for parameter in _active_parameters(test)
    )
    return {"range_required": range_required, "loinc_pending": loinc_pending}


def lab_service_ids():
    """Services that bill a lab catalog test or panel. They are billed on the lab
    order's own invoice (LAB-6), never as encounter-bill lines."""
    from app.lab.models import LabPanel, LabTest

    ids = set()
    for model in (LabTest, LabPanel):
        rows = db.session.query(model.service_id).filter(model.service_id.isnot(None)).distinct()
        ids.update(service_id for (service_id,) in rows)
    return ids


def priced_service_ids():
    """Active services with a price in force now (one query, for lists)."""
    from app.scheduling.models import Service, ServicePrice

    now = utcnow()
    rows = (
        db.session.query(ServicePrice.service_id)
        .join(Service, Service.id == ServicePrice.service_id)
        .filter(
            Service.is_active.is_(True),
            ServicePrice.effective_from <= now,
            or_(ServicePrice.effective_to.is_(None), ServicePrice.effective_to > now),
        )
        .distinct()
    )
    return {row[0] for row in rows}


def is_priced(item, priced_ids=None):
    """POT-1: linked to an active service with a current price. Price is not
    catalog content (never in a snapshot); only an administrator links it."""
    if item.service_id is None:
        return False
    if priced_ids is not None:
        return item.service_id in priced_ids
    from app.scheduling.models import Service
    from app.scheduling.service import current_price

    service = db.session.get(Service, item.service_id)
    return bool(service is not None and service.is_active and current_price(service.id))


def _catalogued(item, priced_ids=None):
    priced = is_priced(item, priced_ids)
    approved = item.current_version_number is not None
    return {
        "id": str(item.id),
        "code": item.code,
        "name": item.name,
        "description": item.description,
        "is_active": item.is_active,
        "is_sensitive": item.is_sensitive,
        "loinc_code": item.loinc_code,
        "loinc_status": item.loinc_status,
        "loinc_hint": item.loinc_hint,
        "display_order": getattr(item, "display_order", 0) or 0,
        "workflow_status": item.workflow_status,
        "current_version_number": item.current_version_number,
        "has_approved_version": approved,
        # POT-1: orderable means approved, active and priced.
        "orderable": bool(item.is_active and approved and priced),
        "priced": priced,
        "needs_price": not priced,
        "seeded": item.seed_key is not None,
        "seed_untouched": item.seed_key is not None and not item.seed_touched,
        "source_note": item.source_note,
        "department": {"id": str(item.department.id), "name": item.department.name}
        if item.department
        else None,
        "updated_at": _iso(item.updated_at),
    }


def serialize_test(test, full=False, priced_ids=None):
    data = {
        **_catalogued(test, priced_ids),
        "kind": "test",
        "short_code": test.short_code,
        "specimen_type": {
            "id": str(test.specimen_type.id),
            "name": test.specimen_type.name,
            "container": test.specimen_type.container,
        }
        if test.specimen_type
        else None,
        "alternate_specimens": test.alternate_specimens or [],
        "tat_routine_minutes": test.tat_routine_minutes,
        "tat_stat_minutes": test.tat_stat_minutes,
        "patient_preparation": test.patient_preparation,
        "differential": test.differential,
        "parameter_count": len(_active_parameters(test)),
        **badges(test),
    }
    if full:
        data["parameters"] = [serialize_parameter(item) for item in test.parameters]
        data["rules"] = [serialize_rule(item) for item in _rules_for("test", test.id)]
    return data


def serialize_panel(panel, full=False, priced_ids=None):
    data = {
        **_catalogued(panel, priced_ids),
        "kind": "panel",
        "specimen_type": {
            "id": str(panel.specimen_type.id),
            "name": panel.specimen_type.name,
            "container": panel.specimen_type.container,
        }
        if getattr(panel, "specimen_type", None)
        else None,
        "differential": getattr(panel, "differential", None),
        "members": [
            {
                "test_id": str(member.test_id),
                "code": member.test.code,
                "name": member.test.name,
                "display_order": member.display_order,
                "has_approved_version": member.test.current_version_number is not None,
            }
            for member in panel.members
            if member.is_active
        ],
        "range_required": False,
        "loinc_pending": panel.loinc_status in (LoincStatus.PENDING, LoincStatus.AMBIGUOUS),
    }
    if full:
        data["rules"] = [serialize_rule(item) for item in _rules_for("panel", panel.id)]
    return data


# --- snapshots and versions -------------------------------------------------------


def build_snapshot(item):
    """The full definition as it would be approved (JSON-safe)."""
    if isinstance(item, LabTest):
        data = serialize_test(item, full=True)
        data["parameters"] = [p for p in data["parameters"] if p["is_active"]]
        data["rules"] = [r for r in data["rules"] if r["is_active"]]
    else:
        data = serialize_panel(item, full=True)
        data["rules"] = [r for r in data["rules"] if r["is_active"]]
        data["members"] = [
            {**member, "version_number": _member_version(member["test_id"])}
            for member in data["members"]
        ]
    for key in (
        "workflow_status",
        "current_version_number",
        "has_approved_version",
        "orderable",
        "priced",
        "needs_price",
        "updated_at",
        "seed_untouched",
    ):
        data.pop(key, None)
    return data


def _member_version(test_id):
    test = db.session.get(LabTest, _uuid(test_id))
    return test.current_version_number if test else None


def _item(item_type, item_id):
    model = LabTest if item_type == "test" else LabPanel if item_type == "panel" else None
    if model is None:
        raise bad_request("Unknown item type")
    item = db.session.get(model, _uuid(item_id))
    if item is None:
        raise not_found(f"Lab {item_type} not found")
    return item


def active_snapshot(item_type, item_id):
    """The current approved snapshot of a test or panel, or None."""
    item = _item(item_type, item_id)
    if item.current_version_number is None:
        return None
    return get_version(item_type, item_id, item.current_version_number)


def get_version(item_type, item_id, version_number):
    version = LabCatalogVersion.query.filter_by(
        item_type=item_type, item_id=_uuid(item_id), version_number=version_number
    ).first()
    return serialize_version(version, with_snapshot=True) if version else None


def serialize_version(version, with_snapshot=False):
    data = {
        "id": str(version.id),
        "item_type": version.item_type,
        "item_id": str(version.item_id),
        "version_number": version.version_number,
        "approved_by": version.approver.full_name if version.approver else None,
        "approved_at": _iso(version.approved_at),
        "note": version.note,
    }
    if with_snapshot:
        data["snapshot"] = version.snapshot
    return data


def is_orderable(item):
    """Approved, active and priced (POT-1)."""
    return bool(item.is_active and item.current_version_number is not None and is_priced(item))


def diff(old, new, path=""):
    """A flat list of changes between two JSON values (for version history)."""
    changes = []
    if isinstance(old, dict) and isinstance(new, dict):
        for key in sorted(set(old) | set(new)):
            if key in ("id", "updated_at", "approved_at"):
                continue
            changes += diff(old.get(key), new.get(key), f"{path}.{key}" if path else key)
        return changes
    if isinstance(old, list) and isinstance(new, list):
        keyed = all(isinstance(x, dict) and "code" in x for x in old + new)
        if keyed:
            old_map = {x["code"]: x for x in old}
            new_map = {x["code"]: x for x in new}
            for code in sorted(set(old_map) | set(new_map)):
                changes += diff(old_map.get(code), new_map.get(code), f"{path}[{code}]")
            return changes
        if old != new:
            changes.append({"path": path, "before": old, "after": new})
        return changes
    if old != new:
        changes.append({"path": path, "before": old, "after": new})
    return changes


# --- validation ---------------------------------------------------------------------


def _overlaps(a, b):
    a_high = a.age_high_days if a.age_high_days is not None else 10**9
    b_high = b.age_high_days if b.age_high_days is not None else 10**9
    return a.age_low_days < b_high and b.age_low_days < a_high


def _same_population(first, second):
    """Ranges compete when the sexes meet ("any" covers male and female) and
    the condition is the same."""
    sexes_meet = first.sex == second.sex or "any" in (first.sex, second.sex)
    return sexes_meet and (first.condition or "") == (second.condition or "")


def range_issues(parameter):
    """Overlaps (block approval) and gaps (warnings) for a parameter's ranges."""
    active = [item for item in parameter.ranges if item.is_active]
    overlaps, gaps = [], []
    for index, first in enumerate(active):
        for second in active[index + 1 :]:
            if _same_population(first, second) and _overlaps(first, second):
                sexes = first.sex if first.sex == second.sex else f"{first.sex} and {second.sex}"
                overlaps.append(
                    f"{parameter.code}: overlapping {sexes} ranges "
                    f"({first.age_low_value}-{first.age_high_value or '∞'} {first.age_unit} and "
                    f"{second.age_low_value}-{second.age_high_value or '∞'} {second.age_unit})"
                )
    for sex in ("male", "female"):
        bands = sorted(
            (item for item in active if item.sex in ("any", sex) and not item.condition),
            key=lambda item: item.age_low_days,
        )
        cursor = 0
        for band in bands:
            if band.age_low_days > cursor:
                gaps.append(
                    f"{parameter.code}: no {sex} range from {cursor} to {band.age_low_days} days"
                )
            if band.age_high_days is None:
                cursor = None
                break
            cursor = max(cursor, band.age_high_days)
        if bands and cursor is not None:
            gaps.append(f"{parameter.code}: no {sex} range from {cursor} days upwards")
        if not bands and active:
            gaps.append(f"{parameter.code}: no range for {sex} patients")
    return overlaps, gaps


def validation_report(item):
    """Blocking errors and warnings shown before submit and approve."""
    errors, warnings = [], []
    if isinstance(item, LabTest):
        parameters = _active_parameters(item)
        if not parameters:
            errors.append("Add at least one parameter")
        codes = {parameter.code for parameter in parameters}
        managed = _active_units()
        for parameter in parameters:
            overlaps, gaps = range_issues(parameter)
            errors += overlaps
            warnings += gaps
            for range_ in parameter.ranges:
                if range_.is_active:
                    errors += _limit_order_errors(parameter, range_)
            if parameter.unit and parameter.unit not in managed:
                errors.append(
                    f"{parameter.code}: unit '{parameter.unit}' is not in the managed unit list"
                )
            for field, problem in _delta_problems(parameter).items():
                errors.append(f"{parameter.code}: {problem[0].lower()} ({field})")
            if (
                parameter.plausibility_low is not None
                and parameter.plausibility_high is not None
                and parameter.plausibility_low >= parameter.plausibility_high
            ):
                errors.append(f"{parameter.code}: plausibility_low must be below plausibility_high")
            if (
                parameter.result_type in (ResultType.NUMERIC, ResultType.CALCULATED)
                and parameter.visibility == "printed"
                and not any(r.is_active for r in parameter.ranges)
            ):
                warnings.append(f"{parameter.code}: range required")
            if parameter.result_type == ResultType.CALCULATED:
                formula = parameter.formula
                if formula is None:
                    errors.append(f"{parameter.code}: calculated field has no formula")
                    continue
                cases = [case for case in formula.test_cases if case.is_active]
                if not cases:
                    errors.append(f"{parameter.code}: formula needs at least one test case")
                else:
                    failed = [
                        result
                        for result in engine.run_test_cases(
                            serialize_formula(formula), [_case_dict(c) for c in cases]
                        )
                        if not result["passed"]
                    ]
                    if failed:
                        errors.append(f"{parameter.code}: {len(failed)} formula test case(s) fail")
                missing = set(formula.inputs or []) - codes
                if missing:
                    errors.append(
                        f"{parameter.code}: formula inputs not in this test: "
                        + ", ".join(sorted(missing))
                    )
        if item.differential:
            numeric = {p.code for p in parameters if p.result_type == ResultType.NUMERIC}
            missing = [code for code in item.differential.get("codes", []) if code not in numeric]
            if missing:
                errors.append("Differential: not active numeric parameters: " + ", ".join(missing))
    else:
        members = [member for member in item.members if member.is_active]
        if not members:
            errors.append("Add at least one test to the panel")
        for member in members:
            if member.test.current_version_number is None:
                errors.append(f"{member.test.code}: approve this test before the panel")
            if not member.test.is_active:
                errors.append(f"{member.test.code}: inactive test in panel")
        if getattr(item, "differential", None):
            known = {
                parameter.code
                for member in members
                for parameter in _active_parameters(member.test)
                if parameter.result_type == ResultType.NUMERIC
            }
            missing = [code for code in item.differential.get("codes", []) if code not in known]
            if missing:
                errors.append(
                    "Panel differential: not numeric parameters of panel tests: "
                    + ", ".join(missing)
                )
    if item.loinc_status in (LoincStatus.PENDING, LoincStatus.AMBIGUOUS):
        warnings.append("LOINC code not mapped yet")
    return {"errors": errors, "warnings": warnings}


def _case_dict(case):
    return {
        "inputs": case.inputs,
        "expected": case.expected,
        "tolerance": case.tolerance,
        "description": case.description,
    }


# --- workflow ---------------------------------------------------------------------------


def _touch(item, actor, seed=False):
    """Any edit turns the working copy into a draft (and stops seed refreshes)."""
    item.workflow_status = WorkflowStatus.DRAFT
    item.submitted_at = None
    if not seed:
        item.seed_touched = True
    item.updated_at = utcnow()


def _audit(action, entity_type, entity_id, actor, before=None, after=None):
    record_audit(action, entity_type, entity_id, actor=actor, before=before, after=after)


def submit(item_type, item_id, actor):
    item = _item(item_type, item_id)
    report = validation_report(item)
    if report["errors"]:
        raise _error(409, "CATALOG_INVALID", "Fix these before submitting", report)
    if item.workflow_status == WorkflowStatus.APPROVED:
        raise conflict("Nothing changed since the approved version")
    item.workflow_status = WorkflowStatus.PENDING_APPROVAL
    item.submitted_at = utcnow()
    _audit(f"lab.{item_type}.submit", f"lab_{item_type}", item.id, actor, after=report)
    db.session.commit()
    return item


def approve(item_type, item_id, actor, note=None):
    """Snapshot the working copy as the next immutable version."""
    item = _item(item_type, item_id)
    lock_row(type(item), item.id)
    db.session.refresh(item)
    if item.workflow_status != WorkflowStatus.PENDING_APPROVAL:
        raise conflict("Submit the draft for approval first")
    report = validation_report(item)
    if report["errors"]:
        raise _error(409, "CATALOG_INVALID", "This draft cannot be approved", report)
    before = item.current_version_number
    number = (before or 0) + 1
    now = utcnow()
    if isinstance(item, LabTest):
        for parameter in item.parameters:
            for range_ in parameter.ranges:
                if range_.is_active and range_.status != "approved":
                    range_.status = "approved"
                    range_.approved_by_id = actor.id
                    range_.approved_at = now
            if parameter.formula is not None:
                parameter.formula.status = "approved"
        db.session.flush()
    snapshot = build_snapshot(item)
    version = LabCatalogVersion(
        item_type=item_type,
        item_id=item.id,
        version_number=number,
        snapshot=snapshot,
        approved_by_id=actor.id,
        note=note,
    )
    db.session.add(version)
    item.current_version_number = number
    item.workflow_status = WorkflowStatus.APPROVED
    item.submitted_at = None
    _audit(
        f"lab.{item_type}.approve",
        f"lab_{item_type}",
        item.id,
        actor,
        before={"version": before},
        after={"version": number, "warnings": report["warnings"]},
    )
    db.session.commit()
    return version


def discard(item_type, item_id, actor):
    """Throw away the draft: restore the working copy from the approved version."""
    item = _item(item_type, item_id)
    if item.current_version_number is None:
        raise conflict("Never approved: deactivate it instead of discarding")
    if item.workflow_status == WorkflowStatus.APPROVED:
        raise conflict("There is no draft to discard")
    snapshot = get_version(item_type, item.id, item.current_version_number)["snapshot"]
    before = build_snapshot(item)
    _restore(item, snapshot)
    item.workflow_status = WorkflowStatus.APPROVED
    item.submitted_at = None
    _audit(
        f"lab.{item_type}.discard",
        f"lab_{item_type}",
        item.id,
        actor,
        before=before,
        after={"restored_version": item.current_version_number},
    )
    db.session.commit()
    return item


_BASIC_FIELDS = (
    "name",
    "description",
    "is_active",
    "is_sensitive",
    "loinc_code",
    "loinc_status",
    "display_order",
)
_TEST_FIELDS = (
    "short_code",
    "alternate_specimens",
    "tat_routine_minutes",
    "tat_stat_minutes",
    "patient_preparation",
    "differential",
)
_PARAM_FIELDS = (
    "name",
    "unit",
    "ucum",
    "decimals",
    "display_order",
    "result_type",
    "value_set",
    "loinc_code",
    "loinc_status",
    "plausibility_low",
    "plausibility_high",
    "delta_mode",
    "delta_value",
    "delta_window_hours",
    "better_direction",
    "visibility",
    "alternate_units",
)
_RANGE_FIELDS = (
    "sex",
    "age_unit",
    "age_low_value",
    "age_high_value",
    "age_low_days",
    "age_high_days",
    "condition",
    "low",
    "high",
    "critical_low",
    "critical_high",
    "normal_text",
    "source_note",
)


def _restore(item, snapshot):
    for field in _BASIC_FIELDS:
        setattr(item, field, snapshot.get(field))
    rules_by_id = {rule["id"]: rule for rule in snapshot.get("rules", [])}
    owner = "test" if isinstance(item, LabTest) else "panel"
    for rule in _rules_for(owner, item.id):
        saved = rules_by_id.get(str(rule.id))
        rule.is_active = saved is not None
        if saved:
            rule.rule_order, rule.condition = saved["rule_order"], saved["condition"]
            rule.text, rule.severity = saved["text"], saved["severity"]
    if isinstance(item, LabPanel):
        for field in ("specimen_type_id", "differential"):
            setattr(item, field, snapshot.get(field))
        saved_members = {m["test_id"]: m for m in snapshot.get("members", [])}
        for member in item.members:
            saved = saved_members.get(str(member.test_id))
            member.is_active = saved is not None
            if saved:
                member.display_order = saved["display_order"]
        return
    for field in _TEST_FIELDS:
        setattr(item, field, snapshot.get(field))
    saved_params = {p["id"]: p for p in snapshot.get("parameters", [])}
    for parameter in item.parameters:
        saved = saved_params.get(str(parameter.id))
        parameter.is_active = saved is not None
        if not saved:
            continue
        for field in _PARAM_FIELDS:
            # Versions approved before phase 3 have no alternate_units key.
            default = [] if field == "alternate_units" else None
            setattr(parameter, field, saved.get(field, default))
        saved_ranges = {r["id"]: r for r in saved.get("ranges", [])}
        for range_ in parameter.ranges:
            kept = saved_ranges.get(str(range_.id))
            range_.is_active = kept is not None
            if kept:
                for field in _RANGE_FIELDS:
                    setattr(range_, field, kept.get(field))
                range_.status = "approved"
        formula, saved_formula = parameter.formula, saved.get("formula")
        if formula is not None and saved_formula:
            for field in (
                "method",
                "expression",
                "inputs",
                "applicability",
                "applicability_message",
                "required_settings",
                "output_unit",
                "output_decimals",
                "version",
            ):
                setattr(formula, field, saved_formula.get(field))
            formula.status = "approved"
            kept_cases = {case["id"] for case in saved_formula.get("test_cases", [])}
            for case in formula.test_cases:
                case.is_active = str(case.id) in kept_cases


def bulk_approve(department_id, actor, codes):
    """Approve the listed seeded drafts of one department, each audited.

    The UI first lists exactly what will be approved; ``codes`` must match
    that list, so nothing unexpected is approved.
    """
    department = db.session.get(LabDepartment, _uuid(department_id, "department_id"))
    if department is None:
        raise not_found("Department not found")
    if not codes:
        raise unprocessable("List the tests to approve", {"codes": ["Required"]})
    tests = LabTest.query.filter(
        LabTest.department_id == department.id, LabTest.code.in_(codes)
    ).all()
    if {test.code for test in tests} != set(codes):
        raise unprocessable("Some tests are not in this department", {"codes": codes})
    approved, skipped = [], []
    for test in tests:
        if test.workflow_status == WorkflowStatus.APPROVED or not test.is_active:
            skipped.append({"code": test.code, "reason": "Nothing to approve"})
            continue
        report = validation_report(test)
        if report["errors"]:
            skipped.append({"code": test.code, "reason": "; ".join(report["errors"])})
            continue
        test.workflow_status = WorkflowStatus.PENDING_APPROVAL
        db.session.flush()
        version = approve("test", test.id, actor, note="Bulk approval")
        approved.append({"code": test.code, "version": version.version_number})
    return {"approved": approved, "skipped": skipped}


def bulk_approve_items(selections, actor):
    """Approve selected tests/panels after running the existing validation per item.

    Items with errors are skipped and listed with the reason; the rest are
    approved individually (each approval is audited by ``approve``).
    """
    if not isinstance(selections, list) or not selections:
        raise unprocessable("Choose items to approve", {"items": ["Required"]})
    approved, skipped = [], []
    for selection in selections:
        kind = selection.get("kind") if isinstance(selection, dict) else None
        item_id = selection.get("id") if isinstance(selection, dict) else None
        if kind not in ("test", "panel") or not item_id:
            skipped.append(
                {
                    "kind": kind,
                    "id": str(item_id) if item_id else None,
                    "reason": "Invalid item selection",
                }
            )
            continue
        item = db.session.get(LabTest if kind == "test" else LabPanel, _uuid(item_id, "id"))
        if item is None:
            skipped.append({"kind": kind, "id": str(item_id), "reason": "Not found"})
            continue
        if item.workflow_status == WorkflowStatus.APPROVED:
            skipped.append(
                {
                    "kind": kind,
                    "id": str(item.id),
                    "code": item.code,
                    "reason": "Nothing changed since the approved version",
                }
            )
            continue
        if not item.is_active:
            skipped.append(
                {"kind": kind, "id": str(item.id), "code": item.code, "reason": "Inactive item"}
            )
            continue
        report = validation_report(item)
        if report["errors"]:
            skipped.append(
                {
                    "kind": kind,
                    "id": str(item.id),
                    "code": item.code,
                    "reason": "; ".join(report["errors"]),
                }
            )
            continue
        try:
            item.workflow_status = WorkflowStatus.PENDING_APPROVAL
            item.submitted_at = utcnow()
            db.session.flush()
            version = approve(kind, item.id, actor, note="Bulk review approval")
            approved.append(
                {
                    "kind": kind,
                    "id": str(item.id),
                    "code": item.code,
                    "version": version.version_number,
                }
            )
        except ApiError as exc:
            db.session.rollback()
            skipped.append(
                {"kind": kind, "id": str(item_id), "code": item.code, "reason": exc.message}
            )
    return {"approved": approved, "skipped": skipped}


# --- tests and panels ----------------------------------------------------------------


def _department(value):
    department = db.session.get(LabDepartment, _uuid(value, "department_id"))
    if department is None or not department.is_active:
        raise unprocessable("Choose an active department", {"department_id": ["Not found"]})
    return department


def _specimen(value):
    specimen = db.session.get(LabSpecimenType, _uuid(value, "specimen_type_id"))
    if specimen is None or not specimen.is_active:
        raise unprocessable("Choose an active specimen type", {"specimen_type_id": ["Not found"]})
    return specimen


def _apply_test_fields(test, data):
    if "name" in data:
        test.name = _text(data, "name", required=True, max_length=160)
    if "short_code" in data:
        test.short_code = _text(data, "short_code", max_length=20)
    if "description" in data:
        test.description = _text(data, "description", max_length=2000)
    if "patient_preparation" in data:
        test.patient_preparation = _text(data, "patient_preparation", max_length=2000)
    if "department_id" in data:
        test.department_id = _department(data["department_id"]).id
    if "specimen_type_id" in data:
        test.specimen_type_id = _specimen(data["specimen_type_id"]).id
    if "alternate_specimens" in data:
        value = data["alternate_specimens"] or []
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise unprocessable("Invalid field", {"alternate_specimens": ["List of codes"]})
        test.alternate_specimens = value
    for field in ("tat_routine_minutes", "tat_stat_minutes"):
        if field in data:
            setattr(test, field, _int(data, field, 1, 60 * 24 * 60))
    if "display_order" in data:
        test.display_order = _int(data, "display_order", 0, 100000) or 0
    if "is_sensitive" in data:
        test.is_sensitive = _bool(data, "is_sensitive")
    if "differential" in data:
        test.differential = _differential(test, data["differential"])


def _differential_shape(value):
    if value in (None, "", {}):
        return None
    message = 'Use {"codes": [parameter codes], "total": 100, "tolerance": 2}'
    if not isinstance(value, dict):
        raise unprocessable("Invalid differential", {"differential": [message]})
    codes = value.get("codes")
    total = value.get("total", 100)
    tolerance = value.get("tolerance", 2)
    numbers = (total, tolerance)
    if (
        not isinstance(codes, list)
        or len(codes) < 2
        or len(set(codes)) != len(codes)
        or not all(isinstance(code, str) for code in codes)
        or any(isinstance(n, bool) or not isinstance(n, (int, float)) for n in numbers)
        or total <= 0
        or tolerance < 0
    ):
        raise unprocessable("Invalid differential", {"differential": [message]})
    return {"codes": codes, "total": float(total), "tolerance": float(tolerance)}


def _differential(test, value):
    """LAB-11: percentage parameters that must add up to ``total`` +/- ``tolerance``."""
    clean = _differential_shape(value)
    if clean is None:
        return None
    known = {
        parameter.code
        for parameter in _active_parameters(test)
        if parameter.result_type == ResultType.NUMERIC
    }
    unknown = [code for code in clean["codes"] if code not in known]
    if unknown:
        raise unprocessable(
            "Invalid differential",
            {"differential": [f"Not numeric parameters of this test: {', '.join(unknown)}"]},
        )
    return clean


def _alternate_units(parameter, value):
    """LAB-11: approved alternative units, each with an explicit factor."""
    if not value:
        return []
    message = 'Use [{"unit": "mg/dL", "factor": 88.4, "offset": 0}]'
    if not isinstance(value, list):
        raise unprocessable("Invalid alternative units", {"alternate_units": [message]})
    if parameter.result_type != ResultType.NUMERIC:
        raise unprocessable(
            "Invalid alternative units",
            {"alternate_units": ["Only numeric parameters take alternative units"]},
        )
    if not parameter.unit:
        raise unprocessable(
            "Invalid alternative units", {"alternate_units": ["Set the parameter's unit first"]}
        )
    clean, seen = [], {parameter.unit}
    managed = _active_units()
    for entry in value:
        unit = entry.get("unit") if isinstance(entry, dict) else None
        factor = entry.get("factor") if isinstance(entry, dict) else None
        offset = entry.get("offset", 0) if isinstance(entry, dict) else None
        valid = (
            isinstance(unit, str)
            and 0 < len(unit.strip()) <= 40
            and unit.strip() not in seen
            and not isinstance(factor, bool)
            and isinstance(factor, (int, float))
            and factor > 0
            and not isinstance(offset, bool)
            and isinstance(offset, (int, float))
        )
        if not valid:
            raise unprocessable("Invalid alternative units", {"alternate_units": [message]})
        if unit.strip() not in managed:
            raise unprocessable(
                "Choose a unit from the managed list",
                {"alternate_units": [f"'{unit.strip()}' is not a managed unit"]},
            )
        seen.add(unit.strip())
        clean.append({"unit": unit.strip(), "factor": float(factor), "offset": float(offset)})
    return clean


def create_test(data, actor):
    code = _text(data, "code", required=True, max_length=40)
    if LabTest.query.filter_by(code=code).first() or LabPanel.query.filter_by(code=code).first():
        raise conflict("This code is already used")
    test = LabTest(
        code=code,
        name=_text(data, "name", required=True, max_length=160),
        department_id=_department(data.get("department_id")).id,
        specimen_type_id=_specimen(data.get("specimen_type_id")).id,
    )
    _apply_test_fields(test, data)
    test.seed_touched = True
    db.session.add(test)
    db.session.flush()
    _audit("lab.test.create", "lab_test", test.id, actor, after=serialize_test(test))
    db.session.commit()
    return test


def update_test(test, data, actor):
    before = serialize_test(test)
    _apply_test_fields(test, data)
    _touch(test, actor)
    db.session.flush()
    _audit("lab.test.update", "lab_test", test.id, actor, before=before, after=serialize_test(test))
    db.session.commit()
    return test


def set_active(item_type, item_id, active, actor):
    item = _item(item_type, item_id)
    before = item.is_active
    item.is_active = active
    item.seed_touched = True
    _audit(
        f"lab.{item_type}.{'activate' if active else 'deactivate'}",
        f"lab_{item_type}",
        item.id,
        actor,
        before={"is_active": before},
        after={"is_active": active},
    )
    db.session.commit()
    return item


def duplicate_test(test, data, actor):
    code = _text(data, "code", required=True, max_length=40)
    if LabTest.query.filter_by(code=code).first() or LabPanel.query.filter_by(code=code).first():
        raise conflict("This code is already used")
    copy = LabTest(
        code=code,
        name=_text(data, "name", max_length=160) or f"{test.name} (copy)",
        department_id=test.department_id,
        specimen_type_id=test.specimen_type_id,
        short_code=None,
        description=test.description,
        alternate_specimens=list(test.alternate_specimens or []),
        tat_routine_minutes=test.tat_routine_minutes,
        tat_stat_minutes=test.tat_stat_minutes,
        patient_preparation=test.patient_preparation,
        is_sensitive=test.is_sensitive,
        loinc_status=LoincStatus.PENDING,
        seed_touched=True,
    )
    db.session.add(copy)
    db.session.flush()
    for parameter in _active_parameters(test):
        new = LabParameter(
            test_id=copy.id,
            code=parameter.code,
            **{f: getattr(parameter, f) for f in _PARAM_FIELDS if f not in ("loinc_code",)},
        )
        new.loinc_status = LoincStatus.PENDING
        db.session.add(new)
        db.session.flush()
        for range_ in parameter.ranges:
            if range_.is_active:
                db.session.add(
                    LabReferenceRange(
                        parameter_id=new.id,
                        status="draft",
                        **{f: getattr(range_, f) for f in _RANGE_FIELDS},
                    )
                )
        if parameter.formula is not None:
            formula = LabFormula(
                parameter_id=new.id,
                method=parameter.formula.method,
                expression=parameter.formula.expression,
                inputs=list(parameter.formula.inputs or []),
                applicability=parameter.formula.applicability,
                applicability_message=parameter.formula.applicability_message,
                required_settings=list(parameter.formula.required_settings or []),
                output_unit=parameter.formula.output_unit,
                output_decimals=parameter.formula.output_decimals,
            )
            db.session.add(formula)
            db.session.flush()
            for case in parameter.formula.test_cases:
                if case.is_active:
                    db.session.add(
                        LabFormulaTestCase(
                            formula_id=formula.id,
                            description=case.description,
                            inputs=case.inputs,
                            expected=case.expected,
                            tolerance=case.tolerance,
                        )
                    )
    for rule in _rules_for("test", test.id):
        if rule.is_active:
            db.session.add(
                LabInterpretationRule(
                    test_id=copy.id,
                    rule_order=rule.rule_order,
                    condition=rule.condition,
                    text=rule.text,
                    severity=rule.severity,
                )
            )
    _audit("lab.test.duplicate", "lab_test", copy.id, actor, after={"from": test.code})
    db.session.commit()
    return copy


def _optional_specimen(value):
    if value in (None, ""):
        return None
    return _specimen(value)


def create_panel(data, actor):
    code = _text(data, "code", required=True, max_length=40)
    if LabTest.query.filter_by(code=code).first() or LabPanel.query.filter_by(code=code).first():
        raise conflict("This code is already used")
    panel = LabPanel(
        code=code,
        name=_text(data, "name", required=True, max_length=160),
        department_id=_department(data.get("department_id")).id,
        specimen_type_id=_optional_specimen(data.get("specimen_type_id")).id
        if data.get("specimen_type_id")
        else None,
        differential=_differential_shape(data.get("differential")),
        description=_text(data, "description", max_length=2000),
        is_sensitive=bool(data.get("is_sensitive", False)),
        display_order=_int(data, "display_order", 0, 100000) or 0,
        seed_touched=True,
    )
    db.session.add(panel)
    db.session.flush()
    if "test_ids" in data:
        _set_members(panel, data["test_ids"])
    _audit("lab.panel.create", "lab_panel", panel.id, actor, after=serialize_panel(panel))
    db.session.commit()
    return panel


def _set_members(panel, test_ids):
    if not isinstance(test_ids, list) or len(set(map(str, test_ids))) != len(test_ids):
        raise unprocessable("Invalid tests", {"test_ids": ["A list of distinct test ids"]})
    existing = {str(member.test_id): member for member in panel.members}
    for order, test_id in enumerate(test_ids, start=1):
        test = db.session.get(LabTest, _uuid(test_id, "test_ids"))
        if test is None:
            raise unprocessable("Unknown test", {"test_ids": [str(test_id)]})
        member = existing.pop(str(test.id), None)
        if member is None:
            member = LabPanelTest(panel_id=panel.id, test_id=test.id)
            db.session.add(member)
        member.display_order = order
        member.is_active = True
    for member in existing.values():
        member.is_active = False
    db.session.flush()
    db.session.expire(panel, ["members"])


def update_panel(panel, data, actor):
    before = serialize_panel(panel)
    if "name" in data:
        panel.name = _text(data, "name", required=True, max_length=160)
    if "description" in data:
        panel.description = _text(data, "description", max_length=2000)
    if "department_id" in data:
        panel.department_id = _department(data["department_id"]).id
    if "specimen_type_id" in data:
        specimen = _optional_specimen(data.get("specimen_type_id"))
        panel.specimen_type_id = specimen.id if specimen else None
    if "differential" in data:
        panel.differential = _differential_shape(data.get("differential"))
    if "display_order" in data:
        panel.display_order = _int(data, "display_order", 0, 100000) or 0
    if "is_sensitive" in data:
        panel.is_sensitive = _bool(data, "is_sensitive")
    if "test_ids" in data:
        _set_members(panel, data["test_ids"])
    _touch(panel, actor)
    db.session.flush()
    _audit(
        "lab.panel.update",
        "lab_panel",
        panel.id,
        actor,
        before=before,
        after=serialize_panel(panel),
    )
    db.session.commit()
    return panel


# --- parameters, ranges, rules, formulas -------------------------------------------


def _validate_value_set(result_type, value_set):
    if result_type in (ResultType.CODED, ResultType.SEMI_QUANTITATIVE, ResultType.TITRE):
        if not isinstance(value_set, list) or not value_set:
            raise unprocessable("Invalid value set", {"value_set": ["List the possible values"]})
        for option in value_set:
            if (
                not isinstance(option, dict)
                or not isinstance(option.get("value"), str)
                or not isinstance(option.get("normal"), bool)
            ):
                raise unprocessable(
                    "Invalid value set",
                    {"value_set": ['Each value: {"value": text, "normal": true/false}']},
                )
        return value_set
    return None


def _delta_problems(parameter):
    """UAT SETUP-1.2: a delta mode needs a positive value and a window."""
    if parameter.delta_mode not in DELTA_MODES:
        return {}
    problems = {}
    if parameter.delta_value is None or parameter.delta_value <= 0:
        problems["delta_value"] = ["A delta check needs a value above 0"]
    if not parameter.delta_window_hours or parameter.delta_window_hours <= 0:
        problems["delta_window_hours"] = ["A delta check needs a window in hours"]
    return problems


def _active_units():
    from app.lab.models import LabUnit

    return {unit.code for unit in LabUnit.query.filter_by(is_active=True)}


def _managed_unit(data, field, required=False):
    """UAT SETUP-1.3: a unit must come from the managed list (exact match)."""
    value = _text(data, field, required=required, max_length=40)
    if value is None:
        return None
    if value not in _active_units():
        raise unprocessable(
            "Choose a unit from the managed list",
            {field: [f"'{value}' is not a managed unit; add it in Lab settings first"]},
        )
    return value


def _apply_parameter_fields(parameter, data):
    if "name" in data:
        parameter.name = _text(data, "name", required=True, max_length=160)
    if "result_type" in data:
        if data["result_type"] not in ResultType.ALL:
            raise unprocessable("Invalid result type", {"result_type": list(ResultType.ALL)})
        parameter.result_type = data["result_type"]
    if "value_set" in data or "result_type" in data:
        parameter.value_set = _validate_value_set(
            parameter.result_type, data.get("value_set", parameter.value_set)
        )
    if "unit" in data:
        parameter.unit = _managed_unit(data, "unit")
    if "ucum" in data:
        parameter.ucum = _text(data, "ucum", max_length=60)
    if "decimals" in data:
        parameter.decimals = _int(data, "decimals", 0, 6)
    if "display_order" in data:
        parameter.display_order = _int(data, "display_order", 0, 10000)
    if "better_direction" in data:
        direction = data.get("better_direction") or "none"
        if direction not in ("none", "lower", "higher", "band"):
            raise unprocessable(
                "Invalid better direction", {"better_direction": ["none, lower, higher or band"]}
            )
        parameter.better_direction = direction
    for field in ("plausibility_low", "plausibility_high", "delta_value"):
        if field in data:
            setattr(parameter, field, _float(data, field))
    if (
        parameter.plausibility_low is not None
        and parameter.plausibility_high is not None
        and parameter.plausibility_low >= parameter.plausibility_high
    ):
        raise unprocessable(
            "Invalid limits", {"plausibility_low": ["Must be below the high limit"]}
        )
    if "delta_mode" in data:
        mode = None if data["delta_mode"] in (None, "", "none") else data["delta_mode"]
        if mode is not None and mode not in DELTA_MODES:
            raise unprocessable("Invalid delta mode", {"delta_mode": ["none, percent or absolute"]})
        parameter.delta_mode = mode
    if "delta_window_hours" in data:
        parameter.delta_window_hours = _int(data, "delta_window_hours", 1, 24 * 365)
    problems = _delta_problems(parameter)
    if problems:
        raise unprocessable("Incomplete delta check", problems)
    if "visibility" in data:
        if data["visibility"] not in ("printed", "hidden"):
            raise unprocessable("Invalid visibility", {"visibility": ["printed or hidden"]})
        parameter.visibility = data["visibility"]
    if "alternate_units" in data:
        parameter.alternate_units = _alternate_units(parameter, data["alternate_units"])


def add_parameter(test, data, actor):
    code = _text(data, "code", required=True, max_length=40)
    if not code.isidentifier() or code.startswith("_") or code in CONTEXT_NAMES:
        raise unprocessable(
            "Invalid code",
            {"code": ["Letters, digits and _ (used as the formula variable name)"]},
        )
    if any(item.code == code for item in test.parameters):
        raise conflict("This test already has a parameter with that code")
    parameter = LabParameter(
        test_id=test.id,
        code=code,
        name=_text(data, "name", required=True, max_length=160),
        display_order=max([p.display_order for p in test.parameters] or [0]) + 10,
    )
    _apply_parameter_fields(parameter, {**data, "result_type": data.get("result_type", "numeric")})
    db.session.add(parameter)
    _touch(test, actor)
    db.session.flush()
    _audit(
        "lab.parameter.create",
        "lab_parameter",
        parameter.id,
        actor,
        after=serialize_parameter(parameter),
    )
    db.session.commit()
    return parameter


def _parameter(parameter_id):
    parameter = db.session.get(LabParameter, _uuid(parameter_id, "parameter_id"))
    if parameter is None:
        raise not_found("Parameter not found")
    return parameter


def update_parameter(parameter_id, data, actor):
    parameter = _parameter(parameter_id)
    before = serialize_parameter(parameter)
    _apply_parameter_fields(parameter, data)
    if "is_active" in data:
        parameter.is_active = _bool(data, "is_active")
    _touch(parameter.test, actor)
    db.session.flush()
    _audit(
        "lab.parameter.update",
        "lab_parameter",
        parameter.id,
        actor,
        before=before,
        after=serialize_parameter(parameter),
    )
    db.session.commit()
    return parameter


def reorder_parameters(test, ordered_ids, actor):
    active = {str(item.id): item for item in _active_parameters(test)}
    if not isinstance(ordered_ids, list) or sorted(map(str, ordered_ids)) != sorted(active):
        raise unprocessable(
            "List every active parameter once", {"parameter_ids": ["Incomplete order"]}
        )
    before = [item.code for item in _active_parameters(test)]
    for index, parameter_id in enumerate(ordered_ids, start=1):
        active[str(parameter_id)].display_order = index * 10
    _touch(test, actor)
    db.session.flush()
    db.session.expire(test, ["parameters"])
    _audit(
        "lab.parameter.reorder",
        "lab_test",
        test.id,
        actor,
        before={"order": before},
        after={"order": [item.code for item in _active_parameters(test)]},
    )
    db.session.commit()
    return test


def _limit_order_errors(parameter, range_):
    """LAB-3 limit order: plausibility < critical < reference < critical < plausibility."""
    errors = []
    pl, ph = parameter.plausibility_low, parameter.plausibility_high
    cl, ch = range_.critical_low, range_.critical_high
    low, high = range_.low, range_.high
    if pl is not None and ph is not None and pl >= ph:
        errors.append(f"{parameter.code}: plausibility_low must be below plausibility_high")
    if cl is not None and ch is not None and cl >= ch:
        errors.append(f"{parameter.code}: critical_low must be below critical_high")
    if cl is not None and low is not None and cl >= low:
        errors.append(f"{parameter.code}: critical_low must be below low")
    if ch is not None and high is not None and ch <= high:
        errors.append(f"{parameter.code}: critical_high must be above high")
    if low is not None and high is not None and low >= high:
        errors.append(f"{parameter.code}: low must be below high")
    if pl is not None:
        marker = cl if cl is not None else low
        if marker is not None and pl >= marker:
            errors.append(f"{parameter.code}: plausibility_low must be below critical_low/low")
        if cl is not None and low is None and pl >= cl:
            errors.append(f"{parameter.code}: plausibility_low must be below critical_low")
    if ph is not None:
        marker = ch if ch is not None else high
        if marker is not None and ph <= marker:
            errors.append(f"{parameter.code}: plausibility_high must be above high/critical_high")
    return errors


def _apply_range_fields(range_, data, parameter=None):
    if "sex" in data:
        if data["sex"] not in SEX:
            raise unprocessable("Invalid sex", {"sex": list(SEX)})
        range_.sex = data["sex"]
    if "age_unit" in data:
        if data["age_unit"] not in AGE_UNITS:
            raise unprocessable("Invalid age unit", {"age_unit": list(AGE_UNITS)})
        range_.age_unit = data["age_unit"]
    if "age_low_value" in data:
        range_.age_low_value = _int(data, "age_low_value", 0, 2000) or 0
    if "age_high_value" in data:
        range_.age_high_value = _int(data, "age_high_value", 1, 2000)
    if range_.age_high_value is not None and range_.age_high_value <= range_.age_low_value:
        raise unprocessable("Invalid age band", {"age_high_value": ["Must be above the lower age"]})
    range_.age_low_days = engine.to_days(range_.age_low_value, range_.age_unit)
    range_.age_high_days = engine.to_days(range_.age_high_value, range_.age_unit)
    if "condition" in data:
        if data["condition"] not in (None, "", "pregnant"):
            raise unprocessable("Invalid condition", {"condition": ["pregnant or empty"]})
        range_.condition = data["condition"] or None
    for field in ("low", "high", "critical_low", "critical_high"):
        if field in data:
            setattr(range_, field, _float(data, field))
    if range_.low is not None and range_.high is not None and range_.low > range_.high:
        raise unprocessable("Invalid range", {"low": ["Must not exceed high"]})
    if (
        range_.critical_low is not None
        and range_.low is not None
        and range_.critical_low > range_.low
    ):
        raise unprocessable("Invalid range", {"critical_low": ["Must not exceed low"]})
    if (
        range_.critical_high is not None
        and range_.high is not None
        and range_.critical_high < range_.high
    ):
        raise unprocessable("Invalid range", {"critical_high": ["Must not be below high"]})
    if "normal_text" in data:
        range_.normal_text = _text(data, "normal_text", max_length=160)
    if "source_note" in data:
        range_.source_note = _text(data, "source_note", max_length=2000)
    if "valid_from" in data:
        try:
            value = data["valid_from"]
            range_.valid_from = date.fromisoformat(value) if value else None
        except (TypeError, ValueError) as exc:
            raise unprocessable("Invalid date", {"valid_from": ["Use YYYY-MM-DD"]}) from exc
    parameter = parameter or getattr(range_, "parameter", None)
    if parameter is not None:
        order_errors = _limit_order_errors(parameter, range_)
        if order_errors:
            raise unprocessable("Invalid limits", {"range": order_errors})


def _check_overlap(parameter, range_):
    for other in parameter.ranges:
        if other is range_ or not other.is_active or other.id == range_.id:
            continue
        if _same_population(other, range_) and _overlaps(other, range_):
            raise _error(
                409,
                "RANGE_OVERLAP",
                "This range overlaps another range for the same sex, age and condition "
                '("any" covers male and female)',
                {"overlaps": str(other.id)},
            )


def add_range(parameter_id, data, actor):
    parameter = _parameter(parameter_id)
    range_ = LabReferenceRange(
        parameter_id=parameter.id, status="draft", sex="any", age_unit="years", age_low_value=0
    )
    _apply_range_fields(range_, {"sex": "any", "age_unit": "years", **data}, parameter)
    _check_overlap(parameter, range_)
    db.session.add(range_)
    _touch(parameter.test, actor)
    db.session.flush()
    _audit(
        "lab.range.create", "lab_reference_range", range_.id, actor, after=serialize_range(range_)
    )
    db.session.commit()
    db.session.expire(parameter, ["ranges"])
    return range_


def update_range(range_id, data, actor):
    range_ = db.session.get(LabReferenceRange, _uuid(range_id, "range_id"))
    if range_ is None:
        raise not_found("Range not found")
    before = serialize_range(range_)
    _apply_range_fields(range_, data, range_.parameter)
    if "is_active" in data:
        range_.is_active = _bool(data, "is_active")
    if range_.is_active:
        _check_overlap(range_.parameter, range_)
    range_.status = "draft"
    range_.approved_by_id = None
    range_.approved_at = None
    _touch(range_.parameter.test, actor)
    db.session.flush()
    _audit(
        "lab.range.update",
        "lab_reference_range",
        range_.id,
        actor,
        before=before,
        after=serialize_range(range_),
    )
    db.session.commit()
    return range_


def _owner(data):
    if data.get("test_id"):
        return "test", _item("test", data["test_id"])
    if data.get("panel_id"):
        return "panel", _item("panel", data["panel_id"])
    raise unprocessable("A rule belongs to a test or a panel", {"test_id": ["Required"]})


def _rule_names(owner_type, owner):
    if owner_type == "test":
        codes = [p.code for p in _active_parameters(owner)]
    else:
        codes = [
            parameter.code
            for member in owner.members
            if member.is_active
            for parameter in _active_parameters(member.test)
        ]
    return engine.rule_names_for(codes)


def _apply_rule_fields(rule, data, names):
    if "condition" in data:
        condition = _text(data, "condition", required=True, max_length=engine.MAX_LENGTH)
        try:
            engine.validate_expression(condition, names)
        except engine.ExpressionError as exc:
            raise unprocessable("Invalid condition", {"condition": [str(exc)]}) from exc
        rule.condition = condition
    if "text" in data:
        rule.text = _text(data, "text", required=True, max_length=2000)
    if "severity" in data:
        if data["severity"] not in ("info", "abnormal", "critical"):
            raise unprocessable("Invalid severity", {"severity": ["info, abnormal or critical"]})
        rule.severity = data["severity"]
    if "rule_order" in data:
        rule.rule_order = _int(data, "rule_order", 0, 10000)


def add_rule(data, actor):
    owner_type, owner = _owner(data)
    rule = LabInterpretationRule(
        test_id=owner.id if owner_type == "test" else None,
        panel_id=owner.id if owner_type == "panel" else None,
        rule_order=len(_rules_for(owner_type, owner.id)) + 1,
    )
    _apply_rule_fields(rule, {"severity": "info", **data}, _rule_names(owner_type, owner))
    if not rule.condition or not rule.text:
        raise unprocessable("A rule needs a condition and a text", {"condition": ["Required"]})
    db.session.add(rule)
    _touch(owner, actor)
    db.session.flush()
    _audit("lab.rule.create", "lab_interpretation_rule", rule.id, actor, after=serialize_rule(rule))
    db.session.commit()
    return rule


def update_rule(rule_id, data, actor):
    rule = db.session.get(LabInterpretationRule, _uuid(rule_id, "rule_id"))
    if rule is None:
        raise not_found("Rule not found")
    owner_type, owner = ("test", rule.test_id) if rule.test_id else ("panel", rule.panel_id)
    owner = _item(owner_type, owner)
    before = serialize_rule(rule)
    _apply_rule_fields(rule, data, _rule_names(owner_type, owner))
    if "is_active" in data:
        rule.is_active = _bool(data, "is_active")
    _touch(owner, actor)
    _audit(
        "lab.rule.update",
        "lab_interpretation_rule",
        rule.id,
        actor,
        before=before,
        after=serialize_rule(rule),
    )
    db.session.commit()
    return rule


def save_formula(parameter_id, data, actor):
    """Create or replace the formula of a calculated parameter; validated now."""
    parameter = _parameter(parameter_id)
    if parameter.result_type != ResultType.CALCULATED:
        raise conflict("Only a calculated parameter has a formula")
    codes = [p.code for p in _active_parameters(parameter.test) if p.id != parameter.id]
    required = data.get("required_settings", [])
    if not isinstance(required, list) or not set(required) <= set(INR_SETTINGS):
        raise unprocessable(
            "Invalid settings", {"required_settings": [f"Use any of {', '.join(INR_SETTINGS)}"]}
        )
    names = set(codes) | CONTEXT_NAMES | set(required)
    expression = _text(data, "expression", required=True, max_length=engine.MAX_LENGTH)
    applicability = _text(data, "applicability", max_length=engine.MAX_LENGTH)
    try:
        tree = engine.validate_expression(expression, names)
        if applicability:
            engine.validate_expression(applicability, names)
    except engine.ExpressionError as exc:
        raise unprocessable("Invalid formula", {"expression": [str(exc)]}) from exc
    used = sorted({node.id for node in _names(tree)} & set(codes))
    formula = parameter.formula
    before = serialize_formula(formula)
    if formula is None:
        formula = LabFormula(parameter_id=parameter.id, version=1)
        db.session.add(formula)
    elif formula.status == "approved":
        formula.version = (formula.version or 1) + 1
    formula.expression = expression
    formula.applicability = applicability
    formula.applicability_message = _text(data, "applicability_message", max_length=200)
    formula.inputs = used
    formula.required_settings = required
    formula.method = _text(data, "method", max_length=60)
    formula.output_unit = _managed_unit(data, "output_unit") or parameter.unit
    formula.output_decimals = _int(data, "output_decimals", 0, 6) or parameter.decimals
    formula.status = "draft"
    _touch(parameter.test, actor)
    db.session.flush()
    db.session.expire(parameter, ["formula"])
    _audit(
        "lab.formula.save",
        "lab_formula",
        formula.id,
        actor,
        before=before,
        after=serialize_formula(formula),
    )
    db.session.commit()
    return formula


def _names(tree):
    import ast

    return [node for node in ast.walk(tree) if isinstance(node, ast.Name)]


def add_test_case(formula_id, data, actor):
    formula = db.session.get(LabFormula, _uuid(formula_id, "formula_id"))
    if formula is None:
        raise not_found("Formula not found")
    inputs = data.get("inputs")
    if not isinstance(inputs, dict) or not inputs:
        raise unprocessable("Invalid test case", {"inputs": ["Give the input values"]})
    for key, value in inputs.items():
        if key == "sex":
            if value not in ("male", "female"):
                raise unprocessable("Invalid test case", {"inputs": ["sex: male or female"]})
        elif key == "condition":
            continue
        elif key == "settings":
            if not isinstance(value, dict):
                raise unprocessable("Invalid test case", {"inputs": ["settings: an object"]})
        elif isinstance(value, bool) or not isinstance(value, (int, float)):
            raise unprocessable("Invalid test case", {"inputs": [f"{key}: a number"]})
    expected = data.get("expected")
    not_number = isinstance(expected, bool) or not isinstance(expected, (int, float))
    if expected is not None and not_number:
        raise unprocessable(
            "Invalid test case", {"expected": ["A number, or null for not calculable"]}
        )
    tolerance = data.get("tolerance", 0.05)
    if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)) or tolerance < 0:
        raise unprocessable("Invalid test case", {"tolerance": ["A number, 0 or more"]})
    case = LabFormulaTestCase(
        formula_id=formula.id,
        description=_text(data, "description", max_length=200),
        inputs=inputs,
        expected=expected,
        tolerance=float(tolerance),
    )
    db.session.add(case)
    parameter = db.session.get(LabParameter, formula.parameter_id)
    _touch(parameter.test, actor)
    db.session.flush()
    _audit("lab.formula.test_case", "lab_formula", formula.id, actor, after=_case_dict(case))
    db.session.commit()
    db.session.expire(formula, ["test_cases"])
    return case


def run_formula_tests(formula_id):
    formula = db.session.get(LabFormula, _uuid(formula_id, "formula_id"))
    if formula is None:
        raise not_found("Formula not found")
    cases = [case for case in formula.test_cases if case.is_active]
    results = engine.run_test_cases(serialize_formula(formula), [_case_dict(c) for c in cases])
    return {
        "passed": bool(results) and all(item["passed"] for item in results),
        "results": [
            {**item, "case": {**item["case"], "id": str(cases[index].id)}}
            for index, item in enumerate(results)
        ],
    }


# --- preview, settings, calibrations ------------------------------------------------


def coag_settings():
    lot = (
        LabCoagCalibration.query.filter_by(is_active=True)
        .order_by(LabCoagCalibration.created_at.desc())
        .first()
    )
    if lot is None:
        return {}
    return {"isi": lot.isi, "mean_normal_pt": lot.mean_normal_pt}


def preview_item(test, data):
    source = data.get("source", "draft")
    if source == "approved":
        version = active_snapshot("test", test.id)
        if version is None:
            raise conflict("This test has no approved version yet")
        snapshot = dict(version["snapshot"])
    else:
        snapshot = build_snapshot(test)
        snapshot["preview_drafts"] = True
    sex = data.get("sex")
    if sex not in ("male", "female"):
        raise unprocessable("Invalid preview", {"sex": ["male or female"]})
    age = data.get("age_years")
    if isinstance(age, bool) or not isinstance(age, (int, float)) or not 0 <= age <= 130:
        raise unprocessable("Invalid preview", {"age_years": ["0 to 130"]})
    values = data.get("values") or {}
    if not isinstance(values, dict):
        raise unprocessable("Invalid preview", {"values": ["An object of parameter values"]})
    clean = {}
    for code, value in values.items():
        if value in (None, ""):
            continue
        if isinstance(value, str):
            try:
                value = float(value)
            except ValueError:
                pass
        clean[str(code)] = value
    result = engine.preview(
        snapshot,
        float(age),
        sex,
        clean,
        condition=data.get("condition") or None,
        settings=coag_settings(),
    )
    result["source"] = source
    result["version_number"] = test.current_version_number if source == "approved" else None
    return result


def get_settings():
    from app.notifications.models import SystemSetting

    keys = [f"lab.{key}" for key in SETTINGS_DEFAULTS]
    rows = {row.key: row.value for row in SystemSetting.query.filter(SystemSetting.key.in_(keys))}
    return {key: rows.get(f"lab.{key}", default) for key, default in SETTINGS_DEFAULTS.items()}


def update_settings(values, actor):
    from app.common.enums import Role
    from app.notifications.models import SystemSetting

    if not isinstance(values, dict) or not values:
        raise unprocessable("Send at least one setting")
    if actor.role == Role.ADMIN and set(values) - set(ADMIN_SETTINGS):
        raise _error(403, "FORBIDDEN", "Admins may change only the self-verification setting")
    errors = {key: ["Unknown setting"] for key in set(values) - set(SETTINGS_DEFAULTS)}
    if "require_separate_verifier" in values and not isinstance(
        values["require_separate_verifier"], bool
    ):
        errors["require_separate_verifier"] = ["Use true or false"]
    if "ldl_method" in values and values["ldl_method"] not in LDL_METHODS:
        errors["ldl_method"] = [f"Use one of: {', '.join(LDL_METHODS)}"]
    if "critical_escalation_minutes" in values:
        minutes = values["critical_escalation_minutes"]
        if isinstance(minutes, bool) or not isinstance(minutes, int) or not 1 <= minutes <= 1440:
            errors["critical_escalation_minutes"] = ["Whole minutes from 1 to 1440"]
    if errors:
        raise unprocessable("Invalid lab settings", errors)
    current = get_settings()
    changed = {key: value for key, value in values.items() if current[key] != value}
    for key, value in changed.items():
        row = SystemSetting.query.filter_by(key=f"lab.{key}").first()
        if row is None:
            db.session.add(SystemSetting(key=f"lab.{key}", value=value, updated_by_id=actor.id))
        else:
            row.value = value
            row.updated_by_id = actor.id
    if changed:
        _audit(
            "lab.settings.update",
            "system_setting",
            None,
            actor,
            before={key: current[key] for key in changed},
            after=changed,
        )
    db.session.commit()
    return get_settings()


def serialize_calibration(item):
    return {
        "id": str(item.id),
        "analyzer": item.analyzer,
        "reagent": item.reagent,
        "reagent_lot": item.reagent_lot,
        "isi": item.isi,
        "mean_normal_pt": item.mean_normal_pt,
        "is_active": item.is_active,
        "created_at": _iso(item.created_at),
    }


def add_calibration(data, actor):
    isi, mnpt = _float(data, "isi"), _float(data, "mean_normal_pt")
    if not isi or isi <= 0 or not mnpt or mnpt <= 0:
        raise unprocessable(
            "Invalid calibration", {"isi": ["Above 0"], "mean_normal_pt": ["Above 0 (seconds)"]}
        )
    item = LabCoagCalibration(
        analyzer=_text(data, "analyzer", required=True, max_length=120),
        reagent=_text(data, "reagent", max_length=120),
        reagent_lot=_text(data, "reagent_lot", required=True, max_length=80),
        isi=isi,
        mean_normal_pt=mnpt,
    )
    db.session.add(item)
    try:
        db.session.flush()
    except Exception as exc:
        db.session.rollback()
        raise conflict("This analyzer and reagent lot already exist") from exc
    _audit(
        "lab.coag_calibration.create",
        "lab_coag_calibration",
        item.id,
        actor,
        after=serialize_calibration(item),
    )
    db.session.commit()
    return item


def set_calibration_active(calibration_id, active, actor):
    item = db.session.get(LabCoagCalibration, _uuid(calibration_id))
    if item is None:
        raise not_found("Calibration not found")
    before = item.is_active
    item.is_active = active
    _audit(
        "lab.coag_calibration.update",
        "lab_coag_calibration",
        item.id,
        actor,
        before={"is_active": before},
        after={"is_active": active},
    )
    db.session.commit()
    return item


# --- LOINC ------------------------------------------------------------------------------


def serialize_loinc(term):
    return {
        "loinc_num": term.loinc_num,
        "long_common_name": term.long_common_name,
        "component": term.component,
        "property": term.property,
        "time_aspect": term.time_aspect,
        "system": term.system,
        "scale": term.scale,
        "method": term.method,
        "status": term.status,
    }


def search_loinc(q, limit=25):
    """Picker search. Rows with an EXTERNAL_COPYRIGHT_NOTICE are excluded (their
    content is third-party copyrighted and the licence restricts reuse)."""
    query = LoincTerm.query.filter(
        or_(
            LoincTerm.external_copyright_notice.is_(None),
            LoincTerm.external_copyright_notice == "",
        )
    )
    if q:
        terms = [term for term in q.split() if term][:5]
        for term in terms:
            like = f"%{term}%"
            query = query.filter(
                or_(
                    LoincTerm.loinc_num.ilike(like),
                    LoincTerm.long_common_name.ilike(like),
                    LoincTerm.component.ilike(like),
                )
            )
    return query.order_by(LoincTerm.loinc_num).limit(max(1, min(limit, 100))).all()


def set_loinc(item_type, item_id, loinc_num, actor):
    """Manual pick from the imported table (status ``manual``)."""
    if item_type == "parameter":
        item = _parameter(item_id)
        owner = item.test
    else:
        item = _item(item_type, item_id)
        owner = item
    before = {"loinc_code": item.loinc_code, "loinc_status": item.loinc_status}
    if loinc_num:
        term = db.session.get(LoincTerm, str(loinc_num))
        if term is None:
            raise unprocessable(
                "Unknown LOINC number", {"loinc_num": ["Not in the imported table"]}
            )
        if term.external_copyright_notice:
            raise unprocessable(
                "This LOINC term carries a third-party copyright notice and is excluded",
                {"loinc_num": ["Excluded"]},
            )
        item.loinc_code, item.loinc_status = term.loinc_num, LoincStatus.MANUAL
    else:
        item.loinc_code, item.loinc_status = None, LoincStatus.PENDING
    _touch(owner, actor)
    _audit(
        f"lab.{item_type}.loinc",
        f"lab_{item_type}",
        item.id,
        actor,
        before=before,
        after={"loinc_code": item.loinc_code, "loinc_status": item.loinc_status},
    )
    db.session.commit()
    return item


def loinc_status():
    from app.notifications.models import SystemSetting

    meta = SystemSetting.query.filter_by(key="lab.loinc_import").first()
    count = LoincTerm.query.count()
    counts = {}
    for model in (LabTest, LabPanel, LabParameter):
        for status in LoincStatus.ALL:
            found = model.query.filter_by(loinc_status=status).count()
            counts[status] = counts.get(status, 0) + found
    info = (meta.value or {}) if meta else {}
    return {
        "imported": count > 0,
        "term_count": count,
        "version": info.get("version"),
        "imported_at": info.get("imported_at"),
        "excluded_copyright_rows": info.get("excluded_copyright_rows"),
        "item_counts": counts,
        "notice": LOINC_NOTICE,
    }


LOINC_NOTICE = (
    "This material contains content from LOINC® (http://loinc.org). LOINC is copyright © "
    "Regenstrief Institute, Inc. and the Logical Observation Identifiers Names and Codes "
    "(LOINC) Committee and is available at no cost under the license at "
    "http://loinc.org/license. LOINC® is a registered United States trademark of "
    "Regenstrief Institute, Inc."
)


# --- lists --------------------------------------------------------------------------------


def catalog_query(filters):
    """Tests and panels together, filtered (for the catalog list)."""
    items = []
    priced_ids = priced_service_ids()
    kinds = filters.get("kind")
    if kinds in (None, "", "test"):
        query = LabTest.query
        if filters.get("specimen_type_id"):
            query = query.filter(
                LabTest.specimen_type_id == _uuid(filters["specimen_type_id"], "specimen_type_id")
            )
        for test in query.all():
            row = serialize_test(test, priced_ids=priced_ids)
            row["validation"] = validation_report(test)
            items.append(row)
    if kinds in (None, "", "panel") and not filters.get("specimen_type_id"):
        for panel in LabPanel.query.all():
            row = serialize_panel(panel, priced_ids=priced_ids)
            row["validation"] = validation_report(panel)
            items.append(row)
    q = (filters.get("q") or "").strip().lower()
    if q:
        items = [
            i
            for i in items
            if q in i["name"].lower()
            or q in i["code"].lower()
            or q in (i.get("loinc_code") or "").lower()
        ]
    if filters.get("department_id"):
        items = [
            i
            for i in items
            if i["department"] and i["department"]["id"] == filters["department_id"]
        ]
    status = filters.get("status")
    if status in WorkflowStatus.ALL:
        items = [i for i in items if i["workflow_status"] == status]
    elif status == "inactive":
        items = [i for i in items if not i["is_active"]]
    elif status == "range_required":
        items = [i for i in items if i["range_required"]]
    elif status == "needs_price":
        items = [i for i in items if i["needs_price"]]
    elif status == "validation_errors":
        items = [i for i in items if i["validation"]["errors"]]
    elif status == "validation_warnings":
        items = [i for i in items if i["validation"]["warnings"]]
    elif status == "needs_attention":
        items = [
            i
            for i in items
            if (
                i["workflow_status"] != WorkflowStatus.APPROVED
                and (i["validation"]["errors"] or i["validation"]["warnings"])
            )
            or (i["kind"] == "test" and i["has_approved_version"] and i["needs_price"])
        ]
    if filters.get("sensitive") in ("true", "false"):
        items = [i for i in items if i["is_sensitive"] == (filters["sensitive"] == "true")]
    if filters.get("loinc_status") in LoincStatus.ALL:
        items = [i for i in items if i["loinc_status"] == filters["loinc_status"]]
    if filters.get("has_approved_version") in ("true", "false"):
        wanted = filters["has_approved_version"] == "true"
        items = [i for i in items if i["has_approved_version"] == wanted]
    items.sort(
        key=lambda i: (
            (i["department"] or {}).get("name", ""),
            i["kind"],
            i.get("display_order", 0),
            i["name"],
        )
    )
    return items


def _approved_snapshots(keys):
    """{(item_type, item_id, version): snapshot} for the given approved versions."""
    ids = {_uuid(item_id) for _, item_id, _ in keys}
    if not ids:
        return {}
    rows = LabCatalogVersion.query.filter(LabCatalogVersion.item_id.in_(ids)).all()
    return {
        (row.item_type, str(row.item_id), row.version_number): row.snapshot
        for row in rows
        if (row.item_type, str(row.item_id), row.version_number) in keys
    }


def _pregnancy_sensitive_items(items):
    """UAT round 2: which orderable items need a pregnancy status (a test with a
    pregnancy-specific range or a formula reading ``pregnant``; a panel when one
    of its pinned members does)."""
    keys = {(i["kind"], i["id"], i["current_version_number"]) for i in items}
    snapshots = _approved_snapshots(keys)
    members = {
        ("test", member["test_id"], member.get("version_number"))
        for (kind, _, _), snapshot in snapshots.items()
        if kind == "panel"
        for member in (snapshot or {}).get("members", [])
    }
    snapshots.update(_approved_snapshots(members))
    result = {}
    for kind, item_id, number in keys:
        snapshot = snapshots.get((kind, item_id, number))
        if kind == "panel":
            result[item_id] = any(
                engine.pregnancy_sensitive(
                    snapshots.get(("test", m["test_id"], m.get("version_number")))
                )
                for m in (snapshot or {}).get("members", [])
            )
        else:
            result[item_id] = engine.pregnancy_sensitive(snapshot)
    return result


def doctor_search(q=None, department_id=None, specimen_type_id=None):
    """Orderable tests and panels only, without ranges, formulas or rules."""
    results = []
    orderable = [
        item
        for item in catalog_query(
            {"q": q, "department_id": department_id, "specimen_type_id": specimen_type_id}
        )
        if item["orderable"]
    ]
    sensitive = _pregnancy_sensitive_items(orderable)
    for item in orderable:
        results.append(
            {
                "id": item["id"],
                "kind": item["kind"],
                "code": item["code"],
                "name": item["name"],
                "department": (item["department"] or {}).get("name"),
                "specimen_type": (item.get("specimen_type") or {}).get("name"),
                "tat_routine_minutes": item.get("tat_routine_minutes"),
                "tat_stat_minutes": item.get("tat_stat_minutes"),
                "is_sensitive": item["is_sensitive"],
                "patient_preparation": item.get("patient_preparation"),
                "version_number": item["current_version_number"],
                "loinc_code": item.get("loinc_code"),
                "pregnancy_sensitive": sensitive.get(item["id"], False),
            }
        )
    return results


def _fold_unit(value):
    return value.translate(_UNIT_FOLD).lower().replace(" ", "")


def create_unit(data, actor):
    """UAT SETUP-1.3: add a unit to the managed list (lab manager or admin).

    Refuses look-alike characters (the digit 1 for l, zero for O) and near
    duplicates of an existing unit, so a typo cannot become a "valid" unit.
    """
    from app.lab.models import LabUnit

    code = _text(data, "code", required=True, max_length=40)
    if not _UNIT_ALLOWED.match(code):
        raise unprocessable(
            "Invalid unit",
            {"code": ["Use Latin letters, digits, µ, ×, superscripts and / % ^ . * - ( )"]},
        )
    if _UNIT_LOOKALIKE.search(code):
        raise unprocessable(
            "Invalid unit",
            {"code": ["Looks like a typo: a digit 1 or 0 where a letter l or O belongs"]},
        )
    if LabUnit.query.filter_by(code=code).first() is not None:
        raise conflict("This unit is already in the list")
    folded = _fold_unit(code)
    for existing in LabUnit.query.all():
        if _fold_unit(existing.code) == folded:
            raise conflict(
                f"This looks like the existing unit '{existing.code}'",
                {"code": "LAB_UNIT_LOOKALIKE", "existing": existing.code},
            )
    unit = LabUnit(
        code=code,
        ucum=_text(data, "ucum", max_length=60),
        description=_text(data, "description", max_length=160),
    )
    db.session.add(unit)
    db.session.flush()
    _audit(
        "lab.unit.create",
        "lab_unit",
        unit.id,
        actor,
        after={"code": unit.code, "ucum": unit.ucum, "description": unit.description},
    )
    db.session.commit()
    return {"code": unit.code, "ucum": unit.ucum, "description": unit.description}


def reference_data():
    from app.lab.models import LabUnit, LabUnitConversion

    return {
        "departments": [
            {"id": str(d.id), "code": d.code, "name": d.name, "is_active": d.is_active}
            for d in LabDepartment.query.order_by(LabDepartment.display_order, LabDepartment.name)
        ],
        "specimen_types": [
            {"id": str(s.id), "code": s.code, "name": s.name, "container": s.container}
            for s in LabSpecimenType.query.order_by(LabSpecimenType.name)
            if s.is_active
        ],
        "units": [
            {"code": u.code, "ucum": u.ucum, "description": u.description}
            for u in LabUnit.query.order_by(LabUnit.code)
            if u.is_active
        ],
        "conversions": [
            {
                "analyte": c.analyte,
                "from_unit": c.from_unit,
                "to_unit": c.to_unit,
                "factor": c.factor,
                "offset": c.offset,
            }
            for c in LabUnitConversion.query.order_by(LabUnitConversion.analyte)
        ],
        "result_types": list(ResultType.ALL),
        "formula_settings": list(INR_SETTINGS),
    }


def version_history(item_type, item_id):
    item = _item(item_type, item_id)
    versions = (
        LabCatalogVersion.query.filter_by(item_type=item_type, item_id=item.id)
        .order_by(LabCatalogVersion.version_number.desc())
        .all()
    )
    rows = [serialize_version(version) for version in versions]
    draft_changes = []
    if versions and item.workflow_status != WorkflowStatus.APPROVED:
        draft_changes = diff(versions[0].snapshot, build_snapshot(item))
    return {
        "versions": rows,
        "draft_changes": draft_changes,
        "workflow_status": item.workflow_status,
    }


def version_diff(item_type, item_id, from_version, to_version=None):
    old = get_version(item_type, item_id, from_version)
    if old is None:
        raise not_found("Version not found")
    if to_version is None:
        new_snapshot = build_snapshot(_item(item_type, item_id))
    else:
        new = get_version(item_type, item_id, to_version)
        if new is None:
            raise not_found("Version not found")
        new_snapshot = new["snapshot"]
    return {"changes": diff(old["snapshot"], new_snapshot)}


def approvals_queue():
    pending = WorkflowStatus.PENDING_APPROVAL
    items = [
        *[serialize_test(t) for t in LabTest.query.filter_by(workflow_status=pending)],
        *[serialize_panel(p) for p in LabPanel.query.filter_by(workflow_status=pending)],
    ]
    for item in items:
        model = LabTest if item["kind"] == "test" else LabPanel
        obj = db.session.get(model, _uuid(item["id"]))
        item["validation"] = validation_report(obj)
        item["changes"] = (
            version_diff(item["kind"], obj.id, obj.current_version_number)["changes"]
            if obj.current_version_number
            else None
        )
    return items
