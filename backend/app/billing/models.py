from uuid import uuid4

from app.common.base import BaseModel, CreatedAtMixin, TimestampMixin, utcnow
from app.common.enums import (
    AllocationPayer,
    AllocationStatus,
    CashReconciliationStatus,
    DiscountStatus,
    InvoiceStatus,
    PaymentIntentStatus,
    PaymentMethod,
    RefundStatus,
    TransactionStatus,
    VoidRequestStatus,
)
from app.extensions import db


class Invoice(BaseModel, TimestampMixin):
    __tablename__ = "invoices"
    __table_args__ = (
        db.Index("ix_invoices_patient_date", "patient_id", "created_at"),
        db.Index("ix_invoices_status_date", "status", "created_at"),
        # An encounter has at most one open draft. The partial index lets the
        # same appointment be invoiced again after a void or after finalizing.
        db.Index(
            "uq_invoices_draft_appointment",
            "appointment_id",
            unique=True,
            sqlite_where=db.text("status = 'DRAFT'"),
            postgresql_where=db.text("status = 'DRAFT'"),
        ),
        # BIL-18: a visit (and its appointment) has at most one active invoice;
        # a voided one may be replaced by a reissue.
        db.Index(
            "uq_invoices_active_visit",
            "visit_id",
            unique=True,
            sqlite_where=db.text("status <> 'VOIDED' AND visit_id IS NOT NULL"),
            postgresql_where=db.text("status <> 'VOIDED' AND visit_id IS NOT NULL"),
        ),
        db.Index(
            "uq_invoices_active_appointment",
            "appointment_id",
            unique=True,
            sqlite_where=db.text("status <> 'VOIDED' AND appointment_id IS NOT NULL"),
            postgresql_where=db.text("status <> 'VOIDED' AND appointment_id IS NOT NULL"),
        ),
        db.UniqueConstraint("replaces_invoice_id", name="uq_invoices_replaces_invoice_id"),
        # LAB-6: a lab order has at most one active (non-voided) invoice.
        db.Index(
            "uq_invoices_active_lab_order",
            "lab_order_id",
            unique=True,
            sqlite_where=db.text("status <> 'VOIDED' AND lab_order_id IS NOT NULL"),
            postgresql_where=db.text("status <> 'VOIDED' AND lab_order_id IS NOT NULL"),
        ),
        # BIL-17: the official number exists exactly when the invoice was finalized.
        # Drafts have none; voided drafts (patient never seen) may have none.
        db.CheckConstraint(
            "status IN ('DRAFT', 'VOIDED') OR invoice_number IS NOT NULL",
            name="ck_invoices_number_when_final",
        ),
        db.CheckConstraint(
            "status <> 'DRAFT' OR invoice_number IS NULL",
            name="ck_invoices_draft_has_no_number",
        ),
    )

    # Drafts carry no number; the number is reserved only when the invoice is
    # finalized. Both SQLite and Postgres allow many NULLs in a unique index.
    invoice_number = db.Column(db.String(40), nullable=True, unique=True, index=True)
    patient_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("patient_profiles.id"),
        nullable=False,
        index=True,
    )
    appointment_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("appointments.id"),
        nullable=True,
        index=True,
    )
    visit_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("visits.id"),
        nullable=True,
        index=True,
    )
    # The voided invoice this one replaces (admin "Reissue invoice", BIL-18).
    replaces_invoice_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("invoices.id", name="fk_invoices_replaces_invoice_id"),
        nullable=True,
    )
    # LAB-6, BIL-17: a lab order's own invoice (never the consultation invoice).
    lab_order_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("lab_orders.id", name="fk_invoices_lab_order_id", ondelete="RESTRICT"),
        nullable=True,
    )
    department_id = db.Column(db.Uuid(as_uuid=True), db.ForeignKey("departments.id"), nullable=True)
    issued_by_id = db.Column(db.Uuid(as_uuid=True), db.ForeignKey("users.id"), nullable=True)
    currency = db.Column(db.String(3), nullable=False, default="KES")
    subtotal_minor = db.Column(db.BigInteger, nullable=False, default=0)
    discount_minor = db.Column(db.BigInteger, nullable=False, default=0)
    total_minor = db.Column(db.BigInteger, nullable=False, default=0)
    amount_paid_minor = db.Column(db.BigInteger, nullable=False, default=0)
    balance_minor = db.Column(db.BigInteger, nullable=False, default=0)
    status = db.Column(
        db.Enum(InvoiceStatus, native_enum=False, length=24),
        nullable=False,
        default=InvoiceStatus.DRAFT,
        index=True,
    )
    primary_method = db.Column(db.Enum(PaymentMethod, native_enum=False, length=16), nullable=True)
    void_reason = db.Column(db.Text, nullable=True)
    # Discount workflow: discount_minor is only what is applied. A discount
    # above the approval threshold waits in discount_requested_minor until an
    # admin other than the requester decides.
    discount_reason = db.Column(db.Text, nullable=True)
    discount_status = db.Column(
        db.Enum(DiscountStatus, native_enum=False, length=24), nullable=True
    )
    discount_requested_minor = db.Column(db.BigInteger, nullable=True)
    discount_requested_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id"), nullable=True
    )
    discount_decided_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id"), nullable=True
    )
    discount_decided_at = db.Column(db.DateTime(timezone=True), nullable=True)
    issued_at = db.Column(db.DateTime(timezone=True), nullable=True)
    finalized_at = db.Column(db.DateTime(timezone=True), nullable=True)
    due_at = db.Column(db.DateTime(timezone=True), nullable=True)

    patient = db.relationship("PatientProfile", lazy="joined")
    department = db.relationship("Department", lazy="joined")
    visit = db.relationship("Visit", lazy="joined")
    lines = db.relationship(
        "InvoiceLine", back_populates="invoice", cascade="all, delete-orphan", lazy="selectin"
    )
    allocations = db.relationship("InvoiceAllocation", back_populates="invoice", lazy="selectin")
    transactions = db.relationship("Transaction", back_populates="invoice", lazy="dynamic")

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)


class InvoiceLine(BaseModel, CreatedAtMixin):
    __tablename__ = "invoice_lines"

    invoice_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("invoices.id"), nullable=False, index=True
    )
    service_id = db.Column(db.Uuid(as_uuid=True), db.ForeignKey("services.id"), nullable=True)
    description = db.Column(db.String(255), nullable=False)
    service_code = db.Column(db.String(64), nullable=True)
    quantity = db.Column(db.Integer, nullable=False, default=1)
    unit_price_minor = db.Column(db.BigInteger, nullable=False)
    line_total_minor = db.Column(db.BigInteger, nullable=False)
    # PHM-5: a drug line keeps the price at prescribing; finalization re-prices
    # only service lines, so these never change after they are written.
    drug_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("drugs.id", ondelete="RESTRICT", name="fk_invoice_lines_drug_id"),
        nullable=True,
    )
    prescription_item_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey(
            "prescription_items.id",
            ondelete="RESTRICT",
            name="fk_invoice_lines_prescription_item_id",
        ),
        nullable=True,
    )

    invoice = db.relationship("Invoice", back_populates="lines")

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)


class InvoiceAllocation(BaseModel, TimestampMixin):
    __tablename__ = "invoice_allocations"

    invoice_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("invoices.id"), nullable=False, index=True
    )
    payer = db.Column(db.Enum(AllocationPayer, native_enum=False, length=16), nullable=False)
    amount_minor = db.Column(db.BigInteger, nullable=False)
    status = db.Column(
        db.Enum(AllocationStatus, native_enum=False, length=16),
        nullable=False,
        default=AllocationStatus.PENDING,
    )
    external_reference = db.Column(db.String(160), nullable=True)

    invoice = db.relationship("Invoice", back_populates="allocations")

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)


class PaymentIntent(BaseModel, TimestampMixin):
    __tablename__ = "payment_intents"
    __table_args__ = (
        db.UniqueConstraint("method", "checkout_request_id", name="uq_payment_intent_checkout"),
    )

    invoice_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("invoices.id"), nullable=False, index=True
    )
    method = db.Column(
        db.Enum(PaymentMethod, native_enum=False, length=16),
        nullable=False,
        default=PaymentMethod.MPESA,
    )
    amount_minor = db.Column(db.BigInteger, nullable=False)
    currency = db.Column(db.String(3), nullable=False, default="KES")
    phone = db.Column(db.String(32), nullable=True)
    checkout_request_id = db.Column(db.String(160), nullable=True, index=True)
    merchant_request_id = db.Column(db.String(160), nullable=True)
    status = db.Column(
        db.Enum(PaymentIntentStatus, native_enum=False, length=24),
        nullable=False,
        default=PaymentIntentStatus.PENDING,
        index=True,
    )
    idempotency_key = db.Column(db.String(128), nullable=True)
    created_by_id = db.Column(db.Uuid(as_uuid=True), db.ForeignKey("users.id"), nullable=True)
    provider_payload = db.Column(db.JSON, nullable=False, default=dict)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=True)

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)


class Transaction(BaseModel, CreatedAtMixin):
    __tablename__ = "transactions"
    __table_args__ = (
        db.Index("ix_transactions_invoice_status", "invoice_id", "status"),
        db.Index("ix_transactions_method_date", "method", "created_at"),
    )

    invoice_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("invoices.id"), nullable=False, index=True
    )
    allocation_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("invoice_allocations.id"),
        nullable=True,
    )
    payment_intent_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("payment_intents.id"),
        nullable=True,
    )
    method = db.Column(db.Enum(PaymentMethod, native_enum=False, length=16), nullable=False)
    amount_minor = db.Column(db.BigInteger, nullable=False)
    tendered_minor = db.Column(db.BigInteger, nullable=True)
    change_minor = db.Column(db.BigInteger, nullable=True)
    currency = db.Column(db.String(3), nullable=False, default="KES")
    status = db.Column(
        db.Enum(TransactionStatus, native_enum=False, length=24),
        nullable=False,
        default=TransactionStatus.SUCCESS,
        index=True,
    )
    reference = db.Column(db.String(160), nullable=True, unique=True, index=True)
    provider_reference = db.Column(db.String(160), nullable=True)
    idempotency_key = db.Column(db.String(128), nullable=True, unique=True)
    recorded_by_id = db.Column(db.Uuid(as_uuid=True), db.ForeignKey("users.id"), nullable=True)
    paid_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    notes = db.Column(db.Text, nullable=True)

    invoice = db.relationship("Invoice", back_populates="transactions")

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)


class VoidRequest(BaseModel, TimestampMixin):
    __tablename__ = "void_requests"

    invoice_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("invoices.id"), nullable=True, index=True
    )
    transaction_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("transactions.id"),
        nullable=True,
        index=True,
    )
    reason = db.Column(db.Text, nullable=False)
    requested_by_id = db.Column(db.Uuid(as_uuid=True), db.ForeignKey("users.id"), nullable=False)
    reviewed_by_id = db.Column(db.Uuid(as_uuid=True), db.ForeignKey("users.id"), nullable=True)
    status = db.Column(
        db.Enum(VoidRequestStatus, native_enum=False, length=16),
        nullable=False,
        default=VoidRequestStatus.PENDING,
    )
    decision_reason = db.Column(db.Text, nullable=True)
    decided_at = db.Column(db.DateTime(timezone=True), nullable=True)

    invoice = db.relationship("Invoice", lazy="joined")
    requested_by = db.relationship("User", foreign_keys=[requested_by_id], lazy="joined")
    reviewed_by = db.relationship("User", foreign_keys=[reviewed_by_id], lazy="joined")

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)


class Refund(BaseModel, TimestampMixin):
    __tablename__ = "refunds"

    invoice_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("invoices.id"), nullable=False, index=True
    )
    original_transaction_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("transactions.id"),
        nullable=False,
        index=True,
    )
    refund_transaction_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("transactions.id"), nullable=True
    )
    amount_minor = db.Column(db.BigInteger, nullable=False)
    reason = db.Column(db.Text, nullable=False)
    requested_by_id = db.Column(db.Uuid(as_uuid=True), db.ForeignKey("users.id"), nullable=False)
    approved_by_id = db.Column(db.Uuid(as_uuid=True), db.ForeignKey("users.id"), nullable=True)
    status = db.Column(
        db.Enum(RefundStatus, native_enum=False, length=16),
        nullable=False,
        default=RefundStatus.PENDING,
    )
    decided_at = db.Column(db.DateTime(timezone=True), nullable=True)

    invoice = db.relationship("Invoice", lazy="joined")
    original_transaction = db.relationship(
        "Transaction", foreign_keys=[original_transaction_id], lazy="joined"
    )
    requested_by = db.relationship("User", foreign_keys=[requested_by_id], lazy="joined")
    approved_by = db.relationship("User", foreign_keys=[approved_by_id], lazy="joined")

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)


class CashReconciliation(BaseModel, TimestampMixin):
    __tablename__ = "cash_reconciliations"

    business_date = db.Column(db.Date, nullable=False, unique=True, index=True)
    expected_cash_minor = db.Column(db.BigInteger, nullable=False, default=0)
    counted_cash_minor = db.Column(db.BigInteger, nullable=False, default=0)
    variance_minor = db.Column(db.BigInteger, nullable=False, default=0)
    status = db.Column(
        db.Enum(CashReconciliationStatus, native_enum=False, length=16),
        nullable=False,
        default=CashReconciliationStatus.OPEN,
    )
    logged_by_id = db.Column(db.Uuid(as_uuid=True), db.ForeignKey("users.id"), nullable=True)
    resolved_by_id = db.Column(db.Uuid(as_uuid=True), db.ForeignKey("users.id"), nullable=True)
    notes = db.Column(db.Text, nullable=True)

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)
