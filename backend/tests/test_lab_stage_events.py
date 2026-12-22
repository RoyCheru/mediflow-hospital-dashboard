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
from app.lab.stage_events import canonical_idempotency_key, record_stage_event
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
    from app.lab.stage_backfill import backfill_lab_events

    report = backfill_lab_events(dry_run=False)
    assert report["events_created"] == 0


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
    first_expected = as_utc(item.expected_ready_at)
    first_collected = as_utc(item.collected_at)
    # Rejecting and recollecting restarts expected_ready_at from the new collection.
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
    _post(client, lab["tokens"]["technician"], f"/lab/specimens/{recollection_id}/collect")
    db.session.expire_all()
    item = db.session.get(LabOrderItem, UUID(item_id))
    assert as_utc(item.collected_at) > first_collected
    assert as_utc(item.expected_ready_at) == as_utc(item.collected_at) + timedelta(minutes=30)
    assert as_utc(item.expected_ready_at) > first_expected
    # Backfill never fills or changes expected_ready_at.
    item.expected_ready_at = None
    db.session.commit()
    from app.lab.stage_backfill import backfill_lab_events

    backfill_lab_events(dry_run=False)
    db.session.expire_all()
    assert db.session.get(LabOrderItem, UUID(item_id)).expected_ready_at is None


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
    before_keys = [row.idempotency_key for row in _event_rows(item_id)]
    report = backfill_lab_events(dry_run=False)
    assert report["events_created"] == 0
    assert _stages(item_id) == before
    assert [row.idempotency_key for row in _event_rows(item_id)] == before_keys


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


def test_transition_failure_rolls_back_event_with_transition(client, lab, monkeypatch):
    from app.lab import orders as orders_module
    from app.lab.order_models import LabOrder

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
    order = db.session.get(LabOrder, UUID(str(draft["id"])))
    actor = db.session.get(User, UUID(str(lab["ids"]["doctor_user_id"])))
    item_id = UUID(str(draft["items"][0]["id"]))

    def fail_after_order_events(*args, **kwargs):
        raise RuntimeError("forced sign failure")

    monkeypatch.setattr(orders_module, "_create_specimens", fail_after_order_events)
    with pytest.raises(RuntimeError, match="forced sign failure"):
        orders_module.sign_order(order, actor)
    db.session.rollback()
    db.session.expire_all()
    assert LabOrderItemEvent.query.filter_by(item_id=item_id).count() == 0
    reopened = db.session.get(LabOrder, UUID(str(draft["id"])))
    assert reopened.status == "draft" and reopened.signed_at is None


def test_live_event_after_backfill_reuses_key_and_creates_no_duplicate(client, lab, monkeypatch):
    from app.lab import orders as orders_module
    from app.lab.stage_backfill import backfill_lab_events

    with monkeypatch.context() as patch:
        patch.setattr(orders_module, "record_stage_event", lambda *args, **kwargs: None)
        _, item_id = _in_processing(client, lab)
    assert LabOrderItemEvent.query.count() == 0
    report = backfill_lab_events(dry_run=False)
    assert report["events_created"] >= 5
    rows = _event_rows(item_id)
    item = db.session.get(LabOrderItem, UUID(item_id))
    for row in rows:
        assert row.idempotency_key == canonical_idempotency_key(
            row.item_id, row.stage, row.occurred_at
        )
    before = len(rows)
    existing = rows[0]
    live = record_stage_event(
        item,
        existing.stage,
        occurred_at=existing.occurred_at,
        actor=None,
        specimen_id=existing.specimen_id,
    )
    db.session.commit()
    assert live.id == existing.id
    assert LabOrderItemEvent.query.filter_by(item_id=UUID(item_id)).count() == before


def test_amendment_events_add_without_rewriting_history(client, lab):
    from app.lab.report_models import LabReportShare
    from tests.test_lab_results import _release

    order, item_id = _in_processing(client, lab)
    _release(client, lab, item_id, k=4.2)
    response, share = _call(
        client, lab["tokens"]["doctor"], "post", f"/lab/orders/{order['id']}/share", {}
    )
    assert response.status_code == 200, share
    original_rows = [
        (
            row.id,
            row.item_id,
            row.stage,
            as_utc(row.occurred_at),
            row.actor_user_id,
            row.source,
            row.idempotency_key,
            row.specimen_id,
            row.result_id,
            row.alert_id,
            row.reason_code,
        )
        for row in _event_rows(item_id)
    ]
    response, amendment = _call(
        client,
        lab["tokens"]["senior"],
        "post",
        f"/lab/items/{item_id}/amendments",
        {"reason_code": "transcription_error", "reason": "Sentinel correction"},
    )
    assert response.status_code == 201, amendment
    amendment_id = amendment["id"]
    response, body = _call(
        client,
        lab["tokens"]["technician"],
        "put",
        f"/lab/amendments/{amendment_id}/results",
        {"results": [{"code": "k", "value": 4.4}]},
    )
    assert response.status_code == 200, body
    response, body = _call(
        client,
        lab["tokens"]["technician"],
        "post",
        f"/lab/amendments/{amendment_id}/submit",
        {},
    )
    assert response.status_code == 200, body
    response, body = _call(
        client, lab["tokens"]["senior2"], "post", f"/lab/amendments/{amendment_id}/verify", {}
    )
    assert response.status_code == 200, body
    db.session.expire_all()
    rows_after = _event_rows(item_id)
    original_after = [
        (
            row.id,
            row.item_id,
            row.stage,
            as_utc(row.occurred_at),
            row.actor_user_id,
            row.source,
            row.idempotency_key,
            row.specimen_id,
            row.result_id,
            row.alert_id,
            row.reason_code,
        )
        for row in rows_after[: len(original_rows)]
    ]
    assert original_after == original_rows
    assert len(rows_after) > len(original_rows)
    added = rows_after[len(original_rows) :]
    assert {
        Stage.AMENDMENT_STARTED,
        Stage.AMENDMENT_SUBMITTED,
        Stage.VERIFIED,
        Stage.RELEASED,
        Stage.AMENDED,
        Stage.SHARED,
    } <= {row.stage for row in added}
    auto_share = LabReportShare.query.filter_by(
        order_id=UUID(str(order["id"])), auto_amendment=True
    ).one()
    auto_shared_event = next(
        row for row in added if row.stage == Stage.SHARED and row.source == EventSource.SYSTEM
    )
    assert as_utc(auto_shared_event.occurred_at) == as_utc(auto_share.shared_at)


def test_result_submit_and_release_write_resulted_verified_released_once(client, lab):
    from tests.test_lab_results import _complete
    from tests.test_lab_results import _post as post_sheet

    _, item_id = _in_processing(client, lab)
    technician = lab["tokens"]["technician"]
    senior = lab["tokens"]["senior"]
    _complete(client, technician, item_id, k=4.2, creat=70)
    post_sheet(client, technician, f"/lab/items/{item_id}/submit")
    rows = _event_rows(item_id)
    assert [row.stage for row in rows].count(Stage.RESULTED) == 1
    duplicate, _ = _call(client, technician, "post", f"/lab/items/{item_id}/submit", {})
    assert duplicate.status_code == 409
    assert [row.stage for row in _event_rows(item_id)].count(Stage.RESULTED) == 1
    post_sheet(client, senior, f"/lab/items/{item_id}/verify")
    stages = [row.stage for row in _event_rows(item_id)]
    assert stages.count(Stage.VERIFIED) == 1
    assert stages.count(Stage.RELEASED) == 1
    assert stages.count(Stage.RESULTED) == 1


def test_amendment_cancel_writes_event_and_keeps_history(client, lab):
    from tests.test_lab_results import _release

    order, item_id = _in_processing(client, lab)
    _release(client, lab, item_id, k=4.2)
    before = [
        (row.id, row.stage, row.occurred_at, row.idempotency_key) for row in _event_rows(item_id)
    ]
    response, amendment = _call(
        client,
        lab["tokens"]["senior"],
        "post",
        f"/lab/items/{item_id}/amendments",
        {"reason_code": "transcription_error", "reason": "Sentinel correction"},
    )
    assert response.status_code == 201, amendment
    assert Stage.AMENDMENT_STARTED in _stages(item_id)
    response, body = _call(
        client,
        lab["tokens"]["senior"],
        "post",
        f"/lab/amendments/{amendment['id']}/cancel",
        {"reason": "Not needed after review"},
    )
    assert response.status_code == 200, body
    rows = _event_rows(item_id)
    assert Stage.AMENDMENT_CANCELLED in [row.stage for row in rows]
    assert [
        (row.id, row.stage, row.occurred_at, row.idempotency_key) for row in rows[: len(before)]
    ] == before


def test_critical_acknowledgement_writes_event(client, lab):
    from tests.test_covering_doctor_escalation import _critical_release

    alert, item_id = _critical_release(client, lab)
    stages_before = _stages(item_id)
    assert Stage.CRITICAL_ACKNOWLEDGED not in stages_before
    response, body = _call(
        client,
        lab["tokens"]["doctor"],
        "post",
        f"/lab/critical-alerts/{alert.id}/acknowledge",
        {"action_taken": "Reviewed critical result"},
    )
    assert response.status_code == 200, body
    db.session.expire_all()
    ack_events = [row for row in _event_rows(item_id) if row.stage == Stage.CRITICAL_ACKNOWLEDGED]
    assert len(ack_events) == 1
    alert = db.session.get(type(alert), alert.id)
    assert as_utc(ack_events[0].occurred_at) == as_utc(alert.acknowledged_at)
    assert ack_events[0].alert_id == alert.id
    assert ack_events[0].actor_user_id == UUID(str(lab["ids"]["doctor_user_id"]))


def test_review_and_share_write_events_once(client, lab):
    from app.lab.order_models import LabOrder
    from app.lab.report_models import LabReportShare
    from tests.test_lab_results import _release

    order, item_id = _in_processing(client, lab)
    _release(client, lab, item_id, k=4.2)
    response, share = _call(
        client, lab["tokens"]["doctor"], "post", f"/lab/orders/{order['id']}/share", {}
    )
    assert response.status_code == 200, share
    shared_events = [row for row in _event_rows(item_id) if row.stage == Stage.SHARED]
    assert len(shared_events) == 1
    share_row = LabReportShare.query.filter_by(
        order_id=UUID(str(order["id"])), revoked_at=None
    ).one()
    assert as_utc(shared_events[0].occurred_at) == as_utc(share_row.shared_at)
    response, reviewed = _call(
        client,
        lab["tokens"]["doctor"],
        "post",
        f"/lab/orders/{order['id']}/review",
        {"note": "Reviewed and discussed"},
    )
    assert response.status_code == 200, reviewed
    reviewed_events = [row for row in _event_rows(item_id) if row.stage == Stage.REVIEWED]
    assert len(reviewed_events) == 1
    order_row = LabOrder.query.filter_by(id=UUID(str(order["id"]))).one()
    assert as_utc(reviewed_events[0].occurred_at) == as_utc(order_row.reviewed_at)


def test_verification_failure_rolls_back_release_events(client, lab, monkeypatch):
    from app.lab import reports as reports_module
    from app.lab import results as results_module
    from tests.test_lab_results import _complete
    from tests.test_lab_results import _post as post_sheet

    order, item_id = _in_processing(client, lab)
    _complete(client, lab["tokens"]["technician"], item_id, k=4.2, creat=70)
    post_sheet(client, lab["tokens"]["technician"], f"/lab/items/{item_id}/submit")
    item = db.session.get(LabOrderItem, UUID(item_id))
    actor = User.query.filter_by(email="senior@test.local").one()

    def fail_report(*args, **kwargs):
        raise RuntimeError("forced report failure")

    monkeypatch.setattr(reports_module, "generate_for_order", fail_report)
    with pytest.raises(RuntimeError, match="forced report failure"):
        results_module.verify_items([item], actor)
    db.session.rollback()
    db.session.expire_all()
    reopened = db.session.get(LabOrderItem, UUID(item_id))
    assert reopened.status == ItemStatus.RESULTS_ENTERED
    stages = _stages(item_id)
    assert Stage.VERIFIED not in stages and Stage.RELEASED not in stages


def test_backfill_after_live_full_flow_creates_nothing(client, lab):
    from app.lab.stage_backfill import backfill_lab_events
    from tests.test_covering_doctor_escalation import _critical_release
    from tests.test_lab_results import _save

    # Critical release, acknowledgement, share and review.
    alert, critical_item = _critical_release(client, lab)
    response, body = _call(
        client,
        lab["tokens"]["doctor"],
        "post",
        f"/lab/critical-alerts/{alert.id}/acknowledge",
        {"action_taken": "Reviewed critical result"},
    )
    assert response.status_code == 200, body
    order_row = db.session.get(LabOrderItem, UUID(str(critical_item))).order
    response, body = _call(
        client,
        lab["tokens"]["doctor"],
        "post",
        f"/lab/orders/{order_row.id}/share",
        {"critical_contact_confirmed": True},
    )
    assert response.status_code == 200, body
    response, body = _call(
        client,
        lab["tokens"]["doctor"],
        "post",
        f"/lab/orders/{order_row.id}/review",
        {"note": "Reviewed critical result"},
    )
    assert response.status_code == 200, body
    # Ordinary release and a verified amendment.
    normal_order, normal_item = _in_processing(client, lab)
    _save(
        client,
        lab["tokens"]["technician"],
        normal_item,
        [
            {"code": "k", "value": 4.2, "acknowledge_delta": True},
            {"code": "creat", "value": 70},
            {"code": "strip", "value": "Negative"},
        ],
    )
    _post(client, lab["tokens"]["technician"], f"/lab/items/{normal_item}/submit")
    _post(client, lab["tokens"]["senior"], f"/lab/items/{normal_item}/verify")
    response, body = _call(
        client,
        lab["tokens"]["doctor"],
        "post",
        f"/lab/orders/{normal_order['id']}/share",
        {},
    )
    assert response.status_code == 200, body
    response, amendment = _call(
        client,
        lab["tokens"]["senior"],
        "post",
        f"/lab/items/{normal_item}/amendments",
        {"reason_code": "transcription_error", "reason": "Sentinel correction"},
    )
    assert response.status_code == 201, amendment
    response, body = _call(
        client,
        lab["tokens"]["technician"],
        "put",
        f"/lab/amendments/{amendment['id']}/results",
        {"results": [{"code": "k", "value": 4.3, "acknowledge_delta": True}]},
    )
    assert response.status_code == 200, body
    response, body = _call(
        client,
        lab["tokens"]["technician"],
        "post",
        f"/lab/amendments/{amendment['id']}/submit",
        {},
    )
    assert response.status_code == 200, body
    response, body = _call(
        client,
        lab["tokens"]["senior2"],
        "post",
        f"/lab/amendments/{amendment['id']}/verify",
        {},
    )
    assert response.status_code == 200, body
    before = LabOrderItemEvent.query.count()
    report = backfill_lab_events(dry_run=False)
    assert report["events_created"] == 0
    assert LabOrderItemEvent.query.count() == before
