"""Covering doctor delegations and critical-alert escalation history."""

from uuid import uuid4

from sqlalchemy import event

from app.common.append_only import make_append_only
from app.common.base import BaseModel, TimestampMixin, as_utc, utcnow
from app.extensions import db

RESTRICT = {"ondelete": "RESTRICT"}

DELEGATION_STATUSES = ("scheduled", "active", "ended", "revoked")


def _uuid_init(self, **kwargs):
    kwargs.setdefault("id", uuid4())
    BaseModel.__init__(self, **kwargs)


class DoctorDelegation(BaseModel, TimestampMixin):
    """A delegate doctor may act on a delegator doctor's lab work for a period."""

    __tablename__ = "doctor_delegations"
    __table_args__ = (
        db.CheckConstraint(
            "status IN ('scheduled', 'active', 'ended', 'revoked')",
            name="ck_doctor_delegation_status",
        ),
        db.CheckConstraint(
            "end_at > start_at",
            name="ck_doctor_delegation_dates",
        ),
        db.CheckConstraint(
            "delegator_id <> delegate_id",
            name="ck_doctor_delegation_people",
        ),
        db.Index(
            "ix_doctor_delegations_delegator_window",
            "delegator_id",
            "start_at",
            "end_at",
        ),
        db.Index("ix_doctor_delegations_delegate", "delegate_id", "start_at", "end_at"),
    )

    delegator_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=False, index=True
    )
    delegate_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=False, index=True
    )
    start_at = db.Column(db.DateTime(timezone=True), nullable=False)
    end_at = db.Column(db.DateTime(timezone=True), nullable=False)
    reason = db.Column(db.Text, nullable=False)
    lab_results_and_alerts = db.Column(db.Boolean, nullable=False, default=True)
    include_sensitive_results = db.Column(db.Boolean, nullable=False, default=False)
    created_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=False
    )
    # Stored status is only a query cache; effective status always derives from
    # the dates plus revocation (see ``status``).
    stored_status = db.Column("status", db.String(12), nullable=False, default="scheduled")
    revoked_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    revoked_at = db.Column(db.DateTime(timezone=True), nullable=True)
    revoke_reason = db.Column(db.Text, nullable=True)

    __init__ = _uuid_init

    def derived_status(self, now=None):
        if self.revoked_at is not None or self.stored_status == "revoked":
            return "revoked"
        moment = as_utc(now or utcnow())
        start = as_utc(self.start_at)
        end = as_utc(self.end_at)
        if start is not None and moment < start:
            return "scheduled"
        if end is not None and moment >= end:
            return "ended"
        return "active"

    @property
    def status(self):
        return self.derived_status()

    def sync_status(self, now=None):
        value = self.derived_status(now)
        if self.stored_status != value:
            self.stored_status = value
        return value


class LabCriticalAlertEscalation(BaseModel, TimestampMixin):
    """Append-only history of every level/recipient notified for a critical alert."""

    __tablename__ = "lab_critical_alert_escalations"
    __table_args__ = (
        db.Index("ix_lab_alert_escalations_alert", "alert_id", "level", "created_at"),
    )

    alert_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("lab_critical_alerts.id", **RESTRICT),
        nullable=False,
        index=True,
    )
    level = db.Column(db.Integer, nullable=False)
    recipient_user_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    recipient_rule = db.Column(db.String(80), nullable=True)
    channels = db.Column(db.JSON, nullable=False, default=list)
    notified_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    outcome = db.Column(db.String(32), nullable=False)
    error = db.Column(db.Text, nullable=True)

    __init__ = _uuid_init


@event.listens_for(LabCriticalAlertEscalation, "before_update")
def _escalation_no_update(mapper, connection, target):
    raise ValueError("lab_critical_alert_escalations is append-only: UPDATE refused")


@event.listens_for(LabCriticalAlertEscalation, "before_delete")
def _escalation_no_delete(mapper, connection, target):
    raise ValueError("lab_critical_alert_escalations is append-only: DELETE refused")


make_append_only(LabCriticalAlertEscalation.__table__)
