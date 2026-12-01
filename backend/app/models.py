"""Import every model so SQLAlchemy and Alembic see the complete metadata."""

from app.ai_assistance.models import AIInteraction
from app.analytics.models import ReportExport
from app.audit.models import AuditLog
from app.auth.models import RefreshTokenFamily, User, VerificationToken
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
from app.claims.models import Claim, ClaimStatusHistory, EligibilityCheck
from app.clinical_records.models import (
    Attachment,
    Prescription,
    PrescriptionItem,
    ReferralLetter,
    Visit,
)
from app.common.models import IdempotencyKey, NumberSequence, OutboxEvent
from app.integrations.models import StorageConfig
from app.notifications.models import (
    ChannelConfig,
    Notification,
    NotificationAttempt,
    NotificationDelivery,
    NotificationRule,
    NotificationTemplate,
    SystemSetting,
)
from app.patients.models import ConsentRecord, PatientProfile
from app.pharmacy.models import (
    DispensingRecord,
    Drug,
    DrugPrice,
    PharmacyAlert,
    PharmacyDispensingAuditLog,
    StockBatch,
    StockMovement,
)
from app.scheduling.models import (
    Appointment,
    AvailabilityException,
    AvailabilityRule,
    Department,
    DoctorProfile,
    Service,
    ServicePrice,
)

__all__ = [
    "AIInteraction",
    "Appointment",
    "Attachment",
    "AuditLog",
    "AvailabilityException",
    "AvailabilityRule",
    "CashReconciliation",
    "Claim",
    "ClaimStatusHistory",
    "ConsentRecord",
    "Department",
    "DoctorProfile",
    "EligibilityCheck",
    "IdempotencyKey",
    "Invoice",
    "InvoiceAllocation",
    "InvoiceLine",
    "ChannelConfig",
    "Notification",
    "NotificationAttempt",
    "NotificationDelivery",
    "NotificationRule",
    "NotificationTemplate",
    "SystemSetting",
    "NumberSequence",
    "OutboxEvent",
    "PatientProfile",
    "PaymentIntent",
    "Prescription",
    "PrescriptionItem",
    "ReferralLetter",
    "RefreshTokenFamily",
    "Refund",
    "ReportExport",
    "Service",
    "ServicePrice",
    "Transaction",
    "User",
    "VerificationToken",
    "Visit",
    "VoidRequest",
    "StorageConfig",
    "DispensingRecord",
    "Drug",
    "DrugPrice",
    "PharmacyAlert",
    "PharmacyDispensingAuditLog",
    "StockBatch",
    "StockMovement",
]
