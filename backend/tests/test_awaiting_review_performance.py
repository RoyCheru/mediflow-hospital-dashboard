"""Performance regression for the doctor awaiting-review list (300 and 1,000 results).

The list previously issued hundreds of per-order delegation/alert/result queries.
It must return under one second at both sizes without changing its rows.
"""

from __future__ import annotations

import time
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event

from app.common.base import utcnow
from app.extensions import db
from app.lab.models import LabCatalogVersion, LabTest
from app.lab.order_models import ItemStatus, LabOrder, LabOrderItem
from app.lab.result_models import Flag, LabResult, ResultStatus
from tests.test_lab_results import _call
from tests.test_lab_results import lab as _lab_fixture

globals()["lab"] = _lab_fixture


def _seed_released_results(lab, count):
    doctor_id = UUID(str(lab["ids"]["doctor_id"]))
    doctor_user_id = UUID(str(lab["ids"]["doctor_user_id"]))
    patient_id = UUID(str(lab["ids"]["patient_id"]))
    visit_id = UUID(str(lab["visit"]["id"]))
    test_id = UUID(str(lab["tests"]["chem"]["id"]))
    test = db.session.get(LabTest, test_id)
    version = LabCatalogVersion.query.filter_by(
        item_type="test", item_id=test_id, version_number=test.current_version_number
    ).one()
    now = utcnow()
    orders, items, results = [], [], []
    for index in range(count):
        order_id = uuid4()
        item_id = uuid4()
        result_id = uuid4()
        released = now - timedelta(minutes=index + 1)
        orders.append(
            LabOrder(
                id=order_id,
                visit_id=visit_id,
                patient_id=patient_id,
                ordering_doctor_id=doctor_id,
                ordered_by_id=doctor_user_id,
                priority="routine",
                status=ItemStatus.VERIFIED,
                pregnancy_status="not_applicable",
                signed_at=released,
                clearance="cleared",
                created_at=now - timedelta(seconds=index),
            )
        )
        items.append(
            LabOrderItem(
                id=item_id,
                order_id=order_id,
                test_id=test_id,
                catalog_version_id=version.id,
                version_number=test.current_version_number,
                code=test.code,
                name=test.name,
                specimen_type_code="SERUM",
                specimen_type_name="Serum",
                status=ItemStatus.VERIFIED,
                released_at=released,
            )
        )
        results.append(
            LabResult(
                id=result_id,
                item_id=item_id,
                order_id=order_id,
                patient_id=patient_id,
                test_id=test_id,
                catalog_version_id=version.id,
                parameter_code="k",
                parameter_name="Potassium",
                result_type="numeric",
                value_numeric=4.2,
                unit="mmol/L",
                flag=Flag.NORMAL,
                status=ResultStatus.RELEASED,
                version_number=1,
                verified_by_id=doctor_user_id,
                verified_at=released,
                released_at=released,
                snapshot={
                    "parameter": {
                        "code": "k",
                        "name": "Potassium",
                        "result_type": "numeric",
                        "display_order": 0,
                        "visibility": "printed",
                    },
                    "flag": Flag.NORMAL,
                    "value": 4.2,
                    "display_value": "4.2",
                    "unit": "mmol/L",
                    "released_at": released.isoformat(),
                },
            )
        )
    db.session.add_all(orders)
    db.session.add_all(items)
    db.session.add_all(results)
    db.session.commit()


@pytest.mark.parametrize("count", [300, 1000])
def test_awaiting_review_responds_under_one_second(client, lab, count):
    _seed_released_results(lab, count)
    queries = []

    def before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        queries.append(statement)

    event.listen(db.engine, "before_cursor_execute", before_cursor_execute)
    durations = []
    query_counts = []
    try:
        for _ in range(5):
            queries.clear()
            started = time.monotonic()
            response, body = _call(
                client, lab["tokens"]["doctor"], "get", "/lab/results/awaiting-review"
            )
            durations.append(time.monotonic() - started)
            query_counts.append(len(queries))
            assert response.status_code == 200, body
            assert len(body["items"]) == count
            assert body["items"][0]["age_minutes"] >= body["items"][-1]["age_minutes"]
            assert body["items"][0]["patient_number"] and body["items"][0]["ordering_doctor"]
    finally:
        event.remove(db.engine, "before_cursor_execute", before_cursor_execute)
    median = sorted(durations)[len(durations) // 2]
    print(
        f"awaiting_review count={count} median={median:.3f}s "
        f"durations={[round(value, 3) for value in durations]} "
        f"queries={set(query_counts)}"
    )
    assert median < 1.0, f"awaiting-review median took {median:.3f}s with {query_counts}"
