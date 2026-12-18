"""Lab results, attachments and critical-value records (LAB-10 to LAB-14; phase 3).

One ``LabResult`` per order item and parameter, defined by the catalog version
the item was ordered under (never the live catalog). Results stay ``entered``
while the technician works; verification and release by a senior lab
technologist move them to ``released`` and store an immutable ``snapshot`` of
what the clinician sees (units, the patient's range and critical limits, the
catalog and formula versions, interpretation, sign-off). A released row can
never change again: the listener below refuses it.
"""

from uuid import uuid4

from sqlalchemy import event, inspect

from app.common.base import BaseModel, TimestampMixin
from app.extensions import db

RESTRICT = {"ondelete": "RESTRICT"}


class ResultStatus:
    ENTERED = "entered"
    VERIFIED = "verified"
    RELEASED = "released"
    ALL = (ENTERED, VERIFIED, RELEASED)


class Flag:
    NORMAL = "normal"
    LOW = "low"
    HIGH = "high"
    CRITICAL_LOW = "critical_low"
    CRITICAL_HIGH = "critical_high"
    ABNORMAL = "abnormal"
    NONE = "none"
    ALL = (NORMAL, LOW, HIGH, CRITICAL_LOW, CRITICAL_HIGH, ABNORMAL, NONE)
    CRITICAL = (CRITICAL_LOW, CRITICAL_HIGH)


class CommunicationMethod:
    PHONE = "phone"
    IN_PERSON = "in_person"
    SECURE_MESSAGE = "secure_message"
    ALL = (PHONE, IN_PERSON, SECURE_MESSAGE)


def _in(values):
    return ", ".join(f"'{value}'" for value in values)


def _uuid_init(self, **kwargs):
    kwargs.setdefault("id", uuid4())
    BaseModel.__init__(self, **kwargs)


class LabResult(BaseModel, TimestampMixin):
    __tablename__ = "lab_results"
    __table_args__ = (
        db.UniqueConstraint(
            "item_id",
            "parameter_code",
            "version_number",
            name="uq_lab_results_item_parameter_version",
        ),
        db.CheckConstraint(f"status IN ({_in(ResultStatus.ALL)})", name="ck_lab_results_status"),
        db.CheckConstraint(f"flag IN ({_in(Flag.ALL)})", name="ck_lab_results_flag"),
        db.CheckConstraint(
            "status <> 'released' OR snapshot IS NOT NULL", name="ck_lab_results_snapshot"
        ),
        db.Index("ix_lab_results_patient_parameter", "patient_id", "test_id", "parameter_code"),
    )

    item_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("lab_order_items.id", **RESTRICT),
        nullable=False,
        index=True,
    )
    order_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_orders.id", **RESTRICT), nullable=False
    )
    specimen_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_specimens.id", **RESTRICT), nullable=True
    )
    patient_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("patient_profiles.id", **RESTRICT), nullable=False
    )
    test_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_tests.id", **RESTRICT), nullable=False
    )
    # The parameter as defined in the item's pinned catalog version.
    catalog_version_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_catalog_versions.id", **RESTRICT), nullable=False
    )
    parameter_id = db.Column(db.Uuid(as_uuid=True), nullable=True)
    parameter_code = db.Column(db.String(40), nullable=False)
    # Phase 4: a released result may be amended into a new immutable version.
    version_number = db.Column(db.Integer, nullable=False, default=1)
    amendment_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("lab_result_amendments.id", **RESTRICT),
        nullable=True,
        index=True,
    )
    parameter_name = db.Column(db.String(160), nullable=False)
    result_type = db.Column(db.String(24), nullable=False)
    display_order = db.Column(db.Integer, nullable=False, default=0)
    # The value in the parameter's unit (numeric) or as text (coded, titre...).
    value_numeric = db.Column(db.Float, nullable=True)
    value_text = db.Column(db.String(500), nullable=True)
    unit = db.Column(db.String(40), nullable=True)
    # As typed, when entered in an approved alternative unit.
    entered_value = db.Column(db.Float, nullable=True)
    entered_unit = db.Column(db.String(40), nullable=True)
    not_performed_reason = db.Column(db.Text, nullable=True)
    flag = db.Column(db.String(16), nullable=False, default=Flag.NONE)
    # The range applied (live, from the pinned version) and calculation detail.
    range_applied = db.Column(db.JSON, nullable=True)
    calculation = db.Column(db.JSON, nullable=True)
    interpretation_system = db.Column(db.Text, nullable=True)
    interpretation_text = db.Column(db.Text, nullable=True)
    technician_comment = db.Column(db.Text, nullable=True)
    # Safeguards (LAB-11).
    plausibility_override_reason = db.Column(db.Text, nullable=True)
    plausibility_override_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    plausibility_override_at = db.Column(db.DateTime(timezone=True), nullable=True)
    delta_failed = db.Column(db.Boolean, nullable=False, default=False)
    delta_previous = db.Column(db.JSON, nullable=True)
    delta_acknowledged_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    delta_acknowledged_at = db.Column(db.DateTime(timezone=True), nullable=True)
    status = db.Column(db.String(10), nullable=False, default=ResultStatus.ENTERED)
    performed_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    performed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    verified_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    verified_at = db.Column(db.DateTime(timezone=True), nullable=True)
    self_verified = db.Column(db.Boolean, nullable=False, default=False)
    released_at = db.Column(db.DateTime(timezone=True), nullable=True)
    # LAB-14: what the clinician sees, frozen at release.
    snapshot = db.Column(db.JSON, nullable=True)

    __init__ = _uuid_init


class LabResultAttachment(BaseModel, TimestampMixin):
    """A scanned slip or image for an item (optionally one result), in MinIO."""

    __tablename__ = "lab_result_attachments"

    item_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("lab_order_items.id", **RESTRICT),
        nullable=False,
        index=True,
    )
    result_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_results.id", **RESTRICT), nullable=True
    )
    storage_key = db.Column(db.String(500), nullable=False)
    file_name = db.Column(db.String(255), nullable=False)
    content_type = db.Column(db.String(120), nullable=False)
    byte_size = db.Column(db.Integer, nullable=False)
    checksum_sha256 = db.Column(db.String(64), nullable=False)
    uploaded_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=False
    )

    __init__ = _uuid_init


class LabCriticalCommunication(BaseModel, TimestampMixin):
    """LAB-13: who was told about a critical result, when, how, read-back."""

    __tablename__ = "lab_critical_communications"
    __table_args__ = (
        db.CheckConstraint(
            f"method IN ({_in(CommunicationMethod.ALL)})", name="ck_lab_critical_comm_method"
        ),
    )

    item_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("lab_order_items.id", **RESTRICT),
        nullable=False,
        index=True,
    )
    notified_name = db.Column(db.String(160), nullable=False)
    notified_role = db.Column(db.String(80), nullable=False)
    notified_at = db.Column(db.DateTime(timezone=True), nullable=False)
    method = db.Column(db.String(20), nullable=False)
    read_back_confirmed = db.Column(db.Boolean, nullable=False)
    amendment_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("lab_result_amendments.id", **RESTRICT),
        nullable=True,
        index=True,
    )
    recorded_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=False
    )
    note = db.Column(db.Text, nullable=True)

    __init__ = _uuid_init


class LabCriticalAlert(BaseModel, TimestampMixin):
    """A released critical result awaiting the ordering doctor's acknowledgment."""

    __tablename__ = "lab_critical_alerts"
    __table_args__ = (
        db.UniqueConstraint(
            "item_id", "amendment_id", name="uq_lab_critical_alerts_item_amendment"
        ),
    )

    item_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_order_items.id", **RESTRICT), nullable=False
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
        index=True,
    )
    released_at = db.Column(db.DateTime(timezone=True), nullable=False)
    acknowledged_at = db.Column(db.DateTime(timezone=True), nullable=True, index=True)
    acknowledged_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    acknowledged_on_behalf = db.Column(db.Boolean, nullable=False, default=False)
    acknowledged_on_behalf_of = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    acknowledgment_note = db.Column(db.Text, nullable=True)
    action_taken = db.Column(db.Text, nullable=True)
    current_level = db.Column(db.Integer, nullable=False, default=1)
    current_recipient_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    delivery_state = db.Column(db.String(16), nullable=False, default="pending")
    last_notified_at = db.Column(db.DateTime(timezone=True), nullable=True)
    escalated_at = db.Column(db.DateTime(timezone=True), nullable=True)
    escalated_to = db.Column(db.JSON, nullable=True)
    previous_alert_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_critical_alerts.id", **RESTRICT), nullable=True
    )

    __init__ = _uuid_init


@event.listens_for(LabResult, "before_update")
def _released_is_immutable(mapper, connection, target):
    """A released result never changes (LAB-14; amendments come in phase 4)."""
    state = inspect(target)
    status = state.attrs.status.history
    was_released = (status.deleted and status.deleted[0] == ResultStatus.RELEASED) or (
        not status.has_changes() and target.status == ResultStatus.RELEASED
    )
    if was_released and any(
        attr.history.has_changes() for attr in state.attrs if attr.key != "updated_at"
    ):
        raise ValueError("A released lab result cannot be changed")


@event.listens_for(LabResult, "before_delete")
def _released_not_deleted(mapper, connection, target):
    if target.status == ResultStatus.RELEASED:
        raise ValueError("A released lab result cannot be deleted")
