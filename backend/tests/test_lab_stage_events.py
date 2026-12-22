"""Stage 1a: append-only item events, transitions, TAT and backfill."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.auth.models import User
from app.common.base import as_utc, utcnow
from app.extensions import db
from app.lab.event_models import LabOrderItemEvent
from app.lab.models import LabCatalogVersion
from app.lab.order_models import ItemStatus, LabOrderItem
from app.lab.stage_constants import TAT_UNKNOWN, EventSource, Stage, TatMetric
from app.lab.stage_events import record_stage_event
from app.lab.stage_tat import (
    catalog_tat_minutes,
    compute_tat,
    expected_ready_at,
)
from tests.test_lab_results import (
    _call,
    _in_processing,
    _post,
)
from tests.test_lab_results import (
    lab as _lab_fixture,
)

globals()["lab"] = _lab_fixture


def _event_rows(item_id):
    return (
        LabOrderItemEvent.query.filter_by(item_id=UUID(str(item_id)))
        .order_by(LabOrderItemEvent.occurred_at)
        .all()
    )


def _stages(item_id):
    return [row.stage for row in _event_rows(item_id)]


def test_item_and_specimen_transitions_write_one_stage_event_each(client, lab):
    order, item_id = _in_processing(client, lab)
    rows = _event_rows(item_id)
    assert _stages(item_id) == [
        Stage.ORDERED,
        Stage.BILLING_CLEARED,
        Stage.COLLECTED,
        Stage.RECEIVED,
        Stage.PROCESSING_STARTED,
    ]
    assert all(row.source == EventSource.USER for row in rows)
    assert all(row.actor_user_id is not None for row in rows)
    item = db.session.get(LabOrderItem, UUID(item_id))
    ordered = rows[0]
    assert as_utc(ordered.occurred_at) == as_utc(item.order.signed_at)
    collected = next(row for row in rows if row.stage == Stage.COLLECTED)
    assert collected.specimen_id == item.specimen_id
    assert collected.actor_user_id is not None
    # All IDs are UUIDs and keys are unique.
    assert len({row.idempotency_key for row in rows}) == len(rows)
    assert item.expected_ready_at is None


def test_double_transition_and_rollback_do_not_duplicate_events(client, lab):
    order, item_id = _in_processing(client, lab)
    item = db.session.get(LabOrderItem, UUID(item_id))
    specimen_id = order["specimens"][0]["id"]
    # A repeated collection is refused by the state machine and writes no event.
    response, _ = _call(
        client,
        lab["tokens"]["technician"],
        "post",
        f"/lab/specimens/{specimen_id}/collect",
    )
    assert response.status_code == 409
    assert _stages(item_id).count(Stage.COLLECTED) == 1
    # Same transition helper call is idempotent.
    actor = db.session.get(User, UUID(str(lab["ids"]["doctor_user_id"])))
    moment = utcnow()
    first = record_stage_event(item, Stage.REVIEWED, occurred_at=moment, actor=actor)
    second = record_stage_event(item, Stage.REVIEWED, occurred_at=moment, actor=actor)
    assert first.idempotency_key == second.idempotency_key
    db.session.commit()
    assert _stages(item_id).count(Stage.REVIEWED) == 1
    # Rolled-back transitions leave no event.
    doomed = record_stage_event(
        item, Stage.SHARED, occurred_at=utcnow() + timedelta(seconds=1), actor=actor
    )
    assert doomed in db.session.new
    db.session.rollback()
    assert Stage.SHARED not in _stages(item_id)


def test_events_are_append_only_in_orm_and_database(client, lab):
    _, item_id = _in_processing(client, lab)
    row = _event_rows(item_id)[0]
    row.stage = Stage.VERIFIED
    with pytest.raises(ValueError, match="append-only"):
        db.session.flush()
    db.session.rollback()
    row = _event_rows(item_id)[0]
    with pytest.raises(SQLAlchemyError) as caught:
        db.session.execute(
            db.text("UPDATE lab_order_item_events SET stage = 'verified' WHERE id = :id"),
            {"id": row.id.hex},
        )
        db.session.commit()
    assert "append-only" in str(caught.value).lower()
    db.session.rollback()
    with pytest.raises(ValueError, match="append-only"):
        db.session.delete(_event_rows(item_id)[0])
        db.session.flush()
    db.session.rollback()


def test_reject_and_recollection_events_and_cancel_events(client, lab):
    order, item_id = _in_processing(client, lab)
    item = db.session.get(LabOrderItem, UUID(item_id))
    specimen_id = str(item.specimen_id)
    response, _ = _call(
        client,
        lab["tokens"]["technician"],
        "post",
        f"/lab/specimens/{specimen_id}/reject",
        {"code": "hemolyzed"},
    )
    assert response.status_code == 200, response.get_json()
    db.session.expire_all()
    item = db.session.get(LabOrderItem, UUID(item_id))
    recollection_id = str(item.specimen_id)
    assert recollection_id != specimen_id
    rows = _event_rows(item_id)
    stages = [row.stage for row in rows]
    assert stages.count(Stage.REJECTED) == 1
    assert stages.count(Stage.RECOLLECTION_REQUESTED) == 1
    assert stages.count(Stage.BILLING_CLEARED) == 1
    rejected = next(row for row in rows if row.stage == Stage.REJECTED)
    recollection = next(row for row in rows if row.stage == Stage.RECOLLECTION_REQUESTED)
    assert str(rejected.specimen_id) == specimen_id and rejected.reason_code == "hemolyzed"
    assert str(recollection.specimen_id) == recollection_id
    # Recollection collection restarts from the new specimen and is not duplicated.
    _post(client, lab["tokens"]["technician"], f"/lab/specimens/{recollection_id}/collect")
    rows = _event_rows(item_id)
    collections = [row for row in rows if row.stage == Stage.COLLECTED]
    assert len(collections) == 2
    assert str(collections[-1].specimen_id) == recollection_id
    # Cancelling another order before collection records one cancelled event.
    draft = _post(
        client,
        lab["tokens"]["doctor"],
        "/lab/orders",
        {
            "visit_id": lab["visit"]["id"],
            "priority": "routine",
            "items": [{"kind": "test", "id": lab["tests"]["chem"]["id"]}],
        },
        status=201,
    )
    signed = _post(client, lab["tokens"]["doctor"], f"/lab/orders/{draft['id']}/sign")
    cancel_response, _ = _call(
        client,
        lab["tokens"]["doctor"],
        "post",
        f"/lab/orders/{signed['id']}/cancel",
        {"reason": "No longer needed"},
    )
    assert cancel_response.status_code == 200, cancel_response.get_json()
    cancel_item = signed["items"][0]["id"]
    assert _stages(cancel_item).count(Stage.CANCELLED) == 1


def test_catalog_tat_target_sets_expected_ready_at_and_priority_path(client, lab):
    manager = lab["tokens"]["lab_manager"]
    test_id = lab["tests"]["chem"]["id"]
    response, _ = _call(
        client,
        manager,
        "patch",
        f"/lab/tests/{test_id}",
        {"tat_routine_minutes": 30, "tat_stat_minutes": 15},
    )
    assert response.status_code == 200, response.get_json()
    _post(client, manager, f"/lab/tests/{test_id}/submit")
    _post(client, manager, f"/lab/tests/{test_id}/approve", status=201)
    _, item_id = _in_processing(client, lab)
    item = db.session.get(LabOrderItem, UUID(item_id))
    assert item.expected_ready_at is not None
    assert as_utc(item.expected_ready_at) == as_utc(item.collected_at) + timedelta(minutes=30)
    version = (
        db.session.query(LabCatalogVersion)
        .filter_by(item_type="test", item_id=UUID(test_id), version_number=2)
        .one()
    )
    fake_item = SimpleNamespace(
        catalog_version_id=version.id,
        order=SimpleNamespace(priority="stat"),
        collected_at=item.collected_at,
    )
    assert catalog_tat_minutes(fake_item) == 15
    assert expected_ready_at(fake_item) == as_utc(item.collected_at) + timedelta(minutes=15)


def test_compute_tat_metrics_rework_missing_and_dst():
    t0 = datetime(2026, 3, 8, 1, 30, tzinfo=ZoneInfo("America/New_York"))
    t1 = t0 + timedelta(minutes=2)
    t2 = t0 + timedelta(minutes=10)
    t3 = t0 + timedelta(minutes=15)
    t4 = t0 + timedelta(minutes=45)
    events = [
        SimpleNamespace(stage=Stage.COLLECTED, occurred_at=t0),
        SimpleNamespace(stage=Stage.RECEIVED, occurred_at=t1),
        SimpleNamespace(stage=Stage.REJECTED, occurred_at=t2),
        SimpleNamespace(stage=Stage.RECOLLECTION_REQUESTED, occurred_at=t3),
        SimpleNamespace(stage=Stage.COLLECTED, occurred_at=t4),
        SimpleNamespace(stage=Stage.RECEIVED, occurred_at=t4 + timedelta(minutes=5)),
        SimpleNamespace(stage=Stage.VERIFIED, occurred_at=t4 + timedelta(minutes=20)),
        SimpleNamespace(stage=Stage.CRITICAL_ACKNOWLEDGED, occurred_at=t4 + timedelta(minutes=35)),
    ]
    assert compute_tat(events, TatMetric.COLLECTED_TO_VERIFIED) == 20.0
    assert compute_tat(events, TatMetric.RECEIVED_TO_VERIFIED) == 15.0
    assert compute_tat(events, TatMetric.VERIFIED_TO_CRITICAL_ACKNOWLEDGED) == 15.0
    assert compute_tat(events[:2], TatMetric.COLLECTED_TO_VERIFIED) == TAT_UNKNOWN
    assert compute_tat(events[:1], TatMetric.RECEIVED_TO_VERIFIED) == TAT_UNKNOWN
    assert compute_tat([], TatMetric.COLLECTED_TO_VERIFIED) == TAT_UNKNOWN
    # UTC elapsed time across the US DST spring-forward is one hour.
    dst_start = datetime(2026, 3, 8, 1, 30, tzinfo=ZoneInfo("America/New_York"))
    dst_end = datetime(2026, 3, 8, 3, 30, tzinfo=ZoneInfo("America/New_York"))
    pair = [
        SimpleNamespace(stage=Stage.COLLECTED, occurred_at=dst_start),
        SimpleNamespace(stage=Stage.VERIFIED, occurred_at=dst_end),
    ]
    assert compute_tat(pair, TatMetric.COLLECTED_TO_VERIFIED) == 60.0


def test_backfill_after_live_transitions_creates_no_duplicates(client, lab):
    from app.lab.stage_backfill import backfill_lab_events

    _, item_id = _in_processing(client, lab)
    before = _stages(item_id)
    report = backfill_lab_events(dry_run=False)
    assert report["events_created"] == 0
    assert _stages(item_id) == before


def test_backfill_dry_run_idempotent_and_incomplete_count(client, lab, monkeypatch):
    from app.lab import orders as orders_module
    from app.lab.order_models import LabOrder
    from app.lab.order_models import LabOrderItem as Item
    from app.lab.stage_backfill import backfill_lab_events
    from app.lab.stage_events import record_stage_event as real_record

    with monkeypatch.context() as patch:
        patch.setattr(orders_module, "record_stage_event", lambda *args, **kwargs: None)
        order, item_id = _in_processing(client, lab)
    assert LabOrderItemEvent.query.count() == 0
    dry = backfill_lab_events(dry_run=True)
    assert dry["dry_run"] is True
    assert dry["events_would_create"] >= 5
    assert dry["events_created"] == 0
    assert LabOrderItemEvent.query.count() == 0
    actual = backfill_lab_events(dry_run=False)
    assert actual["events_created"] >= 5
    rows = _event_rows(item_id)
    assert {row.stage for row in rows} >= {
        Stage.ORDERED,
        Stage.BILLING_CLEARED,
        Stage.COLLECTED,
        Stage.RECEIVED,
        Stage.PROCESSING_STARTED,
    }
    assert all(row.source == EventSource.BACKFILL for row in rows)
    assert actual["items_incomplete"] == 0
    after = LabOrderItemEvent.query.count()
    again = backfill_lab_events(dry_run=False)
    assert again["events_created"] == 0
    assert LabOrderItemEvent.query.count() == after
    # Add an item whose later status has no timestamp/audit time: never guessed,
    # and counted as incomplete history.
    order_row = db.session.get(LabOrder, UUID(str(order["id"])))
    version = (
        db.session.query(LabCatalogVersion)
        .filter_by(
            item_type="test",
            item_id=UUID(str(lab["tests"]["diff"]["id"])),
            version_number=db.session.get(LabOrderItem, UUID(item_id)).version_number,
        )
        .first()
    )
    assert version is not None
    incomplete_item = Item(
        order_id=order_row.id,
        test_id=UUID(str(lab["tests"]["diff"]["id"])),
        catalog_version_id=version.id,
        version_number=version.version_number,
        code="DIFF",
        name="Diff test",
        specimen_type_code="SERUM",
        specimen_type_name="Serum",
        status=ItemStatus.RESULTS_ENTERED,
    )
    db.session.add(incomplete_item)
    db.session.commit()
    report = backfill_lab_events(dry_run=False)
    assert report["items_incomplete"] >= 1
    assert Stage.COLLECTED not in _stages(incomplete_item.id)
    assert Stage.RESULTED not in _stages(incomplete_item.id)
    # We restored the real helper for later tests.
    assert real_record is record_stage_event
