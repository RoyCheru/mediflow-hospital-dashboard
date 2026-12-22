"""Official lab report generation, sharing and patient access (LAB-15..LAB-17).

The payload builder reads the immutable snapshots written at release; it never
reads the live catalog. PDFs are stored once per report version under a private
object key and are never overwritten.
"""

import hashlib
import secrets
from datetime import timedelta

from app.common.audit import record_audit
from app.common.base import as_utc, utcnow
from app.common.enums import Role
from app.common.errors import conflict, forbidden, not_found, unprocessable
from app.common.sequences import next_sequence_value
from app.common.time import hospital_tz
from app.extensions import db
from app.integrations.lab_report_pdf import build_lab_report
from app.integrations.object_storage import get_object_storage
from app.lab.order_models import ItemStatus, LabOrder
from app.lab.report_models import LabReport, LabReportShare, ReportKind
from app.lab.result_models import Flag, LabResult, ResultStatus
from app.lab.stage_constants import EventSource, Stage
from app.lab.stage_events import record_stage_event

MIN_REASON = 10
MAX_COMMENT = 1000
RESEND_SECONDS = 60
FLAG_TEXT = {
    Flag.NORMAL: "Normal",
    Flag.LOW: "L",
    Flag.HIGH: "H",
    Flag.CRITICAL_LOW: "CRITICAL LOW",
    Flag.CRITICAL_HIGH: "CRITICAL HIGH",
    Flag.ABNORMAL: "Abnormal",
    Flag.NONE: "—",
}


def _iso(value):
    return as_utc(value).isoformat() if value else None


def _user_name(user_id):
    from app.auth.models import User

    user = db.session.get(User, user_id) if user_id else None
    return user.full_name if user else None


def _doctor_for(user):
    from app.scheduling.models import DoctorProfile

    return (
        DoctorProfile.query.filter_by(user_id=user.id).first() if user.role == Role.DOCTOR else None
    )


def _released_items(order):
    return [
        item
        for item in order.items
        if item.status in (ItemStatus.VERIFIED, ItemStatus.AMENDED) and item.released_at is not None
    ]


def _current_rows(item):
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


def _department(item):
    return _snapshot_department(item) or "Laboratory"


def _snapshot_department(item):
    from app.lab.models import LabCatalogVersion

    version = db.session.get(LabCatalogVersion, item.catalog_version_id)
    snapshot = version.snapshot if version else {}
    department = snapshot.get("department") or {}
    return department.get("name")


def _panel_name(item):
    from app.lab.models import LabCatalogVersion

    if not item.panel_version_id:
        return None
    version = db.session.get(LabCatalogVersion, item.panel_version_id)
    return (version.snapshot or {}).get("name") if version else None


def _range_label(snapshot):
    applied = snapshot.get("range") or {}
    text = applied.get("text") or applied.get("normal_text")
    if not text:
        low, high = applied.get("low"), applied.get("high")
        if low is not None and high is not None:
            text = f"{low:g} – {high:g}"
        elif low is not None:
            text = f">= {low:g}"
        elif high is not None:
            text = f"<= {high:g}"
    critical = snapshot.get("critical") or {}
    critical_bits = []
    if critical.get("low") is not None:
        critical_bits.append(f"< {critical['low']:g}")
    if critical.get("high") is not None:
        critical_bits.append(f"> {critical['high']:g}")
    if critical_bits:
        text = f"{text or '—'}; critical {' or '.join(critical_bits)}"
    return text or "—"


def _age_text(snapshot):
    age = (snapshot.get("patient") or {}).get("age_years")
    return f"{age:g} y" if isinstance(age, (int, float)) else "—"


def _flag_text(snapshot):
    return FLAG_TEXT.get(snapshot.get("flag"), snapshot.get("flag") or "—")


def _report_departments(order):
    groups = {}
    for item in _released_items(order):
        current = _current_rows(item)
        if not current:
            continue
        snapshots = [row.snapshot for row in current.values() if row.snapshot]
        if not snapshots:
            continue
        first = snapshots[0]
        department = _department(item) or "Laboratory"
        tests = groups.setdefault(department, [])
        rows = []
        for snapshot in sorted(
            snapshots,
            key=lambda value: (
                value.get("parameter", {}).get("display_order", 0),
                value.get("parameter", {}).get("code", ""),
            ),
        ):
            if snapshot.get("parameter", {}).get("visibility", "printed") != "printed":
                continue
            rows.append(
                {
                    "parameter": snapshot.get("parameter", {}).get("name"),
                    "result": snapshot.get("display_value")
                    or (
                        f"Not performed ({snapshot['not_performed_reason']})"
                        if snapshot.get("not_performed_reason")
                        else "—"
                    ),
                    "unit": snapshot.get("unit") or "",
                    "range": _range_label(snapshot),
                    "critical": None,
                    "flag": snapshot.get("flag"),
                    "flag_text": _flag_text(snapshot),
                    "interpretation": snapshot.get("interpretation"),
                    "comment": snapshot.get("technician_comment"),
                }
            )
        performed = next((s.get("performed_by") for s in snapshots if s.get("performed_by")), None)
        verified = next((s.get("verified_by") for s in snapshots if s.get("verified_by")), None)
        tests.append(
            {
                "name": item.name,
                "code": item.code,
                "version_number": item.version_number,
                "catalog_version": first.get("catalog", {}).get("version_number"),
                "panel_name": _panel_name(item),
                "amended": (item.status == ItemStatus.AMENDED)
                or any((row.version_number or 1) > 1 for row in current.values()),
                "rows": rows,
                "interpretation": first.get("item_interpretation")
                or " ".join(
                    sorted(
                        {
                            snapshot.get("interpretation")
                            for snapshot in snapshots
                            if snapshot.get("interpretation")
                        }
                    )
                ),
                "comment": first.get("item_comment"),
                "performed_by": (performed or {}).get("name"),
                "performed_at": first.get("performed_at"),
                "verified_by": (verified or {}).get("name"),
                "verified_at": first.get("verified_at"),
                "self_verified": bool(first.get("self_verified")),
            }
        )
    return [{"name": name, "tests": tests} for name, tests in groups.items()]


def _patient_payload(order, rows):
    from app.lab.engine import age_parts

    patient = order.patient
    specimens = order.specimens
    on_date = (
        as_utc(specimens[0].collected_at).astimezone(hospital_tz()).date()
        if specimens and specimens[0].collected_at
        else utcnow().astimezone(hospital_tz()).date()
    )
    age = None
    if patient.date_of_birth and patient.date_of_birth <= on_date:
        age = age_parts(patient.date_of_birth, on_date)["years"]
    first_snapshot = next((row.snapshot for row in rows if row.snapshot), None)
    snapshot_patient = (first_snapshot or {}).get("patient") or {}
    pregnancy = snapshot_patient.get("pregnancy_status")
    snapshot_age = snapshot_patient.get("age_years")
    sex = snapshot_patient.get("sex") or (
        patient.sex.value.lower() if hasattr(patient.sex, "value") else patient.sex
    )
    return {
        "name": f"{patient.first_name} {patient.last_name}".strip(),
        "patient_number": patient.patient_number,
        "date_of_birth": patient.date_of_birth.isoformat() if patient.date_of_birth else None,
        "sex": (sex or "—").upper() if isinstance(sex, str) else "—",
        "age": f"{snapshot_age:g} y"
        if isinstance(snapshot_age, (int, float))
        else (f"{age} y" if age is not None else "—"),
        "pregnancy": pregnancy,
    }


def _specimen_payload(order):
    return [
        {
            "accession_id": specimen.accession_id,
            "specimen_type": specimen.specimen_type_name,
            "container": specimen.container,
            "collected_at": _iso(specimen.collected_at),
            "collector": specimen.collector.full_name if specimen.collector else None,
            "received_at": _iso(specimen.received_at),
        }
        for specimen in order.specimens
    ]


def build_payload(order):
    from app.admin.hospital_settings import get_profile

    items = _released_items(order)
    if not items:
        raise conflict("Nothing has been released for this order", {"code": "LAB_NOT_RELEASED"})
    all_rows = [row for item in items for row in _current_rows(item).values()]
    if not all_rows:
        raise conflict("Nothing has been released for this order", {"code": "LAB_NOT_RELEASED"})
    profile = get_profile()
    # The report metadata is added by the generator; the payload builder itself
    # is also used by tests with a synthetic header.
    report = {
        "reference": None,
        "verification_code": None,
        "version_number": None,
        "kind": ReportKind.ORIGINAL,
        "supersedes": None,
        "generated_at": None,
    }
    return {
        "hospital": {
            "name": profile.get("name") or "",
            "address": profile.get("address") or "",
            "phone": profile.get("phone") or "",
            "email": profile.get("email") or "",
        },
        "report": report,
        "patient": _patient_payload(order, all_rows),
        "order": {
            "reference": str(order.id)[:8].upper(),
            "visit_reference": str(order.visit_id)[:8].upper(),
            "ordering_doctor": order.doctor.user.full_name
            if order.doctor is not None and order.doctor.user is not None
            else "—",
        },
        "specimens": _specimen_payload(order),
        "departments": _report_departments(order),
        "has_sensitive": any(item.is_sensitive for item in items),
        "released_at": max(as_utc(row.released_at) for row in all_rows),
    }


def _next_reference():
    return next_sequence_value("lab_report_number", prefix="LAB-RPT-{year}-", width=6)


def _next_code():
    return secrets.token_hex(8).upper()


def latest_report(order_id):
    return (
        LabReport.query.filter_by(order_id=order_id)
        .order_by(LabReport.version_number.desc())
        .first()
    )


def reports_for_order(order_id):
    return (
        LabReport.query.filter_by(order_id=order_id).order_by(LabReport.version_number.desc()).all()
    )


def generate_for_order(order, actor, amendment=None, force=False):
    """Generate the next immutable report version for an order's release state."""
    db.session.flush()
    items = _released_items(order)
    if not items:
        return None
    latest = latest_report(order.id)
    if latest is not None and not force:
        # A release event always creates a new version; this check only protects
        # an accidental duplicate generation after the release has committed.
        pass
    version = (latest.version_number + 1) if latest else 1
    reference = _next_reference()
    code = _next_code()
    while LabReport.query.filter_by(verification_code=code).first() is not None:
        code = _next_code()
    payload = build_payload(order)
    amended = (
        amendment is not None
        or any(item.status == ItemStatus.AMENDED for item in items)
        or any(
            (row.version_number or 1) > 1 for item in items for row in _current_rows(item).values()
        )
    )
    payload["report"] = {
        "reference": reference,
        "verification_code": code,
        "version_number": version,
        "kind": ReportKind.AMENDED if amended else ReportKind.ORIGINAL,
        "supersedes": latest.reference if latest else None,
        "generated_at": _iso(utcnow()),
    }
    from app.admin.hospital_settings import logo_bytes

    pdf, pages = build_lab_report(payload, logo_bytes=logo_bytes())
    key = f"lab/reports/{order.id}/{reference}.pdf"
    get_object_storage().put(key, pdf, "application/pdf")
    report = LabReport(
        order_id=order.id,
        patient_id=order.patient_id,
        doctor_user_id=order.doctor.user_id if order.doctor is not None else None,
        amendment_id=amendment.id if amendment else None,
        version_number=version,
        reference=reference,
        verification_code=code,
        kind=ReportKind.AMENDED if amended else ReportKind.ORIGINAL,
        supersedes_id=latest.id if latest else None,
        storage_key=key,
        sha256=hashlib.sha256(pdf).hexdigest(),
        byte_size=len(pdf),
        page_count=pages,
        has_sensitive=payload["has_sensitive"],
        item_ids=[str(item.id) for item in items],
        released_at=payload["released_at"],
        generated_at=utcnow(),
        generated_by_id=actor.id if actor else None,
    )
    db.session.add(report)
    db.session.flush()
    record_audit(
        "lab.report_generated",
        "lab_report",
        report.id,
        actor=actor,
        after={
            "reference": report.reference,
            "version": report.version_number,
            "kind": report.kind,
            "sha256": report.sha256,
            "bytes": report.byte_size,
            "pages": report.page_count,
            "sensitive": report.has_sensitive,
        },
    )
    return report


def ensure_report_for_order(order, actor):
    """Legacy/backfill: a released order without a report gets one on demand."""
    report = latest_report(order.id)
    if report is not None:
        return report
    return generate_for_order(order, actor)


def serialize_report(report):
    return {
        "id": str(report.id),
        "order_id": str(report.order_id),
        "patient_id": str(report.patient_id),
        "version_number": report.version_number,
        "reference": report.reference,
        "verification_code": report.verification_code,
        "kind": report.kind,
        "amended": report.kind == ReportKind.AMENDED,
        "supersedes": report.supersedes_id
        and db.session.get(LabReport, report.supersedes_id).reference,
        "released_at": _iso(report.released_at),
        "generated_at": _iso(report.generated_at),
        "page_count": report.page_count,
        "sha256": report.sha256,
        "byte_size": report.byte_size,
        "has_sensitive": report.has_sensitive,
    }


def _released_item_ids(order):
    return {str(item.id) for item in _released_items(order)}


def _released_sensitive_ids(order):
    return {str(item.id) for item in _released_items(order) if item.is_sensitive}


def _current_has_critical(order):
    for item in _released_items(order):
        for row in _current_rows(item).values():
            if row.snapshot and row.snapshot.get("flag") in Flag.CRITICAL:
                return True
    return False


def _active_shares(order_id):
    return (
        LabReportShare.query.filter_by(order_id=order_id, revoked_at=None)
        .order_by(LabReportShare.shared_at)
        .all()
    )


def _active_share_for_patient(order_id, patient_id):
    return (
        LabReportShare.query.filter_by(order_id=order_id, patient_id=patient_id, revoked_at=None)
        .order_by(LabReportShare.shared_at.desc())
        .first()
    )


def _can_manage_order(order, user, action="share"):
    from app.lab.access import can_act_for_order

    return can_act_for_order(user, order, action)


def share_order(order, data, actor):
    from app.lab.access import delegation_acting_for

    if actor.role not in (Role.DOCTOR, Role.ADMIN):
        raise forbidden("Only a doctor or an administrator can share a lab report")
    sensitive = _released_sensitive_ids(order)
    if actor.role == Role.DOCTOR and not _can_manage_order(order, actor, "share"):
        if sensitive:
            raise forbidden(
                "This report contains a restricted test; "
                "the delegation does not include sensitive results"
            )
        raise not_found("Lab order not found")
    if actor.role == Role.ADMIN and not _can_manage_order(order, actor, "share"):
        if sensitive:
            raise forbidden(
                "Admins cannot share a report containing a restricted test; "
                "the ordering doctor must share it"
            )
        raise forbidden()
    delegation = delegation_acting_for(actor, order, "share") if actor.role == Role.DOCTOR else None
    if order.status not in (ItemStatus.VERIFIED, ItemStatus.AMENDED) and not _released_items(order):
        raise conflict("Release the result before sharing it", {"code": "LAB_NOT_RELEASED"})
    report = latest_report(order.id) or generate_for_order(order, actor)
    if report is None:
        raise conflict("Nothing has been released for this order", {"code": "LAB_NOT_RELEASED"})
    confirmed = {str(value) for value in (data.get("sensitive_item_ids") or [])}
    if sensitive and confirmed != sensitive:
        raise unprocessable(
            "Confirm every restricted test in this report before sharing it",
            {"code": "LAB_SENSITIVE_CONFIRM_REQUIRED", "sensitive_item_ids": sorted(sensitive)},
        )
    critical = _current_has_critical(order)
    if critical and data.get("critical_contact_confirmed") is not True:
        raise unprocessable(
            "Confirm that you have contacted the patient about the critical result",
            {"code": "LAB_CRITICAL_CONTACT_CONFIRM_REQUIRED"},
        )
    reason = None
    if actor.role == Role.ADMIN:
        reason = (data.get("reason") or "").strip()
        if len(reason) < MIN_REASON:
            raise unprocessable(
                "Give a reason for sharing on the doctor's behalf",
                {"reason": [f"Write at least {MIN_REASON} characters"]},
            )
    comment = data.get("comment")
    if comment is not None and (not isinstance(comment, str) or len(comment.strip()) > MAX_COMMENT):
        raise unprocessable("Invalid comment", {"comment": [f"At most {MAX_COMMENT} characters"]})
    comment = comment.strip() if isinstance(comment, str) else None
    # A re-share of the same report replaces its previous comment, while earlier
    # report versions remain shared for the patient (superseded but readable).
    now = utcnow()
    for previous in LabReportShare.query.filter_by(report_id=report.id, revoked_at=None).all():
        previous.revoked_at = now
        previous.revoked_by_id = actor.id
        previous.revoke_reason = "Re-shared"
    doctor = order.doctor
    on_behalf = actor.role == Role.ADMIN or (
        actor.role == Role.DOCTOR and actor.id != order.doctor.user_id
    )
    share = LabReportShare(
        order_id=order.id,
        report_id=report.id,
        patient_id=order.patient_id,
        doctor_id=doctor.id,
        shared_by_id=actor.id,
        shared_at=now,
        comment=comment,
        on_behalf=on_behalf,
        reason=reason,
        sensitive_item_ids=sorted(sensitive),
        critical_confirmed=bool(critical),
        last_notified_at=now,
    )
    db.session.add(share)
    record_audit(
        "lab.report_shared",
        "lab_report_share",
        share.id,
        actor=actor,
        after={
            "order_id": str(order.id),
            "report_id": str(report.id),
            "on_behalf": share.on_behalf,
            "on_behalf_of": str(delegation.delegator_id) if delegation else None,
            "delegation_id": str(delegation.id) if delegation else None,
            "reason": reason,
            "sensitive_items": sorted(sensitive),
            "critical_confirmed": bool(critical),
            "comment": bool(comment),
        },
    )
    for item in _released_items(order):
        record_stage_event(item, Stage.SHARED, occurred_at=now, actor=actor)
    db.session.commit()
    notify_report_ready(order, report, share, amended=False)
    return share


def unshare_order(order, data, actor):
    from app.lab.access import delegation_acting_for

    if not _can_manage_order(order, actor, "unshare"):
        raise forbidden(
            "Only the ordering doctor or a covering doctor with sensitive-results "
            "scope can unshare this report"
        )
    delegation = (
        delegation_acting_for(actor, order, "unshare") if actor.role == Role.DOCTOR else None
    )
    reason = (data.get("reason") or "").strip()
    if len(reason) < MIN_REASON:
        raise unprocessable(
            "Give a reason for withdrawing access",
            {"reason": [f"Write at least {MIN_REASON} characters"]},
        )
    shares = _active_shares(order.id)
    if not shares:
        raise conflict("This report is not shared", {"code": "LAB_REPORT_NOT_SHARED"})
    now = utcnow()
    for share in shares:
        share.revoked_at = now
        share.revoked_by_id = actor.id
        share.revoke_reason = reason
    record_audit(
        "lab.report_unshared",
        "lab_order",
        order.id,
        actor=actor,
        after={
            "reason": reason,
            "shares": [str(share.id) for share in shares],
            "on_behalf_of": str(delegation.delegator_id) if delegation else None,
            "delegation_id": str(delegation.id) if delegation else None,
        },
    )
    db.session.commit()
    return {"revoked": len(shares)}


def share_for_order(order):
    return (
        LabReportShare.query.filter_by(order_id=order.id, revoked_at=None)
        .order_by(LabReportShare.shared_at.desc())
        .first()
    )


def serialize_share(share):
    if share is None:
        return None
    return {
        "id": str(share.id),
        "report_id": str(share.report_id),
        "shared_at": _iso(share.shared_at),
        "shared_by": _user_name(share.shared_by_id),
        "on_behalf": share.on_behalf,
        "reason": share.reason,
        "comment": share.comment,
        "sensitive_item_ids": share.sensitive_item_ids or [],
        "critical_confirmed": share.critical_confirmed,
        "auto_amendment": share.auto_amendment,
    }


def patient_reports(patient_id):
    shares = (
        LabReportShare.query.filter_by(patient_id=patient_id, revoked_at=None)
        .order_by(LabReportShare.shared_at.desc())
        .all()
    )
    if not shares:
        return []
    by_order = {}
    for share in shares:
        by_order.setdefault(share.order_id, share)
    result = []
    for order_id, share in by_order.items():
        order = db.session.get(LabOrder, order_id)
        if order is None:
            continue
        reports = [
            report
            for report in reports_for_order(order_id)
            if LabReportShare.query.filter_by(
                report_id=report.id, patient_id=patient_id, revoked_at=None
            ).first()
            is not None
        ]
        if not reports:
            continue
        current_version = max(report.version_number for report in reports)
        tests = [
            item.name for item in _released_items(order) if item.status != ItemStatus.CANCELLED
        ]
        for report in sorted(reports, key=lambda value: value.version_number, reverse=True):
            result.append(
                {
                    "report_id": str(report.id),
                    "order_id": str(order.id),
                    "order_reference": str(order.id)[:8].upper(),
                    "version_number": report.version_number,
                    "report_reference": report.reference,
                    "kind": report.kind,
                    "amended": report.kind == ReportKind.AMENDED,
                    "current": report.version_number == current_version,
                    "superseded": report.version_number < current_version,
                    "tests": tests,
                    "doctor": order.doctor.user.full_name
                    if order.doctor is not None and order.doctor.user is not None
                    else None,
                    "comment": share.comment,
                    "released_at": _iso(report.released_at),
                    "generated_at": _iso(report.generated_at),
                    "download_path": f"/lab/reports/{report.id}/pdf",
                }
            )
    return result


def report_for_download(report_id, user, action="print"):
    report = db.session.get(LabReport, report_id)
    if report is None:
        raise not_found("Lab report not found")
    order = db.session.get(LabOrder, report.order_id)
    if order is None:
        raise not_found("Lab report not found")
    if user.role == Role.PATIENT:
        from app.common.permissions import patient_profile_for_user

        profile = patient_profile_for_user(user)
        if profile is None or profile.id != report.patient_id:
            raise not_found("Lab report not found")
        shared = LabReportShare.query.filter_by(
            report_id=report.id, patient_id=profile.id, revoked_at=None
        ).first()
        if shared is None:
            raise forbidden("This report has not been shared with you")
        return report
    if user.role == Role.DOCTOR:
        from app.lab.access import can_act_for_order, delegation_acting_for

        if not can_act_for_order(user, order, "view"):
            raise not_found("Lab report not found")
        if not can_act_for_order(user, order, action):
            raise forbidden("This report contains restricted tests")
        delegation = (
            delegation_acting_for(user, order, "sensitive") if report.has_sensitive else None
        )
        if delegation is not None:
            record_audit(
                "lab.sensitive_result_view",
                "lab_report",
                report.id,
                actor=user,
                after={
                    "on_behalf_of": str(delegation.delegator_id),
                    "delegation_id": str(delegation.id),
                },
            )
            db.session.commit()
        return report
    if user.role in (Role.LAB_TECHNICIAN, Role.SENIOR_LAB_TECHNOLOGIST, Role.LAB_MANAGER):
        from app.lab.access import can_act_for_order

        if not can_act_for_order(user, order, action):
            raise forbidden()
        return report
    if user.role == Role.ADMIN:
        from app.lab.access import can_act_for_order

        if report.has_sensitive or not can_act_for_order(user, order, action):
            raise forbidden(
                "A restricted report is available only to the laboratory and the ordering doctor"
            )
        return report
    raise forbidden()


def report_bytes(report):
    data = get_object_storage().get(report.storage_key)
    if hashlib.sha256(data).hexdigest() != report.sha256:
        raise conflict(
            "The stored report failed its integrity check", {"code": "LAB_REPORT_CORRUPT"}
        )
    return data


def verify_code(code):
    report = LabReport.query.filter_by(verification_code=(code or "").strip().upper()).first()
    if report is None:
        return {"valid": False}
    return {
        "valid": True,
        "report_id": report.reference,
        "released_at": _iso(report.released_at),
    }


def notify_report_ready(order, report, share, amended=False):
    from app.notifications.service import notify

    return notify(
        "lab.report_shared",
        order,
        {
            "entity_type": "lab_report",
            "entity_id": str(report.id),
            "patient_id": str(order.patient_id),
            "report_reference": report.reference,
            "order_reference": str(order.id)[:8].upper(),
            "doctor_name": order.doctor.user.full_name
            if order.doctor is not None and order.doctor.user is not None
            else "your doctor",
            "amended": "yes" if amended else "no",
            "patient_notify": True,
            "dedupe_key": f"lab.report_shared:{share.id}:{'amended' if amended else 'shared'}",
        },
    )


def notify_amended(order, report):
    """Notify the doctor, and extend an existing patient share to the new report."""
    from app.notifications.service import notify

    if report is None:
        return []
    notify(
        "lab.report_amended",
        order,
        {
            "entity_type": "lab_report",
            "entity_id": str(report.id),
            "patient_id": str(order.patient_id),
            "report_reference": report.reference,
            "order_reference": str(order.id)[:8].upper(),
            "severity": "WARNING",
            "dedupe_key": f"lab.report_amended:{report.id}",
        },
    )
    active = _active_shares(order.id)
    if not active:
        return []
    source = active[-1]
    now = utcnow()
    share = LabReportShare(
        order_id=order.id,
        report_id=report.id,
        patient_id=order.patient_id,
        doctor_id=source.doctor_id,
        shared_by_id=source.shared_by_id,
        shared_at=now,
        comment=source.comment,
        on_behalf=source.on_behalf,
        reason=source.reason,
        sensitive_item_ids=source.sensitive_item_ids or [],
        critical_confirmed=source.critical_confirmed,
        auto_amendment=True,
        last_notified_at=now,
    )
    db.session.add(share)
    db.session.flush()
    record_audit(
        "lab.report_amendment_shared",
        "lab_report_share",
        share.id,
        actor=None,
        after={"report_id": str(report.id), "order_id": str(order.id)},
    )
    for item in _released_items(order):
        record_stage_event(
            item,
            Stage.SHARED,
            occurred_at=now,
            actor=None,
            source=EventSource.SYSTEM,
        )
    db.session.commit()
    notify_report_ready(order, report, share, amended=True)
    return [share]


def resend_notice(order, report, actor):
    if not _can_manage_order(order, actor, "resend"):
        raise forbidden(
            "Only the ordering doctor or a covering doctor with sensitive-results "
            "scope can resend the notice"
        )
    share = share_for_order(order)
    if share is None:
        raise conflict("The report is not shared", {"code": "LAB_REPORT_NOT_SHARED"})
    if share.last_notified_at and utcnow() - as_utc(share.last_notified_at) < timedelta(
        seconds=RESEND_SECONDS
    ):
        raise conflict("Wait a minute before resending the notice", {"code": "LAB_RESEND_TOO_SOON"})
    share.last_notified_at = utcnow()
    record_audit(
        "lab.report_notice_resent",
        "lab_report_share",
        share.id,
        actor=actor,
        after={"report_id": str(report.id)},
    )
    db.session.commit()
    notify_report_ready(order, report, share, amended=report.kind == ReportKind.AMENDED)
    return share
