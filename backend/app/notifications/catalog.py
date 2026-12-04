from app.common.enums import NotificationChannel, Role

IN_APP = NotificationChannel.IN_APP.value
WHATSAPP = NotificationChannel.WHATSAPP.value
SMS = NotificationChannel.SMS.value
EMAIL = NotificationChannel.EMAIL.value

DEFAULT_SETTINGS = {
    "queue_warning_minutes": 10,
    "queue_escalation_minutes": 20,
    "reminder_offsets": [24, 2],
    "claim_aging_days": [14, 30, 60],
    "quiet_hours_start": "21:00",
    "quiet_hours_end": "07:00",
    "retry_max_attempts": 3,
    "retry_backoff_seconds": 60,
    "retention_days": 90,
    "default_sender_name": "MediFlow",
    "default_sender_email": "no-reply@mediflow.local",
}

DEFAULT_CHANNELS = [
    {"channel": EMAIL, "provider": "smtp", "settings": {}, "enabled": False},
    {"channel": SMS, "provider": "twilio", "settings": {}, "enabled": False},
    {"channel": WHATSAPP, "provider": "twilio", "settings": {}, "enabled": False},
]

DEFAULT_TEMPLATES = [
    (
        "booking_confirmation",
        "Appointment confirmed",
        "Hello {patient_name}, your appointment with {doctor_name} is "
        "confirmed for {scheduled_start}.",
    ),
    (
        "appointment_reminder_24h",
        "Appointment reminder",
        "Hello {patient_name}, reminder: your appointment is tomorrow at {scheduled_start}.",
    ),
    (
        "appointment_reminder_2h",
        "Appointment reminder",
        "Hello {patient_name}, your appointment starts in 2 hours at {scheduled_start}.",
    ),
    (
        "appointment_change",
        "Appointment updated",
        "Hello {patient_name}, your appointment has been updated. Status: {status}.",
    ),
    (
        "prescription_ready",
        "Prescription ready",
        "Hello {patient_name}, your prescription is ready for collection.",
    ),
    (
        "invoice_issued",
        "Invoice issued",
        "Hello {patient_name}, invoice {invoice_number} has been issued. Amount due: KES {amount}.",
    ),
    (
        "receipt",
        "Payment receipt",
        "Hello {patient_name}, we received your payment of KES {amount}. Reference: {reference}.",
    ),
    ("claim_aging_alert", "Aging SHA claim", "Claim {claim_id} has been open for {age_days} days."),
    (
        "cash_variance_alert",
        "Cash variance alert",
        "Cash reconciliation for {business_date} has a variance of KES {variance}.",
    ),
    (
        "mpesa_failed_alert",
        "M-Pesa payment needs attention",
        "M-Pesa payment {checkout_id} for invoice {invoice_id} is {status}.",
    ),
    (
        "discount_approval_alert",
        "Discount waiting for approval",
        "A discount of KES {amount} on invoice {invoice_number} needs approval: {reason}.",
    ),
    (
        "claim_patient_share_alert",
        "Patient balance increased after SHA decision",
        "Claim {claim_id} is {status}; the patient now owes KES {patient_share} "
        "on invoice {invoice_number}.",
    ),
    (
        "queue_checked_in",
        "Patient checked in",
        "Patient {patient_name} ({patient_number}) checked in. "
        "Source: {source}. Urgency: {urgency}.",
    ),
    (
        "queue_wait_warning",
        "Queue waiting warning",
        "Patient {patient_name} has been waiting for {waiting_minutes} minutes.",
    ),
    (
        "queue_wait_escalation",
        "Queue waiting escalation",
        "Patient {patient_name} has been waiting for {waiting_minutes} minutes. "
        "Please review the queue.",
    ),
    (
        "queue_urgent",
        "Urgent patient",
        "Patient {patient_name} is marked {urgency}. Please review.",
    ),
    (
        "visit_completed",
        "Invoice ready for payment",
        "Visit for {patient_name} is complete. Invoice {invoice_number} is ready for payment.",
    ),
    (
        "payment_received_staff",
        "Payment received",
        "Payment of KES {amount} received for invoice {invoice_number} ({method}).",
    ),
    (
        "mpesa_attention",
        "M-Pesa needs review",
        "M-Pesa payment {checkout_id} for invoice {invoice_number} is {status}.",
    ),
    ("void_requested", "Void request", "Void requested for invoice {invoice_number}: {reason}."),
    ("void_decided", "Void decision", "Void request for invoice {invoice_number} was {decision}."),
    (
        "invoice_reissued",
        "Invoice reissued",
        "Invoice {invoice_number} was reissued for {patient_name}.",
    ),
    (
        "claim_status_changed",
        "Claim status changed",
        "Claim {claim_id} for invoice {invoice_number} is now {status}.",
    ),
    (
        "appointment_booked_staff",
        "New appointment booked",
        "{patient_name} booked {scheduled_start} with {doctor_name}.",
    ),
    (
        "appointment_rescheduled",
        "Appointment rescheduled",
        "{patient_name}'s appointment with {doctor_name} moved to {scheduled_start}.",
    ),
    (
        "appointment_cancelled",
        "Appointment cancelled",
        "{patient_name}'s appointment with {doctor_name} was cancelled.",
    ),
    (
        "appointment_no_show",
        "Appointment marked no-show",
        "{patient_name} did not arrive for the {slot_time} appointment with {doctor_name}; "
        "marked no-show after {grace_minutes} minutes.",
    ),
    (
        "pharmacy_low_stock",
        "Low stock",
        "{drug_name} is low: {available} left (reorder level {reorder_level}).",
    ),
    (
        "pharmacy_expiry",
        "Stock expiry",
        "{drug_name} batch {batch_number} expires {expiry_date} ({window}).",
    ),
    (
        "pharmacy_reconciliation",
        "Stock mismatch",
        "{drug_name} batch {batch_number}: cached stock differs from the ledger by {difference}.",
    ),
    # Lab (LAB-7..9): bodies never name tests (sensitive tests must not leak).
    (
        "lab_stat_order",
        "STAT lab order",
        "STAT lab order {order_reference} for {patient_name}: {test_count} test(s).",
    ),
    (
        "lab_order_cleared",
        "Lab order ready for collection",
        "{priority} lab order {order_reference} for {patient_name} is cleared for collection.",
    ),
    (
        "lab_stat_override",
        "Lab clearance overridden",
        "{actor_name} used a STAT override on lab order {order_reference} for {patient_name}; "
        "the invoice stays open for payment.",
    ),
    (
        "lab_sample_rejected",
        "Lab sample rejected",
        "The {specimen_type} sample {accession_id} for {patient_name} was rejected "
        "({rejection_reason}). A recollection has been requested.",
    ),
    # Lab phase 3 (LAB-12, LAB-13, LAB-17): never values and never test names;
    # these may go out by WhatsApp, SMS or email to the doctor.
    (
        "lab_results_released",
        "Lab report ready",
        "A lab report is ready for {patient_name} (order {order_reference}).",
    ),
    (
        "lab_critical_result",
        "Critical lab result",
        "Critical lab result awaiting your acknowledgment for {patient_name} "
        "(order {order_reference}).",
    ),
    (
        "lab_critical_escalated",
        "Critical lab result not acknowledged",
        "A critical lab result for {patient_name} (order {order_reference}) has not been "
        "acknowledged by {doctor_name} after {minutes} minutes.",
    ),
    (
        "lab_results_returned",
        "Lab results returned",
        "{actor_name} returned results for order {order_reference} ({accession_id}) for "
        "correction: {reason}",
    ),
    (
        "attachment_uploaded",
        "New lab result or scan",
        "A new {attachment_type} was uploaded for {patient_name}.",
    ),
    (
        "integration_failure",
        "Integration failure",
        "The {provider} channel failed repeatedly: {error}.",
    ),
    ("security_alert", "Security alert", "Security event: {message}."),
    ("test_message", "MediFlow test notification", "This is a test notification from MediFlow."),
]

DEFAULT_RULES = [
    {
        "event_type": "queue.checked_in",
        "name": "Patient checked in",
        "recipient_roles": [Role.DOCTOR.value],
        "channels": [IN_APP],
        "template_key": "queue_checked_in",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "queue.wait_warning",
        "name": "Queue waiting warning",
        "recipient_roles": [Role.DOCTOR.value, Role.RECEPTIONIST.value, Role.ADMIN.value],
        "channels": [IN_APP],
        "template_key": "queue_wait_warning",
        "threshold_minutes": 10,
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "queue.wait_escalation",
        "name": "Queue waiting escalation",
        "recipient_roles": [Role.RECEPTIONIST.value, Role.ADMIN.value],
        "channels": [IN_APP],
        "template_key": "queue_wait_escalation",
        "threshold_minutes": 20,
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "queue.urgent",
        "name": "Urgent patient",
        "recipient_roles": [Role.DOCTOR.value, Role.ADMIN.value],
        "channels": [IN_APP],
        "template_key": "queue_urgent",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "visit.completed",
        "name": "Visit completed and invoice ready",
        "recipient_roles": [Role.CASHIER.value, Role.RECEPTIONIST.value],
        "channels": [IN_APP],
        "template_key": "visit_completed",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "payment.received",
        "name": "Payment received",
        "recipient_roles": [Role.RECEPTIONIST.value, Role.CASHIER.value],
        "channels": [IN_APP],
        "template_key": "payment_received_staff",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "payment.receipt",
        "name": "Patient payment receipt",
        "recipient_roles": [Role.PATIENT.value],
        "channels": [IN_APP, WHATSAPP, SMS, EMAIL],
        "template_key": "receipt",
        "quiet_hours_exempt": False,
    },
    {
        "event_type": "mpesa.attention",
        "name": "M-Pesa payment needs review",
        "recipient_roles": [Role.CASHIER.value, Role.ADMIN.value],
        "channels": [IN_APP],
        "template_key": "mpesa_failed_alert",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "void.requested",
        "name": "Void requested",
        "recipient_roles": [Role.ADMIN.value],
        "channels": [IN_APP],
        "template_key": "void_requested",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "void.decided",
        "name": "Void decision",
        "recipient_roles": [],
        "channels": [IN_APP],
        "template_key": "void_decided",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "invoice.reissued",
        "name": "Invoice reissued",
        "recipient_roles": [Role.CASHIER.value, Role.RECEPTIONIST.value],
        "channels": [IN_APP],
        "template_key": "invoice_reissued",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "claim.status_changed",
        "name": "Claim status changed",
        "recipient_roles": [Role.ADMIN.value],
        "channels": [IN_APP],
        "template_key": "claim_status_changed",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "claim.aging",
        "name": "Claim aging alert",
        "recipient_roles": [Role.ADMIN.value],
        "channels": [IN_APP],
        "template_key": "claim_aging_alert",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "cash.variance",
        "name": "Cash variance",
        "recipient_roles": [Role.ADMIN.value],
        "channels": [IN_APP],
        "template_key": "cash_variance_alert",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "appointment.booked",
        "name": "Appointment booked",
        "recipient_roles": [Role.DOCTOR.value, Role.RECEPTIONIST.value],
        "channels": [IN_APP],
        "template_key": "appointment_booked_staff",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "appointment.rescheduled",
        "name": "Appointment rescheduled",
        "recipient_roles": [Role.DOCTOR.value, Role.RECEPTIONIST.value],
        "channels": [IN_APP],
        "template_key": "appointment_rescheduled",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "appointment.cancelled",
        "name": "Appointment cancelled",
        "recipient_roles": [Role.DOCTOR.value, Role.RECEPTIONIST.value],
        "channels": [IN_APP],
        "template_key": "appointment_cancelled",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "pharmacy.low_stock",
        "name": "Pharmacy low stock",
        "recipient_roles": [Role.PHARMACIST.value, Role.ADMIN.value],
        "channels": [IN_APP],
        "template_key": "pharmacy_low_stock",
        "severity": "WARNING",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "pharmacy.expiry",
        "name": "Pharmacy stock expiry",
        "recipient_roles": [Role.PHARMACIST.value, Role.ADMIN.value],
        "channels": [IN_APP],
        "template_key": "pharmacy_expiry",
        "severity": "WARNING",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "pharmacy.reconciliation",
        "name": "Pharmacy stock reconciliation mismatch",
        "recipient_roles": [Role.ADMIN.value],
        "channels": [IN_APP],
        "template_key": "pharmacy_reconciliation",
        "severity": "CRITICAL",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "lab.stat_order",
        "name": "New STAT lab order",
        "recipient_roles": [
            Role.LAB_TECHNICIAN.value,
            Role.SENIOR_LAB_TECHNOLOGIST.value,
            Role.LAB_MANAGER.value,
        ],
        "channels": [IN_APP],
        "template_key": "lab_stat_order",
        "severity": "WARNING",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "lab.order_cleared",
        "name": "Lab order cleared for collection",
        "recipient_roles": [
            Role.LAB_TECHNICIAN.value,
            Role.SENIOR_LAB_TECHNOLOGIST.value,
            Role.LAB_MANAGER.value,
        ],
        "channels": [IN_APP],
        "template_key": "lab_order_cleared",
        "severity": "INFO",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "lab.stat_override",
        "name": "Lab STAT override used",
        "recipient_roles": [Role.ADMIN.value, Role.CASHIER.value],
        "channels": [IN_APP],
        "template_key": "lab_stat_override",
        "severity": "WARNING",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "lab.sample_rejected",
        "name": "Lab sample rejected",
        "recipient_roles": [Role.DOCTOR.value],
        "channels": [IN_APP],
        "template_key": "lab_sample_rejected",
        "severity": "WARNING",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "lab.results_released",
        "name": "Lab results released",
        "recipient_roles": [Role.DOCTOR.value],
        "channels": [IN_APP, WHATSAPP, EMAIL],
        "template_key": "lab_results_released",
        "severity": "INFO",
        "quiet_hours_exempt": False,
    },
    {
        "event_type": "lab.critical_result",
        "name": "Critical lab result released",
        "recipient_roles": [Role.DOCTOR.value],
        "channels": [IN_APP, WHATSAPP, SMS],
        "template_key": "lab_critical_result",
        "severity": "CRITICAL",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "lab.critical_escalated",
        "name": "Critical lab result escalated",
        "recipient_roles": [Role.ADMIN.value],
        "channels": [IN_APP],
        "template_key": "lab_critical_escalated",
        "severity": "CRITICAL",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "lab.results_returned",
        "name": "Lab results returned to technician",
        "recipient_roles": [Role.LAB_TECHNICIAN.value, Role.SENIOR_LAB_TECHNOLOGIST.value],
        "channels": [IN_APP],
        "template_key": "lab_results_returned",
        "severity": "WARNING",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "appointment.no_show",
        "name": "Appointment marked no-show automatically",
        "recipient_roles": [Role.RECEPTIONIST.value, Role.ADMIN.value],
        "channels": [IN_APP],
        "template_key": "appointment_no_show",
        "severity": "INFO",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "patient.appointment_reminder_24h",
        "name": "Appointment reminder (24 hours)",
        "recipient_roles": [Role.PATIENT.value],
        "channels": [IN_APP, WHATSAPP, SMS, EMAIL],
        "template_key": "appointment_reminder_24h",
        "quiet_hours_exempt": False,
    },
    {
        "event_type": "patient.appointment_reminder_2h",
        "name": "Appointment reminder (2 hours)",
        "recipient_roles": [Role.PATIENT.value],
        "channels": [IN_APP, WHATSAPP, SMS, EMAIL],
        "template_key": "appointment_reminder_2h",
        "quiet_hours_exempt": False,
    },
    {
        "event_type": "attachment.uploaded",
        "name": "Attachment uploaded",
        "recipient_roles": [Role.DOCTOR.value],
        "channels": [IN_APP],
        "template_key": "attachment_uploaded",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "integration.failure",
        "name": "Integration failure",
        "recipient_roles": [Role.ADMIN.value],
        "channels": [IN_APP],
        "template_key": "integration_failure",
        "quiet_hours_exempt": True,
    },
    {
        "event_type": "security.event",
        "name": "Security event",
        "recipient_roles": [Role.ADMIN.value],
        "channels": [IN_APP],
        "template_key": "security_alert",
        "quiet_hours_exempt": True,
    },
]

DEFAULT_RULES_BY_EVENT = {item["event_type"]: item for item in DEFAULT_RULES}
