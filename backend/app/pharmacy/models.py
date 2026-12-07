"""Pharmacy inventory, prices and dispensing (PHM-1 to PHM-8).

Money is integer minor units (KES cents). Ledger and audit timestamps come
from the database (server_default), never from the application or a request.
Foreign keys are ON DELETE RESTRICT so no delete can remove history.
"""

from uuid import uuid4

from sqlalchemy import DDL, event, func

from app.common.append_only import make_append_only
from app.common.base import BaseModel, TimestampMixin
from app.extensions import db

RESTRICT = {"ondelete": "RESTRICT"}


class BatchStatus:
    ACTIVE = "ACTIVE"
    QUARANTINED = "QUARANTINED"
    EXPIRED = "EXPIRED"
    DEPLETED = "DEPLETED"
    ALL = (ACTIVE, QUARANTINED, EXPIRED, DEPLETED)


class MovementType:
    RECEIPT = "RECEIPT"
    DISPENSE = "DISPENSE"
    DISPENSE_REVERSAL = "DISPENSE_REVERSAL"
    ADJUSTMENT = "ADJUSTMENT"
    EXPIRY_WRITEOFF = "EXPIRY_WRITEOFF"
    ALL = (RECEIPT, DISPENSE, DISPENSE_REVERSAL, ADJUSTMENT, EXPIRY_WRITEOFF)


class DispenseStatus:
    DISPENSED = "DISPENSED"
    REVERSAL = "REVERSAL"


class AlertKind:
    LOW_STOCK = "LOW_STOCK"
    EXPIRY_WARNING = "EXPIRY_WARNING"
    EXPIRY_CRITICAL = "EXPIRY_CRITICAL"
    EXPIRED = "EXPIRED"
    RECONCILIATION = "RECONCILIATION"


def _quoted(values):
    return ", ".join(f"'{value}'" for value in values)


class Drug(BaseModel, TimestampMixin):
    __tablename__ = "drugs"
    __table_args__ = (
        db.UniqueConstraint("generic_name", "strength", "dosage_form", name="uq_drugs_identity"),
        db.CheckConstraint("reorder_level >= 0", name="ck_drugs_reorder_level"),
    )

    # Identity: immutable once a prescription item or a batch references the drug.
    generic_name = db.Column(db.String(160), nullable=False)
    strength = db.Column(db.String(60), nullable=False)
    dosage_form = db.Column(db.String(60), nullable=False)
    brand_name = db.Column(db.String(160), nullable=True)
    unit_of_measure = db.Column(db.String(30), nullable=False, default="unit")
    category = db.Column(db.String(80), nullable=True, index=True)
    reorder_level = db.Column(db.Integer, nullable=False, default=0)
    requires_prescription = db.Column(db.Boolean, nullable=False, default=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)

    @property
    def display_name(self):
        return f"{self.generic_name} {self.strength} {self.dosage_form}".strip()


class DrugPrice(BaseModel):
    """Effective-dated selling price. Exactly one current row (effective_to IS
    NULL) per drug. Rows are never deleted; effective_to is set once, when the
    next price replaces it (enforced by a database trigger)."""

    __tablename__ = "drug_prices"
    __table_args__ = (
        db.Index(
            "uq_drug_prices_current",
            "drug_id",
            unique=True,
            postgresql_where=db.text("effective_to IS NULL"),
            sqlite_where=db.text("effective_to IS NULL"),
        ),
        db.CheckConstraint("price_minor >= 0", name="ck_drug_prices_price"),
    )

    drug_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("drugs.id", **RESTRICT), nullable=False, index=True
    )
    price_minor = db.Column(db.BigInteger, nullable=False)
    effective_from = db.Column(db.DateTime(timezone=True), nullable=False)
    effective_to = db.Column(db.DateTime(timezone=True), nullable=True)
    reason = db.Column(db.Text, nullable=False)
    changed_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now())

    changed_by = db.relationship("User", lazy="joined")

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)


class StockBatch(BaseModel, TimestampMixin):
    __tablename__ = "stock_batches"
    __table_args__ = (
        db.UniqueConstraint("drug_id", "batch_number", name="uq_stock_batches_drug_batch"),
        db.CheckConstraint("quantity_on_hand >= 0", name="ck_stock_batches_on_hand"),
        db.CheckConstraint("quantity_received > 0", name="ck_stock_batches_received"),
        db.CheckConstraint("unit_cost_minor >= 0", name="ck_stock_batches_unit_cost"),
        db.CheckConstraint(
            f"status IN ({_quoted(BatchStatus.ALL)})", name="ck_stock_batches_status"
        ),
        db.Index("ix_stock_batches_fefo", "drug_id", "status", "expiry_date"),
    )

    drug_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("drugs.id", **RESTRICT), nullable=False, index=True
    )
    batch_number = db.Column(db.String(60), nullable=False)
    supplier = db.Column(db.String(160), nullable=True)
    received_date = db.Column(db.Date, nullable=False)
    expiry_date = db.Column(db.Date, nullable=False)
    quantity_received = db.Column(db.Integer, nullable=False)
    # Cached sum of this batch's stock_movements, kept in the same transaction.
    quantity_on_hand = db.Column(db.Integer, nullable=False)
    unit_cost_minor = db.Column(db.BigInteger, nullable=False, default=0)
    status = db.Column(db.String(16), nullable=False, default=BatchStatus.ACTIVE)
    created_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )

    drug = db.relationship("Drug", lazy="joined")

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)


class StockMovement(BaseModel):
    """Append-only stock ledger. quantity_delta is signed."""

    __tablename__ = "stock_movements"
    __table_args__ = (
        db.CheckConstraint(
            f"movement_type IN ({_quoted(MovementType.ALL)})", name="ck_stock_movements_type"
        ),
        db.CheckConstraint("quantity_delta <> 0", name="ck_stock_movements_delta"),
        db.Index("ix_stock_movements_batch_time", "batch_id", "created_at"),
    )

    batch_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("stock_batches.id", **RESTRICT),
        nullable=False,
    )
    drug_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("drugs.id", **RESTRICT), nullable=False, index=True
    )
    movement_type = db.Column(db.String(24), nullable=False)
    quantity_delta = db.Column(db.Integer, nullable=False)
    reason = db.Column(db.Text, nullable=True)
    reference_type = db.Column(db.String(40), nullable=True)
    reference_id = db.Column(db.Uuid(as_uuid=True), nullable=True)
    actor_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now())

    actor = db.relationship("User", lazy="joined")

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)


class DispensingRecord(BaseModel):
    """One row per batch used by a dispense (or per reversal of one).

    quantity is always positive; status says whether stock went out
    (DISPENSED) or back (REVERSAL, with reversal_of the original record).
    """

    __tablename__ = "dispensing_records"
    __table_args__ = (
        db.CheckConstraint("quantity > 0", name="ck_dispensing_records_quantity"),
        db.CheckConstraint(
            "status IN ('DISPENSED', 'REVERSAL')", name="ck_dispensing_records_status"
        ),
        db.CheckConstraint(
            "(status = 'REVERSAL') = (reversal_of IS NOT NULL)",
            name="ck_dispensing_records_reversal",
        ),
        db.UniqueConstraint("reversal_of", name="uq_dispensing_records_reversal_of"),
        db.Index("ix_dispensing_records_item", "prescription_item_id"),
    )

    prescription_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("prescriptions.id", **RESTRICT), nullable=False
    )
    prescription_item_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("prescription_items.id", **RESTRICT),
        nullable=False,
    )
    patient_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("patient_profiles.id", **RESTRICT),
        nullable=False,
        index=True,
    )
    drug_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("drugs.id", **RESTRICT), nullable=False, index=True
    )
    batch_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("stock_batches.id", **RESTRICT), nullable=False
    )
    batch_number = db.Column(db.String(60), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    unit_price_minor = db.Column(db.BigInteger, nullable=False)
    status = db.Column(db.String(16), nullable=False, default=DispenseStatus.DISPENSED)
    reversal_of = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("dispensing_records.id", **RESTRICT), nullable=True
    )
    reason = db.Column(db.Text, nullable=True)
    # "<Idempotency-Key>:<n>" for the n-th batch of a request; request_key groups them.
    idempotency_key = db.Column(db.String(200), nullable=True, unique=True)
    request_key = db.Column(db.String(160), nullable=True, index=True)
    dispensed_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=False
    )
    dispensed_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now())

    drug = db.relationship("Drug", lazy="joined")
    dispensed_by = db.relationship("User", lazy="joined")

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)


class PharmacyDispensingAuditLog(BaseModel):
    """Strict, append-only record of every batch touched by a dispense or reversal."""

    __tablename__ = "pharmacy_dispensing_audit_log"
    __table_args__ = (
        db.Index("ix_pharmacy_audit_time", "timestamp"),
        db.Index("ix_pharmacy_audit_drug_time", "drug_id", "timestamp"),
        db.Index("ix_pharmacy_audit_patient", "patient_id"),
    )

    drug_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("drugs.id", **RESTRICT), nullable=False
    )
    batch_number = db.Column(db.String(60), nullable=False)
    # Signed: negative for a reversal returning stock.
    qty = db.Column(db.Integer, nullable=False)
    patient_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("patient_profiles.id", **RESTRICT), nullable=False
    )
    prescription_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("prescriptions.id", **RESTRICT), nullable=False
    )
    dispensed_by = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=False
    )
    timestamp = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now())
    dispensing_record_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("dispensing_records.id", **RESTRICT),
        nullable=False,
    )
    prescription_item_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("prescription_items.id", **RESTRICT),
        nullable=False,
    )
    unit_price_snapshot = db.Column(db.BigInteger, nullable=False)
    reversal_of = db.Column(db.Uuid(as_uuid=True), nullable=True)

    drug = db.relationship("Drug", lazy="joined")
    dispenser = db.relationship("User", lazy="joined")

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)


class PharmacyAlert(BaseModel):
    """Open alerts (resolved_at IS NULL). One open alert per drug, batch and kind,
    so a low-stock crossing alerts once until it is resolved by a restock."""

    __tablename__ = "pharmacy_alerts"
    __table_args__ = (
        db.Index(
            "uq_pharmacy_alerts_open",
            "kind",
            "drug_id",
            "batch_key",
            unique=True,
            postgresql_where=db.text("resolved_at IS NULL"),
            sqlite_where=db.text("resolved_at IS NULL"),
        ),
    )

    kind = db.Column(db.String(24), nullable=False, index=True)
    drug_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("drugs.id", **RESTRICT), nullable=False
    )
    batch_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("stock_batches.id", **RESTRICT), nullable=True
    )
    # batch id as text, or "" for drug-level alerts (NULLs are distinct in unique indexes).
    batch_key = db.Column(db.String(40), nullable=False, default="")
    detail = db.Column(db.JSON, nullable=False, default=dict)
    opened_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now())
    resolved_at = db.Column(db.DateTime(timezone=True), nullable=True)

    drug = db.relationship("Drug", lazy="joined")

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)


for _model in (StockMovement, PharmacyDispensingAuditLog, DispensingRecord):

    @event.listens_for(_model, "before_update")
    def _no_update(mapper, connection, target):
        raise ValueError(f"{target.__tablename__} is append-only: UPDATE refused")

    @event.listens_for(_model, "before_delete")
    def _no_delete(mapper, connection, target):
        raise ValueError(f"{target.__tablename__} is append-only: DELETE refused")

    make_append_only(_model.__table__)


# drug_prices: no DELETE or TRUNCATE; an UPDATE may only close the current row
# (effective_to NULL -> a value), changing nothing else.
DRUG_PRICE_FUNCTION = "mediflow_drug_price_guard"


def drug_price_guard_statements(dialect_name):
    if dialect_name == "postgresql":
        return [
            f"""
            CREATE OR REPLACE FUNCTION {DRUG_PRICE_FUNCTION}() RETURNS trigger
            LANGUAGE plpgsql AS $$
            BEGIN
                IF TG_OP = 'UPDATE'
                   AND OLD.effective_to IS NULL AND NEW.effective_to IS NOT NULL
                   AND NEW.id = OLD.id AND NEW.drug_id = OLD.drug_id
                   AND NEW.price_minor = OLD.price_minor
                   AND NEW.effective_from = OLD.effective_from
                   AND NEW.reason = OLD.reason
                   AND NEW.changed_by_id IS NOT DISTINCT FROM OLD.changed_by_id
                   AND NEW.created_at = OLD.created_at THEN
                    RETURN NEW;
                END IF;
                RAISE EXCEPTION USING
                    MESSAGE = 'drug_prices is append-only: ' || TG_OP || ' refused',
                    ERRCODE = 'insufficient_privilege';
            END
            $$
            """,
            "DROP TRIGGER IF EXISTS trg_drug_prices_guard ON drug_prices",
            f"""
            CREATE TRIGGER trg_drug_prices_guard BEFORE UPDATE OR DELETE ON drug_prices
            FOR EACH ROW EXECUTE FUNCTION {DRUG_PRICE_FUNCTION}()
            """,
            "DROP TRIGGER IF EXISTS trg_drug_prices_no_truncate ON drug_prices",
            f"""
            CREATE TRIGGER trg_drug_prices_no_truncate BEFORE TRUNCATE ON drug_prices
            FOR EACH STATEMENT EXECUTE FUNCTION {DRUG_PRICE_FUNCTION}()
            """,
        ]
    if dialect_name == "sqlite":
        return [
            """
            CREATE TRIGGER IF NOT EXISTS trg_drug_prices_no_delete BEFORE DELETE ON drug_prices
            BEGIN SELECT RAISE(ABORT, 'drug_prices is append-only: DELETE refused'); END
            """,
            """
            CREATE TRIGGER IF NOT EXISTS trg_drug_prices_guard BEFORE UPDATE ON drug_prices
            WHEN NOT (OLD.effective_to IS NULL AND NEW.effective_to IS NOT NULL
                      AND NEW.id = OLD.id AND NEW.drug_id = OLD.drug_id
                      AND NEW.price_minor = OLD.price_minor
                      AND NEW.effective_from = OLD.effective_from
                      AND NEW.reason = OLD.reason
                      AND NEW.changed_by_id IS OLD.changed_by_id
                      AND NEW.created_at = OLD.created_at)
            BEGIN SELECT RAISE(ABORT, 'drug_prices is append-only: UPDATE refused'); END
            """,
        ]
    return []


for _dialect in ("postgresql", "sqlite"):
    for _statement in drug_price_guard_statements(_dialect):
        event.listen(
            DrugPrice.__table__, "after_create", DDL(_statement).execute_if(dialect=_dialect)
        )

APPEND_ONLY_TABLES = (
    "stock_movements",
    "pharmacy_dispensing_audit_log",
    "dispensing_records",
)
