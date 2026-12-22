"""One write path for lab order-item stage events."""

from __future__ import annotations

import hashlib
from uuid import UUID

from app.common.base import as_utc, utcnow
from app.extensions import db
from app.lab.stage_constants import EventSource, Stage


def _uuid_or_none(value):
    if value is None:
        return None
    if isinstance(value, UUID):
        return value
    return UUID(str(value))


def canonical_idempotency_key(
    item_id,
    stage,
    occurred_at,
    *,
    specimen_id=None,
    result_id=None,
    alert_id=None,
    reason_code=None,
):
    """Shared live/backfill transition key: one item + stage + instant.

    Related ids and reason code are stored on the event and are deliberately
    not part of the key so a backfilled transition and its live counterpart
    converge on the same key even when an old audit row lacks a related id.
    """
    raw = f"{item_id}|{stage}|{as_utc(occurred_at).isoformat()}"
    if len(raw) > 255:
        return "sha256:" + hashlib.sha256(raw.encode()).hexdigest()
    return raw


def record_stage_event(
    item,
    stage,
    *,
    occurred_at=None,
    actor=None,
    source=None,
    specimen_id=None,
    result_id=None,
    alert_id=None,
    reason_code=None,
    idempotency_key=None,
):
    """Append one stage event in the caller's transaction; idempotent by key."""
    from app.lab.event_models import LabOrderItemEvent

    if stage not in Stage.ALL:
        raise ValueError(f"Unknown lab item stage: {stage}")
    if source is None:
        source = EventSource.USER if actor is not None else EventSource.SYSTEM
    if source not in EventSource.ALL:
        raise ValueError(f"Unknown lab stage event source: {source}")
    moment = as_utc(occurred_at or utcnow())
    specimen = _uuid_or_none(specimen_id)
    result = _uuid_or_none(result_id)
    alert = _uuid_or_none(alert_id)
    reason = str(reason_code) if reason_code is not None else None
    if reason is not None and len(reason) > 64:
        raise ValueError("Stage event reason_code exceeds String(64)")
    key = idempotency_key or canonical_idempotency_key(
        item.id,
        stage,
        moment,
        specimen_id=specimen,
        result_id=result,
        alert_id=alert,
        reason_code=reason,
    )
    if len(key) > 255:
        key = "sha256:" + hashlib.sha256(key.encode()).hexdigest()
    for pending in db.session.new:
        if isinstance(pending, LabOrderItemEvent) and pending.idempotency_key == key:
            return pending
    with db.session.no_autoflush:
        existing = (
            db.session.query(LabOrderItemEvent)
            .filter(LabOrderItemEvent.idempotency_key == key)
            .first()
        )
    if existing is not None:
        return existing
    event = LabOrderItemEvent(
        item_id=item.id,
        stage=stage,
        occurred_at=moment,
        actor_user_id=actor.id if actor is not None else None,
        source=source,
        specimen_id=specimen,
        result_id=result,
        alert_id=alert,
        reason_code=reason,
        idempotency_key=key,
    )
    db.session.add(event)
    return event
