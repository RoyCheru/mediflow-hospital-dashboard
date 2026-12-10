"""Official lab reports, report sharing and result amendments (LAB-15..LAB-17, phase 4).

A ``LabReport`` is an immutable PDF generated from release snapshots. New report
versions are appended when more results of the same order are released or when a
result is amended; an earlier report is never overwritten. ``LabReportShare`` is
the doctor's explicit decision to show a report to the patient.
"""

from uuid import uuid4

from app.common.append_only import make_append_only
from app.common.base import BaseModel, TimestampMixin
from app.extensions import db

RESTRICT = {"ondelete": "RESTRICT"}


class ReportKind:
    ORIGINAL = "original"
    AMENDED = "amended"
    ALL = (ORIGINAL, AMENDED)


class AmendmentStatus:
    DRAFT = "draft"
    SUBMITTED = "submitted"
    VERIFIED = "verified"
    CANCELLED = "cancelled"
    ALL = (DRAFT, SUBMITTED, VERIFIED, CANCELLED)


AMENDMENT_REASONS = {
    "transcription_error": "Transcription error",
    "wrong_patient_value": "Wrong patient value",
    "analyzer_rerun": "Analyzer re-run",
    "other": "Other",
}


def _in(values):
    return ", ".join(f"'{value}'" for value in values)


def _uuid_init(self, **kwargs):
    kwargs.setdefault("id", uuid4())
    BaseModel.__init__(self, **kwargs)


class LabReport(BaseModel, TimestampMixin):
    """An immutable stored PDF for one release state of an order."""

    __tablename__ = "lab_reports"
    __table_args__ = (
        db.UniqueConstraint("order_id", "version_number", name="uq_lab_report_order_version"),
        db.CheckConstraint(f"kind IN ({_in(ReportKind.ALL)})", name="ck_lab_reports_kind"),
        db.Index("ix_lab_reports_order_created", "order_id", "created_at"),
    )

    order_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_orders.id", **RESTRICT), nullable=False
    )
    patient_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("patient_profiles.id", **RESTRICT), nullable=False
    )
    doctor_user_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    amendment_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("lab_result_amendments.id", **RESTRICT),
        nullable=True,
    )
    version_number = db.Column(db.Integer, nullable=False)
    reference = db.Column(db.String(40), nullable=False, unique=True, index=True)
    verification_code = db.Column(db.String(32), nullable=False, unique=True, index=True)
    kind = db.Column(db.String(12), nullable=False, default=ReportKind.ORIGINAL)
    supersedes_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_reports.id", **RESTRICT), nullable=True
    )
    storage_key = db.Column(db.String(500), nullable=False, unique=True)
    sha256 = db.Column(db.String(64), nullable=False)
    byte_size = db.Column(db.Integer, nullable=False)
    page_count = db.Column(db.Integer, nullable=False)
    has_sensitive = db.Column(db.Boolean, nullable=False, default=False)
    item_ids = db.Column(db.JSON, nullable=False, default=list)
    released_at = db.Column(db.DateTime(timezone=True), nullable=False)
    generated_at = db.Column(db.DateTime(timezone=True), nullable=False)
    generated_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )

    __init__ = _uuid_init


class LabReportShare(BaseModel, TimestampMixin):
    """A doctor's explicit share of a released order's report with the patient."""

    __tablename__ = "lab_report_shares"
    __table_args__ = (
        db.Index("ix_lab_report_shares_order_active", "order_id", "revoked_at"),
        db.Index("ix_lab_report_shares_patient_active", "patient_id", "revoked_at"),
    )

    order_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_orders.id", **RESTRICT), nullable=False
    )
    report_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_reports.id", **RESTRICT), nullable=False
    )
    patient_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("patient_profiles.id", **RESTRICT), nullable=False
    )
    doctor_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("doctor_profiles.id", **RESTRICT), nullable=False
    )
    shared_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=False
    )
    shared_at = db.Column(db.DateTime(timezone=True), nullable=False)
    comment = db.Column(db.Text, nullable=True)
    on_behalf = db.Column(db.Boolean, nullable=False, default=False)
    reason = db.Column(db.Text, nullable=True)
    sensitive_item_ids = db.Column(db.JSON, nullable=False, default=list)
    critical_confirmed = db.Column(db.Boolean, nullable=False, default=False)
    auto_amendment = db.Column(db.Boolean, nullable=False, default=False)
    last_notified_at = db.Column(db.DateTime(timezone=True), nullable=True)
    revoked_at = db.Column(db.DateTime(timezone=True), nullable=True)
    revoked_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    revoke_reason = db.Column(db.Text, nullable=True)

    report = db.relationship("LabReport", lazy="joined")

    __init__ = _uuid_init


class LabResultAmendment(BaseModel, TimestampMixin):
    """A post-release amendment; each amendment creates a new result version."""

    __tablename__ = "lab_result_amendments"
    __table_args__ = (
        db.UniqueConstraint("item_id", "to_version", name="uq_lab_amendment_item_version"),
        db.CheckConstraint(
            f"status IN ({_in(AmendmentStatus.ALL)})", name="ck_lab_amendments_status"
        ),
        db.CheckConstraint(
            f"reason_code IN ({_in(AMENDMENT_REASONS)})", name="ck_lab_amendments_reason"
        ),
        db.Index("ix_lab_amendments_item_status", "item_id", "status"),
    )

    item_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_order_items.id", **RESTRICT), nullable=False
    )
    from_version = db.Column(db.Integer, nullable=False)
    to_version = db.Column(db.Integer, nullable=False)
    reason_code = db.Column(db.String(40), nullable=False)
    reason = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(16), nullable=False, default=AmendmentStatus.DRAFT)
    started_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=False
    )
    started_at = db.Column(db.DateTime(timezone=True), nullable=False)
    submitted_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    submitted_at = db.Column(db.DateTime(timezone=True), nullable=True)
    verified_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    verified_at = db.Column(db.DateTime(timezone=True), nullable=True)
    cancelled_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    cancelled_at = db.Column(db.DateTime(timezone=True), nullable=True)
    cancel_reason = db.Column(db.Text, nullable=True)

    item = db.relationship("LabOrderItem", lazy="joined")

    __init__ = _uuid_init


# A stored report is a record of a released clinical document: no updates/deletes.
make_append_only(LabReport.__table__)
