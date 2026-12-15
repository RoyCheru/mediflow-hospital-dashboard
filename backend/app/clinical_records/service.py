import hashlib
import os

from flask import current_app

from app.clinical_records.models import (
    Attachment,
    Prescription,
    PrescriptionItem,
    ReferralLetter,
    Visit,
)
from app.common.audit import record_audit
from app.common.base import utcnow
from app.common.enums import AppointmentStatus, InvoiceStatus
from app.common.errors import bad_request, conflict, forbidden, not_found, unprocessable
from app.common.outbox import enqueue_event
from app.extensions import db
from app.integrations.documents import get_document_renderer
from app.integrations.object_storage import (
    build_storage_key,
    get_object_storage,
)


def _iso(value):
    return value.isoformat() if value else None


def serialize_visit(visit, include_clinical=True):
    patient = getattr(visit, "patient", None)
    doctor = getattr(visit, "doctor", None)
    doctor_user = getattr(doctor, "user", None) if doctor is not None else None
    department = getattr(visit, "department", None)
    payload = {
        "id": str(visit.id),
        "appointment_id": str(visit.appointment_id) if visit.appointment_id else None,
        "patient_id": str(visit.patient_id),
        "patient_name": " ".join(part for part in (patient.first_name, patient.last_name) if part)
        if patient is not None
        else None,
        "patient_number": getattr(patient, "patient_number", None),
        "doctor_id": str(visit.doctor_id),
        "doctor_name": doctor_user.full_name if doctor_user is not None else None,
        "department_id": str(visit.department_id) if visit.department_id else None,
        "department_name": getattr(department, "name", None),
        "vitals": visit.vitals or {},
        "follow_up_date": visit.follow_up_date.isoformat() if visit.follow_up_date else None,
        "ai_summary_approved": visit.ai_summary_approved,
        "started_at": _iso(visit.started_at),
        "completed_at": _iso(visit.completed_at),
        "created_at": _iso(visit.created_at),
    }
    if include_clinical:
        payload.update(
            {
                "presenting_complaint": visit.presenting_complaint,
                "notes": visit.notes,
                "diagnosis": visit.diagnosis,
                "plan": visit.plan,
                "ai_summary": visit.ai_summary,
            }
        )
    return payload


def serialize_prescription(prescription):
    return {
        "id": str(prescription.id),
        "visit_id": str(prescription.visit_id),
        "doctor_id": str(prescription.doctor_id),
        "status": prescription.status.value,
        "notes": prescription.notes,
        "issued_at": _iso(prescription.issued_at),
        "items": [
            {
                "id": str(item.id),
                "drug_name": item.drug_name,
                "dose": item.dose,
                "frequency": item.frequency,
                "duration": item.duration,
                "route": item.route,
                "instructions": item.instructions,
                "quantity": item.quantity,
                "drug_id": str(item.drug_id) if item.drug_id else None,
                "drug_strength": item.drug_strength,
                "drug_form": item.drug_form,
                "unit_price_minor": item.unit_price_minor,
            }
            for item in prescription.items
        ],
    }


def serialize_attachment(attachment):
    return {
        "id": str(attachment.id),
        "visit_id": str(attachment.visit_id),
        "patient_id": str(attachment.patient_id),
        "attachment_type": attachment.attachment_type.value,
        "file_name": attachment.file_name,
        "content_type": attachment.content_type,
        "byte_size": attachment.byte_size,
        "checksum_sha256": attachment.checksum_sha256,
        "scan_state": attachment.scan_state,
        "created_at": _iso(attachment.created_at),
    }


def serialize_referral(letter):
    return {
        "id": str(letter.id),
        "visit_id": str(letter.visit_id),
        "destination": letter.destination,
        "reason": letter.reason,
        "created_at": _iso(letter.created_at),
    }


def get_visit_or_404(visit_id):
    visit = Visit.query.get(visit_id)
    if visit is None:
        raise not_found("Visit not found")
    return visit


def doctor_owns_appointment(doctor_user, appointment):
    from app.scheduling.models import DoctorProfile

    doctor = DoctorProfile.query.filter_by(user_id=doctor_user.id).first()
    if doctor is None or appointment.doctor_id != doctor.id:
        return False
    return True


def create_visit(appointment, data, doctor_user):
    if not doctor_owns_appointment(doctor_user, appointment):
        raise forbidden()
    existing = Visit.query.filter_by(appointment_id=appointment.id).first()
    if existing is not None:
        raise conflict("A visit already exists for this appointment")
    if appointment.status == AppointmentStatus.SCHEDULED:
        from app.scheduling.service import transition

        transition(appointment, AppointmentStatus.CHECKED_IN, doctor_user)
        transition(appointment, AppointmentStatus.IN_CONSULTATION, doctor_user)
    elif appointment.status == AppointmentStatus.CHECKED_IN:
        from app.scheduling.service import transition

        transition(appointment, AppointmentStatus.IN_CONSULTATION, doctor_user)
    elif appointment.status != AppointmentStatus.IN_CONSULTATION:
        raise conflict("Appointment is not in a consultable state")

    from app.scheduling.models import DoctorProfile

    doctor = DoctorProfile.query.filter_by(user_id=doctor_user.id).first()
    visit = Visit(
        appointment_id=appointment.id,
        patient_id=appointment.patient_id,
        doctor_id=doctor.id,
        department_id=appointment.department_id,
        presenting_complaint=data.get("presenting_complaint"),
        vitals=data.get("vitals") or {},
        notes=data.get("notes"),
        diagnosis=data.get("diagnosis"),
        plan=data.get("plan"),
        follow_up_date=data.get("follow_up_date"),
        started_at=utcnow(),
    )
    db.session.add(visit)
    db.session.flush()

    from app.billing.models import Invoice

    # Link the appointment's active bill to the visit, whatever its status: a
    # bill finalized before the visit existed (legacy desk flow) must not stay
    # linked by appointment only (BIL-18 root cause).
    bill = Invoice.query.filter(
        Invoice.appointment_id == appointment.id, Invoice.status != InvoiceStatus.VOIDED
    ).first()
    if bill is not None and bill.visit_id is None:
        bill.visit_id = visit.id
        db.session.flush()

    record_audit(
        "visit.create",
        "visit",
        visit.id,
        actor=doctor_user,
        after={"patient_id": str(visit.patient_id)},
    )
    from app.trends.service import capture_vitals, record_event

    capture_vitals(visit, doctor_user)
    record_event(
        visit.patient_id,
        "visit",
        "Visit recorded"
        + (f": {visit.presenting_complaint}" if visit.presenting_complaint else ""),
        visit.started_at,
        visit.id,
        doctor_user,
    )
    db.session.commit()
    return visit


def update_visit(visit, data, doctor_user):
    from app.scheduling.models import DoctorProfile

    doctor = DoctorProfile.query.filter_by(user_id=doctor_user.id).first()
    if doctor is None or visit.doctor_id != doctor.id:
        raise forbidden()
    for field in (
        "presenting_complaint",
        "vitals",
        "notes",
        "diagnosis",
        "plan",
        "follow_up_date",
    ):
        if field in data:
            setattr(visit, field, data[field])
    if visit.completed_at is None:
        record_audit(
            "visit.update",
            "visit",
            visit.id,
            actor=doctor_user,
            after={"fields": sorted(data.keys())},
        )
    else:
        # Amending a completed (possibly billed or claimed) visit is allowed,
        # but recorded distinctly. Only field names are logged, never the
        # clinical text. Charges are not affected by clinical amendments.
        from app.billing.models import Invoice

        invoice = Invoice.query.filter_by(visit_id=visit.id).first()
        record_audit(
            "visit.amend_after_completion",
            "visit",
            visit.id,
            actor=doctor_user,
            before={"completed_at": visit.completed_at.isoformat()},
            after={
                "fields": sorted(data.keys()),
                "invoice_id": str(invoice.id) if invoice else None,
                "invoice_status": invoice.status.value if invoice else None,
            },
        )
    from app.trends.service import capture_vitals

    capture_vitals(visit, doctor_user)
    db.session.commit()
    return visit


FORCE_COMPLETE_MIN_REASON = 10


def complete_encounter(visit, actor, reason=None):
    """Complete the visit and finalize its bill in one transaction (BIL-17).

    Marks the visit completed, moves the appointment to COMPLETED, snapshots the
    service prices and finalizes the invoice (official number, fixed totals).
    Any failure rolls all of it back. Idempotent: on a completed visit whose
    bill is already finalized nothing changes; a completed visit whose bill was
    left in draft (legacy data) gets it finalized.
    Returns (visit, invoice).
    """
    from app.billing.service import finalize_encounter_invoice
    from app.scheduling.models import Appointment
    from app.scheduling.service import transition

    try:
        newly_completed = visit.completed_at is None
        if newly_completed:
            visit.completed_at = utcnow()
            if visit.appointment_id:
                appointment = db.session.get(Appointment, visit.appointment_id)
                if appointment is not None and appointment.status in {
                    AppointmentStatus.CHECKED_IN,
                    AppointmentStatus.IN_CONSULTATION,
                }:
                    # commit=False: everything commits together below (or not at all).
                    if appointment.status == AppointmentStatus.CHECKED_IN:
                        transition(
                            appointment, AppointmentStatus.IN_CONSULTATION, actor, commit=False
                        )
                    transition(appointment, AppointmentStatus.COMPLETED, actor, commit=False)
            enqueue_event(
                "visit.completed",
                "visit",
                visit.id,
                {
                    "visit_id": str(visit.id),
                    "patient_id": str(visit.patient_id),
                    "doctor_id": str(visit.doctor_id),
                },
            )
            record_audit(
                "visit.complete",
                "visit",
                visit.id,
                actor=actor,
                after={"forced": bool(reason)},
            )
        invoice = finalize_encounter_invoice(visit, actor)
        if reason:
            record_audit(
                "visit.force_complete",
                "visit",
                visit.id,
                actor=actor,
                after={
                    "reason": reason,
                    "visit_was_open": newly_completed,
                    "invoice_id": str(invoice.id) if invoice else None,
                    "invoice_number": invoice.invoice_number if invoice else None,
                },
            )
        db.session.commit()
        from app.notifications.emitters import invoice_issued, visit_completed

        visit_completed(visit, invoice)
        invoice_issued(invoice, visit)
    except Exception:
        db.session.rollback()
        raise
    return visit, invoice


def complete_visit(visit, doctor_user):
    """The doctor completes their own visit; the bill finalizes with it."""
    from app.scheduling.models import DoctorProfile

    doctor = DoctorProfile.query.filter_by(user_id=doctor_user.id).first()
    if doctor is None or visit.doctor_id != doctor.id:
        raise forbidden()
    return complete_encounter(visit, doctor_user)


def force_complete_visit(visit, admin_user, reason):
    """Admin completes a stuck (not completed) visit with a mandatory reason; same
    transaction as a doctor's completion.

    A completed visit is refused: its voided bill is replaced through "Reissue
    invoice" (BIL-18). The only exception is legacy data, a completed visit whose
    draft was never finalized, which this finalizes.
    """
    from app.billing.state import visit_billing_state

    reason = (reason or "").strip()
    if len(reason) < FORCE_COMPLETE_MIN_REASON:
        raise bad_request(
            "A reason is required to force-complete a visit",
            {"reason": [f"At least {FORCE_COMPLETE_MIN_REASON} characters"]},
        )
    if visit.completed_at is not None:
        state = visit_billing_state(visit)
        if state.reason_code != "DRAFT_AFTER_COMPLETION":
            hint = (
                " Use Reissue invoice to replace its voided bill."
                if state.billing_state == "needs_reissue"
                else ""
            )
            raise conflict(
                f"This visit is already completed.{hint}",
                {
                    "code": "VISIT_ALREADY_COMPLETED",
                    "visit_id": str(visit.id),
                    "billing_state": state.billing_state,
                },
            )
    return complete_encounter(visit, admin_user, reason=reason)


def create_prescription(visit, data, doctor_user):
    from app.scheduling.models import DoctorProfile

    doctor = DoctorProfile.query.filter_by(user_id=doctor_user.id).first()
    if doctor is None or visit.doctor_id != doctor.id:
        raise forbidden()
    prescription = Prescription(
        visit_id=visit.id,
        doctor_id=doctor.id,
        notes=data.get("notes"),
        issued_at=utcnow(),
    )
    from app.pharmacy.models import Drug
    from app.pharmacy.service import current_drug_price

    for item in data["items"]:
        drug = db.session.get(Drug, item["drug_id"])
        if drug is None or not drug.is_active:
            raise unprocessable(
                "Choose an active drug from the catalog",
                {"drug_id": [f"{item['drug_id']} is not an active catalog drug"]},
            )
        price = current_drug_price(drug.id)
        prescription.items.append(
            PrescriptionItem(
                drug_id=drug.id,
                # Copies, so a later catalog or price change never alters this item.
                drug_name=drug.display_name,
                drug_strength=drug.strength,
                drug_form=drug.dosage_form,
                unit_price_minor=int(price.price_minor) if price else None,
                dose=item["dose"],
                frequency=item["frequency"],
                duration=item["duration"],
                route=item.get("route"),
                instructions=item.get("instructions"),
                quantity=item["quantity"],
            )
        )
    db.session.add(prescription)
    db.session.flush()
    _bill_prescribed_drugs(visit, prescription, doctor_user)
    enqueue_event(
        "prescription.issued",
        "prescription",
        prescription.id,
        {
            "prescription_id": str(prescription.id),
            "patient_id": str(visit.patient_id),
        },
    )
    from app.trends.service import record_event

    record_event(
        visit.patient_id,
        "medication_start",
        "Prescription started: " + ", ".join(item.drug_name for item in prescription.items),
        prescription.issued_at,
        visit.id,
        doctor_user,
    )
    record_audit(
        "prescription.create",
        "prescription",
        prescription.id,
        actor=doctor_user,
        after={"items": len(data["items"])},
    )
    db.session.commit()
    from app.notifications.emitters import prescription_issued

    prescription_issued(visit, prescription)
    return prescription


def _bill_prescribed_drugs(visit, prescription, actor):
    """Add each priced catalog item to the visit's open draft bill (PHM-5).

    The line carries the price at prescribing; finalization re-prices only
    service lines, so it never changes afterwards. Without an open draft (a
    completed visit) nothing is billed here.
    """
    from app.billing.models import InvoiceLine
    from app.billing.service import _recalculate_draft_totals
    from app.billing.state import active_invoice_of_visit
    from app.common.enums import InvoiceStatus

    invoice = active_invoice_of_visit(visit)
    if invoice is None or invoice.status != InvoiceStatus.DRAFT:
        return None
    added = []
    for item in prescription.items:
        if item.drug_id is None or item.unit_price_minor is None:
            continue
        line = InvoiceLine(
            drug_id=item.drug_id,
            prescription_item_id=item.id,
            description=item.drug_name,
            service_code="DRUG",
            quantity=item.quantity,
            unit_price_minor=item.unit_price_minor,
            line_total_minor=item.quantity * item.unit_price_minor,
        )
        invoice.lines.append(line)
        added.append(line)
    if added:
        db.session.flush()
        _recalculate_draft_totals(invoice)
        record_audit(
            "invoice.line_add",
            "invoice",
            invoice.id,
            actor=actor,
            after={
                "drug_lines": [line.description for line in added],
                "prescription_id": str(prescription.id),
            },
        )
    return invoice


def create_attachment(visit, file_storage, attachment_type, doctor_user):
    from app.scheduling.models import DoctorProfile

    doctor = DoctorProfile.query.filter_by(user_id=doctor_user.id).first()
    if doctor is None or visit.doctor_id != doctor.id:
        raise forbidden()
    content_type = file_storage.mimetype or "application/octet-stream"
    if content_type not in current_app.config["ALLOWED_UPLOAD_TYPES"]:
        raise bad_request(
            "Only PDF, JPG and PNG files are supported",
            {"file": ["Unsupported content type"]},
        )
    data = file_storage.read()
    if len(data) > current_app.config["MAX_CONTENT_LENGTH"]:
        raise bad_request("File exceeds the 10 MB limit")
    if len(data) == 0:
        raise bad_request("Uploaded file is empty")
    key = build_storage_key(visit.patient_id, file_storage.filename or "upload")
    get_object_storage().put(key, data, content_type)
    attachment = Attachment(
        visit_id=visit.id,
        patient_id=visit.patient_id,
        attachment_type=attachment_type,
        storage_key=key,
        file_name=os.path.basename(file_storage.filename or "upload"),
        content_type=content_type,
        byte_size=len(data),
        checksum_sha256=hashlib.sha256(data).hexdigest(),
        scan_state="PENDING",
        uploaded_by_id=doctor_user.id,
    )
    db.session.add(attachment)
    db.session.flush()
    record_audit(
        "attachment.create",
        "attachment",
        attachment.id,
        actor=doctor_user,
        after={"file_name": attachment.file_name, "type": attachment_type.value},
    )
    db.session.commit()
    from app.notifications.emitters import attachment_uploaded

    attachment_uploaded(visit, attachment)
    return attachment


def attachment_download_url(attachment):
    return get_object_storage().signed_url(attachment.storage_key)


def attachment_content(attachment):
    return get_object_storage().get(attachment.storage_key)


def create_referral(visit, data, doctor_user):
    from app.scheduling.models import DoctorProfile

    doctor = DoctorProfile.query.filter_by(user_id=doctor_user.id).first()
    if doctor is None or visit.doctor_id != doctor.id:
        raise forbidden()
    renderer = get_document_renderer()
    content = renderer.referral_letter(visit, data["destination"], data["reason"])
    key = build_storage_key(visit.patient_id, "referral.pdf")
    get_object_storage().put(key, content, "application/pdf")
    letter = ReferralLetter(
        visit_id=visit.id,
        destination=data["destination"],
        reason=data["reason"],
        content=f"Referral to {data['destination']}: {data['reason']}",
        storage_key=key,
        generated_by_id=doctor_user.id,
    )
    db.session.add(letter)
    db.session.flush()
    record_audit("referral.create", "referral_letter", letter.id, actor=doctor_user)
    db.session.commit()
    return letter
