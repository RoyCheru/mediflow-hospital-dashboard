"""Patient health trends: conditions, observations, panels, targets and care gaps."""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone
from uuid import UUID, uuid4

from sqlalchemy import or_

from app.common.audit import record_audit
from app.common.base import as_utc, utcnow
from app.common.enums import Role, UserStatus
from app.common.errors import conflict, forbidden, not_found, unprocessable
from app.common.time import (
    hospital_local_datetime,
    hospital_today,
    hospital_tz,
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

    if user is None or user.role != Role.DOCTOR:
        raise forbidden()
    patient = db.session.get(PatientProfile, _uuid(patient_id))
    if patient is None:
        raise not_found("Patient not found")
    # TRD-14: only doctors who may open the patient's record can see trends.
    assert_can_view_clinical(user, patient.id)
    return patient


def _number(value, field):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise unprocessable("Invalid number", {field: ["Must be a number"]})
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise unprocessable("Invalid number", {field: ["Must be a number"]}) from exc
    if not math.isfinite(number):
        raise unprocessable("Invalid number", {field: ["Must be a finite number"]})
    return number


def _integer(value, field):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise unprocessable("Invalid whole number", {field: ["Must be a whole number"]})
    if isinstance(value, float) and not value.is_integer():
        raise unprocessable("Invalid whole number", {field: ["Must be a whole number"]})
    try:
        if isinstance(value, str) and any(char in value.lower() for char in ".e"):
            raise ValueError
        return int(value)
    except (TypeError, ValueError) as exc:
        raise unprocessable("Invalid whole number", {field: ["Must be a whole number"]}) from exc


def _validate_range(low, high, field="target_low"):
    if low is not None and high is not None and low > high:
        raise unprocessable(
            "Target low cannot be greater than target high",
            {field: ["Must be less than or equal to target_high"]},
        )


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
    record_audit(
        "trends.conditions_read",
        "patient",
        patient.id,
        actor=user,
        after={"count": len(items)},
    )
    db.session.commit()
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
    if "name" in data:
        name = (data.get("name") or "").strip()
        if not name:
            raise unprocessable("Condition name is required", {"name": ["Required"]})
        item.name = name[:160]
    if "code" in data:
        item.code = (data.get("code") or "").strip()[:40] or None
    if "onset_date" in data:
        item.onset_date = _parse_date(data.get("onset_date"), "onset_date")
    if "status" in data:
        status = data.get("status")
        if status not in CONDITION_STATUSES:
            raise unprocessable("Invalid condition status", {"status": list(CONDITION_STATUSES)})
        previous_status = item.status
        item.status = status
        if status == "resolved":
            item.resolved_at = item.resolved_at or utcnow()
            item.resolved_by_id = actor.id
            if previous_status != "resolved":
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


PREGNANCY_DAYS = 280
PREGNANCY_MAX_AGE_DAYS = 42 * 7
PREGNANCY_DATE_TOLERANCE_DAYS = 14


def _pregnancies_for(patient):
    items = (
        PregnancyRecord.query.filter_by(patient_id=patient.id)
        .order_by(PregnancyRecord.created_at.desc())
        .all()
    )
    return [serialize_pregnancy(item) for item in items]


def list_pregnancies(patient_id, user):
    patient = _patient_or_403(patient_id, user)
    items = _pregnancies_for(patient)
    record_audit(
        "trends.pregnancies_read",
        "patient",
        patient.id,
        actor=user,
        after={"count": len(items)},
    )
    db.session.commit()
    return items


def _validate_pregnancy_dates(lmp, edd):
    today = hospital_today()
    if lmp > today:
        raise unprocessable(
            "Last menstrual period cannot be in the future",
            {"last_menstrual_period": ["Must be today or earlier"]},
        )
    if (today - lmp).days > PREGNANCY_MAX_AGE_DAYS:
        raise unprocessable(
            "Last menstrual period is more than 42 weeks ago; update or end the pregnancy record",
            {"last_menstrual_period": ["More than 42 weeks ago"]},
        )
    expected = lmp + timedelta(days=PREGNANCY_DAYS)
    if abs((expected - edd).days) > PREGNANCY_DATE_TOLERANCE_DAYS:
        raise unprocessable(
            "Last menstrual period and estimated due date are inconsistent; "
            "give one or correct both dates",
            {"estimated_due_date": ["Conflicts with the last menstrual period"]},
        )


def _assert_single_active_pregnancy(patient_id, exclude_id=None):
    query = PregnancyRecord.query.filter_by(patient_id=patient_id, status="active")
    if exclude_id is not None:
        query = query.filter(PregnancyRecord.id != exclude_id)
    if query.first() is not None:
        raise conflict(
            "An active pregnancy record already exists for this patient",
            {"code": "PREGNANCY_ALREADY_ACTIVE"},
        )


def create_pregnancy(patient_id, data, actor):
    patient = _patient_or_403(patient_id, actor)
    lmp = _parse_date(data.get("last_menstrual_period"), "last_menstrual_period")
    edd = _parse_date(data.get("estimated_due_date"), "estimated_due_date")
    if lmp is None and edd is None:
        raise unprocessable("Give the last menstrual period or the estimated due date")
    if lmp is None:
        lmp = edd - timedelta(days=PREGNANCY_DAYS)
    if edd is None:
        edd = lmp + timedelta(days=PREGNANCY_DAYS)
    _validate_pregnancy_dates(lmp, edd)
    _assert_single_active_pregnancy(patient.id)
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
    lmp = item.last_menstrual_period
    edd = item.estimated_due_date
    lmp_given = "last_menstrual_period" in data
    edd_given = "estimated_due_date" in data
    if lmp_given or edd_given:
        if lmp_given and edd_given:
            lmp = _parse_date(data.get("last_menstrual_period"), "last_menstrual_period")
            edd = _parse_date(data.get("estimated_due_date"), "estimated_due_date")
        elif lmp_given:
            lmp = _parse_date(data.get("last_menstrual_period"), "last_menstrual_period")
            if lmp is not None:
                edd = lmp + timedelta(days=PREGNANCY_DAYS)
            elif edd is not None:
                lmp = edd - timedelta(days=PREGNANCY_DAYS)
        else:
            edd = _parse_date(data.get("estimated_due_date"), "estimated_due_date")
            if edd is not None:
                lmp = edd - timedelta(days=PREGNANCY_DAYS)
            elif lmp is not None:
                edd = lmp + timedelta(days=PREGNANCY_DAYS)
        if lmp is None and edd is None:
            raise unprocessable("Give the last menstrual period or the estimated due date")
        if lmp is None:
            lmp = edd - timedelta(days=PREGNANCY_DAYS)
        if edd is None:
            edd = lmp + timedelta(days=PREGNANCY_DAYS)
    status = data.get("status")
    if status is not None and status not in ("active", "delivered", "ended"):
        raise unprocessable("Invalid pregnancy status", {"status": ["active, delivered or ended"]})
    final_status = status if status is not None else item.status
    if final_status == "active":
        _validate_pregnancy_dates(lmp, edd)
        _assert_single_active_pregnancy(item.patient_id, exclude_id=item.id)
    item.last_menstrual_period = lmp
    item.estimated_due_date = edd
    if status is not None:
        item.status = status
        if status != "active":
            item.ended_at = utcnow()
            item.ended_by_id = actor.id
        else:
            item.ended_at = None
            item.ended_by_id = None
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
    items = query.order_by(ClinicalEvent.date.desc()).all()
    record_audit(
        "trends.events_read",
        "patient",
        patient.id,
        actor=user,
        after={"count": len(items)},
    )
    db.session.commit()
    return [serialize_event(item) for item in items]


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
    visit_id = data.get("visit_id")
    if visit_id:
        from app.clinical_records.models import Visit

        visit = db.session.get(Visit, _uuid(visit_id, "visit_id"))
        if visit is None or visit.patient_id != patient.id:
            raise unprocessable(
                "Visit does not belong to this patient", {"visit_id": ["Unknown visit"]}
            )
        visit_id = visit.id
    item = record_event(patient.id, event_type, text, when, visit_id, actor)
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
        item.status = "final"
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
    # A vital removed from the visit must stop appearing as a current vital.
    desired = {item.source_id for item in made}
    existing = Observation.query.filter(
        Observation.source_id.like(f"visit:{visit.id}:%"),
        Observation.status == "final",
    ).all()
    for observation in existing:
        if observation.source_id not in desired:
            observation.status = "entered_in_error"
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
            .order_by(LabResult.parameter_code, LabResult.version_number)
            .all()
        )
        latest_version = {}
        for row in rows:
            latest_version[row.parameter_code] = max(
                latest_version.get(row.parameter_code, 0), row.version_number or 1
            )
        # Capture every released version: older versions become amended history
        # and the latest version stays final.
        for row in rows:
            added = capture_lab_release(item, {row.parameter_code: row})
            for observation in added:
                if (row.version_number or 1) < latest_version[row.parameter_code]:
                    observation.status = "amended"
            result_count += len(added)
    for visit in Visit.query.filter(Visit.vitals.isnot(None)).all():
        visit_count += len(capture_vitals(visit))
    if dry_run:
        db.session.rollback()
        return {
            "lab_observations": result_count,
            "vital_observations": visit_count,
            "dry_run": True,
        }
    reference = uuid4()
    record_audit(
        "trends.backfill",
        "backfill_run",
        reference,
        actor_role="SYSTEM",
        after={
            "reference": str(reference),
            "lab_observations": result_count,
            "vital_observations": visit_count,
        },
    )
    db.session.commit()
    return {
        "lab_observations": result_count,
        "vital_observations": visit_count,
        "dry_run": False,
        "reference": str(reference),
    }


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


def _is_reviewer(actor):
    if actor is None or actor.role != Role.DOCTOR:
        return False
    reviewer = _reviewer()
    return bool(reviewer and str(actor.id) == reviewer["id"])


def _approved_panels():
    """Current approved panel per code (older approved versions are superseded)."""
    rows = (
        MonitoringPanel.query.filter_by(status="approved")
        .order_by(MonitoringPanel.code, MonitoringPanel.version.desc())
        .all()
    )
    latest = {}
    for panel in rows:
        latest.setdefault(panel.code, panel)
    return list(latest.values())


def list_panels(actor, condition_code=None, status=None):
    if actor is None or not (actor.role == Role.ADMIN or _is_reviewer(actor)):
        raise forbidden("Only an admin or the designated clinical reviewer can view panels")
    query = MonitoringPanel.query
    if condition_code:
        query = query.filter(MonitoringPanel.condition_code == condition_code)
    if status:
        query = query.filter(MonitoringPanel.status == status)
    return query.order_by(
        MonitoringPanel.condition_code, MonitoringPanel.code, MonitoringPanel.version.desc()
    ).all()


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
    seen_codes = set()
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
            if item_code in seen_codes:
                raise unprocessable(
                    "Duplicate measurement code in panel items",
                    {"items": [f"Duplicate measurement code: {item_code}"]},
                )
            seen_codes.add(item_code)
            direction = raw.get("better_direction") or "none"
            if direction not in ("lower", "higher", "band", "none"):
                raise unprocessable(
                    "Invalid better direction", {item_code: ["lower, higher, band or none"]}
                )
            target_low = _number(raw.get("target_low"), "target_low")
            target_high = _number(raw.get("target_high"), "target_high")
            _validate_range(target_low, target_high)
            interval_at = _integer(raw.get("interval_at_target_days"), "interval_at_target_days")
            interval_not = _integer(
                raw.get("interval_not_at_target_days"), "interval_not_at_target_days"
            )
            for label, interval in (
                ("interval_at_target_days", interval_at),
                ("interval_not_at_target_days", interval_not),
            ):
                if interval is not None and interval < 1:
                    raise unprocessable(
                        "Interval must be at least 1 day", {label: ["Must be 1 or more"]}
                    )
            threshold = _number(
                raw.get("meaningful_change_threshold"), "meaningful_change_threshold"
            )
            if threshold is not None and threshold <= 0:
                raise unprocessable(
                    "Meaningful change threshold must be greater than 0",
                    {"meaningful_change_threshold": ["Must be greater than 0"]},
                )
            from_week = _integer(
                raw.get("applies_from_gestational_week"), "applies_from_gestational_week"
            )
            if from_week is not None and from_week < 0:
                raise unprocessable(
                    "Gestational week cannot be negative",
                    {"applies_from_gestational_week": ["Must be 0 or more"]},
                )
            display_order = _integer(raw.get("display_order"), "display_order")
            if display_order is None:
                display_order = (index + 1) * 10
            clean_items.append(
                {
                    "measurement_code": item_code[:40],
                    "display_name": display[:160],
                    "unit": (raw.get("unit") or "").strip()[:40] or None,
                    "display_order": display_order,
                    "better_direction": direction,
                    "target_low": target_low,
                    "target_high": target_high,
                    "interval_at_target_days": interval_at,
                    "interval_not_at_target_days": interval_not,
                    "meaningful_change_threshold": threshold,
                    "threshold_unit": (raw.get("threshold_unit") or "").strip()[:40] or None,
                    "applies_from_gestational_week": from_week,
                    "source_note": (raw.get("source_note") or source_note)[:4000],
                    "is_active": bool(raw.get("is_active", True)),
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
    if MonitoringPanel.query.filter_by(code=code).first() is not None:
        raise conflict(
            "A monitoring panel with this code already exists", {"code": "PANEL_CODE_EXISTS"}
        )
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
    if panel.status == "superseded":
        raise conflict("Superseded panels are read-only", {"code": "PANEL_SUPERSEDED"})
    if panel.status == "approved":
        # Approved items are immutable: edits start a new draft version.
        panel = _clone_approved(panel, actor)
    name, code, condition_code, condition_name, source_note, items = _panel_payload(data, panel)
    if code != panel.code:
        existing = MonitoringPanel.query.filter(
            MonitoringPanel.code == code, MonitoringPanel.id != panel.id
        ).first()
        if existing is not None:
            raise conflict(
                "A monitoring panel with this code already exists", {"code": "PANEL_CODE_EXISTS"}
            )
    panel.name = name
    panel.code = code
    panel.condition_code = condition_code
    panel.condition_name = condition_name
    panel.source_note = source_note
    if "items" in data and data.get("items") is not None:
        existing_items = {item.measurement_code: item for item in panel.items}
        incoming_codes = {item["measurement_code"] for item in items}
        for item_data in items:
            current = existing_items.get(item_data["measurement_code"])
            if current is None:
                panel.items.append(MonitoringPanelItem(**item_data))
            else:
                for key, value in item_data.items():
                    setattr(current, key, value)
        for item_code, current in existing_items.items():
            if item_code not in incoming_codes:
                panel.items.remove(current)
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
    if panel.status == "superseded":
        raise conflict("Superseded panels cannot be approved", {"code": "PANEL_SUPERSEDED"})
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
    superseded = (
        MonitoringPanel.query.filter(
            MonitoringPanel.code == panel.code,
            MonitoringPanel.status == "approved",
            MonitoringPanel.id != panel.id,
        )
        .order_by(MonitoringPanel.version.desc())
        .all()
    )
    for previous in superseded:
        previous.status = "superseded"
        if panel.supersedes_id is None:
            panel.supersedes_id = previous.id
    record_audit(
        "trends.panel_approve",
        "monitoring_panel",
        panel.id,
        actor=actor,
        after={
            **serialize_panel(panel),
            "superseded_panel_ids": [str(previous.id) for previous in superseded],
        },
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
    target_low = _number(data.get("target_low"), "target_low")
    target_high = _number(data.get("target_high"), "target_high")
    if target_low is None and target_high is None:
        raise unprocessable(
            "Enter at least one target limit",
            {"target_low": ["Enter a low or high target"]},
        )
    _validate_range(target_low, target_high)
    target = PatientTarget(
        patient_id=patient.id,
        measurement_code=code[:40],
        target_low=target_low,
        target_high=target_high,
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


def _hospital_date(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return as_utc(value).astimezone(hospital_tz()).date()


def _point(observation, previous=None, panel_unit=None):
    value = observation.value_numeric
    range_ = observation.range_snapshot or {}
    unit_differs = bool(
        observation.unit_differs
        or (panel_unit and observation.unit and panel_unit != observation.unit)
    )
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
    if unit_differs:
        if marker is None:
            marker = {
                "unit_changed": False,
                "range_changed": False,
                "method_changed": False,
                "catalog_changed": False,
            }
        marker["unit_differs"] = True
    return {
        "id": str(observation.id),
        "value": value,
        "value_text": observation.value_text,
        "unit": observation.unit,
        "unit_differs": unit_differs,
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
        "sensitive": bool(observation.sensitive),
        "change_marker": marker,
    }


def _user_name(user_id):
    from app.auth.models import User

    user = db.session.get(User, user_id) if user_id else None
    return user.full_name if user else None


def _measurement(patient_id, item, observations, events, pregnancy=None, offset=None):
    panel_unit = item.unit if item and item.unit else None
    points = []
    previous = None
    for observation in observations:
        point = _point(observation, previous, panel_unit)
        points.append(point)
        previous = observation
    final_points = [point for point in points if point["status"] == "final"]
    latest = final_points[-1] if final_points else None
    # Only the trailing same-unit segment may be compared or plotted on one axis;
    # TRD-10: no change or direction is computed across units without conversion.
    comparable = []
    if final_points:
        latest_unit = final_points[-1]["unit"]
        for point in reversed(final_points):
            if point["unit"] != latest_unit:
                break
            comparable.insert(0, point)
    prior = comparable[-2] if len(comparable) > 1 else None
    change_reason = None
    if len(final_points) > 1 and prior is None:
        change_reason = "unit changed"
    target = latest_patient_target(patient_id, item.measurement_code) if item else None
    if target:
        target_low, target_high, origin = target.target_low, target.target_high, "patient"
    elif item:
        target_low, target_high, origin = item.target_low, item.target_high, "panel"
    else:
        target_low, target_high, origin = None, None, "none"
    latest_value = latest["value"] if latest else None
    unit_mismatch = bool(
        item and item.unit and latest and latest["unit"] and item.unit != latest["unit"]
    )
    at_target = None if unit_mismatch else _at_target(latest_value, target_low, target_high)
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
    if not item:
        direction, reason = None, "not configured"
    elif unit_mismatch:
        direction, reason = None, "unit differs from panel unit"
    elif change_reason:
        direction, reason = None, change_reason
    else:
        direction, reason = _direction(comparable, item, target_low, target_high)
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
        due_date = _hospital_date(final_points[-1]["observed_at"]) + timedelta(days=interval)
        due = _iso(hospital_local_datetime(due_date, time.min))
        overdue = due_date < hospital_today()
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
        "comparable_series": comparable,
        "target": {
            "low": target_low,
            "high": target_high,
            "origin": origin,
            "reason": target.reason if target else None,
        },
        "at_target": at_target,
        "change": change,
        "change_reason": change_reason,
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


def _observations_for(patient_id, code, date_from, date_to, include_history):
    query = Observation.query.filter(
        Observation.patient_id == patient_id,
        or_(Observation.measurement_code == code, Observation.display_code == code),
    )
    if not include_history:
        query = query.filter(Observation.status == "final")
    start = _start(date_from)
    end = _end(date_to)
    if start:
        query = query.filter(Observation.observed_at >= start)
    if end:
        query = query.filter(Observation.observed_at < end)
    return query.order_by(Observation.observed_at).all()


def _start(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        target = date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        raise unprocessable("Invalid date", {"from": ["Use YYYY-MM-DD"]}) from exc
    return hospital_local_datetime(target, time.min).astimezone(timezone.utc)


def _end(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        target = date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        raise unprocessable("Invalid date", {"to": ["Use YYYY-MM-DD"]}) from exc
    return hospital_local_datetime(target + timedelta(days=1), time.min).astimezone(timezone.utc)


def _visible_observation(observation, user):
    if not observation.sensitive:
        return True
    return user.role in (Role.LAB_TECHNICIAN, Role.SENIOR_LAB_TECHNOLOGIST, Role.LAB_MANAGER) or (
        observation.ordering_doctor_id == user.id
    )


def _condition_matches(panel, conditions):
    codes = {item.code for item in conditions if item.code}
    names = {item.name.lower() for item in conditions if item.name}
    return panel.condition_code in codes or panel.condition_name.lower() in names


def patient_trends(
    patient_id, user, panel_codes=None, date_from=None, date_to=None, include_history=False
):
    patient = _patient_or_403(patient_id, user)
    conditions = PatientCondition.query.filter_by(patient_id=patient.id, status="active").all()
    pregnancy = active_pregnancy(patient.id)
    approved = [panel for panel in _approved_panels() if _condition_matches(panel, conditions)]
    draft_panels = []
    drafts = (
        MonitoringPanel.query.filter_by(status="draft")
        .order_by(MonitoringPanel.code, MonitoringPanel.version.desc())
        .all()
    )
    seen_drafts = set()
    for panel in drafts:
        if panel.code in seen_drafts or not _condition_matches(panel, conditions):
            continue
        seen_drafts.add(panel.code)
        draft_panels.append(panel)
    if panel_codes:
        wanted = {item.strip() for item in panel_codes.split(",") if item.strip()}
        approved = [panel for panel in approved if panel.code in wanted]
        draft_panels = [panel for panel in draft_panels if panel.code in wanted]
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
            measurement = _measurement(patient.id, item, observations, [], pregnancy)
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
        _measurement(patient.id, None, rows, [], pregnancy) for rows in extra.values()
    ]
    events = []
    event_query = ClinicalEvent.query.filter_by(patient_id=patient.id)
    if start:
        event_query = event_query.filter(ClinicalEvent.date >= start)
    if end:
        event_query = event_query.filter(ClinicalEvent.date < end)
    events = [serialize_event(event) for event in event_query.order_by(ClinicalEvent.date).all()]
    record_audit("trends.read", "patient", patient.id, actor=user, after={"panels": len(panels)})
    db.session.commit()
    return {
        "patient_id": str(patient.id),
        "conditions": [serialize_condition(item) for item in conditions],
        "pregnancies": _pregnancies_for(patient),
        "active_pregnancy": serialize_pregnancy(pregnancy) if pregnancy else None,
        "panels": panels,
        "pending_panels": [serialize_panel(panel, full=False) for panel in draft_panels],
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
    approved_panels = _approved_panels()
    rows = []
    for patient_id in patient_ids:
        conditions = PatientCondition.query.filter_by(patient_id=patient_id, status="active").all()
        panels = [panel for panel in approved_panels if _condition_matches(panel, conditions)]
        pregnancy = active_pregnancy(patient_id)
        for panel in panels:
            for item in panel.items:
                if not item.is_active:
                    continue
                observations = _observations_for(
                    patient_id, item.measurement_code, None, None, False
                )
                # TRD-12: sensitive observations never appear in the due list,
                # even for the ordering doctor.
                observations = [row for row in observations if not row.sensitive]
                measurement = _measurement(patient_id, item, observations, [], pregnancy)
                if measurement and measurement["overdue"]:
                    from app.patients.models import PatientProfile

                    patient = db.session.get(PatientProfile, patient_id)
                    if patient is None:
                        continue
                    due_date = _hospital_date(measurement["next_due"])
                    days = (hospital_today() - due_date).days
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
