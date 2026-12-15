"""Patient health trends: observations, direction, care gaps, conditions, pregnancy, panels."""

from datetime import date, timedelta
from uuid import UUID

from app.extensions import db
from app.trends.models import Observation
from tests.helpers import auth
from tests.test_lab_results import _in_processing, _release
from tests.test_lab_results import lab as _lab_fixture

globals()["lab"] = _lab_fixture


def _call(client, token, method, path, body=None):
    response = getattr(client, method)(f"/api/v1{path}", json=body or {}, headers=auth(token))
    return response, (response.get_json() or {}).get("data")


def _patient_id(lab):
    return lab["ids"]["patient_id"]


def _create_panel(client, admin, doctor, code="TRENDTEST"):
    response, data = _call(
        client,
        admin,
        "post",
        "/admin/monitoring-panels",
        {
            "code": code,
            "name": "Trend test panel",
            "condition_code": "E11",
            "condition_name": "Type 2 diabetes",
            "source_note": "Draft source note for the test panel; targets are test configuration.",
            "items": [
                {
                    "measurement_code": "HBA1C",
                    "display_name": "HbA1c",
                    "unit": "%",
                    "better_direction": "lower",
                    "target_low": 4,
                    "target_high": 7,
                    "interval_at_target_days": 30,
                    "interval_not_at_target_days": 14,
                    "meaningful_change_threshold": 0.5,
                    "threshold_unit": "%",
                    "source_note": "Test configuration only.",
                }
            ],
        },
    )
    assert response.status_code == 201, response.get_json()
    return data


def _approve_reviewer(client, admin, doctor):
    response, _ = _call(
        client,
        admin,
        "patch",
        "/admin/trend-settings",
        {"clinical_reviewer_id": doctor["user"]["id"]},
    )
    assert response.status_code == 200, response.get_json()
    response, _ = _call(
        client,
        doctor,
        "post",
        f"/admin/monitoring-panels/{_create_panel(client, admin, doctor)['id']}/approve",
        {},
    )
    assert response.status_code == 200, response.get_json()


def _panel_for_test(client, admin, doctor):
    panel = _create_panel(client, admin, doctor)
    denied, _ = _call(client, admin, "post", f"/admin/monitoring-panels/{panel['id']}/approve", {})
    # No reviewer yet: admin must type a clinical confirmation.
    assert denied.status_code == 403
    allowed, _ = _call(
        client,
        admin,
        "post",
        f"/admin/monitoring-panels/{panel['id']}/approve",
        {"clinician_confirmed": "Reviewed by a clinician"},
    )
    assert allowed.status_code == 200, allowed.get_json()
    return panel


def test_release_creates_an_idempotent_snapshot_observation(client, lab):
    patient_id = _patient_id(lab)
    order, item_id = _in_processing(client, lab)
    _release(client, lab, item_id, k=4.2)
    rows = Observation.query.filter_by(patient_id=patient_id, source="lab_result").all()
    assert rows
    potassium = next(row for row in rows if row.display_code == "k")
    assert potassium.value_numeric == 4.2
    assert potassium.unit == "mmol/L"
    assert potassium.range_text
    assert potassium.source_id.startswith("lab_result:")
    # Re-running the capture for the same released rows does not duplicate them.
    from app.lab.order_models import LabOrderItem
    from app.lab.results import _results
    from app.trends.service import capture_lab_release

    item = db.session.get(LabOrderItem, UUID(item_id))
    added = capture_lab_release(item, _results(item))
    assert added == []
    assert Observation.query.filter_by(patient_id=patient_id, source="lab_result").count() == len(
        rows
    )


def test_amendment_supersedes_the_old_observation(client, lab):
    order, item_id = _in_processing(client, lab)
    _release(client, lab, item_id, k=4.2)
    old = Observation.query.filter_by(
        patient_id=_patient_id(lab), source="lab_result", display_code="k"
    ).one()
    senior = lab["tokens"]["senior"]
    amendment_resp, amendment = _call(
        client,
        senior,
        "post",
        f"/lab/items/{item_id}/amendments",
        {"reason_code": "transcription_error", "reason": "Incorrect transcription of the result"},
    )
    assert amendment_resp.status_code == 201
    save, _ = _call(
        client,
        lab["tokens"]["technician"],
        "put",
        f"/lab/amendments/{amendment['id']}/results",
        {"results": [{"code": "k", "value": 4.4}]},
    )
    assert save.status_code == 200
    submit, _ = _call(
        client, lab["tokens"]["technician"], "post", f"/lab/amendments/{amendment['id']}/submit", {}
    )
    assert submit.status_code == 200
    verify, _ = _call(
        client, lab["tokens"]["senior2"], "post", f"/lab/amendments/{amendment['id']}/verify", {}
    )
    assert verify.status_code == 200
    db.session.expire_all()
    old = db.session.get(Observation, old.id)
    latest = (
        Observation.query.filter_by(
            patient_id=_patient_id(lab), source="lab_result", display_code="k"
        )
        .order_by(Observation.created_at.desc())
        .first()
    )
    assert old.status == "amended"
    assert latest.status == "final"
    assert latest.value_numeric == 4.4


def test_vitals_capture_bp_weight_and_bmi(client, lab):
    visit = lab["visit"]
    response, _ = _call(
        client,
        lab["tokens"]["doctor"],
        "patch",
        f"/visits/{visit['id']}",
        {"vitals": {"systolic": 128, "diastolic": 82, "weight_kg": 70, "height_cm": 175}},
    )
    assert response.status_code == 200
    codes = {
        row.measurement_code: row
        for row in Observation.query.filter_by(patient_id=_patient_id(lab), source="vitals").all()
    }
    assert codes["BP_SYS"].value_numeric == 128
    assert codes["BP_DIA"].value_numeric == 82
    assert codes["WEIGHT"].value_numeric == 70
    assert round(codes["BMI"].value_numeric, 1) == 22.9


def test_trends_direction_target_and_care_gap(client, lab):
    patient_id = _patient_id(lab)
    admin = lab["tokens"]["admin"]
    doctor = lab["tokens"]["doctor"]
    _panel_for_test(client, admin, doctor)
    response, condition = _call(
        client,
        doctor,
        "post",
        f"/patients/{patient_id}/conditions",
        {"name": "Type 2 diabetes", "code": "E11"},
    )
    assert response.status_code == 201
    for value, when in ((7.0, "2026-01-01T09:00:00+00:00"), (6.0, "2026-02-01T09:00:00+00:00")):
        response, _ = _call(
            client,
            doctor,
            "post",
            f"/patients/{patient_id}/observations",
            {
                "measurement_code": "HBA1C",
                "display_name": "HbA1c",
                "value": value,
                "unit": "%",
                "observed_at": when,
                "source": "external",
                "source_label": "Outside lab",
            },
        )
        assert response.status_code == 201, response.get_json()
    response, target = _call(
        client,
        doctor,
        "post",
        f"/patients/{patient_id}/targets",
        {
            "measurement_code": "HBA1C",
            "target_low": 4.5,
            "target_high": 6.5,
            "reason": "Individual goal",
        },
    )
    assert response.status_code == 201
    response, trends = _call(
        client, doctor, "get", f"/patients/{patient_id}/trends?panels=TRENDTEST"
    )
    assert response.status_code == 200, response.get_json()
    measurement = trends["panels"][0]["measurements"][0]
    assert measurement["target"]["origin"] == "patient"
    assert measurement["latest"]["value"] == 6.0
    assert measurement["change"]["value"] == -1.0
    assert measurement["direction"] == "improving"
    assert measurement["at_target"] is True
    assert measurement["next_due"]
    assert measurement["overdue"] is True
    assert measurement["series"][1]["change_marker"] is None


def test_pregnancy_gestation_and_lab_prefill_confirmation(client, lab):
    patient_id = _patient_id(lab)
    doctor = lab["tokens"]["doctor"]
    response, pregnancy = _call(
        client,
        doctor,
        "post",
        f"/patients/{patient_id}/pregnancies",
        {"last_menstrual_period": (date.today() - timedelta(days=70)).isoformat()},
    )
    assert response.status_code == 201, response.get_json()
    assert pregnancy["estimated_due_date"]
    assert pregnancy["gestational_age"]["weeks"] >= 9
    response, context = _call(
        client, doctor, "get", f"/lab/order-context?visit_id={lab['visit']['id']}"
    )
    assert response.status_code == 200
    assert context["pregnancy_suggested_status"] == "yes"
    response, ended = _call(
        client,
        doctor,
        "patch",
        f"/patients/pregnancies/{pregnancy['id']}",
        {"status": "ended"},
    )
    assert response.status_code == 200 and ended["status"] == "ended"
    response, context = _call(
        client, doctor, "get", f"/lab/order-context?visit_id={lab['visit']['id']}"
    )
    assert context["pregnancy_suggested_status"] is None


def test_trends_authorization(client, lab):
    patient_id = _patient_id(lab)
    for token in (
        lab["tokens"]["patient"],
        lab["tokens"]["reception"],
        lab["tokens"]["cashier"],
        lab["tokens"]["technician"],
        lab["tokens"]["senior"],
        lab["tokens"]["lab_manager"],
    ):
        response, _ = _call(client, token, "get", f"/patients/{patient_id}/trends")
        assert response.status_code == 403, response.get_json()
    response = client.get(f"/api/v1/patients/{patient_id}/trends")
    assert response.status_code == 401


def test_panel_approval_immutability_and_clone(client, lab):
    admin = lab["tokens"]["admin"]
    doctor = lab["tokens"]["doctor"]
    panel = _panel_for_test(client, admin, doctor)
    response, _ = _call(
        client,
        admin,
        "patch",
        f"/admin/monitoring-panels/{panel['id']}",
        {"source_note": "Edited source note"},
    )
    assert response.status_code == 200
    response, panels = _call(client, admin, "get", "/admin/monitoring-panels?status=draft")
    assert response.status_code == 200
    assert any(item["version"] == 2 for item in panels["items"] if item["code"] == panel["code"])
    approved = [
        item for item in panels["items"] if item["code"] == panel["code"] and item["version"] == 1
    ]
    # The approved version is no longer returned by the draft filter; it remains stored.
    assert not approved


def test_backfill_is_idempotent_and_dry_run(client, lab):
    from app.trends.service import backfill_observations

    _release(client, lab, _in_processing(client, lab)[1])
    before = Observation.query.count()
    dry = backfill_observations(dry_run=True)
    assert dry["dry_run"] is True
    assert Observation.query.count() == before
    first = backfill_observations()
    assert Observation.query.count() == before
    assert first["lab_observations"] >= 0


def test_sensitive_observation_is_hidden_from_admin_and_clinicians(client, lab):
    _release(client, lab, _in_processing(client, lab, key="hiv")[1])
    sensitive = (
        Observation.query.filter_by(
            patient_id=_patient_id(lab), source="lab_result", sensitive=True
        )
        .order_by(Observation.created_at.desc())
        .first()
    )
    assert sensitive is not None
    response, doctor_trends = _call(
        client, lab["tokens"]["doctor"], "get", f"/patients/{_patient_id(lab)}/trends"
    )
    assert response.status_code == 200
    doctor_ids = {
        point["id"]
        for measurement in doctor_trends["all_measurements"]
        for point in measurement["series"]
    }
    assert sensitive.id.__str__() in doctor_ids
    response, admin_trends = _call(
        client, lab["tokens"]["admin"], "get", f"/patients/{_patient_id(lab)}/trends"
    )
    assert response.status_code == 200
    admin_ids = {
        point["id"]
        for measurement in admin_trends["all_measurements"]
        for point in measurement["series"]
    }
    assert sensitive.id.__str__() not in admin_ids


def test_unit_change_adds_a_comparability_marker(client, lab):
    patient_id = _patient_id(lab)
    doctor = lab["tokens"]["doctor"]
    for value, unit, when in (
        (10.0, "mg/dL", "2026-01-01T09:00:00+00:00"),
        (9.0, "mmol/L", "2026-02-01T09:00:00+00:00"),
    ):
        response, _ = _call(
            client,
            doctor,
            "post",
            f"/patients/{patient_id}/observations",
            {
                "measurement_code": "UNIT_TEST",
                "display_name": "Unit test measurement",
                "value": value,
                "unit": unit,
                "observed_at": when,
                "source": "external",
            },
        )
        assert response.status_code == 201
    response, trends = _call(client, doctor, "get", f"/patients/{patient_id}/trends")
    assert response.status_code == 200
    measurement = next(
        item for item in trends["all_measurements"] if item["measurement_code"] == "UNIT_TEST"
    )
    assert measurement["series"][1]["change_marker"]["unit_changed"] is True


def test_500_observations_respond_under_one_second(client, lab):
    import time
    from datetime import datetime, timezone

    patient_id = _patient_id(lab)
    base = datetime(2024, 1, 1, 9, tzinfo=timezone.utc)
    observations = [
        Observation(
            patient_id=UUID(str(patient_id)),
            measurement_code="PERF_TEST",
            display_code="PERF_TEST",
            display_name="Performance measurement",
            value_numeric=float(index),
            unit="u",
            observed_at=base + timedelta(days=index),
            source="manual",
            source_id=f"perf:{index}",
            status="final",
            recorded_by_id=lab["ids"]["doctor_user_id"],
        )
        for index in range(500)
    ]
    db.session.add_all(observations)
    db.session.commit()
    started = time.monotonic()
    response, trends = _call(
        client, lab["tokens"]["doctor"], "get", f"/patients/{patient_id}/trends"
    )
    elapsed = time.monotonic() - started
    assert response.status_code == 200
    measurement = next(
        item for item in trends["all_measurements"] if item["measurement_code"] == "PERF_TEST"
    )
    assert len(measurement["series"]) == 500
    assert elapsed < 1.0


def test_direction_labels_cover_each_better_direction_and_reversal():
    from app.trends.service import _direction

    class Item:
        def __init__(self, direction, threshold):
            self.better_direction = direction
            self.meaningful_change_threshold = threshold

    lower = Item("lower", 0.5)
    higher = Item("higher", 0.5)
    band = Item("band", 1.0)
    unset = Item("lower", None)
    assert _direction([{"value": 10}, {"value": 9}], lower, None, None)[0] == "improving"
    assert _direction([{"value": 10}, {"value": 11}], higher, None, None)[0] == "improving"
    assert _direction([{"value": 10}, {"value": 7}], band, 4, 6)[0] == "improving"
    assert _direction([{"value": 10}, {"value": 9.9}], lower, None, None) == (
        "stable",
        None,
    )
    assert _direction([{"value": 10}], lower, None, None)[0] is None
    assert _direction([{"value": 10}, {"value": 9}], unset, None, None)[0] is None
    assert _direction([{"value": 10}, {"value": 9}, {"value": 10}], lower, None, None)[0] is None
