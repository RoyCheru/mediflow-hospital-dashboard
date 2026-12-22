"""Backfill lab order-item stage events from audit history and status timestamps."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import and_, or_

from app.common.base import as_utc
from app.extensions import db
from app.lab.stage_constants import ITEM_STATUS_STAGE, EventSource, Stage


def _when(value):
    if isinstance(value, datetime):
        return as_utc(value)
    if isinstance(value, str) and value:
        try:
            return as_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))
        except ValueError:
            return None
    return None


def _audit_moment(row):
    after = row.after or {}
    return _when(after.get("at")) or as_utc(row.created_at)


def _key(item_id, stage, moment):
    return (item_id, stage, as_utc(moment))


def _expected_stages(item, order, specimen_chain, amendments=None):
    if order is None or order.signed_at is None:
        return set()
    expected = {Stage.ORDERED}
    status = item.status
    if status not in ("ordered", "cancelled") or item.cleared_at is not None:
        expected.add(Stage.BILLING_CLEARED)
    progress = (
        "sample_collected",
        "sample_received",
        "in_processing",
        "results_entered",
        "verified",
        "amended",
    )
    if status in progress or item.collected_at is not None:
        expected.add(Stage.COLLECTED)
    if status in progress[1:] or item.received_at is not None:
        expected.add(Stage.RECEIVED)
    if status in progress[2:] or item.processing_at is not None:
        expected.add(Stage.PROCESSING_STARTED)
    if status in progress[3:] or item.results_entered_at is not None:
        expected.add(Stage.RESULTED)
    if status in ("verified", "amended") or item.verified_at is not None:
        expected.update({Stage.VERIFIED, Stage.RELEASED})
    if status == "amended":
        expected.add(Stage.AMENDED)
    if status == "cancelled":
        expected.add(Stage.CANCELLED)
    if len(specimen_chain) > 1:
        expected.update({Stage.REJECTED, Stage.RECOLLECTION_REQUESTED, Stage.COLLECTED})
    for amendment in amendments or []:
        if amendment.started_at is not None:
            expected.add(Stage.AMENDMENT_STARTED)
        if amendment.submitted_at is not None:
            expected.add(Stage.AMENDMENT_SUBMITTED)
        if amendment.cancelled_at is not None:
            expected.add(Stage.AMENDMENT_CANCELLED)
        if amendment.verified_at is not None:
            expected.update(
                {
                    Stage.VERIFIED,
                    Stage.RELEASED,
                    Stage.AMENDED,
                    Stage.AMENDMENT_STARTED,
                    Stage.AMENDMENT_SUBMITTED,
                }
            )
    return expected


def backfill_lab_events(dry_run=False):
    from app.audit.models import AuditLog
    from app.auth.models import User
    from app.lab.event_models import LabOrderItemEvent
    from app.lab.order_models import LabOrder, LabOrderItem, Specimen
    from app.lab.report_models import LabReportShare, LabResultAmendment
    from app.lab.result_models import LabCriticalAlert
    from app.lab.stage_events import record_stage_event

    items = LabOrderItem.query.all()
    item_ids = [item.id for item in items]
    order_ids = {item.order_id for item in items}
    orders = (
        {order.id: order for order in LabOrder.query.filter(LabOrder.id.in_(order_ids)).all()}
        if order_ids
        else {}
    )
    specimens = Specimen.query.filter(Specimen.order_id.in_(order_ids)).all() if order_ids else []
    specimen_by_id = {specimen.id: specimen for specimen in specimens}
    orders_by_id = orders
    amendments = (
        LabResultAmendment.query.filter(LabResultAmendment.item_id.in_(item_ids)).all()
        if item_ids
        else []
    )
    amendments_by_item = {}
    for amendment in amendments:
        amendments_by_item.setdefault(amendment.item_id, []).append(amendment)

    def specimen_chain(item):
        chain = []
        current = specimen_by_id.get(item.specimen_id)
        seen = set()
        while current is not None and current.id not in seen:
            seen.add(current.id)
            chain.append(current)
            current = specimen_by_id.get(current.recollection_of)
        return chain

    chains = {item.id: specimen_chain(item) for item in items}
    chain_specimen_ids = {
        specimen_id
        for chain in chains.values()
        for specimen in chain
        for specimen_id in [specimen.id]
    }
    relevant_actions = (
        "lab.order_signed",
        "lab.item_status",
        "lab.specimen_collected",
        "lab.specimen_received",
        "lab.specimen_processing",
        "lab.specimen_rejected",
        "lab.recollection_requested",
        "lab.results_submitted",
        "lab.results_verified",
        "lab.results_released",
        "lab.result_reviewed",
        "lab.report_shared",
        "lab.report_amendment_shared",
        "lab.amendment_verified",
    )
    audits = (
        AuditLog.query.filter(
            or_(
                and_(AuditLog.entity_type == "lab_order_item", AuditLog.entity_id.in_(item_ids)),
                and_(AuditLog.entity_type == "lab_order", AuditLog.entity_id.in_(order_ids)),
                and_(
                    AuditLog.entity_type == "lab_specimen",
                    AuditLog.entity_id.in_(chain_specimen_ids),
                ),
                AuditLog.action == "lab.order_signed",
            ),
            AuditLog.action.in_(relevant_actions),
        )
        .order_by(AuditLog.created_at)
        .all()
        if item_ids
        else []
    )
    order_audits = {}
    item_audits = {}
    specimen_audits = {}
    for row in audits:
        if row.entity_type == "lab_order" and row.entity_id:
            order_audits.setdefault(row.entity_id, []).append(row)
        elif row.entity_type == "lab_order_item" and row.entity_id:
            item_audits.setdefault(row.entity_id, []).append(row)
        elif row.entity_type == "lab_specimen" and row.entity_id:
            specimen_audits.setdefault(row.entity_id, []).append(row)

    shares_by_order = {}
    if order_ids:
        for share in LabReportShare.query.filter(LabReportShare.order_id.in_(order_ids)).all():
            shares_by_order.setdefault(share.order_id, []).append(share)
    alerts_by_item = {}
    if item_ids:
        for alert in LabCriticalAlert.query.filter(LabCriticalAlert.item_id.in_(item_ids)).all():
            alerts_by_item.setdefault(alert.item_id, []).append(alert)

    existing_rows = (
        db.session.query(
            LabOrderItemEvent.item_id,
            LabOrderItemEvent.stage,
            LabOrderItemEvent.occurred_at,
            LabOrderItemEvent.specimen_id,
            LabOrderItemEvent.result_id,
            LabOrderItemEvent.alert_id,
        )
        .filter(LabOrderItemEvent.item_id.in_(item_ids))
        .all()
        if item_ids
        else []
    )
    existing = {_key(row[0], row[1], row[2]) for row in existing_rows}
    existing_refs = (
        {(row[0], row[1], row[3]) for row in existing_rows if row[3] is not None}
        | {(row[0], row[1], row[4]) for row in existing_rows if row[4] is not None}
        | {(row[0], row[1], row[5]) for row in existing_rows if row[5] is not None}
    )
    stages_by_item = {}
    for item_id, stage, _moment, _specimen_id, _result_id, _alert_id in existing_rows:
        stages_by_item.setdefault(item_id, set()).add(stage)
    candidates = {}

    def add(
        item,
        stage,
        moment,
        *,
        actor_id=None,
        specimen_id=None,
        result_id=None,
        alert_id=None,
        reason_code=None,
    ):
        if moment is None:
            return
        key = _key(item.id, stage, moment)
        if key in candidates or key in existing:
            return
        if (
            (specimen_id is not None and (item.id, stage, specimen_id) in existing_refs)
            or (result_id is not None and (item.id, stage, result_id) in existing_refs)
            or (alert_id is not None and (item.id, stage, alert_id) in existing_refs)
        ):
            return
        candidates[key] = {
            "item": item,
            "stage": stage,
            "occurred_at": as_utc(moment),
            "actor_id": actor_id,
            "specimen_id": specimen_id,
            "result_id": result_id,
            "alert_id": alert_id,
            "reason_code": reason_code,
        }
        stages_by_item.setdefault(item.id, set()).add(stage)

    for item in items:
        order = orders_by_id.get(item.order_id)
        if order is not None and order.signed_at is not None:
            signed_audit = next(
                (row for row in order_audits.get(order.id, []) if row.action == "lab.order_signed"),
                None,
            )
            add(
                item,
                Stage.ORDERED,
                as_utc(order.signed_at),
                actor_id=signed_audit.actor_user_id if signed_audit else order.ordered_by_id,
            )

    for item in items:
        order = orders_by_id.get(item.order_id)
        item_rows = item_audits.get(item.id, [])
        chain = chains[item.id]
        specimen_ids = [specimen.id for specimen in chain]
        # Audit-backed item statuses. A cleared status written while returning
        # a rejected specimen to awaiting collection is not a new billing event.
        for row in item_rows:
            if row.action == "lab.item_status":
                after = row.after or {}
                stage = ITEM_STATUS_STAGE.get(after.get("status"))
                if stage is None:
                    continue
                if stage == Stage.BILLING_CLEARED and any(
                    other.action
                    in (
                        "lab.specimen_rejected",
                        "lab.recollection_requested",
                    )
                    and _audit_moment(other) <= _audit_moment(row)
                    for specimen_id in specimen_ids
                    for other in specimen_audits.get(specimen_id, [])
                ):
                    continue
                add(item, stage, _audit_moment(row), actor_id=row.actor_user_id)
            elif row.action == "lab.results_submitted":
                add(
                    item,
                    Stage.RESULTED,
                    item.results_entered_at or _audit_moment(row),
                    actor_id=row.actor_user_id or item.submitted_by_id,
                )
            elif row.action == "lab.results_verified":
                add(
                    item,
                    Stage.VERIFIED,
                    item.verified_at or _audit_moment(row),
                    actor_id=row.actor_user_id or item.verified_by_id,
                )
            elif row.action == "lab.results_released":
                add(
                    item,
                    Stage.RELEASED,
                    item.released_at or _audit_moment(row),
                    actor_id=row.actor_user_id or item.verified_by_id,
                    result_id=(row.after or {}).get("result_id"),
                )
        for amendment in amendments_by_item.get(item.id, []):
            if amendment.started_at is not None:
                add(
                    item,
                    Stage.AMENDMENT_STARTED,
                    amendment.started_at,
                    actor_id=amendment.started_by_id,
                )
            if amendment.submitted_at is not None:
                add(
                    item,
                    Stage.AMENDMENT_SUBMITTED,
                    amendment.submitted_at,
                    actor_id=amendment.submitted_by_id,
                )
            if amendment.cancelled_at is not None:
                add(
                    item,
                    Stage.AMENDMENT_CANCELLED,
                    amendment.cancelled_at,
                    actor_id=amendment.cancelled_by_id,
                )
            if amendment.verified_at is not None:
                add(
                    item,
                    Stage.VERIFIED,
                    amendment.verified_at,
                    actor_id=amendment.verified_by_id,
                )
                add(
                    item,
                    Stage.RELEASED,
                    amendment.verified_at,
                    actor_id=amendment.verified_by_id,
                )
                add(
                    item,
                    Stage.AMENDED,
                    amendment.verified_at,
                    actor_id=amendment.verified_by_id,
                )

        # Specimen events through the recollection chain.
        for specimen_id in specimen_ids:
            specimen = specimen_by_id.get(specimen_id)
            for row in specimen_audits.get(specimen_id, []):
                stage = {
                    "lab.specimen_collected": Stage.COLLECTED,
                    "lab.specimen_received": Stage.RECEIVED,
                    "lab.specimen_processing": Stage.PROCESSING_STARTED,
                    "lab.specimen_rejected": Stage.REJECTED,
                    "lab.recollection_requested": Stage.RECOLLECTION_REQUESTED,
                }.get(row.action)
                if stage is None:
                    continue
                after = row.after or {}
                add(
                    item,
                    stage,
                    _audit_moment(row),
                    actor_id=row.actor_user_id,
                    specimen_id=specimen_id,
                    reason_code=after.get("code")
                    if stage in (Stage.REJECTED, Stage.RECOLLECTION_REQUESTED)
                    else None,
                )
            if specimen is None:
                continue
            timestamp_stage = (
                (Stage.COLLECTED, specimen.collected_at, specimen.collected_by_id),
                (Stage.RECEIVED, specimen.received_at, specimen.received_by_id),
                (Stage.PROCESSING_STARTED, specimen.processing_at, specimen.processing_by_id),
                (Stage.REJECTED, specimen.rejected_at, specimen.rejected_by_id),
            )
            for stage, moment, actor_id in timestamp_stage:
                if moment is not None and stage not in stages_by_item.get(item.id, set()):
                    add(
                        item,
                        stage,
                        moment,
                        actor_id=actor_id,
                        specimen_id=specimen.id,
                        reason_code=specimen.rejection_code if stage == Stage.REJECTED else None,
                    )
            if specimen.recollection_of is not None:
                add(
                    item,
                    Stage.RECOLLECTION_REQUESTED,
                    specimen.created_at,
                    actor_id=specimen.rejected_by_id,
                    specimen_id=specimen.id,
                    reason_code=(
                        specimen_by_id.get(specimen.recollection_of).rejection_code
                        if specimen_by_id.get(specimen.recollection_of) is not None
                        else None
                    ),
                )

        # Timestamp fallbacks only for stages without a known audit/specimen event.
        item_stages = stages_by_item.get(item.id, set())

        def has_stage(stage, item_stages=item_stages):
            return stage in item_stages

        fallbacks = (
            (Stage.BILLING_CLEARED, item.cleared_at, None, None),
            (Stage.RESULTED, item.results_entered_at, item.submitted_by_id, None),
            (Stage.VERIFIED, item.verified_at, item.verified_by_id, None),
            (Stage.CANCELLED, item.cancelled_at, item.cancelled_by_id, None),
        )
        for stage, moment, actor_id, specimen_id in fallbacks:
            if moment is not None and not has_stage(stage):
                add(item, stage, moment, actor_id=actor_id, specimen_id=specimen_id)
        if item.released_at is not None and not has_stage(Stage.RELEASED):
            add(item, Stage.RELEASED, item.released_at, actor_id=item.verified_by_id)
        if order is not None and order.reviewed_at is not None and not has_stage(Stage.REVIEWED):
            add(item, Stage.REVIEWED, order.reviewed_at, actor_id=order.reviewed_by_id)
        for share in shares_by_order.get(item.order_id, []):
            add(item, Stage.SHARED, share.shared_at, actor_id=share.shared_by_id)
        for alert in alerts_by_item.get(item.id, []):
            if alert.acknowledged_at is not None and alert.acknowledged_by_id is not None:
                add(
                    item,
                    Stage.CRITICAL_ACKNOWLEDGED,
                    alert.acknowledged_at,
                    actor_id=alert.acknowledged_by_id,
                    alert_id=alert.id,
                )

    incomplete = 0
    for item in items:
        order = orders_by_id.get(item.order_id)
        expected = _expected_stages(
            item, order, chains[item.id], amendments_by_item.get(item.id, [])
        )
        stages = stages_by_item.get(item.id, set())
        if not expected <= stages:
            incomplete += 1

    if dry_run:
        return {
            "dry_run": True,
            "items": len(items),
            "events_existing": len(existing),
            "events_would_create": len(candidates),
            "events_created": 0,
            "items_incomplete": incomplete,
        }
    actor_ids = {cand["actor_id"] for cand in candidates.values() if cand["actor_id"]}
    actors = (
        {user.id: user for user in User.query.filter(User.id.in_(actor_ids)).all()}
        if actor_ids
        else {}
    )
    created = 0
    for cand in sorted(candidates.values(), key=lambda row: (row["occurred_at"], row["item"].id)):
        before_rows = len(db.session.new)
        event = record_stage_event(
            cand["item"],
            cand["stage"],
            occurred_at=cand["occurred_at"],
            actor=actors.get(cand["actor_id"]),
            source=EventSource.BACKFILL,
            specimen_id=cand["specimen_id"],
            result_id=cand["result_id"],
            alert_id=cand["alert_id"],
            reason_code=cand["reason_code"],
        )
        if event in db.session.new and len(db.session.new) > before_rows:
            created += 1
    db.session.commit()
    return {
        "dry_run": False,
        "items": len(items),
        "events_existing": len(existing),
        "events_would_create": 0,
        "events_created": created,
        "items_incomplete": incomplete,
    }
