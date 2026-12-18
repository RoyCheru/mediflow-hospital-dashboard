"""Patient health trends: conditions, observations, panels, targets and events (TRD-1..TRD-11)."""

from uuid import uuid4

from app.common.base import BaseModel, TimestampMixin
from app.extensions import db

RESTRICT = {"ondelete": "RESTRICT"}

CONDITION_STATUSES = ("active", "resolved")
OBSERVATION_STATUSES = ("final", "amended", "entered_in_error")
OBSERVATION_SOURCES = ("lab_result", "vitals", "external", "manual")
PANEL_STATUSES = ("draft", "approved", "superseded")
BETTER_DIRECTIONS = ("lower", "higher", "band", "none")
EVENT_TYPES = (
    "visit",
    "medication_start",
    "medication_change",
    "medication_stop",
    "diagnosis",
    "other",
)
PREGNANCY_STATUSES = ("active", "delivered", "ended")


def _in(values):
    return ", ".join(f"'{value}'" for value in values)


def _uuid_init(self, **kwargs):
    kwargs.setdefault("id", uuid4())
    BaseModel.__init__(self, **kwargs)


class PatientCondition(BaseModel, TimestampMixin):
    __tablename__ = "patient_conditions"
    __table_args__ = (
        db.CheckConstraint(f"status IN ({_in(CONDITION_STATUSES)})", name="ck_condition_status"),
        db.Index("ix_patient_conditions_patient_status", "patient_id", "status"),
    )

    patient_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("patient_profiles.id", **RESTRICT), nullable=False
    )
    name = db.Column(db.String(160), nullable=False)
    code = db.Column(db.String(40), nullable=True)
    status = db.Column(db.String(12), nullable=False, default="active")
    onset_date = db.Column(db.Date, nullable=True)
    recorded_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=False
    )
    resolved_at = db.Column(db.DateTime(timezone=True), nullable=True)
    resolved_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )

    __init__ = _uuid_init


class Observation(BaseModel, TimestampMixin):
    __tablename__ = "observations"
    __table_args__ = (
        db.UniqueConstraint("source_id", name="uq_observation_source"),
        db.CheckConstraint(
            f"status IN ({_in(OBSERVATION_STATUSES)})", name="ck_observation_status"
        ),
        db.CheckConstraint(
            f"source IN ({_in(OBSERVATION_SOURCES)})", name="ck_observation_source_type"
        ),
        db.Index(
            "ix_observations_patient_code_time", "patient_id", "measurement_code", "observed_at"
        ),
        db.Index("ix_observations_patient_time", "patient_id", "observed_at"),
    )

    patient_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("patient_profiles.id", **RESTRICT), nullable=False
    )
    measurement_code = db.Column(db.String(40), nullable=False)
    display_code = db.Column(db.String(40), nullable=True)
    display_name = db.Column(db.String(160), nullable=True)
    value_numeric = db.Column(db.Float, nullable=True)
    value_text = db.Column(db.String(500), nullable=True)
    unit = db.Column(db.String(40), nullable=True)
    observed_at = db.Column(db.DateTime(timezone=True), nullable=False)
    source = db.Column(db.String(20), nullable=False)
    source_id = db.Column(db.String(200), nullable=False)
    visit_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("visits.id", **RESTRICT), nullable=True
    )
    lab_item_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_order_items.id", **RESTRICT), nullable=True
    )
    lab_result_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_results.id", **RESTRICT), nullable=True
    )
    status = db.Column(db.String(16), nullable=False, default="final")
    flag = db.Column(db.String(20), nullable=True)
    range_snapshot = db.Column(db.JSON, nullable=True)
    range_text = db.Column(db.String(240), nullable=True)
    catalog_version = db.Column(db.Integer, nullable=True)
    method = db.Column(db.String(120), nullable=True)
    sensitive = db.Column(db.Boolean, nullable=False, default=False)
    ordering_doctor_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    recorded_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    verified_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    source_label = db.Column(db.String(160), nullable=True)
    attachment_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("attachments.id", **RESTRICT), nullable=True
    )
    unit_differs = db.Column(db.Boolean, nullable=False, default=False)

    __init__ = _uuid_init


class MonitoringPanel(BaseModel, TimestampMixin):
    __tablename__ = "monitoring_panels"
    __table_args__ = (
        db.CheckConstraint(f"status IN ({_in(PANEL_STATUSES)})", name="ck_panel_status"),
        db.UniqueConstraint("code", "version", name="uq_monitoring_panel_code_version"),
        db.Index("ix_monitoring_panels_condition_status", "condition_code", "status"),
    )

    code = db.Column(db.String(40), nullable=False)
    name = db.Column(db.String(160), nullable=False)
    condition_code = db.Column(db.String(40), nullable=False)
    condition_name = db.Column(db.String(160), nullable=False)
    version = db.Column(db.Integer, nullable=False, default=1)
    supersedes_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("monitoring_panels.id", **RESTRICT), nullable=True
    )
    source_note = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(12), nullable=False, default="draft")
    approved_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    approved_at = db.Column(db.DateTime(timezone=True), nullable=True)
    approved_note = db.Column(db.Text, nullable=True)

    items = db.relationship(
        "MonitoringPanelItem",
        back_populates="panel",
        order_by="MonitoringPanelItem.display_order",
        lazy="selectin",
        cascade="all, delete-orphan",
    )

    __init__ = _uuid_init


class MonitoringPanelItem(BaseModel, TimestampMixin):
    __tablename__ = "monitoring_panel_items"
    __table_args__ = (
        db.CheckConstraint(
            f"better_direction IN ({_in(BETTER_DIRECTIONS)})", name="ck_panel_item_direction"
        ),
        db.UniqueConstraint("panel_id", "measurement_code", name="uq_panel_item_code"),
    )

    panel_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("monitoring_panels.id", **RESTRICT), nullable=False
    )
    measurement_code = db.Column(db.String(40), nullable=False)
    display_name = db.Column(db.String(160), nullable=False)
    unit = db.Column(db.String(40), nullable=True)
    display_order = db.Column(db.Integer, nullable=False, default=0)
    better_direction = db.Column(db.String(10), nullable=False, default="none")
    target_low = db.Column(db.Float, nullable=True)
    target_high = db.Column(db.Float, nullable=True)
    interval_at_target_days = db.Column(db.Integer, nullable=True)
    interval_not_at_target_days = db.Column(db.Integer, nullable=True)
    meaningful_change_threshold = db.Column(db.Float, nullable=True)
    threshold_unit = db.Column(db.String(40), nullable=True)
    applies_from_gestational_week = db.Column(db.Integer, nullable=True)
    source_note = db.Column(db.Text, nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    panel = db.relationship("MonitoringPanel", back_populates="items")

    __init__ = _uuid_init


class PatientTarget(BaseModel, TimestampMixin):
    __tablename__ = "patient_targets"
    __table_args__ = (
        db.Index("ix_patient_targets_patient_code", "patient_id", "measurement_code", "created_at"),
    )

    patient_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("patient_profiles.id", **RESTRICT), nullable=False
    )
    measurement_code = db.Column(db.String(40), nullable=False)
    target_low = db.Column(db.Float, nullable=True)
    target_high = db.Column(db.Float, nullable=True)
    reason = db.Column(db.Text, nullable=False)
    set_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=False
    )

    __init__ = _uuid_init


class ClinicalEvent(BaseModel, TimestampMixin):
    __tablename__ = "clinical_events"
    __table_args__ = (
        db.CheckConstraint(f"type IN ({_in(EVENT_TYPES)})", name="ck_clinical_event_type"),
        db.Index("ix_clinical_events_patient_date", "patient_id", "date"),
    )

    patient_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("patient_profiles.id", **RESTRICT), nullable=False
    )
    type = db.Column(db.String(24), nullable=False)
    text = db.Column(db.Text, nullable=False)
    date = db.Column(db.DateTime(timezone=True), nullable=False)
    visit_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("visits.id", **RESTRICT), nullable=True
    )
    recorded_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )

    __init__ = _uuid_init


class PregnancyRecord(BaseModel, TimestampMixin):
    __tablename__ = "pregnancy_records"
    __table_args__ = (
        db.CheckConstraint(f"status IN ({_in(PREGNANCY_STATUSES)})", name="ck_pregnancy_status"),
        db.Index("ix_pregnancy_patient_status", "patient_id", "status"),
    )

    patient_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("patient_profiles.id", **RESTRICT), nullable=False
    )
    last_menstrual_period = db.Column(db.Date, nullable=True)
    estimated_due_date = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(12), nullable=False, default="active")
    recorded_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=False
    )
    ended_at = db.Column(db.DateTime(timezone=True), nullable=True)
    ended_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    note = db.Column(db.Text, nullable=True)

    __init__ = _uuid_init


from sqlalchemy import event as _sa_event  # noqa: E402


@_sa_event.listens_for(MonitoringPanelItem, "before_update")
def _approved_panel_item_immutable(mapper, connection, target):
    if target.panel is not None and target.panel.status in ("approved", "superseded"):
        raise ValueError("Approved monitoring panel items are immutable; create a new draft")


@_sa_event.listens_for(MonitoringPanelItem, "before_delete")
def _approved_panel_item_not_deleted(mapper, connection, target):
    if target.panel is not None and target.panel.status in ("approved", "superseded"):
        raise ValueError("Approved monitoring panel items cannot be deleted")
