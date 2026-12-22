"""Append-only stage history for lab order items."""

from uuid import uuid4

from sqlalchemy import event

from app.common.append_only import make_append_only
from app.common.base import BaseModel
from app.extensions import db
from app.lab.stage_constants import EventSource, Stage

RESTRICT = {"ondelete": "RESTRICT"}


def _in(values):
    return ", ".join(f"'{value}'" for value in values)


class LabOrderItemEvent(BaseModel):
    __tablename__ = "lab_order_item_events"
    __table_args__ = (
        db.CheckConstraint(f"stage IN ({_in(Stage.ALL)})", name="ck_lab_item_events_stage"),
        db.CheckConstraint(f"source IN ({_in(EventSource.ALL)})", name="ck_lab_item_events_source"),
        db.Index("ix_lab_item_events_item_time", "item_id", "occurred_at"),
        db.Index("ix_lab_item_events_stage_time", "stage", "occurred_at"),
    )

    item_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("lab_order_items.id", **RESTRICT),
        nullable=False,
    )
    stage = db.Column(db.String(40), nullable=False)
    occurred_at = db.Column(db.DateTime(timezone=True), nullable=False)
    actor_user_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    source = db.Column(db.String(16), nullable=False)
    specimen_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_specimens.id", **RESTRICT), nullable=True
    )
    result_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_results.id", **RESTRICT), nullable=True
    )
    alert_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_critical_alerts.id", **RESTRICT), nullable=True
    )
    reason_code = db.Column(db.String(64), nullable=True)
    idempotency_key = db.Column(db.String(255), nullable=False, unique=True)

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)


@event.listens_for(LabOrderItemEvent, "before_update")
def _event_no_update(mapper, connection, target):
    raise ValueError("lab_order_item_events is append-only: UPDATE refused")


@event.listens_for(LabOrderItemEvent, "before_delete")
def _event_no_delete(mapper, connection, target):
    raise ValueError("lab_order_item_events is append-only: DELETE refused")


make_append_only(LabOrderItemEvent.__table__)
