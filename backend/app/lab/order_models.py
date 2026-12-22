"""Lab orders, items and specimens (LAB-6 to LAB-9). Phase 2: order to specimen.

Phase 3 fills in ``results_entered`` (submitted for verification) and
``verified`` (verified and released). ``amended`` stays reserved for phase 4.
"""

from uuid import uuid4

from app.common.base import BaseModel, TimestampMixin
from app.extensions import db

RESTRICT = {"ondelete": "RESTRICT"}


class ItemStatus:
    ORDERED = "ordered"
    CLEARED_FOR_LAB = "cleared_for_lab"
    SAMPLE_COLLECTED = "sample_collected"
    SAMPLE_RECEIVED = "sample_received"
    IN_PROCESSING = "in_processing"
    # Phase 3: submitted for verification, then verified and released.
    RESULTS_ENTERED = "results_entered"
    VERIFIED = "verified"
    # Reserved for phase 4 (amendments; not implemented):
    AMENDED = "amended"
    CANCELLED = "cancelled"
    ALL = (
        ORDERED,
        CLEARED_FOR_LAB,
        SAMPLE_COLLECTED,
        SAMPLE_RECEIVED,
        IN_PROCESSING,
        RESULTS_ENTERED,
        VERIFIED,
        AMENDED,
        CANCELLED,
    )
    # Progress order used for the order's aggregate status.
    PROGRESS = (
        ORDERED,
        CLEARED_FOR_LAB,
        SAMPLE_COLLECTED,
        SAMPLE_RECEIVED,
        IN_PROCESSING,
        RESULTS_ENTERED,
        VERIFIED,
    )


class OrderStatus:
    DRAFT = "draft"
    ALL = ("draft", *ItemStatus.ALL)


class Clearance:
    NOT_CLEARED = "not_cleared"
    CLEARED = "cleared"
    EXEMPT = "exempt"
    OVERRIDE = "override"
    ALL = (NOT_CLEARED, CLEARED, EXEMPT, OVERRIDE)
    COLLECTABLE = (CLEARED, EXEMPT, OVERRIDE)


class SpecimenStatus:
    AWAITING_COLLECTION = "awaiting_collection"
    COLLECTED = "collected"
    RECEIVED = "received"
    IN_PROCESSING = "in_processing"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    ALL = (AWAITING_COLLECTION, COLLECTED, RECEIVED, IN_PROCESSING, REJECTED, CANCELLED)


REJECTION_CODES = {
    "hemolyzed": "Hemolyzed",
    "clotted": "Clotted",
    "insufficient": "Insufficient volume",
    "wrong_container": "Wrong container",
    "unlabelled": "Unlabelled",
    "other": "Other",
}


def _in(values):
    return ", ".join(f"'{value}'" for value in values)


PREGNANCY_CHECK = (
    "pregnancy_status IS NULL OR pregnancy_status IN ('yes', 'no', 'unknown', 'not_applicable')"
)


def _uuid_init(self, **kwargs):
    kwargs.setdefault("id", uuid4())
    BaseModel.__init__(self, **kwargs)


class LabOrder(BaseModel, TimestampMixin):
    __tablename__ = "lab_orders"
    __table_args__ = (
        db.CheckConstraint("priority IN ('routine', 'stat')", name="ck_lab_orders_priority"),
        db.CheckConstraint(f"status IN ({_in(OrderStatus.ALL)})", name="ck_lab_orders_status"),
        db.CheckConstraint(f"clearance IN ({_in(Clearance.ALL)})", name="ck_lab_orders_clearance"),
        db.CheckConstraint(
            "status = 'draft' OR signed_at IS NOT NULL", name="ck_lab_orders_signed"
        ),
        db.CheckConstraint(PREGNANCY_CHECK, name="ck_lab_orders_pregnancy"),
        db.Index("ix_lab_orders_status", "status", "clearance"),
    )

    visit_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("visits.id", **RESTRICT), nullable=False, index=True
    )
    patient_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("patient_profiles.id", **RESTRICT),
        nullable=False,
        index=True,
    )
    ordering_doctor_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("doctor_profiles.id", **RESTRICT), nullable=False
    )
    ordered_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=False
    )
    priority = db.Column(db.String(10), nullable=False, default="routine")
    status = db.Column(db.String(24), nullable=False, default=OrderStatus.DRAFT)
    clinical_notes = db.Column(db.Text, nullable=True)
    # yes / no / unknown, set by the ordering doctor (female patients in the
    # pregnancy age band); not_applicable otherwise. NULL on a draft until chosen.
    pregnancy_status = db.Column(db.String(16), nullable=True)
    signed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    clearance = db.Column(db.String(16), nullable=False, default=Clearance.NOT_CLEARED)
    clearance_reason = db.Column(db.Text, nullable=True)
    cleared_at = db.Column(db.DateTime(timezone=True), nullable=True)
    override_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    override_justification = db.Column(db.Text, nullable=True)
    cancel_reason = db.Column(db.Text, nullable=True)
    cancelled_at = db.Column(db.DateTime(timezone=True), nullable=True)
    cancelled_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    # Section 5: ordinary result review (does not gate release/trends/billing).
    reviewed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    reviewed_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    reviewed_on_behalf_of_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    review_note = db.Column(db.Text, nullable=True)

    items = db.relationship(
        "LabOrderItem", order_by="LabOrderItem.created_at", lazy="selectin", back_populates="order"
    )
    specimens = db.relationship(
        "Specimen", order_by="Specimen.created_at", lazy="selectin", back_populates="order"
    )
    patient = db.relationship("PatientProfile", lazy="joined")
    doctor = db.relationship("DoctorProfile", lazy="joined")

    __init__ = _uuid_init


class LabOrderItem(BaseModel, TimestampMixin):
    """One test, pinned to the approved catalog version it was ordered at."""

    __tablename__ = "lab_order_items"
    __table_args__ = (
        db.CheckConstraint(f"status IN ({_in(ItemStatus.ALL)})", name="ck_lab_items_status"),
        db.CheckConstraint(PREGNANCY_CHECK, name="ck_lab_items_pregnancy"),
        db.UniqueConstraint("order_id", "test_id", name="uq_lab_order_items_test"),
    )

    order_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("lab_orders.id", **RESTRICT),
        nullable=False,
        index=True,
    )
    test_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_tests.id", **RESTRICT), nullable=False
    )
    catalog_version_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_catalog_versions.id", **RESTRICT), nullable=False
    )
    version_number = db.Column(db.Integer, nullable=False)
    # Set when the item came from a panel (pinned to the panel's version too).
    panel_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_panels.id", **RESTRICT), nullable=True
    )
    panel_version_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_catalog_versions.id", **RESTRICT), nullable=True
    )
    # Copies from the pinned snapshot (never re-read from the live catalog).
    code = db.Column(db.String(40), nullable=False)
    name = db.Column(db.String(160), nullable=False)
    specimen_type_code = db.Column(db.String(32), nullable=False)
    specimen_type_name = db.Column(db.String(120), nullable=False)
    container = db.Column(db.String(160), nullable=True)
    is_sensitive = db.Column(db.Boolean, nullable=False, default=False)
    # The order's pregnancy status for this item (copied at signing; kept as it
    # was on a released item when the doctor later changes the order's status).
    pregnancy_status = db.Column(db.String(16), nullable=True)
    status = db.Column(db.String(24), nullable=False, default=ItemStatus.ORDERED)
    specimen_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_specimens.id", **RESTRICT), nullable=True
    )
    invoice_line_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("invoice_lines.id", **RESTRICT), nullable=True
    )
    cancel_reason = db.Column(db.Text, nullable=True)
    cancelled_at = db.Column(db.DateTime(timezone=True), nullable=True)
    cancelled_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    cleared_at = db.Column(db.DateTime(timezone=True), nullable=True)
    collected_at = db.Column(db.DateTime(timezone=True), nullable=True)
    received_at = db.Column(db.DateTime(timezone=True), nullable=True)
    processing_at = db.Column(db.DateTime(timezone=True), nullable=True)
    status_changed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    # Phase 3: entry, submission, return, verification and release (LAB-10..14).
    technician_comment = db.Column(db.Text, nullable=True)
    interpretation_system = db.Column(db.Text, nullable=True)
    interpretation_text = db.Column(db.Text, nullable=True)
    results_entered_at = db.Column(db.DateTime(timezone=True), nullable=True)
    submitted_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    return_count = db.Column(db.Integer, nullable=False, default=0)
    return_reason = db.Column(db.Text, nullable=True)
    returned_at = db.Column(db.DateTime(timezone=True), nullable=True)
    returned_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    verified_at = db.Column(db.DateTime(timezone=True), nullable=True)
    verified_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    self_verified = db.Column(db.Boolean, nullable=False, default=False)
    released_at = db.Column(db.DateTime(timezone=True), nullable=True)
    # Nullable TAT target; only set when the pinned test has a configured target.
    expected_ready_at = db.Column(db.DateTime(timezone=True), nullable=True)

    order = db.relationship("LabOrder", back_populates="items")

    __init__ = _uuid_init


class Specimen(BaseModel, TimestampMixin):
    """A physical sample. The accession ID is assigned at collection."""

    __tablename__ = "lab_specimens"
    __table_args__ = (
        db.CheckConstraint(
            f"status IN ({_in(SpecimenStatus.ALL)})", name="ck_lab_specimens_status"
        ),
        db.CheckConstraint(
            "status = 'awaiting_collection' OR status = 'cancelled' OR accession_id IS NOT NULL",
            name="ck_lab_specimens_accession",
        ),
        db.CheckConstraint(
            f"rejection_code IS NULL OR rejection_code IN ({_in(REJECTION_CODES)})",
            name="ck_lab_specimens_rejection_code",
        ),
        db.Index("ix_lab_specimens_status", "status", "created_at"),
    )

    accession_id = db.Column(db.String(24), nullable=True, unique=True)
    order_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("lab_orders.id", **RESTRICT),
        nullable=False,
        index=True,
    )
    specimen_type_code = db.Column(db.String(32), nullable=False)
    specimen_type_name = db.Column(db.String(120), nullable=False)
    container = db.Column(db.String(160), nullable=True)
    status = db.Column(db.String(24), nullable=False, default=SpecimenStatus.AWAITING_COLLECTION)
    collected_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    collected_at = db.Column(db.DateTime(timezone=True), nullable=True)
    received_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    received_at = db.Column(db.DateTime(timezone=True), nullable=True)
    processing_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    processing_at = db.Column(db.DateTime(timezone=True), nullable=True)
    rejection_code = db.Column(db.String(20), nullable=True)
    rejection_reason = db.Column(db.Text, nullable=True)
    rejected_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    rejected_at = db.Column(db.DateTime(timezone=True), nullable=True)
    recollection_of = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_specimens.id", **RESTRICT), nullable=True
    )

    order = db.relationship("LabOrder", back_populates="specimens")
    collector = db.relationship("User", foreign_keys=[collected_by_id], lazy="joined")

    __init__ = _uuid_init
