"""Patient health trends: conditions, observations, panels, targets and care gaps."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from uuid import UUID, uuid4

from app.common.audit import record_audit
from app.common.base import as_utc, utcnow
from app.common.enums import Role, UserStatus
from app.common.errors import conflict, forbidden, not_found, unprocessable
from app.common.time import (
    hospital_local_datetime,
    hospital_today,
)
from app.extensions import db
from app.scheduling.models import DoctorProfile
from app.trends.models import (
    CONDITION_STATUSES,
    ClinicalEvent,
    MonitoringPanel,
    MonitoringPanelItem,
    Observation,
    PatientCondition,
    PatientTarget,
    PregnancyRecord,
)

CLINICAL_REVIEWER_KEY = "trends.clinical_reviewer_id"
AI_ENABLED_KEY = "trends.ai_summary_enabled"
VITALS = {
    "systolic": ("BP_SYS", "Systolic blood pressure", "mmHg"),
    "diastolic": ("BP_DIA", "Diastolic blood pressure", "mmHg"),
    "weight_kg": ("WEIGHT", "Weight", "kg"),
    "height_cm": ("HEIGHT", "Height", "cm"),
    "temperature": ("TEMP", "Temperature", "°C"),
    "pulse": ("PULSE", "Pulse", "bpm"),
    "respiratory_rate": ("RESP_RATE", "Respiratory rate", "/min"),
    "spo2": ("SPO2", "SpO2", "%"),
}
FLAG_LABEL = {
    "normal": "Normal",
    "low": "Low",
    "high": "High",
    "critical_low": "Critical low",
    "critical_high": "Critical high",
    "abnormal": "Abnormal",
    "none": "—",
}


def _iso(value):
    return as_utc(value).isoformat() if value else None


def _date(value):
    return value.isoformat() if value else None


def _uuid(value, field="id"):
    if isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise unprocessable("Invalid identifier", {field: ["Not a valid id"]}) from exc


def _optional_uuid(value):
    return _uuid(value) if value else None


def _setting(key, default=None):
    from app.notifications.models import SystemSetting

    row = SystemSetting.query.filter_by(key=key).first()
    return row.value if row is not None and row.value is not None else default


def _set_setting(key, value, actor):
    from app.notifications.models import SystemSetting

    row = SystemSetting.query.filter_by(key=key).first()
    if row is None:
        db.session.add(SystemSetting(key=key, value=value, updated_by_id=actor.id))
    else:
        row.value = value
        row.updated_by_id = actor.id


def get_trend_settings():
    reviewer_id = _setting(CLINICAL_REVIEWER_KEY)
    reviewer = None
    if reviewer_id:
        from app.auth.models import User

        user = db.session.get(User, _uuid(reviewer_id))
        if user is not None and user.role == Role.DOCTOR:
            reviewer = {"id": str(user.id), "name": user.full_name}
    return {
        "clinical_reviewer": reviewer,
        "ai_summary_enabled": bool(_setting(AI_ENABLED_KEY, False)),
    }


def doctor_for(user):
    return (
        DoctorProfile.query.filter_by(user_id=user.id).first() if user.role == Role.DOCTOR else None
    )


def _patient_or_403(patient_id, user):
    from app.common.permissions import assert_can_view_clinical
    from app.patients.models import PatientProfile

    patient = db.session.get(PatientProfile, _uuid(patient_id))
    if patient is None:
        raise not_found("Patient not found")
    assert_can_view_clinical(user, patient.id)
    return patient


# --- conditions ---------------------------------------------------------------------------


def serialize_condition(item):
    from app.auth.models import User

    recorder = db.session.get(User, item.recorded_by_id)
    return {
        "id": str(item.id),
        "patient_id": str(item.patient_id),
        "name": item.name,
        "code": item.code,
        "status": item.status,
        "onset_date": _date(item.onset_date),
        "recorded_by": recorder.full_name if recorder else None,
        "resolved_at": _iso(item.resolved_at),
        "created_at": _iso(item.created_at),
    }


def list_conditions(patient_id, user):
    patient = _patient_or_403(patient_id, user)
    items = (
        PatientCondition.query.filter_by(patient_id=patient.id)
        .order_by(PatientCondition.status, PatientCondition.created_at)
        .all()
    )
    return [serialize_condition(item) for item in items]


def _condition_payload(data, required=False):
    name = (data.get("name") or "").strip()
    if required and not name:
        raise unprocessable("Condition name is required", {"name": ["Required"]})
    status = data.get("status", "active")
    if status not in CONDITION_STATUSES:
        raise unprocessable("Invalid condition status", {"status": list(CONDITION_STATUSES)})
    onset = data.get("onset_date")
    if onset:
        try:
            onset = date.fromisoformat(str(onset))
        except ValueError as exc:
            raise unprocessable("Invalid onset date", {"onset_date": ["YYYY-MM-DD"]}) from exc
    return name[:160], (data.get("code") or "").strip()[:40] or None, status, onset


def create_condition(patient_id, data, actor):
    patient = _patient_or_403(patient_id, actor)
    name, code, status, onset = _condition_payload(data, required=True)
    item = PatientCondition(
        patient_id=patient.id,
        name=name,
        code=code,
        status=status,
        onset_date=onset,
        recorded_by_id=actor.id,
        resolved_at=utcnow() if status == "resolved" else None,
        resolved_by_id=actor.id if status == "resolved" else None,
    )
    db.session.add(item)
    db.session.flush()
    record_audit(
        "trends.condition_create",
        "patient_condition",
        item.id,
        actor=actor,
        after={"patient_id": str(patient.id), "name": name, "code": code, "status": status},
    )
    record_event(
        patient.id,
        "diagnosis",
        f"Condition recorded: {name}" + (f" ({code})" if code else ""),
        utcnow(),
        None,
        actor,
    )
    db.session.commit()
    return item


def update_condition(condition_id, data, actor):
    item = db.session.get(PatientCondition, _uuid(condition_id))
    if item is None:
        raise not_found("Condition not found")
    _patient_or_403(item.patient_id, actor)
    before = serialize_condition(item)
    if "name" in data or "code" in data or "onset_date" in data:
        name, code, status, onset = _condition_payload(
            {**serialize_condition(item), **data}, required=True
        )
        item.name, item.code, item.onset_date = name, code, onset
        if "status" in data:
            item.status = status
            if status == "resolved":
                item.resolved_at = item.resolved_at or utcnow()
                item.resolved_by_id = actor.id
                record_event(
                    item.patient_id,
                    "diagnosis",
                    f"Condition resolved: {item.name}",
                    utcnow(),
                    None,
                    actor,
                )
            else:
                item.resolved_at = None
                item.resolved_by_id = None
    record_audit(
        "trends.condition_update",
        "patient_condition",
        item.id,
        actor=actor,
        before=before,
        after=serialize_condition(item),
    )
    db.session.commit()
    return item


# --- pregnancy ----------------------------------------------------------------------------


def gestational_age(pregnancy, on_date=None):
    if pregnancy.last_menstrual_period:
        start = pregnancy.last_menstrual_period
    elif pregnancy.estimated_due_date:
        start = pregnancy.estimated_due_date - timedelta(days=280)
    else:
        return None
    on_date = on_date or hospital_today()
    days = (on_date - start).days
    if days < 0:
        return {"weeks": 0, "days": 0, "total_days": 0, "label": "not started"}
    weeks, rem = divmod(days, 7)
    return {"weeks": weeks, "days": rem, "total_days": days, "label": f"{weeks}+{rem}"}


def serialize_pregnancy(item):
    return {
        "id": str(item.id),
        "patient_id": str(item.patient_id),
        "last_menstrual_period": _date(item.last_menstrual_period),
        "estimated_due_date": _date(item.estimated_due_date),
        "status": item.status,
        "gestational_age": gestational_age(item) if item.status == "active" else None,
        "recorded_by": _user_name(item.recorded_by_id),
        "ended_at": _iso(item.ended_at),
        "note": item.note,
    }


def list_pregnancies(patient_id, user):
    patient = _patient_or_403(patient_id, user)
    items = (
        PregnancyRecord.query.filter_by(patient_id=patient.id)
        .order_by(PregnancyRecord.created_at.desc())
        .all()
    )
    return [serialize_pregnancy(item) for item in items]


def create_pregnancy(patient_id, data, actor):
    patient = _patient_or_403(patient_id, actor)
    lmp = _parse_date(data.get("last_menstrual_period"), "last_menstrual_period")
    edd = _parse_date(data.get("estimated_due_date"), "estimated_due_date")
    if lmp is None and edd is None:
        raise unprocessable("Give the last menstrual period or the estimated due date")
    if lmp is None:
        lmp = edd - timedelta(days=280)
    if edd is None:
        edd = lmp + timedelta(days=280)
    item = PregnancyRecord(
        patient_id=patient.id,
        last_menstrual_period=lmp,
        estimated_due_date=edd,
        status="active",
        recorded_by_id=actor.id,
        note=(data.get("note") or "").strip()[:1000] or None,
    )
    db.session.add(item)
    db.session.flush()
    record_audit(
        "trends.pregnancy_create",
        "pregnancy_record",
        item.id,
        actor=actor,
        after={"patient_id": str(patient.id), "lmp": _date(lmp), "edd": _date(edd)},
    )
    db.session.commit()
    return item


def update_pregnancy(pregnancy_id, data, actor):
    item = db.session.get(PregnancyRecord, _uuid(pregnancy_id))
    if item is None:
        raise not_found("Pregnancy record not found")
    _patient_or_403(item.patient_id, actor)
    before = serialize_pregnancy(item)
    if "last_menstrual_period" in data:
        lmp = _parse_date(data.get("last_menstrual_period"), "last_menstrual_period")
        item.last_menstrual_period = lmp
        if lmp:
            item.estimated_due_date = lmp + timedelta(days=280)
    if "estimated_due_date" in data:
        edd = _parse_date(data.get("estimated_due_date"), "estimated_due_date")
        item.estimated_due_date = edd
        if edd:
            item.last_menstrual_period = edd - timedelta(days=280)
    status = data.get("status")
    if status is not None:
        if status not in ("active", "delivered", "ended"):
            raise unprocessable(
                "Invalid pregnancy status", {"status": ["active, delivered or ended"]}
            )
        item.status = status
        if status != "active":
            item.ended_at = utcnow()
            item.ended_by_id = actor.id
    if "note" in data:
        item.note = (data.get("note") or "").strip()[:1000] or None
    record_audit(
        "trends.pregnancy_update",
        "pregnancy_record",
        item.id,
        actor=actor,
        before=before,
        after=serialize_pregnancy(item),
    )
    db.session.commit()
    return item


def _parse_date(value, field):
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise unprocessable("Invalid date", {field: ["YYYY-MM-DD"]}) from exc


def active_pregnancy(patient_id):
    return (
        PregnancyRecord.query.filter_by(patient_id=patient_id, status="active")
        .order_by(PregnancyRecord.created_at.desc())
        .first()
    )


# --- clinical events ----------------------------------------------------------------------


def serialize_event(item):
    from app.auth.models import User

    recorder = db.session.get(User, item.recorded_by_id) if item.recorded_by_id else None
    return {
        "id": str(item.id),
        "patient_id": str(item.patient_id),
        "type": item.type,
        "text": item.text,
        "date": _iso(item.date),
        "visit_id": str(item.visit_id) if item.visit_id else None,
        "recorded_by": recorder.full_name if recorder else None,
    }


def list_events(patient_id, user, date_from=None, date_to=None):
    patient = _patient_or_403(patient_id, user)
    query = ClinicalEvent.query.filter_by(patient_id=patient.id)
    if date_from:
        query = query.filter(ClinicalEvent.date >= _start(date_from))
    if date_to:
        query = query.filter(ClinicalEvent.date < _end(date_to))
    return [serialize_event(item) for item in query.order_by(ClinicalEvent.date.desc()).all()]


def record_event(patient_id, event_type, text, when=None, visit_id=None, actor=None):
    if event_type not in (
        "visit",
        "medication_start",
        "medication_change",
        "medication_stop",
        "diagnosis",
        "other",
    ):
        raise unprocessable("Invalid clinical event type")
    item = ClinicalEvent(
        patient_id=_uuid(patient_id),
        type=event_type,
        text=text[:2000],
        date=when or utcnow(),
        visit_id=_uuid(visit_id) if visit_id else None,
        recorded_by_id=actor.id if actor else None,
    )
    db.session.add(item)
    return item


def create_event(patient_id, data, actor):
    patient = _patient_or_403(patient_id, actor)
    event_type = data.get("type") or "other"
    text = (data.get("text") or "").strip()
    if not text:
        raise unprocessable("Event text is required", {"text": ["Required"]})
    when = data.get("date")
    if when:
        try:
            when = as_utc(datetime.fromisoformat(str(when).replace("Z", "+00:00")))
        except ValueError as exc:
            raise unprocessable("Invalid date", {"date": ["ISO date and time"]}) from exc
    item = record_event(patient.id, event_type, text, when, data.get("visit_id"), actor)
    db.session.flush()
    record_audit(
        "trends.clinical_event_create",
        "clinical_event",
        item.id,
        actor=actor,
        after=serialize_event(item),
    )
    db.session.commit()
    return item


# --- observations -------------------------------------------------------------------------


def _range_text(snapshot):
    applied = snapshot.get("range") or {}
    text = applied.get("text") or applied.get("normal_text")
    critical = snapshot.get("critical") or {}
    if not text:
        low, high = applied.get("low"), applied.get("high")
        if low is not None and high is not None:
            text = f"{low:g} – {high:g}"
        elif low is not None:
            text = f">= {low:g}"
        elif high is not None:
            text = f"<= {high:g}"
    bits = []
    if critical.get("low") is not None:
        bits.append(f"< {critical['low']:g}")
    if critical.get("high") is not None:
        bits.append(f"> {critical['high']:g}")
    if bits:
        text = f"{text or '—'}; critical {' or '.join(bits)}"
    return text or None


def _snapshot_value(snapshot):
    if snapshot.get("not_performed_reason"):
        return None, f"Not performed ({snapshot['not_performed_reason']})"
    if isinstance(snapshot.get("value"), (int, float)):
        return float(snapshot["value"]), None
    return None, snapshot.get("display_value") or snapshot.get("value")


def capture_lab_release(item, rows, actor=None, amendment=False):
    """Create one observation per released parameter from its immutable snapshot."""
    from app.lab.result_models import ResultStatus

    if amendment:
        Observation.query.filter_by(lab_item_id=item.id, status="final").update(
            {"status": "amended"}, synchronize_session=False
        )
    made = []
    for row in rows.values():
        if not row.snapshot or row.status != ResultStatus.RELEASED:
            continue
        source_id = f"lab_result:{row.id}"
        if Observation.query.filter_by(source_id=source_id).first() is not None:
            continue
        snapshot = row.snapshot
        value, text_value = _snapshot_value(snapshot)
        ordering_doctor = item.order.doctor.user_id if item.order and item.order.doctor else None
        observation = Observation(
            patient_id=item.order.patient_id,
            measurement_code=(snapshot.get("parameter") or {}).get("loinc_code")
            or row.parameter_code,
            display_code=row.parameter_code,
            display_name=row.parameter_name,
            value_numeric=value,
            value_text=text_value,
            unit=snapshot.get("unit"),
            observed_at=as_utc(row.released_at) if row.released_at else utcnow(),
            source="lab_result",
            source_id=source_id,
            visit_id=item.order.visit_id,
            lab_item_id=item.id,
            lab_result_id=row.id,
            status="final",
            flag=snapshot.get("flag"),
            range_snapshot={
                **(snapshot.get("range") or {}),
                "critical": snapshot.get("critical"),
            },
            range_text=_range_text(snapshot),
            catalog_version=(snapshot.get("catalog") or {}).get("version_number"),
            method=(snapshot.get("formula") or {}).get("method"),
            sensitive=item.is_sensitive,
            ordering_doctor_id=ordering_doctor,
            recorded_by_id=_optional_uuid((snapshot.get("performed_by") or {}).get("id")),
            verified_by_id=_optional_uuid((snapshot.get("verified_by") or {}).get("id")),
        )
        db.session.add(observation)
        made.append(observation)
    return made


def _upsert_vital(patient_id, code, name, value, unit, observed_at, visit_id, actor):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number <= 0:
        return None
    source_id = f"visit:{visit_id}:{code}"
    item = Observation.query.filter_by(source_id=source_id).first()
    if item is None:
        item = Observation(
            patient_id=_uuid(patient_id),
            measurement_code=code,
            display_code=code,
            display_name=name,
            value_numeric=number,
            unit=unit,
            observed_at=observed_at,
            source="vitals",
            source_id=source_id,
            visit_id=_uuid(visit_id) if visit_id else None,
            status="final",
            recorded_by_id=actor.id if actor else None,
        )
        db.session.add(item)
    else:
        item.value_numeric = number
        item.unit = unit
        item.observed_at = observed_at
    return item


def capture_vitals(visit, actor=None):
    vitals = visit.vitals or {}
    when = visit.completed_at or visit.started_at or utcnow()
    made = []
    for key, (code, name, unit) in VITALS.items():
        item = _upsert_vital(
            visit.patient_id, code, name, vitals.get(key), unit, when, visit.id, actor
        )
        if item is not None:
            made.append(item)
    weight = vitals.get("weight_kg")
    height = vitals.get("height_cm")
    if weight and height:
        try:
            bmi = float(weight) / ((float(height) / 100) ** 2)
        except (TypeError, ValueError, ZeroDivisionError):
            bmi = None
        if bmi:
            item = _upsert_vital(
                visit.patient_id, "BMI", "BMI", bmi, "kg/m²", when, visit.id, actor
            )
            if item is not None:
                made.append(item)
    return made


def backfill_observations(dry_run=False):
    from app.clinical_records.models import Visit
    from app.lab.order_models import ItemStatus, LabOrderItem
    from app.lab.result_models import LabResult, ResultStatus

    result_count = 0
    visit_count = 0
    items = LabOrderItem.query.filter(
        LabOrderItem.status.in_([ItemStatus.VERIFIED, ItemStatus.AMENDED])
    ).all()
    for item in items:
        rows = (
            LabResult.query.filter_by(item_id=item.id, status=ResultStatus.RELEASED)
            .order_by(LabResult.version_number, LabResult.parameter_code)
            .all()
        )
        latest = {}
        for row in rows:
            current = latest.get(row.parameter_code)
            if current is None or (row.version_number or 1) >= (current.version_number or 1):
                latest[row.parameter_code] = row
        result_count += len(capture_lab_release(item, latest))
    for visit in Visit.query.filter(Visit.vitals.isnot(None)).all():
        visit_count += len(capture_vitals(visit))
    if dry_run:
        db.session.rollback()
        return {
            "lab_observations": result_count,
            "vital_observations": visit_count,
            "dry_run": True,
        }
    record_audit(
        "trends.backfill",
        "observation",
        None,
        after={"lab_observations": result_count, "vital_observations": visit_count},
    )
    db.session.commit()
    return {"lab_observations": result_count, "vital_observations": visit_count, "dry_run": False}


# --- panels and targets -------------------------------------------------------------------


def _reviewer():
    return get_trend_settings().get("clinical_reviewer")


def serialize_panel(panel, full=True):
    data = {
        "id": str(panel.id),
        "code": panel.code,
        "name": panel.name,
        "condition_code": panel.condition_code,
        "condition_name": panel.condition_name,
        "version": panel.version,
        "status": panel.status,
        "source_note": panel.source_note,
        "approved_by": str(panel.approved_by_id) if panel.approved_by_id else None,
        "approved_at": _iso(panel.approved_at),
        "supersedes_id": str(panel.supersedes_id) if panel.supersedes_id else None,
    }
    if full:
        data["items"] = [serialize_panel_item(item) for item in panel.items if item.is_active]
    return data


def serialize_panel_item(item):
    return {
        "id": str(item.id),
        "measurement_code": item.measurement_code,
        "display_name": item.display_name,
        "unit": item.unit,
        "display_order": item.display_order,
        "better_direction": item.better_direction,
        "target_low": item.target_low,
        "target_high": item.target_high,
        "interval_at_target_days": item.interval_at_target_days,
        "interval_not_at_target_days": item.interval_not_at_target_days,
        "meaningful_change_threshold": item.meaningful_change_threshold,
        "threshold_unit": item.threshold_unit,
        "applies_from_gestational_week": item.applies_from_gestational_week,
        "source_note": item.source_note,
    }


def list_panels(condition_code=None, status=None):
    query = MonitoringPanel.query
    if condition_code:
        query = query.filter(MonitoringPanel.condition_code == condition_code)
    if status:
        query = query.filter(MonitoringPanel.status == status)
    return query.order_by(MonitoringPanel.condition_code, MonitoringPanel.version.desc()).all()


def _panel_payload(data, panel=None):
    items = data.get("items")
    name = (data.get("name") or (panel.name if panel else "") or "").strip()
    code = (data.get("code") or (panel.code if panel else "") or "").strip().upper()
    condition_code = (
        data.get("condition_code") or (panel.condition_code if panel else "") or ""
    ).strip()
    condition_name = (
        data.get("condition_name") or (panel.condition_name if panel else "") or ""
    ).strip()
    source_note = (data.get("source_note") or (panel.source_note if panel else "") or "").strip()
    if not all((name, code, condition_code, condition_name, source_note)):
        raise unprocessable("Panel name, code, condition and source note are required")
    clean_items = []
    if items is not None:
        if not isinstance(items, list):
            raise unprocessable("Items must be a list")
        for index, raw in enumerate(items):
            if not isinstance(raw, dict):
                continue
            item_code = (raw.get("measurement_code") or "").strip()
            display = (raw.get("display_name") or item_code).strip()
            if not item_code:
                raise unprocessable("Each panel item needs a measurement code")
            direction = raw.get("better_direction") or "none"
            if direction not in ("lower", "higher", "band", "none"):
                raise unprocessable(
                    "Invalid better direction", {item_code: ["lower, higher, band or none"]}
                )
            clean_items.append(
                {
                    "measurement_code": item_code[:40],
                    "display_name": display[:160],
                    "unit": (raw.get("unit") or "").strip()[:40] or None,
                    "display_order": int(raw.get("display_order") or (index + 1) * 10),
                    "better_direction": direction,
                    "target_low": raw.get("target_low"),
                    "target_high": raw.get("target_high"),
                    "interval_at_target_days": raw.get("interval_at_target_days"),
                    "interval_not_at_target_days": raw.get("interval_not_at_target_days"),
                    "meaningful_change_threshold": raw.get("meaningful_change_threshold"),
                    "threshold_unit": (raw.get("threshold_unit") or "").strip()[:40] or None,
                    "applies_from_gestational_week": raw.get("applies_from_gestational_week"),
                    "source_note": (raw.get("source_note") or source_note)[:4000],
                    "is_active": raw.get("is_active", True),
                }
            )
    return (
        name[:160],
        code[:40],
        condition_code[:40],
        condition_name[:160],
        source_note[:4000],
        clean_items,
    )


def create_panel(data, actor):
    name, code, condition_code, condition_name, source_note, items = _panel_payload(data)
    panel = MonitoringPanel(
        code=code,
        name=name,
        condition_code=condition_code,
        condition_name=condition_name,
        version=1,
        source_note=source_note,
        status="draft",
    )
    for item in items:
        panel.items.append(MonitoringPanelItem(**item))
    db.session.add(panel)
    db.session.flush()
    record_audit(
        "trends.panel_create",
        "monitoring_panel",
        panel.id,
        actor=actor,
        after=serialize_panel(panel),
    )
    db.session.commit()
    return panel


def update_panel(panel_id, data, actor):
    panel = db.session.get(MonitoringPanel, _uuid(panel_id))
    if panel is None:
        raise not_found("Monitoring panel not found")
    if panel.status == "approved":
        # Approved items are immutable: edits start a new draft version.
        panel = _clone_approved(panel, actor)
    name, code, condition_code, condition_name, source_note, items = _panel_payload(data, panel)
    panel.name = name
    panel.code = code
    panel.condition_code = condition_code
    panel.condition_name = condition_name
    panel.source_note = source_note
    if items:
        panel.items.clear()
        for item in items:
            panel.items.append(MonitoringPanelItem(**item))
    record_audit(
        "trends.panel_update",
        "monitoring_panel",
        panel.id,
        actor=actor,
        after=serialize_panel(panel),
    )
    db.session.commit()
    return panel


def _clone_approved(panel, actor):
    latest_version = max(
        item.version for item in MonitoringPanel.query.filter_by(code=panel.code).all()
    )
    clone = MonitoringPanel(
        code=panel.code,
        name=panel.name,
        condition_code=panel.condition_code,
        condition_name=panel.condition_name,
        version=latest_version + 1,
        supersedes_id=panel.id,
        source_note=panel.source_note,
        status="draft",
    )
    for item in panel.items:
        clone.items.append(
            MonitoringPanelItem(
                measurement_code=item.measurement_code,
                display_name=item.display_name,
                unit=item.unit,
                display_order=item.display_order,
                better_direction=item.better_direction,
                target_low=item.target_low,
                target_high=item.target_high,
                interval_at_target_days=item.interval_at_target_days,
                interval_not_at_target_days=item.interval_not_at_target_days,
                meaningful_change_threshold=item.meaningful_change_threshold,
                threshold_unit=item.threshold_unit,
                applies_from_gestational_week=item.applies_from_gestational_week,
                source_note=item.source_note,
                is_active=item.is_active,
            )
        )
    db.session.add(clone)
    db.session.flush()
    record_audit(
        "trends.panel_clone",
        "monitoring_panel",
        clone.id,
        actor=actor,
        after={"from": str(panel.id)},
    )
    return clone


def approve_panel(panel_id, data, actor):
    panel = db.session.get(MonitoringPanel, _uuid(panel_id))
    if panel is None:
        raise not_found("Monitoring panel not found")
    if panel.status == "approved":
        raise conflict("This panel is already approved", {"code": "PANEL_ALREADY_APPROVED"})
    reviewer = _reviewer()
    confirmed = str(data.get("clinician_confirmed") or "").strip()
    if reviewer:
        if actor.id != _uuid(reviewer["id"]):
            raise forbidden("Only the designated clinical reviewer can approve this panel")
    else:
        if actor.role != Role.ADMIN or not confirmed:
            raise forbidden(
                "No clinical reviewer is designated; an admin must confirm a clinician reviewed it"
            )
    panel.status = "approved"
    panel.approved_by_id = actor.id
    panel.approved_at = utcnow()
    panel.approved_note = (data.get("note") or confirmed or "")[:2000] or None
    record_audit(
        "trends.panel_approve",
        "monitoring_panel",
        panel.id,
        actor=actor,
        after=serialize_panel(panel),
    )
    db.session.commit()
    return panel


def latest_patient_target(patient_id, measurement_code):
    return (
        PatientTarget.query.filter_by(
            patient_id=_uuid(patient_id), measurement_code=measurement_code
        )
        .order_by(PatientTarget.created_at.desc())
        .first()
    )


def set_target(patient_id, data, actor):
    patient = _patient_or_403(patient_id, actor)
    code = (data.get("measurement_code") or "").strip()
    reason = (data.get("reason") or "").strip()
    if not code or not reason:
        raise unprocessable("Measurement and reason are required")
    target = PatientTarget(
        patient_id=patient.id,
        measurement_code=code[:40],
        target_low=data.get("target_low"),
        target_high=data.get("target_high"),
        reason=reason[:2000],
        set_by_id=actor.id,
    )
    db.session.add(target)
    db.session.flush()
    record_audit(
        "trends.target_set",
        "patient_target",
        target.id,
        actor=actor,
        after={
            "measurement_code": code,
            "target_low": target.target_low,
            "target_high": target.target_high,
            "reason": reason,
        },
    )
    db.session.commit()
    return target


# --- trends -------------------------------------------------------------------------------


def _at_target(value, low, high):
    if value is None or (low is None and high is None):
        return None
    if low is not None and value < low:
        return False
    if high is not None and value > high:
        return False
    return True


def _direction(points, item, target_low, target_high):
    if len(points) < 2:
        return None, "not enough data"
    direction = item.better_direction if item else "none"
    threshold = item.meaningful_change_threshold if item else None
    if direction == "none" or not threshold:
        return None, "no approved threshold"
    latest = points[-1]["value"]
    previous = points[-2]["value"]
    if latest is None or previous is None:
        return None, "not enough data"
    if direction == "band":
        if target_low is None and target_high is None:
            return None, "no target band"

        def distance(value):
            if target_low is not None and value < target_low:
                return target_low - value
            if target_high is not None and value > target_high:
                return value - target_high
            return 0

        change = distance(previous) - distance(latest)
    else:
        change = latest - previous
    if abs(change) < threshold:
        return "stable", None
    improving = change < 0 if direction == "lower" else change > 0
    label = "improving" if improving else "worsening"
    if len(points) >= 3:
        before = points[-3]["value"]
        if before is not None and previous is not None:
            prior = previous - before
            if abs(prior) >= threshold:
                prior_improving = prior < 0 if direction == "lower" else prior > 0
                if prior_improving != improving and direction != "band":
                    return None, "change direction not consistent"
    return label, None


def _point(observation, previous=None):
    value = observation.value_numeric
    range_ = observation.range_snapshot or {}
    marker = None
    if previous is not None and (
        observation.unit != previous.unit
        or observation.range_text != previous.range_text
        or observation.catalog_version != previous.catalog_version
        or observation.method != previous.method
    ):
        marker = {
            "unit_changed": observation.unit != previous.unit,
            "range_changed": observation.range_text != previous.range_text,
            "method_changed": observation.method != previous.method,
            "catalog_changed": observation.catalog_version != previous.catalog_version,
        }
    return {
        "id": str(observation.id),
        "value": value,
        "value_text": observation.value_text,
        "unit": observation.unit,
        "observed_at": _iso(observation.observed_at),
        "flag": observation.flag,
        "flag_label": FLAG_LABEL.get(observation.flag, observation.flag),
        "range": range_,
        "range_text": observation.range_text,
        "source": observation.source,
        "visit_id": str(observation.visit_id) if observation.visit_id else None,
        "recorded_by": observation.recorded_by_id and _user_name(observation.recorded_by_id),
        "verified_by": observation.verified_by_id and _user_name(observation.verified_by_id),
        "status": observation.status,
        "amended": observation.status == "amended",
        "change_marker": marker,
    }


def _user_name(user_id):
    from app.auth.models import User

    user = db.session.get(User, user_id) if user_id else None
    return user.full_name if user else None


def _measurement(patient_id, item, observations, events, pregnancy=None, offset=None):
    points = []
    previous = None
    for observation in observations:
        point = _point(observation, previous)
        points.append(point)
        previous = observation
    final_points = [point for point in points if point["status"] == "final"]
    latest = final_points[-1] if final_points else None
    prior = final_points[-2] if len(final_points) > 1 else None
    target = latest_patient_target(patient_id, item.measurement_code) if item else None
    if target:
        target_low, target_high, origin = target.target_low, target.target_high, "patient"
    elif item:
        target_low, target_high, origin = item.target_low, item.target_high, "panel"
    else:
        target_low, target_high, origin = None, None, "none"
    latest_value = latest["value"] if latest else None
    at_target = _at_target(latest_value, target_low, target_high)
    change = None
    if latest and prior and latest_value is not None and prior["value"] is not None:
        elapsed = None
        try:
            elapsed = (
                as_utc(datetime.fromisoformat(latest["observed_at"].replace("Z", "+00:00")))
                - as_utc(datetime.fromisoformat(prior["observed_at"].replace("Z", "+00:00")))
            ).days
        except (TypeError, ValueError):
            pass
        change = {
            "value": latest_value - prior["value"],
            "elapsed_days": elapsed,
            "previous_value": prior["value"],
            "previous_at": prior["observed_at"],
        }
    direction, reason = (
        _direction(final_points, item, target_low, target_high)
        if item
        else (None, "not configured")
    )
    interval = None
    if item:
        interval = (
            item.interval_at_target_days
            if at_target is not False
            else item.interval_not_at_target_days
        )
        if at_target is None:
            interval = item.interval_not_at_target_days or item.interval_at_target_days
    due = None
    overdue = False
    never_recorded = False
    if interval and final_points:
        due_dt = as_utc(
            datetime.fromisoformat(final_points[-1]["observed_at"].replace("Z", "+00:00"))
        ) + timedelta(days=interval)
        due = due_dt.isoformat()
        overdue = due_dt < utcnow()
    elif interval:
        never_recorded = True
    age = pregnancy and gestational_age(pregnancy)
    if age and item and item.applies_from_gestational_week is not None:
        if age["weeks"] < item.applies_from_gestational_week:
            return None
    return {
        "measurement_code": item.measurement_code if item else observations[0].measurement_code,
        "display_name": item.display_name
        if item
        else (observations[0].display_name or observations[0].measurement_code),
        "unit": item.unit
        if item and item.unit
        else (observations[0].unit if observations else None),
        "latest": latest,
        "series": points,
        "target": {
            "low": target_low,
            "high": target_high,
            "origin": origin,
            "reason": target.reason if target else None,
        },
        "at_target": at_target,
        "change": change,
        "direction": direction,
        "direction_reason": reason,
        "next_due": due,
        "overdue": overdue,
        "never_recorded": never_recorded,
        "better_direction": item.better_direction if item else "none",
        "threshold": item.meaningful_change_threshold if item else None,
        "threshold_unit": item.threshold_unit if item else None,
        "gestational_age": age,
    }


def _matches(observation, code):
    return observation.measurement_code == code or observation.display_code == code


def _observations_for(patient_id, code, date_from, date_to, include_history):
    query = Observation.query.filter_by(patient_id=patient_id)
    if not include_history:
        query = query.filter(Observation.status == "final")
    start = _start(date_from)
    end = _end(date_to)
    if start:
        query = query.filter(Observation.observed_at >= start)
    if end:
        query = query.filter(Observation.observed_at < end)
    rows = query.order_by(Observation.observed_at).all()
    return [row for row in rows if _matches(row, code)]


def _start(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    target = date.fromisoformat(str(value)[:10])
    return hospital_local_datetime(target, time.min).astimezone(timezone.utc)


def _end(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    target = date.fromisoformat(str(value)[:10])
    return hospital_local_datetime(target + timedelta(days=1), time.min).astimezone(timezone.utc)


def _visible_observation(observation, user):
    if not observation.sensitive:
        return True
    return user.role in (Role.LAB_TECHNICIAN, Role.SENIOR_LAB_TECHNOLOGIST, Role.LAB_MANAGER) or (
        observation.ordering_doctor_id == user.id
    )


def patient_trends(
    patient_id, user, panel_codes=None, date_from=None, date_to=None, include_history=False
):
    patient = _patient_or_403(patient_id, user)
    conditions = PatientCondition.query.filter_by(patient_id=patient.id, status="active").all()
    conditions_codes = {item.code for item in conditions if item.code}
    approved = [
        panel
        for panel in MonitoringPanel.query.filter_by(status="approved")
        .order_by(MonitoringPanel.condition_code, MonitoringPanel.version.desc())
        .all()
        if panel.condition_code in conditions_codes
        or panel.condition_name.lower() in {item.name.lower() for item in conditions}
    ]
    if panel_codes:
        wanted = {item.strip() for item in panel_codes.split(",") if item.strip()}
        approved = [panel for panel in approved if panel.code in wanted]
    panels = []
    seen_codes = set()
    for panel in approved:
        items = []
        for item in panel.items:
            if not item.is_active:
                continue
            observations = _observations_for(
                patient.id, item.measurement_code, date_from, date_to, include_history
            )
            observations = [row for row in observations if _visible_observation(row, user)]
            measurement = _measurement(
                patient.id, item, observations, [], active_pregnancy(patient.id)
            )
            if measurement is not None:
                items.append(measurement)
                seen_codes.add(item.measurement_code)
        panels.append({"panel": serialize_panel(panel), "measurements": items})
    # All measurements not covered by an approved panel remain visible in the
    # "All measurements" selector without inventing targets or intervals.
    all_observations = Observation.query.filter_by(patient_id=patient.id)
    if not include_history:
        all_observations = all_observations.filter(Observation.status == "final")
    start, end = _start(date_from), _end(date_to)
    if start:
        all_observations = all_observations.filter(Observation.observed_at >= start)
    if end:
        all_observations = all_observations.filter(Observation.observed_at < end)
    all_observations = [
        row
        for row in all_observations.order_by(Observation.observed_at).all()
        if _visible_observation(row, user)
    ]
    extra = {}
    for observation in all_observations:
        if (
            observation.measurement_code not in seen_codes
            and observation.display_code not in seen_codes
        ):
            extra.setdefault(observation.measurement_code, []).append(observation)
    extra_measurements = [
        _measurement(patient.id, None, rows, [], active_pregnancy(patient.id))
        for rows in extra.values()
    ]
    events = []
    event_query = ClinicalEvent.query.filter_by(patient_id=patient.id)
    if start:
        event_query = event_query.filter(ClinicalEvent.date >= start)
    if end:
        event_query = event_query.filter(ClinicalEvent.date < end)
    events = [serialize_event(event) for event in event_query.order_by(ClinicalEvent.date).all()]
    pregnancy = active_pregnancy(patient.id)
    record_audit("trends.read", "patient", patient.id, actor=user, after={"panels": len(panels)})
    db.session.commit()
    return {
        "patient_id": str(patient.id),
        "conditions": [serialize_condition(item) for item in conditions],
        "pregnancies": [serialize_pregnancy(item) for item in list_pregnancies(patient.id, user)],
        "active_pregnancy": serialize_pregnancy(pregnancy) if pregnancy else None,
        "panels": panels,
        "all_measurements": extra_measurements,
        "events": events,
    }


def monitoring_due(user, limit=20):
    if user.role != Role.DOCTOR:
        raise forbidden()
    doctor = doctor_for(user)
    if doctor is None:
        return []
    from app.clinical_records.models import Visit

    patient_ids = {
        row[0]
        for row in db.session.query(Visit.patient_id)
        .filter(Visit.doctor_id == doctor.id)
        .distinct()
    }
    rows = []
    for patient_id in patient_ids:
        conditions = PatientCondition.query.filter_by(patient_id=patient_id, status="active").all()
        codes = {item.code for item in conditions if item.code}
        names = {item.name.lower() for item in conditions}
        panels = [
            panel
            for panel in MonitoringPanel.query.filter_by(status="approved").all()
            if panel.condition_code in codes or panel.condition_name.lower() in names
        ]
        for panel in panels:
            for item in panel.items:
                observations = _observations_for(
                    patient_id, item.measurement_code, None, None, False
                )
                observations = [row for row in observations if _visible_observation(row, user)]
                measurement = _measurement(
                    patient_id, item, observations, [], active_pregnancy(patient_id)
                )
                if measurement and measurement["overdue"]:
                    from app.patients.models import PatientProfile

                    patient = db.session.get(PatientProfile, patient_id)
                    if patient is None:
                        continue
                    due = datetime.fromisoformat(measurement["next_due"].replace("Z", "+00:00"))
                    days = (utcnow() - as_utc(due)).days
                    rows.append(
                        {
                            "patient_id": str(patient.id),
                            "patient_name": f"{patient.first_name} {patient.last_name}".strip(),
                            "patient_number": patient.patient_number,
                            "measurement_code": item.measurement_code,
                            "display_name": item.display_name,
                            "days_overdue": max(days, 1),
                            "next_due": measurement["next_due"],
                            "latest": measurement["latest"],
                        }
                    )
    rows.sort(key=lambda row: row["days_overdue"], reverse=True)
    return rows[:limit]


def update_trend_settings(data, actor):
    if "clinical_reviewer_id" in data:
        value = data.get("clinical_reviewer_id")
        if value:
            from app.auth.models import User

            reviewer = db.session.get(User, _uuid(value))
            if (
                reviewer is None
                or reviewer.role != Role.DOCTOR
                or reviewer.status != UserStatus.ACTIVE
            ):
                raise unprocessable(
                    "Choose an active doctor as the clinical reviewer",
                    {"clinical_reviewer_id": ["Not an active doctor"]},
                )
            _set_setting(CLINICAL_REVIEWER_KEY, str(reviewer.id), actor)
        else:
            _set_setting(CLINICAL_REVIEWER_KEY, None, actor)
    if "ai_summary_enabled" in data:
        _set_setting(AI_ENABLED_KEY, bool(data["ai_summary_enabled"]), actor)
    record_audit(
        "trends.settings_update",
        "system_setting",
        None,
        actor=actor,
        after={
            "clinical_reviewer_id": data.get("clinical_reviewer_id"),
            "ai_summary_enabled": data.get("ai_summary_enabled"),
        },
    )
    db.session.commit()
    return get_trend_settings()


def create_external_observation(patient_id, data, actor):
    patient = _patient_or_403(patient_id, actor)
    code = (data.get("measurement_code") or "").strip()
    name = (data.get("display_name") or code).strip()
    if not code:
        raise unprocessable("Measurement code is required")
    observed = data.get("observed_at")
    try:
        observed_at = as_utc(datetime.fromisoformat(str(observed).replace("Z", "+00:00")))
    except (TypeError, ValueError) as exc:
        raise unprocessable("Invalid observation date", {"observed_at": ["ISO date"]}) from exc
    value = data.get("value")
    numeric = None
    text = None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        numeric = float(value)
    elif value not in (None, ""):
        text = str(value)[:500]
    if numeric is None and text is None:
        raise unprocessable("Enter a value")
    source = data.get("source") or "external"
    if source not in ("external", "manual"):
        raise unprocessable("Only external or manual observations can be entered here")
    attachment_id = data.get("attachment_id")
    if attachment_id:
        from app.clinical_records.models import Attachment

        attachment = db.session.get(Attachment, _uuid(attachment_id))
        if attachment is None or attachment.patient_id != patient.id:
            raise unprocessable("Attachment does not belong to this patient")
    item = Observation(
        patient_id=patient.id,
        measurement_code=code[:40],
        display_code=code[:40],
        display_name=name[:160],
        value_numeric=numeric,
        value_text=text,
        unit=(data.get("unit") or "").strip()[:40] or None,
        observed_at=observed_at,
        source=source,
        source_id=f"{source}:{uuid4().hex}",
        status="final",
        source_label=(data.get("source_label") or "").strip()[:160] or None,
        attachment_id=_uuid(attachment_id) if attachment_id else None,
        recorded_by_id=actor.id,
    )
    panel_item = (
        MonitoringPanelItem.query.join(MonitoringPanel)
        .filter(
            MonitoringPanel.status == "approved",
            MonitoringPanelItem.measurement_code == item.measurement_code,
        )
        .first()
    )
    if panel_item and panel_item.unit and item.unit and panel_item.unit != item.unit:
        item.unit_differs = True
    db.session.add(item)
    db.session.flush()
    record_audit(
        "trends.observation_external",
        "observation",
        item.id,
        actor=actor,
        after={
            "patient_id": str(patient.id),
            "measurement_code": code,
            "source": source,
            "unit": item.unit,
            "value": numeric if numeric is not None else text,
        },
    )
    db.session.commit()
    return item
