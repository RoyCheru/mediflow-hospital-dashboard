import uuid
from datetime import timezone

from sqlalchemy import func
from sqlalchemy.orm import lazyload

from app.billing.lifecycle import ensure_payable, payable_problem, set_invoice_status
from app.billing.models import (
    CashReconciliation,
    Invoice,
    InvoiceAllocation,
    InvoiceLine,
    PaymentIntent,
    Refund,
    Transaction,
    VoidRequest,
)
from app.billing.state import invoice_billing_state
from app.common.audit import record_audit
from app.common.base import utcnow
from app.common.enums import (
    AllocationPayer,
    AllocationStatus,
    CashReconciliationStatus,
    ClaimStatus,
    DiscountStatus,
    InvoiceStatus,
    PaymentIntentStatus,
    PaymentMethod,
    RefundStatus,
    TransactionStatus,
    VoidRequestStatus,
)
from app.common.errors import ApiError, bad_request, conflict, not_found
from app.common.locking import lock_row
from app.common.outbox import enqueue_event
from app.common.sequences import next_sequence_value
from app.common.time import hospital_day_bounds
from app.extensions import db
from app.integrations.mpesa import (
    MINOR_UNITS_PER_SHILLING,
    get_mpesa_gateway,
    normalize_phone,
    shillings_to_minor,
)


def _iso(value):
    return value.isoformat() if value else None


def _aware(value):
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _person_name(person):
    if person is None:
        return None
    return getattr(person, "full_name", None) or " ".join(
        part
        for part in (getattr(person, "first_name", None), getattr(person, "last_name", None))
        if part
    )


def serialize_invoice(invoice):
    patient = getattr(invoice, "patient", None)
    department = getattr(invoice, "department", None)
    visit = getattr(invoice, "visit", None)
    doctor = getattr(visit, "doctor", None) if visit is not None else None
    doctor_user = getattr(doctor, "user", None) if doctor is not None else None
    return {
        "id": str(invoice.id),
        "invoice_number": invoice.invoice_number,
        "patient_id": str(invoice.patient_id),
        "patient_name": _person_name(patient),
        "patient_number": getattr(patient, "patient_number", None),
        "appointment_id": str(invoice.appointment_id) if invoice.appointment_id else None,
        "visit_id": str(invoice.visit_id) if invoice.visit_id else None,
        # LAB-6: a lab order's own invoice (labelled "Lab order" in billing views).
        "lab_order_id": str(invoice.lab_order_id) if invoice.lab_order_id else None,
        "invoice_kind": "lab_order" if invoice.lab_order_id else "encounter",
        "doctor_name": _person_name(doctor_user),
        "department_id": str(invoice.department_id) if invoice.department_id else None,
        "department_name": getattr(department, "name", None),
        "currency": invoice.currency,
        "subtotal_minor": invoice.subtotal_minor,
        "discount_minor": invoice.discount_minor,
        "discount_reason": invoice.discount_reason,
        "discount_status": invoice.discount_status.value if invoice.discount_status else None,
        "discount_requested_minor": invoice.discount_requested_minor,
        "total_minor": invoice.total_minor,
        "amount_paid_minor": invoice.amount_paid_minor,
        "balance_minor": invoice.balance_minor,
        "status": invoice.status.value,
        "primary_method": invoice.primary_method.value if invoice.primary_method else None,
        "issued_at": _iso(_aware(invoice.issued_at)),
        "finalized_at": _iso(_aware(invoice.finalized_at)),
        "due_at": _iso(_aware(invoice.due_at)),
        "created_at": _iso(_aware(invoice.created_at)),
        "lines": [
            {
                "id": str(line.id),
                "service_id": str(line.service_id) if line.service_id else None,
                "description": line.description,
                "service_code": line.service_code,
                "quantity": line.quantity,
                "unit_price_minor": line.unit_price_minor,
                "line_total_minor": line.line_total_minor,
            }
            for line in invoice.lines
        ],
        "allocations": [
            {
                "id": str(allocation.id),
                "payer": allocation.payer.value,
                "amount_minor": allocation.amount_minor,
                "status": allocation.status.value,
                "external_reference": allocation.external_reference,
            }
            for allocation in invoice.allocations
        ],
        "void_reason": invoice.void_reason,
        "replaces_invoice_id": (
            str(invoice.replaces_invoice_id) if invoice.replaces_invoice_id else None
        ),
        "replaced_by_invoice_id": _replaced_by(invoice),
        # BIL-18: the single billing state; screens render these, never the status.
        **_billing_fields(invoice_billing_state(invoice)),
    }


def _billing_fields(state):
    data = state.as_dict()
    data.pop("visit_id")
    return data


def _replaced_by(invoice):
    if invoice.status != InvoiceStatus.VOIDED:
        return None
    replacement = Invoice.query.filter_by(replaces_invoice_id=invoice.id).first()
    return str(replacement.id) if replacement is not None else None


def serialize_transaction(transaction):
    invoice = getattr(transaction, "invoice", None)
    patient = getattr(invoice, "patient", None) if invoice is not None else None
    return {
        "id": str(transaction.id),
        "invoice_id": str(transaction.invoice_id),
        "invoice_number": getattr(invoice, "invoice_number", None),
        "patient_name": _person_name(patient),
        "allocation_id": str(transaction.allocation_id) if transaction.allocation_id else None,
        "method": transaction.method.value,
        "amount_minor": transaction.amount_minor,
        "tendered_minor": transaction.tendered_minor,
        "change_minor": transaction.change_minor,
        "currency": transaction.currency,
        "status": transaction.status.value,
        "reference": transaction.reference,
        "provider_reference": transaction.provider_reference,
        "paid_at": _iso(_aware(transaction.paid_at)),
        "created_at": _iso(_aware(transaction.created_at)),
        "notes": transaction.notes,
    }


def serialize_intent(intent):
    return {
        "id": str(intent.id),
        "invoice_id": str(intent.invoice_id),
        "method": intent.method.value,
        "amount_minor": intent.amount_minor,
        "phone": intent.phone,
        "checkout_request_id": intent.checkout_request_id,
        "merchant_request_id": intent.merchant_request_id,
        "status": intent.status.value,
        "attempts": intent.attempts if hasattr(intent, "attempts") else None,
        "created_at": _iso(_aware(intent.created_at)),
    }


def serialize_void_request(item):
    invoice = getattr(item, "invoice", None)
    patient = getattr(invoice, "patient", None) if invoice is not None else None
    return {
        "id": str(item.id),
        "invoice_id": str(item.invoice_id) if item.invoice_id else None,
        "invoice_number": getattr(invoice, "invoice_number", None),
        "patient_name": _person_name(patient),
        "requested_by_name": _person_name(getattr(item, "requested_by", None)),
        "reviewed_by_name": _person_name(getattr(item, "reviewed_by", None)),
        "transaction_id": str(item.transaction_id) if item.transaction_id else None,
        "reason": item.reason,
        "status": item.status.value,
        "requested_by_id": str(item.requested_by_id),
        "reviewed_by_id": str(item.reviewed_by_id) if item.reviewed_by_id else None,
        "decision_reason": item.decision_reason,
        "decided_at": _iso(_aware(item.decided_at)),
        "created_at": _iso(_aware(item.created_at)),
    }


def serialize_refund(item):
    invoice = getattr(item, "invoice", None)
    patient = getattr(invoice, "patient", None) if invoice is not None else None
    return {
        "id": str(item.id),
        "invoice_id": str(item.invoice_id),
        "invoice_number": getattr(invoice, "invoice_number", None),
        "patient_name": _person_name(patient),
        "requested_by_name": _person_name(getattr(item, "requested_by", None)),
        "approved_by_name": _person_name(getattr(item, "approved_by", None)),
        "original_transaction_id": str(item.original_transaction_id),
        "amount_minor": item.amount_minor,
        "reason": item.reason,
        "status": item.status.value,
        "requested_by_id": str(item.requested_by_id),
        "approved_by_id": str(item.approved_by_id) if item.approved_by_id else None,
        "decided_at": _iso(_aware(item.decided_at)),
        "created_at": _iso(_aware(item.created_at)),
    }


def serialize_cash_reconciliation(item):
    return {
        "id": str(item.id),
        "business_date": item.business_date.isoformat(),
        "expected_cash_minor": item.expected_cash_minor,
        "counted_cash_minor": item.counted_cash_minor,
        "variance_minor": item.variance_minor,
        "status": item.status.value,
        "notes": item.notes,
    }


def invoice_lock_query(invoice_id):
    """Query that re-reads an invoice with a row lock (``SELECT ... FOR UPDATE``).

    Every balance check followed by a money write must run under this lock so
    concurrent payments, callbacks, settlements and voids serialize per
    invoice. SQLite ignores ``FOR UPDATE``; Postgres honours it.
    """
    # Lock only the invoices row: Invoice eager-loads relationships through
    # LEFT OUTER JOINs, and Postgres refuses FOR UPDATE on the nullable side of
    # an outer join. lazyload("*") also keeps the locking query small.
    return (
        Invoice.query.options(lazyload("*"))
        .filter(Invoice.id == invoice_id)
        .with_for_update(of=Invoice)
        .execution_options(populate_existing=True)
    )


def lock_invoice(invoice_or_id):
    invoice_id = getattr(invoice_or_id, "id", invoice_or_id)
    invoice = invoice_lock_query(invoice_id).first()
    if invoice is None:
        raise not_found("Invoice not found")
    return invoice


def get_invoice_or_404(invoice_id):
    invoice = Invoice.query.get(invoice_id)
    if invoice is None:
        raise not_found("Invoice not found")
    return invoice


def ready_to_bill_query():
    """Unbilled visits (BIL-18): completed visits with no active invoice, i.e.
    billing state ``needs_reissue`` (voided bill, or none created by a failure).

    A visit with an active invoice, linked by ``visit_id`` or through its
    appointment, never appears; visits awaiting completion do not either.
    """
    from app.billing.state import needs_reissue_visits_query

    return needs_reissue_visits_query()


def serialize_ready_to_bill(visit):
    """Unbilled-visit row: who was seen, the voided bill (if any) and the state."""
    from app.billing.state import invoices_of_visit, visit_billing_state

    patient = visit.patient
    doctor_user = getattr(visit.doctor, "user", None) if visit.doctor else None
    invoices = invoices_of_visit(visit)
    state = visit_billing_state(visit, invoices)
    voided = next((item for item in invoices if item.status == InvoiceStatus.VOIDED), None)
    try:
        default_line = _default_consultation_line(visit)
    except ApiError:
        default_line = None  # unpriced service
    # The charge a reissue would carry: the voided bill's total, else the
    # consultation at today's price.
    if voided is not None:
        expected_line = {
            "description": ", ".join(line.description for line in voided.lines) or "Voided bill",
            "unit_price_minor": voided.total_minor,
        }
    elif default_line is not None:
        expected_line = {
            "description": default_line["description"],
            "unit_price_minor": default_line["unit_price_minor"],
        }
    else:
        expected_line = None

    return {
        "visit_id": str(visit.id),
        "appointment_id": str(visit.appointment_id) if visit.appointment_id else None,
        "completed_at": _iso(_aware(visit.completed_at)),
        "patient": {
            "id": str(visit.patient_id),
            "name": _person_name(patient),
            "number": getattr(patient, "patient_number", None),
            "has_sha_number": bool(getattr(patient, "sha_number", None)),
        },
        "doctor_name": _person_name(doctor_user),
        "department_name": getattr(visit.department, "name", None),
        "expected_line": expected_line,
        "voided_invoice": _voided_summary(voided),
        **state.as_dict(),
    }


def _voided_summary(invoice):
    if invoice is None:
        return None
    decision = (
        VoidRequest.query.filter_by(invoice_id=invoice.id, status=VoidRequestStatus.APPROVED)
        .order_by(VoidRequest.decided_at.desc())
        .first()
    )
    return {
        "id": str(invoice.id),
        "invoice_number": invoice.invoice_number,
        "total_minor": invoice.total_minor,
        "void_reason": invoice.void_reason,
        "voided_at": _iso(_aware(decision.decided_at)) if decision is not None else None,
    }


def _default_line_for_appointment(appointment, doctor=None):
    """The single consultation charge for an encounter.

    The service price list is the source of truth. The doctor's consultation
    fee is only the default price for that service when the price list has
    no current price, or the charge when the appointment names no service.
    The two are never billed together.
    """
    from app.scheduling.models import DoctorProfile, Service
    from app.scheduling.service import current_price

    if doctor is None and appointment is not None:
        doctor = DoctorProfile.query.get(appointment.doctor_id)
    doctor_fee = doctor.consultation_fee_minor if doctor is not None else 0

    if appointment is not None and appointment.service_id:
        service = Service.query.get(appointment.service_id)
        if service is None:
            raise not_found("Service not found")
        price = current_price(service.id)
        unit_price = price.amount_minor if price else doctor_fee
        if not unit_price:
            raise bad_request(
                "The visit's service has no current price",
                {"service_id": str(service.id)},
            )
        return {
            "service_id": service.id,
            "description": service.name,
            "quantity": 1,
            "unit_price_minor": unit_price,
        }
    if doctor_fee > 0:
        return {"description": "Consultation", "quantity": 1, "unit_price_minor": doctor_fee}
    return None


def _default_consultation_line(visit):
    from app.scheduling.models import Appointment, DoctorProfile

    appointment = Appointment.query.get(visit.appointment_id) if visit.appointment_id else None
    return _default_line_for_appointment(appointment, DoctorProfile.query.get(visit.doctor_id))


def estimate_appointment_charge_minor(appointment):
    """Expected charge for the encounter bill, used by the check-in badge."""
    try:
        line = _default_line_for_appointment(appointment)
    except ApiError:
        return 0
    if line is None:
        return 0
    return int(line.get("quantity", 1)) * int(line["unit_price_minor"])


def _invoice_line_from_spec(spec):
    quantity = int(spec.get("quantity", 1))
    unit_price = spec.get("unit_price_minor")
    service = None
    if spec.get("service_id"):
        from app.scheduling.models import Service
        from app.scheduling.service import current_price

        service = Service.query.get(spec["service_id"])
        if service is None:
            raise not_found("Service not found")
        if unit_price is None:
            price = current_price(service.id)
            unit_price = price.amount_minor if price else 0
    if unit_price is None:
        raise bad_request(
            "Each line requires service_id or unit_price_minor",
            {"items": ["Missing unit_price_minor"]},
        )
    line_total = quantity * int(unit_price)
    return InvoiceLine(
        service_id=service.id if service else None,
        description=spec.get("description") or (service.name if service else "Service"),
        service_code=service.code if service else None,
        quantity=quantity,
        unit_price_minor=int(unit_price),
        line_total_minor=line_total,
    )


MAX_LINE_QUANTITY = 100


def _priced_line_spec(spec):
    """Validate a line someone asked to bill; the price list sets the price.

    Lines must name an active service with a current price. A caller-supplied
    unit price or free-text description is refused, so nobody at the desk or in
    the consulting room can bill an amount the price list does not hold.
    """
    from app.scheduling.models import Service
    from app.scheduling.service import current_price

    if spec.get("unit_price_minor") is not None or spec.get("description"):
        raise bad_request(
            "Prices come from the service price list",
            {"service_id": ["Choose a service; its configured price is used"]},
        )
    if not spec.get("service_id"):
        raise bad_request("A service is required", {"service_id": ["Required"]})
    service = Service.query.get(spec["service_id"])
    if service is None:
        raise not_found("Service not found")
    if not service.is_active:
        raise bad_request(f"{service.name} is not active", {"service_id": ["Inactive service"]})
    price = current_price(service.id)
    if price is None:
        raise bad_request(
            f"{service.name} has no price configured",
            {"service_id": ["Ask an administrator to set its price"]},
        )
    quantity = int(spec.get("quantity") or 1)
    if not 1 <= quantity <= MAX_LINE_QUANTITY:
        raise bad_request("Invalid quantity", {"quantity": [f"Use 1 to {MAX_LINE_QUANTITY}"]})
    return {"service_id": service.id, "quantity": quantity, "unit_price_minor": price.amount_minor}


def _replace_invoice_lines(invoice, specs):
    priced = [_priced_line_spec(spec) for spec in specs]
    invoice.lines.clear()
    db.session.flush()
    for spec in priced:
        invoice.lines.append(_invoice_line_from_spec(spec))
    db.session.flush()


def _recalculate_draft_totals(invoice):
    subtotal = sum(int(line.line_total_minor) for line in invoice.lines)
    if invoice.discount_minor > subtotal:
        raise conflict(
            "The discount would exceed the invoice subtotal",
            {"subtotal_minor": subtotal, "discount_minor": invoice.discount_minor},
        )
    invoice.subtotal_minor = subtotal
    invoice.total_minor = subtotal - invoice.discount_minor
    invoice.amount_paid_minor = 0
    invoice.balance_minor = invoice.total_minor
    db.session.flush()
    if any(item.status != AllocationStatus.VOIDED for item in invoice.allocations):
        rebalance_patient_share(invoice)


def _find_active_invoice_for_appointment(appointment_id):
    return (
        Invoice.query.filter(
            Invoice.appointment_id == appointment_id,
            Invoice.status != InvoiceStatus.VOIDED,
        )
        .order_by(Invoice.created_at.desc())
        .first()
    )


def void_open_draft(appointment, actor, reason):
    """Void the open draft of an appointment that will not be seen (cancelled or
    no-show). Kept, never deleted; it can no longer be finalized or paid."""
    draft = Invoice.query.filter_by(
        appointment_id=appointment.id, status=InvoiceStatus.DRAFT
    ).first()
    if draft is None:
        return None
    set_invoice_status(draft, InvoiceStatus.VOIDED)
    draft.void_reason = reason
    db.session.flush()
    record_audit(
        "invoice.draft_void",
        "invoice",
        draft.id,
        actor=actor,
        after={"reason": reason, "appointment_id": str(appointment.id)},
    )
    return draft


def ensure_draft_invoice_for_appointment(appointment, actor=None, commit=True):
    """Return the encounter bill for an appointment, creating it once.

    The appointment row is locked so concurrent check-ins/finalize fallbacks
    serialize on Postgres. A partial unique index is the database backstop.
    """
    from app.clinical_records.models import Visit
    from app.scheduling.models import Appointment as AppointmentModel
    from app.scheduling.models import DoctorProfile

    lock_row(AppointmentModel, appointment.id)
    existing = _find_active_invoice_for_appointment(appointment.id)
    visit = Visit.query.filter_by(appointment_id=appointment.id).first()
    if existing is not None:
        if existing.visit_id is None and visit is not None:
            existing.visit_id = visit.id
            db.session.flush()
        if commit:
            db.session.commit()
        return existing

    invoice = Invoice(
        patient_id=appointment.patient_id,
        appointment_id=appointment.id,
        visit_id=visit.id if visit is not None else None,
        department_id=appointment.department_id,
        issued_by_id=actor.id if actor else None,
        status=InvoiceStatus.DRAFT,
    )
    line = _default_line_for_appointment(
        appointment, DoctorProfile.query.get(appointment.doctor_id)
    )
    if line is not None:
        invoice.lines.append(_invoice_line_from_spec(line))
    invoice.subtotal_minor = sum(int(item.line_total_minor) for item in invoice.lines)
    invoice.discount_minor = 0
    invoice.total_minor = invoice.subtotal_minor
    invoice.amount_paid_minor = 0
    invoice.balance_minor = invoice.total_minor
    db.session.add(invoice)
    db.session.flush()
    record_audit(
        "invoice.draft_create",
        "invoice",
        invoice.id,
        actor=actor,
        after={
            "appointment_id": str(appointment.id),
            "total_minor": invoice.total_minor,
        },
    )
    if commit:
        db.session.commit()
    return invoice


def _snapshot_line_prices(invoice):
    """Price every service line at the price list in force at finalization.

    After this the lines carry their own prices, so later price-list changes
    never alter a finalized invoice. A line whose service has no current price
    (the doctor-fee fallback for the consultation) keeps its amount.
    """
    from app.scheduling.service import current_price

    for line in invoice.lines:
        if not line.service_id:
            continue
        price = current_price(line.service_id)
        if price is not None and int(price.amount_minor) != int(line.unit_price_minor):
            line.unit_price_minor = int(price.amount_minor)
            line.line_total_minor = int(line.quantity) * int(price.amount_minor)


def finalize_invoice(invoice, actor, commit=True):
    """Assign the number, snapshot prices, lock the lines and post the totals.

    Internal: only visit completion (complete_encounter) calls it (BIL-17). A bill
    with no billable lines finalizes at zero and, with nothing to collect, is
    settled at once by recompute_invoice.
    """
    invoice = lock_invoice(invoice)
    if invoice.status != InvoiceStatus.DRAFT:
        raise conflict(
            "Invoice is already finalized",
            {
                "invoice_id": str(invoice.id),
                "invoice_number": invoice.invoice_number,
                "status": invoice.status.value,
            },
        )
    _snapshot_line_prices(invoice)
    subtotal = sum(int(line.line_total_minor) for line in invoice.lines)
    if invoice.discount_minor > subtotal:
        raise conflict(
            "The discount would exceed the invoice subtotal",
            {"subtotal_minor": subtotal, "discount_minor": invoice.discount_minor},
        )
    invoice.subtotal_minor = subtotal
    invoice.total_minor = subtotal - invoice.discount_minor
    invoice.amount_paid_minor = 0
    invoice.balance_minor = invoice.total_minor
    invoice.finalized_at = utcnow()
    invoice.issued_at = invoice.issued_at or invoice.finalized_at
    invoice.invoice_number = next_sequence_value("invoice_number", prefix="INV-{year}-", width=6)
    set_invoice_status(invoice, InvoiceStatus.ISSUED)
    db.session.flush()
    recompute_invoice(
        invoice,
        actor=actor,
        trigger=payment_trigger("invoice_finalized", invoice.id, invoice.invoice_number),
    )
    if any(item.status != AllocationStatus.VOIDED for item in invoice.allocations):
        rebalance_patient_share(invoice)
    enqueue_event(
        "invoice.created",
        "invoice",
        invoice.id,
        {
            "invoice_id": str(invoice.id),
            "invoice_number": invoice.invoice_number,
            "patient_id": str(invoice.patient_id),
            "total_minor": invoice.total_minor,
        },
    )
    record_audit(
        "invoice.finalize",
        "invoice",
        invoice.id,
        actor=actor,
        after={
            "invoice_number": invoice.invoice_number,
            "total_minor": invoice.total_minor,
            "finalized_at": _iso(_aware(invoice.finalized_at)),
        },
    )
    if commit:
        db.session.commit()
        if invoice.visit_id is not None:
            from app.clinical_records.models import Visit
            from app.notifications.emitters import invoice_issued

            visit = Visit.query.get(invoice.visit_id)
            if visit is not None:
                invoice_issued(invoice, visit)
    return invoice


def find_invoice_for_visit(visit):
    """The visit's active invoice (by visit_id or its appointment), or None."""
    from app.billing.state import active_invoice_of_visit

    return active_invoice_of_visit(visit)


def finalize_encounter_invoice(visit, actor):
    """Finalize the visit's encounter bill as part of completing the visit.

    Runs inside the completion transaction (no commit). Idempotent: a bill that
    is already finalized is returned unchanged, so completing twice never
    re-numbers or duplicates it. A visit without a draft (legacy) gets one first.
    """
    invoice = find_invoice_for_visit(visit)
    if invoice is not None and invoice.status != InvoiceStatus.DRAFT:
        if invoice.visit_id is None:
            invoice.visit_id = visit.id  # BIL-18: never leave it linked by appointment only
            db.session.flush()
        return invoice

    if invoice is None:
        if visit.appointment_id:
            from app.scheduling.models import Appointment

            appointment = db.session.get(Appointment, visit.appointment_id)
            invoice = ensure_draft_invoice_for_appointment(appointment, actor, commit=False)
        else:
            invoice = Invoice(
                patient_id=visit.patient_id,
                visit_id=visit.id,
                department_id=visit.department_id,
                issued_by_id=actor.id if actor else None,
                status=InvoiceStatus.DRAFT,
            )
            line = _default_consultation_line(visit)
            if line is not None:
                invoice.lines.append(_invoice_line_from_spec(line))
            db.session.add(invoice)
            db.session.flush()
            record_audit(
                "invoice.draft_create",
                "invoice",
                invoice.id,
                actor=actor,
                after={"visit_id": str(visit.id)},
            )

    if invoice.visit_id is None:
        invoice.visit_id = visit.id
    if not invoice.lines:
        line = _default_consultation_line(visit)
        if line is not None:
            invoice.lines.append(_invoice_line_from_spec(line))
    _recalculate_draft_totals(invoice)
    return finalize_invoice(invoice, actor, commit=False)


REISSUE_MIN_REASON = 10


def reissue_visit_invoice(visit, actor, reason):
    """Admin-only replacement of a completed visit's voided bill (BIL-18).

    Requires a completed visit with no active invoice (state needs_reissue) and a
    reason. In one transaction: a new invoice for the same visit and appointment,
    linked to the voided one by ``replaces_invoice_id``, carrying the voided
    bill's services and quantities (or the consultation when there was no bill),
    finalized through the normal path, so it gets the next official number and
    today's prices (discounts are not carried over). Audited as invoice.reissue.
    """
    from sqlalchemy.exc import IntegrityError

    from app.billing.state import NEEDS_REISSUE, invoices_of_visit, visit_billing_state
    from app.clinical_records.models import Visit
    from app.scheduling.models import Appointment as AppointmentModel

    reason = (reason or "").strip()
    if len(reason) < REISSUE_MIN_REASON:
        raise bad_request(
            "A reason is required to reissue an invoice",
            {"reason": [f"At least {REISSUE_MIN_REASON} characters"]},
        )
    # Serialize concurrent reissues of the same encounter.
    lock_row(Visit, visit.id)
    if visit.appointment_id:
        lock_row(AppointmentModel, visit.appointment_id)
    invoices = invoices_of_visit(visit)
    state = visit_billing_state(visit, invoices)
    if visit.completed_at is None:
        raise conflict(
            "This visit is not completed: force-complete it instead of reissuing",
            {"code": "VISIT_NOT_COMPLETED", "visit_id": str(visit.id)},
        )
    if state.billing_state != NEEDS_REISSUE:
        raise conflict(
            "This visit already has an active invoice; only a voided bill is reissued",
            {
                "code": "ACTIVE_INVOICE_EXISTS",
                "visit_id": str(visit.id),
                "active_invoice_id": str(state.active_invoice_id),
                "billing_state": state.billing_state,
            },
        )
    voided = next((item for item in invoices if item.status == InvoiceStatus.VOIDED), None)

    invoice = Invoice(
        patient_id=visit.patient_id,
        visit_id=visit.id,
        appointment_id=visit.appointment_id,
        department_id=visit.department_id,
        issued_by_id=actor.id,
        status=InvoiceStatus.DRAFT,
        replaces_invoice_id=voided.id if voided is not None else None,
        primary_method=voided.primary_method if voided is not None else None,
    )
    source_lines = list(voided.lines) if voided is not None else []
    for line in source_lines:
        invoice.lines.append(
            InvoiceLine(
                service_id=line.service_id,
                description=line.description,
                service_code=line.service_code,
                quantity=line.quantity,
                unit_price_minor=line.unit_price_minor,
                line_total_minor=line.line_total_minor,
            )
        )
    if not source_lines:
        line = _default_consultation_line(visit)
        if line is not None:
            invoice.lines.append(_invoice_line_from_spec(line))
    try:
        db.session.add(invoice)
        db.session.flush()
    except IntegrityError as error:  # a concurrent reissue won (uq_invoices_active_*)
        db.session.rollback()
        raise conflict(
            "This visit already has an active invoice",
            {"code": "ACTIVE_INVOICE_EXISTS", "visit_id": str(visit.id)},
        ) from error
    _recalculate_draft_totals(invoice)
    invoice = finalize_invoice(invoice, actor, commit=False)
    record_audit(
        "invoice.reissue",
        "invoice",
        invoice.id,
        actor=actor,
        before={
            "replaces_invoice_id": str(voided.id) if voided is not None else None,
            "replaces_invoice_number": voided.invoice_number if voided is not None else None,
            "void_reason": voided.void_reason if voided is not None else None,
        },
        after={
            "visit_id": str(visit.id),
            "invoice_number": invoice.invoice_number,
            "total_minor": invoice.total_minor,
            "reason": reason,
            "lines": "copied from the voided invoice, priced at reissue"
            if source_lines
            else "consultation at the current price (no previous bill)",
        },
    )
    if voided is not None:
        record_audit(
            "invoice.replaced",
            "invoice",
            voided.id,
            actor=actor,
            after={"replaced_by_invoice_id": str(invoice.id), "reason": reason},
        )
    db.session.commit()
    from app.notifications.emitters import invoice_reissued

    invoice_reissued(invoice, visit)
    return invoice


def assert_can_edit_lines(invoice, actor):
    """Only the doctor of the encounter edits its bill, and only while it is a draft.

    Billing roles see drafts read-only; a finalized invoice is immutable and is
    corrected only through void or refund with admin approval (BIL-17).
    """
    from app.billing.lifecycle import encounter_of
    from app.common.enums import Role
    from app.common.errors import forbidden
    from app.scheduling.models import DoctorProfile

    # Role and ownership first (403), then state (409).
    if actor is None or actor.role != Role.DOCTOR:
        raise forbidden("Only the doctor of the encounter adds or removes services")
    visit, appointment = encounter_of(invoice)
    doctor = DoctorProfile.query.filter_by(user_id=actor.id).first()
    owner = visit.doctor_id if visit is not None else getattr(appointment, "doctor_id", None)
    if doctor is None or owner is None or owner != doctor.id:
        raise forbidden("This bill belongs to another doctor's encounter")
    if invoice.status != InvoiceStatus.DRAFT:
        raise conflict(
            "A finalized invoice cannot be edited; use a void or refund",
            {"invoice_id": str(invoice.id), "status": invoice.status.value},
        )
    return appointment


def add_invoice_line(invoice, data, actor):
    invoice = lock_invoice(invoice)
    assert_can_edit_lines(invoice, actor)
    if invoice.status != InvoiceStatus.DRAFT:
        raise conflict(
            "Only draft invoices can be edited",
            {"invoice_id": str(invoice.id), "status": invoice.status.value},
        )
    spec = _priced_line_spec(data)
    if invoice.lab_order_id is None:
        from app.lab.service import lab_service_ids

        if spec["service_id"] in lab_service_ids():
            # LAB-6: a lab test or panel is billed on its lab order's own invoice.
            raise conflict(
                "Order lab tests from the Lab orders section",
                {"code": "LAB_SERVICE_NOT_ON_ENCOUNTER", "service_id": str(spec["service_id"])},
            )
    line = _invoice_line_from_spec(spec)
    invoice.lines.append(line)
    db.session.flush()
    _recalculate_draft_totals(invoice)
    record_audit(
        "invoice.line_add",
        "invoice",
        invoice.id,
        actor=actor,
        after={"description": line.description, "line_total_minor": line.line_total_minor},
    )
    db.session.commit()
    return invoice


def remove_invoice_line(invoice, line_id, actor):
    from app.common.errors import forbidden

    invoice = lock_invoice(invoice)
    appointment = assert_can_edit_lines(invoice, actor)
    target = next((item for item in invoice.lines if item.id == line_id), None)
    if (
        target is not None
        and appointment is not None
        and appointment.service_id
        and target.service_id == appointment.service_id
    ):
        raise forbidden("The booked consultation stays on the bill")
    if invoice.status != InvoiceStatus.DRAFT:
        raise conflict(
            "Only draft invoices can be edited",
            {"invoice_id": str(invoice.id), "status": invoice.status.value},
        )
    line = next((item for item in invoice.lines if item.id == line_id), None)
    if line is None:
        raise not_found("Invoice line not found")
    description = line.description
    line_total = line.line_total_minor
    invoice.lines.remove(line)
    db.session.flush()
    _recalculate_draft_totals(invoice)
    record_audit(
        "invoice.line_remove",
        "invoice",
        invoice.id,
        actor=actor,
        before={"description": description, "line_total_minor": line_total},
    )
    db.session.commit()
    return invoice


def _ensure_discount_allowed(invoice, amount):
    from app.claims.models import Claim  # local: claims imports billing

    if invoice.status == InvoiceStatus.DRAFT:
        raise conflict(
            "A discount can be requested once the visit is completed and the invoice finalized",
            {"invoice_id": str(invoice.id), "status": invoice.status.value},
        )
    if invoice.status in {InvoiceStatus.VOIDED, InvoiceStatus.REFUNDED}:
        raise conflict("Cannot discount a voided or refunded invoice")
    if amount < 0 or amount > invoice.subtotal_minor:
        raise bad_request("Discount must be between zero and the invoice subtotal")
    if invoice.subtotal_minor - amount < invoice.amount_paid_minor:
        raise conflict(
            "The discount would leave the invoice overpaid; refund the difference first",
            {"net_paid_minor": invoice.amount_paid_minor},
        )
    open_claim = Claim.query.filter(
        Claim.invoice_id == invoice.id, Claim.status.in_(OPEN_CLAIM_STATUSES)
    ).first()
    if open_claim is not None:
        raise conflict(
            "Cannot change the discount while a SHA claim is open",
            {"claim_id": str(open_claim.id)},
        )


def _apply_discount(invoice, amount, actor=None):
    invoice.discount_minor = amount
    invoice.total_minor = invoice.subtotal_minor - amount
    db.session.flush()
    recompute_invoice(
        invoice,
        actor=actor,
        trigger=payment_trigger("discount", invoice.id, invoice.invoice_number),
    )
    if any(item.status != AllocationStatus.VOIDED for item in invoice.allocations):
        rebalance_patient_share(invoice)


def _record_discount_request(invoice, amount, reason, actor):
    """Park a discount on a finalized invoice for approval by a different admin."""
    _ensure_discount_allowed(invoice, amount)
    before = {"discount_minor": invoice.discount_minor, "total_minor": invoice.total_minor}
    invoice.discount_reason = reason
    invoice.discount_requested_minor = amount
    invoice.discount_requested_by_id = actor.id if actor else None
    invoice.discount_decided_by_id = None
    invoice.discount_decided_at = None
    # A finalized invoice is immutable (BIL-17): any discount on it is an
    # adjustment that waits for a second admin's approval, whatever its size.
    invoice.discount_status = DiscountStatus.PENDING_APPROVAL
    alert_admins(
        "discount_approval_alert",
        {
            "invoice_number": invoice.invoice_number,
            "amount": f"{amount / 100:.2f}",
            "reason": reason,
        },
    )
    action = "invoice.discount_request"
    record_audit(
        action,
        "invoice",
        invoice.id,
        actor=actor,
        before=before,
        after={
            "requested_minor": amount,
            "reason": reason,
            "status": invoice.discount_status.value,
            "total_minor": invoice.total_minor,
        },
    )


def request_discount(invoice, data, actor):
    invoice = lock_invoice(invoice)
    if invoice.discount_status == DiscountStatus.PENDING_APPROVAL:
        raise conflict("A discount request is already waiting for approval")
    reason = (data.get("reason") or "").strip()
    if not reason:
        raise bad_request("A discount requires a reason", {"reason": ["Required"]})
    _record_discount_request(invoice, int(data["amount_minor"]), reason, actor)
    db.session.commit()
    return invoice


def decide_discount(invoice, data, actor):
    invoice = lock_invoice(invoice)
    if invoice.discount_status != DiscountStatus.PENDING_APPROVAL:
        raise conflict("There is no discount waiting for approval")
    if invoice.discount_requested_by_id == actor.id:
        raise conflict("The requester cannot approve their own discount")
    amount = int(invoice.discount_requested_minor or 0)
    before = {"discount_minor": invoice.discount_minor, "total_minor": invoice.total_minor}
    if data["approve"]:
        # Money or a claim may have arrived since the request; re-check.
        _ensure_discount_allowed(invoice, amount)
        _apply_discount(invoice, amount, actor)
        invoice.discount_status = DiscountStatus.APPLIED
    else:
        invoice.discount_status = DiscountStatus.REJECTED
    invoice.discount_decided_by_id = actor.id
    invoice.discount_decided_at = utcnow()
    record_audit(
        "invoice.discount_decision",
        "invoice",
        invoice.id,
        actor=actor,
        before=before,
        after={
            "approved": bool(data["approve"]),
            "requested_minor": amount,
            "decision_reason": data.get("reason"),
            "total_minor": invoice.total_minor,
        },
    )
    db.session.commit()
    return invoice


def rebalance_patient_share(invoice):
    """Keep the PATIENT allocation equal to what third-party payers do not cover.

    Invariant: patient share = invoice total - active (non-voided) SHA and
    insurance allocations. Call after any payer-mix change (self-pay
    conversion, claim creation, rejection, partial approval, resubmission).
    The caller holds the invoice lock and commits.
    """
    active = [item for item in invoice.allocations if item.status != AllocationStatus.VOIDED]
    third_party = sum(item.amount_minor for item in active if item.payer != AllocationPayer.PATIENT)
    target = max(invoice.total_minor - third_party, 0)
    patient_allocations = [item for item in active if item.payer == AllocationPayer.PATIENT]
    allocation = patient_allocations[0] if patient_allocations else None
    for duplicate in patient_allocations[1:]:
        duplicate.status = AllocationStatus.VOIDED

    if allocation is None:
        if target == 0:
            return None
        allocation = InvoiceAllocation(
            invoice_id=invoice.id, payer=AllocationPayer.PATIENT, amount_minor=target
        )
        invoice.allocations.append(allocation)
        db.session.add(allocation)
        db.session.flush()
    allocation.amount_minor = target
    _refresh_patient_allocation_status(invoice, allocation)
    return allocation


def patient_paid_minor(invoice):
    """Money the patient has paid on the invoice: non-SHA payments less refunds."""
    paid = (
        db.session.query(func.coalesce(func.sum(Transaction.amount_minor), 0))
        .filter(
            Transaction.invoice_id == invoice.id,
            Transaction.status == TransactionStatus.SUCCESS,
            Transaction.method != PaymentMethod.SHA,
        )
        .scalar()
    )
    refunded = (
        db.session.query(func.coalesce(func.sum(Refund.amount_minor), 0))
        .filter(Refund.invoice_id == invoice.id, Refund.status == RefundStatus.COMPLETED)
        .scalar()
    )
    return int(paid) - int(refunded)


def _refresh_patient_allocation_status(invoice, allocation):
    paid = patient_paid_minor(invoice)
    if allocation.amount_minor == 0 and paid <= 0:
        allocation.status = AllocationStatus.VOIDED
    elif paid >= allocation.amount_minor:
        allocation.status = AllocationStatus.PAID
    else:
        allocation.status = AllocationStatus.PENDING


def _active_patient_allocation(invoice):
    return next(
        (
            item
            for item in invoice.allocations
            if item.payer == AllocationPayer.PATIENT and item.status != AllocationStatus.VOIDED
        ),
        None,
    )


def apply_patient_money(invoice, transaction=None):
    """Attribute patient money to the PATIENT allocation and refresh its status.

    Links ``transaction`` (a non-SHA payment) to the invoice's active patient
    allocation, if the invoice has one, so outstanding co-pay can be
    reported. Also call after refunds. No-op for invoices without a payer
    split.
    """
    allocation = _active_patient_allocation(invoice)
    if allocation is None:
        return None
    if transaction is not None and transaction.method != PaymentMethod.SHA:
        transaction.allocation_id = allocation.id
    db.session.flush()
    _refresh_patient_allocation_status(invoice, allocation)
    return allocation


def add_allocation(invoice, data, actor):
    invoice = lock_invoice(invoice)
    ensure_payable(invoice, "payer_allocation")
    allocated = sum(
        item.amount_minor for item in invoice.allocations if item.status != AllocationStatus.VOIDED
    )
    if allocated + data["amount_minor"] > invoice.total_minor:
        raise bad_request("Allocation exceeds the invoice total")
    allocation = InvoiceAllocation(
        invoice_id=invoice.id,
        payer=data["payer"],
        amount_minor=data["amount_minor"],
        external_reference=data.get("external_reference"),
    )
    db.session.add(allocation)
    db.session.flush()
    record_audit(
        "invoice.allocation_create",
        "invoice_allocation",
        allocation.id,
        actor=actor,
        after={"payer": allocation.payer.value, "amount_minor": allocation.amount_minor},
    )
    db.session.commit()
    return allocation


def record_payment(invoice, data, actor):
    method = data.get("method", PaymentMethod.CASH)
    if method == PaymentMethod.SHA:
        raise bad_request("Use the SHA claims workflow for SHA payments")
    if method == PaymentMethod.MPESA:
        raise bad_request("Use the M-Pesa payment-intent workflow")
    invoice = lock_invoice(invoice)
    ensure_payable(invoice, f"{method.value.lower()}_payment")
    if invoice.balance_minor <= 0:
        raise conflict("Invoice is already settled")
    amount = int(data["amount_minor"])
    if amount > invoice.balance_minor:
        raise bad_request("Payment exceeds the outstanding balance")
    tendered = data.get("tendered_minor")
    if method == PaymentMethod.CASH:
        if tendered is None:
            tendered = amount
        if tendered < amount:
            raise bad_request("Tendered amount is less than the payment amount")
        change = tendered - amount
    else:
        change = None

    reference = data.get("reference") or f"{method.value}-{uuid.uuid4().hex[:16].upper()}"
    if Transaction.query.filter_by(reference=reference).first():
        raise conflict("A transaction with this reference already exists")
    transaction = Transaction(
        invoice_id=invoice.id,
        method=method,
        amount_minor=amount,
        tendered_minor=tendered,
        change_minor=change,
        status=TransactionStatus.SUCCESS,
        reference=reference,
        recorded_by_id=actor.id if actor else None,
        paid_at=utcnow(),
        notes=data.get("notes"),
    )
    db.session.add(transaction)
    db.session.flush()
    recompute_invoice(
        invoice,
        actor=actor,
        trigger=payment_trigger("payment", transaction.id, transaction.reference),
    )
    apply_patient_money(invoice, transaction)
    enqueue_event(
        "payment.received",
        "transaction",
        transaction.id,
        {
            "transaction_id": str(transaction.id),
            "invoice_id": str(invoice.id),
            "patient_id": str(invoice.patient_id),
            "amount_minor": amount,
            "method": method.value,
            "reference": reference,
        },
    )
    record_audit(
        "payment.record",
        "transaction",
        transaction.id,
        actor=actor,
        after={"amount_minor": amount, "method": method.value},
    )
    db.session.commit()
    from app.notifications.emitters import payment_received

    payment_received(invoice, transaction, actor=actor)
    return transaction


def payment_trigger(kind, record_id, reference=None):
    """What caused an invoice recompute, for the audit trail of anything it
    changes downstream (for example a lab order's clearance, UAT K-2)."""
    return {"type": kind, "id": str(record_id) if record_id else None, "reference": reference}


def recompute_invoice(invoice, actor=None, trigger=None):
    """``actor`` and ``trigger`` (see ``payment_trigger``) are passed on to the
    lab clearance it may cause; no actor means an automatic trigger (system).
    """
    paid = (
        db.session.query(func.coalesce(func.sum(Transaction.amount_minor), 0))
        .filter(
            Transaction.invoice_id == invoice.id,
            Transaction.status == TransactionStatus.SUCCESS,
        )
        .scalar()
    )
    refunded = (
        db.session.query(func.coalesce(func.sum(Refund.amount_minor), 0))
        .filter(
            Refund.invoice_id == invoice.id,
            Refund.status == RefundStatus.COMPLETED,
        )
        .scalar()
    )
    net = int(paid) - int(refunded)
    invoice.amount_paid_minor = net
    invoice.balance_minor = invoice.total_minor - net
    # A draft keeps its lifecycle status until finalize assigns the number.
    if invoice.status == InvoiceStatus.DRAFT:
        return invoice
    if invoice.status == InvoiceStatus.VOIDED:
        return invoice
    if invoice.status == InvoiceStatus.REFUNDED:
        return invoice
    if invoice.total_minor == 0 and net == 0:
        target = InvoiceStatus.PAID  # nothing to collect (zero amount or fully discounted)
    elif net <= 0:
        target = InvoiceStatus.REFUNDED if refunded > 0 else InvoiceStatus.ISSUED
    elif net >= invoice.total_minor:
        target = InvoiceStatus.PAID
    else:
        target = InvoiceStatus.PARTIALLY_PAID
    set_invoice_status(invoice, target)
    if invoice.lab_order_id is not None:
        # LAB-7: a lab order clears in the same transaction as the payment.
        from app.lab.orders import refresh_clearance_for_invoice

        refresh_clearance_for_invoice(invoice, actor=actor, trigger=trigger)
    return invoice


def create_payment_intent(invoice, data, actor, idempotency_key=None):
    invoice = lock_invoice(invoice)
    ensure_payable(invoice, "mpesa_stk_push")
    if invoice.balance_minor <= 0:
        raise conflict("Invoice is already settled")
    amount = int(data["amount_minor"])
    if amount > invoice.balance_minor:
        raise bad_request("Payment exceeds the outstanding balance")
    if amount % MINOR_UNITS_PER_SHILLING:
        raise bad_request(
            "M-Pesa payments must be in whole shillings",
            {"amount_minor": ["Must be a multiple of 100"]},
        )
    gateway = get_mpesa_gateway()
    result = gateway.stk_push(
        data["phone"],
        amount,
        data.get("account_reference") or invoice.invoice_number,
        f"Payment for {invoice.invoice_number}",
    )
    intent = PaymentIntent(
        invoice_id=invoice.id,
        method=PaymentMethod.MPESA,
        amount_minor=amount,
        phone=normalize_phone(data["phone"]),
        checkout_request_id=result["checkout_request_id"],
        merchant_request_id=result.get("merchant_request_id"),
        status=PaymentIntentStatus.PENDING,
        idempotency_key=idempotency_key,
        created_by_id=actor.id if actor else None,
        provider_payload=result,
    )
    db.session.add(intent)
    db.session.flush()
    invoice.primary_method = PaymentMethod.MPESA
    enqueue_event(
        "payment.intent_created",
        "payment_intent",
        intent.id,
        {
            "payment_intent_id": str(intent.id),
            "invoice_id": str(invoice.id),
            "amount_minor": amount,
        },
    )
    record_audit(
        "payment.intent_create",
        "payment_intent",
        intent.id,
        actor=actor,
        after={"amount_minor": amount, "phone": intent.phone},
    )
    db.session.commit()
    return intent


def _callback_amount_minor(metadata, intent):
    """Amount reported by the Daraja callback, converted from shillings to minor units."""
    reported = metadata.get("Amount")
    return shillings_to_minor(reported) if reported is not None else int(intent.amount_minor)


def _callback_problem(intent, invoice, amount):
    """Why a successful M-Pesa callback cannot be applied automatically, if at all."""
    if invoice is None:
        return "invoice not found"
    # The shared guard: draft, voided, refunded, or the visit is not completed.
    not_payable = payable_problem(invoice)
    if not_payable:
        return not_payable[0].lower() + not_payable[1:]
    if amount != int(intent.amount_minor):
        return f"amount {amount} does not match requested {intent.amount_minor}"
    if amount > invoice.balance_minor:
        return "amount exceeds outstanding balance"
    return None


def handle_mpesa_callback(payload):
    callback = (payload or {}).get("Body", {}).get("stkCallback", {}) or {}
    checkout_id = callback.get("CheckoutRequestID")
    intent = PaymentIntent.query.filter_by(checkout_request_id=checkout_id).first()
    if intent is None:
        return {"ResultCode": 0, "ResultDesc": "Accepted"}

    if intent.status == PaymentIntentStatus.SUCCESS:
        return {"ResultCode": 0, "ResultDesc": "Already processed"}

    result_code = int(callback.get("ResultCode", -1))
    metadata = {
        item.get("Name"): item.get("Value")
        for item in (callback.get("CallbackMetadata") or {}).get("Item", [])
    }
    if result_code == 0:
        receipt = metadata.get("MpesaReceiptNumber") or f"MPESA-{uuid.uuid4().hex[:12]}"
        amount = _callback_amount_minor(metadata, intent)
        invoice = invoice_lock_query(intent.invoice_id).first()
        problem = _callback_problem(intent, invoice, amount)
        transaction = Transaction.query.filter_by(reference=receipt).first()
        if transaction is None:
            transaction = Transaction(
                invoice_id=intent.invoice_id,
                payment_intent_id=intent.id,
                method=PaymentMethod.MPESA,
                amount_minor=amount,
                # Money that cannot be applied safely is kept, but parked
                # for manual reconciliation instead of settling the invoice.
                status=TransactionStatus.UNCONFIRMED if problem else TransactionStatus.SUCCESS,
                reference=receipt,
                provider_reference=receipt,
                paid_at=utcnow(),
                notes=(
                    f"Needs reconciliation: {problem}"
                    if problem
                    else "Matched from M-Pesa Daraja callback"
                ),
            )
            db.session.add(transaction)
        if problem:
            intent.status = PaymentIntentStatus.UNCONFIRMED
        else:
            intent.status = PaymentIntentStatus.SUCCESS
            invoice.primary_method = PaymentMethod.MPESA
            db.session.flush()
            # Automatic: the provider's callback, recorded as the system.
            recompute_invoice(
                invoice, trigger=payment_trigger("mpesa_callback", transaction.id, receipt)
            )
            apply_patient_money(invoice, transaction)
            enqueue_event(
                "payment.received",
                "payment_intent",
                intent.id,
                {
                    "payment_intent_id": str(intent.id),
                    "invoice_id": str(intent.invoice_id),
                    "patient_id": str(invoice.patient_id),
                    "amount_minor": amount,
                    "reference": receipt,
                },
            )
    elif result_code in {1032, 1037, 2001}:
        intent.status = PaymentIntentStatus.UNCONFIRMED
    else:
        intent.status = PaymentIntentStatus.FAILED
    record_audit(
        "payment.callback",
        "payment_intent",
        intent.id,
        after={"status": intent.status.value, "result_code": result_code},
    )
    db.session.commit()
    from app.notifications.emitters import mpesa_attention, payment_received

    invoice = Invoice.query.get(intent.invoice_id)
    if intent.status == PaymentIntentStatus.SUCCESS and invoice is not None:
        transaction = Transaction.query.filter_by(payment_intent_id=intent.id).first()
        if transaction is not None:
            payment_received(invoice, transaction)
    elif intent.status in {PaymentIntentStatus.UNCONFIRMED, PaymentIntentStatus.FAILED}:
        mpesa_attention(intent, intent.status.value)
    return {"ResultCode": 0, "ResultDesc": "Accepted"}


OPEN_CLAIM_STATUSES = (
    ClaimStatus.DRAFT,
    ClaimStatus.SUBMITTED,
    ClaimStatus.UNDER_REVIEW,
    ClaimStatus.APPROVED,
)


def ensure_invoice_voidable(invoice):
    """An invoice may only be voided once no money or payer claim is attached.

    Collected money must be refunded (or the transaction reversed) and open SHA
    claims cancelled first, otherwise the money or claim would be stranded on a
    dead invoice.
    """
    from app.claims.models import Claim  # local: claims imports billing

    open_claims = Claim.query.filter(
        Claim.invoice_id == invoice.id, Claim.status.in_(OPEN_CLAIM_STATUSES)
    ).all()
    if invoice.amount_paid_minor > 0 or open_claims:
        raise conflict(
            "Refund collected payments and cancel open claims before voiding this invoice",
            {
                "net_paid_minor": invoice.amount_paid_minor,
                "open_claim_ids": [str(claim.id) for claim in open_claims],
            },
        )


def create_void_request(data, actor):
    if not data.get("invoice_id") and not data.get("transaction_id"):
        raise bad_request("invoice_id or transaction_id is required")
    if data.get("invoice_id") and data.get("transaction_id"):
        raise bad_request("Provide only one of invoice_id or transaction_id")
    if data.get("invoice_id"):
        invoice = get_invoice_or_404(data["invoice_id"])
        if invoice.status == InvoiceStatus.VOIDED:
            raise conflict("Invoice is already voided")
        ensure_invoice_voidable(invoice)
    if data.get("transaction_id"):
        transaction = Transaction.query.get(data["transaction_id"])
        if transaction is None:
            raise not_found("Transaction not found")
        if transaction.status == TransactionStatus.REVERSED:
            raise conflict("Transaction is already reversed")
    item = VoidRequest(
        invoice_id=data.get("invoice_id"),
        transaction_id=data.get("transaction_id"),
        reason=data["reason"],
        requested_by_id=actor.id,
    )
    db.session.add(item)
    db.session.flush()
    record_audit(
        "void.request",
        "void_request",
        item.id,
        actor=actor,
        after={"reason": item.reason},
    )
    db.session.commit()
    from app.notifications.emitters import void_requested

    void_requested(item)
    return item


def decide_void(request_id, data, actor):
    item = VoidRequest.query.get(request_id)
    if item is None:
        raise not_found("Void request not found")
    if item.status != VoidRequestStatus.PENDING:
        raise conflict("Void request has already been decided")
    if item.requested_by_id == actor.id:
        raise conflict("The requester cannot approve their own void request")
    invoice = None
    if data["approve"] and item.invoice_id:
        # Re-check under the lock: money may have arrived since the request.
        invoice = lock_invoice(item.invoice_id)
        ensure_invoice_voidable(invoice)
    item.status = VoidRequestStatus.APPROVED if data["approve"] else VoidRequestStatus.REJECTED
    item.reviewed_by_id = actor.id
    item.decision_reason = data.get("reason")
    item.decided_at = utcnow()
    if data["approve"]:
        if invoice is not None:
            set_invoice_status(invoice, InvoiceStatus.VOIDED)
            invoice.void_reason = item.reason
            for allocation in invoice.allocations:
                allocation.status = AllocationStatus.VOIDED
        elif item.transaction_id:
            transaction = Transaction.query.get(item.transaction_id)
            if transaction is not None:
                invoice = lock_invoice(transaction.invoice_id)
                transaction.status = TransactionStatus.REVERSED
                recompute_invoice(
                    invoice,
                    actor=actor,
                    trigger=payment_trigger("payment_reversal", transaction.id, item.reason),
                )
                apply_patient_money(invoice)
    record_audit(
        "void.decision",
        "void_request",
        item.id,
        actor=actor,
        after={"status": item.status.value, "reason": item.decision_reason},
    )
    db.session.commit()
    from app.notifications.emitters import void_decided

    void_decided(item)
    return item


def create_refund_request(data, actor):
    transaction = Transaction.query.get(data["transaction_id"])
    if transaction is None:
        raise not_found("Transaction not found")
    if transaction.status != TransactionStatus.SUCCESS:
        raise conflict("Only successful transactions can be refunded")
    already = (
        db.session.query(func.coalesce(func.sum(Refund.amount_minor), 0))
        .filter(
            Refund.original_transaction_id == transaction.id,
            Refund.status.in_([RefundStatus.PENDING, RefundStatus.COMPLETED]),
        )
        .scalar()
    )
    if int(already) + data["amount_minor"] > transaction.amount_minor:
        raise bad_request("Refund exceeds the original transaction amount")
    refund = Refund(
        invoice_id=transaction.invoice_id,
        original_transaction_id=transaction.id,
        amount_minor=data["amount_minor"],
        reason=data["reason"],
        requested_by_id=actor.id,
    )
    db.session.add(refund)
    db.session.flush()
    record_audit(
        "refund.request",
        "refund",
        refund.id,
        actor=actor,
        after={"amount_minor": refund.amount_minor},
    )
    db.session.commit()
    return refund


def decide_refund(refund_id, data, actor):
    refund = Refund.query.get(refund_id)
    if refund is None:
        raise not_found("Refund not found")
    if refund.status != RefundStatus.PENDING:
        raise conflict("Refund has already been decided")
    if refund.requested_by_id == actor.id:
        raise conflict("The requester cannot approve their own refund request")
    refund.status = RefundStatus.COMPLETED if data["approve"] else RefundStatus.REJECTED
    refund.approved_by_id = actor.id
    refund.decided_at = utcnow()
    if data["approve"]:
        invoice = lock_invoice(refund.invoice_id)
        db.session.flush()
        recompute_invoice(invoice, actor=actor, trigger=payment_trigger("refund", refund.id))
        apply_patient_money(invoice)
    record_audit(
        "refund.decision",
        "refund",
        refund.id,
        actor=actor,
        after={"status": refund.status.value},
    )
    db.session.commit()
    return refund


def reconciliation_queue():
    intents = PaymentIntent.query.filter(
        PaymentIntent.status == PaymentIntentStatus.UNCONFIRMED
    ).all()
    transactions = Transaction.query.filter(
        Transaction.status == TransactionStatus.UNCONFIRMED
    ).all()
    return intents, transactions


def resolve_payment_intent(intent, data, actor):
    invoice = lock_invoice(intent.invoice_id)
    if intent.status not in {
        PaymentIntentStatus.PENDING,
        PaymentIntentStatus.UNCONFIRMED,
    }:
        raise conflict(
            "Only pending or unconfirmed payment intents can be resolved",
            {"payment_intent_id": str(intent.id), "status": intent.status.value},
        )
    transaction = Transaction.query.filter_by(payment_intent_id=intent.id).first()
    if data["resolution"] == "SUCCESS":
        ensure_payable(
            invoice,
            "reconcile_payment_intent",
            "Return the money to the payer and resolve it as failed",
        )
        if int(intent.amount_minor) > int(invoice.balance_minor):
            raise conflict(
                "Payment exceeds the outstanding balance",
                {
                    "amount_minor": int(intent.amount_minor),
                    "balance_minor": int(invoice.balance_minor),
                },
            )
        reference = (
            transaction.reference
            if transaction is not None
            else (f"MANUAL-{intent.id.hex[:12].upper()}")
        )
        if transaction is None:
            transaction = Transaction(
                invoice_id=intent.invoice_id,
                payment_intent_id=intent.id,
                method=PaymentMethod.MPESA,
                amount_minor=intent.amount_minor,
                status=TransactionStatus.SUCCESS,
                reference=reference,
                provider_reference=intent.checkout_request_id,
                paid_at=utcnow(),
                notes="Manually confirmed from the reconciliation queue",
            )
            db.session.add(transaction)
        else:
            transaction.status = TransactionStatus.SUCCESS
            transaction.notes = "Manually accepted at reconciliation"
        intent.status = PaymentIntentStatus.SUCCESS
        invoice.primary_method = PaymentMethod.MPESA
        db.session.flush()
        recompute_invoice(
            invoice,
            actor=actor,
            trigger=payment_trigger("payment", transaction.id, transaction.reference),
        )
        apply_patient_money(invoice, transaction)
        enqueue_event(
            "payment.received",
            "payment_intent",
            intent.id,
            {
                "payment_intent_id": str(intent.id),
                "invoice_id": str(intent.invoice_id),
                "patient_id": str(invoice.patient_id),
                "amount_minor": int(intent.amount_minor),
                "reference": reference,
            },
        )
    else:
        intent.status = PaymentIntentStatus.FAILED
        if transaction is not None and transaction.status == TransactionStatus.UNCONFIRMED:
            transaction.status = TransactionStatus.FAILED
            transaction.notes = "Marked failed at reconciliation"
    record_audit(
        "payment.intent_resolve",
        "payment_intent",
        intent.id,
        actor=actor,
        after={
            "resolution": data["resolution"],
            "status": intent.status.value,
            "notes": data.get("notes"),
        },
    )
    db.session.commit()
    from app.notifications.emitters import mpesa_attention, payment_received

    if intent.status == PaymentIntentStatus.SUCCESS:
        transaction = Transaction.query.filter_by(payment_intent_id=intent.id).first()
        if transaction is not None:
            payment_received(invoice, transaction, actor=actor)
    else:
        mpesa_attention(intent, intent.status.value, data.get("notes"))
    return intent


def resolve_transaction(transaction, data, actor):
    """Settle a parked (UNCONFIRMED) payment from the reconciliation queue.

    Accepting it (SUCCESS) is only allowed when it could have been applied in the
    first place: the invoice is payable and the amount fits the outstanding
    balance. Otherwise the money must be returned to the payer and the
    transaction resolved as FAILED, so a click cannot overpay or pay a voided bill.
    """
    invoice = lock_invoice(transaction.invoice_id)
    if transaction.status != TransactionStatus.UNCONFIRMED:
        raise conflict(
            "Only unconfirmed payments can be resolved",
            {"transaction_id": str(transaction.id), "status": transaction.status.value},
        )
    if data["resolution"] == "SUCCESS":
        ensure_payable(
            invoice,
            "reconcile_transaction",
            "Return the money to the payer and resolve it as failed",
        )
        if int(transaction.amount_minor) > int(invoice.balance_minor):
            raise conflict(
                "Payment exceeds the outstanding balance; return the money to the payer "
                "and resolve it as failed",
                {
                    "amount_minor": int(transaction.amount_minor),
                    "balance_minor": int(invoice.balance_minor),
                },
            )
        transaction.status = TransactionStatus.SUCCESS
    else:
        transaction.status = TransactionStatus.FAILED
    recompute_invoice(
        invoice,
        actor=actor,
        trigger=payment_trigger("payment", transaction.id, transaction.reference),
    )
    apply_patient_money(
        invoice, transaction if transaction.status == TransactionStatus.SUCCESS else None
    )
    record_audit(
        "payment.reconcile",
        "transaction",
        transaction.id,
        actor=actor,
        after={
            "resolution": data["resolution"],
            "notes": data.get("notes"),
        },
    )
    db.session.commit()
    return transaction


def cash_expected_for(business_date):
    """Net cash expected in the drawer for a hospital business day.

    Successful cash payments increase the expected amount; completed refunds
    of cash transactions decrease it. Refunds are counted on the day they were
    approved, not the day the original payment was taken.
    """
    start, end = hospital_day_bounds(business_date)
    received = (
        db.session.query(func.coalesce(func.sum(Transaction.amount_minor), 0))
        .filter(
            Transaction.method == PaymentMethod.CASH,
            Transaction.status == TransactionStatus.SUCCESS,
            Transaction.paid_at >= start,
            Transaction.paid_at < end,
        )
        .scalar()
    )
    refunded = (
        db.session.query(func.coalesce(func.sum(Refund.amount_minor), 0))
        .join(Transaction, Refund.original_transaction_id == Transaction.id)
        .filter(
            Refund.status == RefundStatus.COMPLETED,
            Transaction.method == PaymentMethod.CASH,
            Refund.decided_at >= start,
            Refund.decided_at < end,
        )
        .scalar()
    )
    return int(received) - int(refunded)


def cash_reconciliation(data, actor):
    business_date = data["business_date"]
    expected = cash_expected_for(business_date)
    counted = int(data["counted_cash_minor"])
    variance = counted - expected
    item = CashReconciliation.query.filter_by(business_date=business_date).first()
    if item is None:
        item = CashReconciliation(business_date=business_date)
        db.session.add(item)
    item.expected_cash_minor = expected
    item.counted_cash_minor = counted
    item.variance_minor = variance
    item.status = (
        CashReconciliationStatus.BALANCED if variance == 0 else CashReconciliationStatus.DISCREPANCY
    )
    item.logged_by_id = actor.id if actor else None
    item.notes = data.get("notes")
    record_audit(
        "cash.reconcile",
        "cash_reconciliation",
        item.id,
        actor=actor,
        after={"expected": expected, "counted": counted, "variance": variance},
    )
    db.session.commit()
    if variance != 0:
        from app.notifications.emitters import cash_variance

        cash_variance(item)
    return item


def alert_admins(template_key, payload):
    """Create a modern in-app alert for every active admin."""
    from app.auth.models import User
    from app.common.enums import NotificationChannel, NotificationStatus, Role, UserStatus
    from app.notifications.models import Notification, NotificationTemplate
    from app.notifications.service import render_text

    template = NotificationTemplate.query.filter_by(
        key=template_key, channel=NotificationChannel.IN_APP, is_active=True
    ).first()
    title = render_text(template.subject or template.name, payload) if template else template_key
    body = render_text(template.body, payload) if template else template_key
    admins = User.query.filter_by(role=Role.ADMIN, status=UserStatus.ACTIVE).all()
    for admin in admins:
        db.session.add(
            Notification(
                recipient_user_id=admin.id,
                event_type=template_key,
                title=title,
                body=body,
                channel=NotificationChannel.IN_APP,
                template_key=template_key,
                payload=payload,
                status=NotificationStatus.SENT,
                sent_at=utcnow(),
            )
        )


def cash_summary(business_date):
    start, end = hospital_day_bounds(business_date)
    rows = (
        db.session.query(
            Transaction.method,
            func.coalesce(func.sum(Transaction.amount_minor), 0),
            func.count(Transaction.id),
        )
        .filter(
            Transaction.status == TransactionStatus.SUCCESS,
            Transaction.paid_at >= start,
            Transaction.paid_at < end,
        )
        .group_by(Transaction.method)
        .all()
    )
    return {
        "business_date": business_date.isoformat(),
        "methods": [
            {
                "method": method.value,
                "amount_minor": int(amount),
                "count": int(count),
            }
            for method, amount, count in rows
        ],
        "cash_expected_minor": cash_expected_for(business_date),
    }
