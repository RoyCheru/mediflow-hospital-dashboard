from app.notifications.service import notify


def _patient(patient):
    if patient is None:
        return {}
    return {
        "patient_id": str(patient.id),
        "patient_name": f"{patient.first_name} {patient.last_name}".strip(),
        "patient_number": patient.patient_number,
    }


def queue_checked_in(appointment):
    patient = appointment.patient
    doctor_user_id = appointment.doctor.user_id if appointment.doctor else None
    return notify(
        "queue.checked_in",
        appointment,
        {
            "entity_type": "appointment",
            "entity_id": str(appointment.id),
            **_patient(patient),
            "recipient_user_ids": [doctor_user_id] if doctor_user_id else [],
            "source": appointment.source.value,
            "urgency": appointment.urgency.value,
            "dedupe_key": f"queue.checked_in:{appointment.id}",
        },
    )


def urgent(appointment):
    patient = appointment.patient
    doctor_user_id = appointment.doctor.user_id if appointment.doctor else None
    return notify(
        "queue.urgent",
        appointment,
        {
            "entity_type": "appointment",
            "entity_id": str(appointment.id),
            **_patient(patient),
            "recipient_user_ids": [doctor_user_id] if doctor_user_id else [],
            "include_roles": True,
            "urgency": appointment.urgency.value,
            "severity": "WARNING",
            "dedupe_key": f"queue.urgent:{appointment.id}",
        },
    )


def visit_completed(visit, invoice):
    return notify(
        "visit.completed",
        visit,
        {
            "entity_type": "visit",
            "entity_id": str(visit.id),
            **_patient(visit.patient),
            "invoice_id": str(invoice.id) if invoice else None,
            "invoice_number": invoice.invoice_number if invoice else None,
            "dedupe_key": f"visit.completed:{visit.id}",
        },
    )


def payment_received(invoice, transaction, actor=None):
    context = {
        "entity_type": "invoice",
        "entity_id": str(invoice.id),
        **_patient(invoice.patient),
        "invoice_number": invoice.invoice_number,
        "amount": f"{transaction.amount_minor / 100:.2f}",
        "method": transaction.method.value,
        "reference": transaction.reference,
        "dedupe_key": f"payment.received:{transaction.id}",
    }
    notify(
        "payment.received",
        invoice,
        {
            **context,
            "recipient_user_ids": [
                value
                for value in (
                    getattr(actor, "id", None),
                    invoice.issued_by_id,
                )
                if value is not None
            ],
        },
    )
    receipt = notify(
        "payment.receipt",
        invoice,
        {
            **context,
            "patient_notify": True,
            "dedupe_key": f"payment.receipt:{transaction.id}",
        },
    )
    if getattr(invoice, "lab_order_id", None) is not None:
        # LAB-7: tell the lab the order is now cleared (in-app, no test names).
        from app.lab.orders import notify_cleared_for_invoice

        notify_cleared_for_invoice(invoice)
    return receipt


def mpesa_attention(intent, status, reason=None):
    from app.billing.models import Invoice

    invoice = Invoice.query.get(intent.invoice_id)
    return notify(
        "mpesa.attention",
        intent,
        {
            "entity_type": "payment_intent",
            "entity_id": str(intent.id),
            "checkout_id": intent.checkout_request_id or "",
            "invoice_id": str(intent.invoice_id),
            "invoice_number": invoice.invoice_number if invoice else None,
            "status": f"{status}{f' ({reason})' if reason else ''}",
            "severity": "WARNING",
            "dedupe_key": f"mpesa.attention:{intent.id}:{status}",
        },
    )


def void_requested(item):
    invoice = item.invoice
    return notify(
        "void.requested",
        item,
        {
            "entity_type": "void_request",
            "entity_id": str(item.id),
            "invoice_id": str(item.invoice_id) if item.invoice_id else None,
            "invoice_number": invoice.invoice_number if invoice else None,
            **_patient(invoice.patient if invoice else None),
            "reason": item.reason,
            "dedupe_key": f"void.requested:{item.id}",
        },
    )


def void_decided(item):
    invoice = item.invoice
    return notify(
        "void.decided",
        item,
        {
            "entity_type": "void_request",
            "entity_id": str(item.id),
            "invoice_id": str(item.invoice_id) if item.invoice_id else None,
            "invoice_number": invoice.invoice_number if invoice else None,
            **_patient(invoice.patient if invoice else None),
            "decision": item.status.value,
            "recipient_user_ids": [item.requested_by_id] if item.requested_by_id else [],
            "dedupe_key": f"void.decided:{item.id}",
        },
    )


def invoice_reissued(invoice, visit):
    return notify(
        "invoice.reissued",
        invoice,
        {
            "entity_type": "invoice",
            "entity_id": str(invoice.id),
            **_patient(visit.patient),
            "invoice_number": invoice.invoice_number,
            "dedupe_key": f"invoice.reissued:{invoice.id}",
        },
    )


def claim_status_changed(claim):
    return notify(
        "claim.status_changed",
        claim,
        {
            "entity_type": "claim",
            "entity_id": str(claim.id),
            "claim_id": str(claim.id),
            "invoice_id": str(claim.invoice_id),
            "invoice_number": getattr(claim.invoice, "invoice_number", None),
            "status": claim.status.value,
            "dedupe_key": f"claim.status_changed:{claim.id}:{claim.status.value}",
        },
    )


def cash_variance(item):
    return notify(
        "cash.variance",
        item,
        {
            "entity_type": "cash_reconciliation",
            "entity_id": str(item.id),
            "business_date": item.business_date.isoformat(),
            "variance": f"{item.variance_minor / 100:.2f}",
            "severity": "WARNING",
            "dedupe_key": f"cash.variance:{item.id}",
        },
    )


def appointment_event(event_type, appointment, template_key=None):
    patient = appointment.patient
    doctor_user_id = appointment.doctor.user_id if appointment.doctor else None
    context = {
        "entity_type": "appointment",
        "entity_id": str(appointment.id),
        **_patient(patient),
        "doctor_name": (
            appointment.doctor.user.full_name
            if appointment.doctor and appointment.doctor.user
            else "your doctor"
        ),
        "scheduled_start": appointment.scheduled_start.isoformat()
        if appointment.scheduled_start
        else "",
        "status": appointment.status.value,
        "recipient_user_ids": [doctor_user_id] if doctor_user_id else [],
        "include_roles": True,
        "dedupe_key": f"{event_type}:{appointment.id}:{appointment.updated_at}",
        **({"template_key": template_key} if template_key else {}),
    }
    created = notify(event_type, appointment, context)
    if event_type == "appointment.booked":
        created.extend(
            notify(
                "patient.booking_confirmation",
                appointment,
                {
                    **context,
                    "patient_notify": True,
                    "dedupe_key": f"patient.booking_confirmation:{appointment.id}",
                },
            )
        )
    elif event_type in {"appointment.rescheduled", "appointment.cancelled"}:
        created.extend(
            notify(
                "patient.appointment_change",
                appointment,
                {
                    **context,
                    "patient_notify": True,
                    "dedupe_key": (
                        f"patient.appointment_change:{appointment.id}:{appointment.updated_at}"
                    ),
                },
            )
        )
    return created


def attachment_uploaded(visit, attachment):
    return notify(
        "attachment.uploaded",
        attachment,
        {
            "entity_type": "attachment",
            "entity_id": str(attachment.id),
            **_patient(visit.patient),
            "attachment_type": attachment.attachment_type.value,
            "dedupe_key": f"attachment.uploaded:{attachment.id}",
        },
    )


def security_event(message, entity_id=None):
    return notify(
        "security.event",
        context={
            "entity_type": "security",
            "entity_id": entity_id,
            "message": message,
            "severity": "WARNING",
            "dedupe_key": f"security.event:{entity_id}:{message}",
        },
    )


def integration_failure(provider, error, key):
    return notify(
        "integration.failure",
        context={
            "entity_type": "integration",
            "entity_id": None,
            "provider": provider,
            "error": error,
            "severity": "ERROR",
            "dedupe_key": key,
        },
    )


def prescription_issued(visit, prescription):
    return notify(
        "patient.prescription_ready",
        prescription,
        {
            "entity_type": "prescription",
            "entity_id": str(prescription.id),
            **_patient(visit.patient),
            "patient_notify": True,
            "dedupe_key": f"patient.prescription_ready:{prescription.id}",
        },
    )


def invoice_issued(invoice, visit):
    return notify(
        "patient.invoice_issued",
        invoice,
        {
            "entity_type": "invoice",
            "entity_id": str(invoice.id),
            **_patient(visit.patient),
            "patient_notify": True,
            "invoice_number": invoice.invoice_number,
            "amount": f"{invoice.total_minor / 100:.2f}",
            "dedupe_key": f"patient.invoice_issued:{invoice.id}",
        },
    )
