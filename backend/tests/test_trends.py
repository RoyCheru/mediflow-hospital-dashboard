"""Patient health trends: observations, direction, care gaps, conditions, pregnancy, panels."""

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

from app.audit.models import AuditLog
from app.common.enums import Role
from app.common.time import hospital_today
from app.extensions import db
from app.trends.models import MonitoringPanelItem, Observation, PregnancyRecord
from tests.conftest import login, make_user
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


def test_sensitive_observation_is_marked_and_hidden_from_admin(client, lab):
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
    doctor_points = {
        point["id"]: point
        for measurement in doctor_trends["all_measurements"]
        for point in measurement["series"]
    }
    assert doctor_points[str(sensitive.id)]["sensitive"] is True
    response, _ = _call(
        client, lab["tokens"]["admin"], "get", f"/patients/{_patient_id(lab)}/trends"
    )
    assert response.status_code == 403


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


def _add_condition(client, token, patient_id, name="Type 2 diabetes", code="E11"):
    response, condition = _call(
        client,
        token,
        "post",
        f"/patients/{patient_id}/conditions",
        {"name": name, "code": code},
    )
    assert response.status_code == 201, response.get_json()
    return condition


def _panel_body(code, condition_code="E11", condition_name="Type 2 diabetes", items=None):
    return {
        "code": code,
        "name": f"{code} monitoring",
        "condition_code": condition_code,
        "condition_name": condition_name,
        "source_note": "Test configuration only; clinical source to be approved.",
        "items": items
        if items is not None
        else [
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
    }


def _approve(client, admin, panel_id, **body):
    response, data = _call(
        client,
        admin,
        "post",
        f"/admin/monitoring-panels/{panel_id}/approve",
        body or {"clinician_confirmed": "Reviewed by a clinician"},
    )
    assert response.status_code == 200, response.get_json()
    return data


def test_trends_with_pregnancy_returns_200_and_antenatal_items(client, lab):
    patient_id = _patient_id(lab)
    doctor = lab["tokens"]["doctor"]
    admin = lab["tokens"]["admin"]
    lmp = hospital_today() - timedelta(days=70)
    response, pregnancy = _call(
        client,
        doctor,
        "post",
        f"/patients/{patient_id}/pregnancies",
        {"last_menstrual_period": lmp.isoformat()},
    )
    assert response.status_code == 201, response.get_json()
    response, panel = _call(
        client,
        admin,
        "post",
        "/admin/monitoring-panels",
        _panel_body(
            "ANTENATAL",
            condition_code="ANTENATAL",
            condition_name="Antenatal care",
            items=[
                {
                    "measurement_code": "WEIGHT",
                    "display_name": "Weight",
                    "unit": "kg",
                    "interval_not_at_target_days": 14,
                    "source_note": "Test configuration only.",
                },
                {
                    "measurement_code": "FUNDAL",
                    "display_name": "Fundal height",
                    "unit": "cm",
                    "applies_from_gestational_week": 24,
                    "interval_not_at_target_days": 14,
                    "source_note": "Test configuration only.",
                },
            ],
        ),
    )
    assert response.status_code == 201, response.get_json()
    _approve(client, admin, panel["id"])
    _add_condition(client, doctor, patient_id, name="Antenatal care", code="ANTENATAL")
    response, obs = _call(
        client,
        doctor,
        "post",
        f"/patients/{patient_id}/observations",
        {
            "measurement_code": "WEIGHT",
            "display_name": "Weight",
            "value": 68,
            "unit": "kg",
            "observed_at": f"{hospital_today().isoformat()}T09:00:00+00:00",
            "source": "external",
        },
    )
    assert response.status_code == 201
    response, trends = _call(client, doctor, "get", f"/patients/{patient_id}/trends")
    assert response.status_code == 200, response.get_json()
    assert trends["active_pregnancy"]["id"] == pregnancy["id"]
    assert trends["active_pregnancy"]["gestational_age"]["weeks"] >= 9
    assert len(trends["pregnancies"]) == 1
    assert [item["panel"]["code"] for item in trends["panels"]] == ["ANTENATAL"]
    codes = [item["measurement_code"] for item in trends["panels"][0]["measurements"]]
    assert codes == ["WEIGHT"]
    assert trends["panels"][0]["measurements"][0]["gestational_age"]["weeks"] >= 9


def test_panel_item_edit_draft_clone_and_v2_supersedes_v1(client, lab):
    admin = lab["tokens"]["admin"]
    doctor = lab["tokens"]["doctor"]
    patient_id = _patient_id(lab)
    panel = _create_panel(client, admin, doctor)
    item = panel["items"][0]
    response, edited = _call(
        client,
        admin,
        "patch",
        f"/admin/monitoring-panels/{panel['id']}",
        {"items": [{**item, "target_low": 5.0, "interval_not_at_target_days": 21}]},
    )
    assert response.status_code == 200, response.get_json()
    assert edited["status"] == "draft"
    assert edited["items"][0]["target_low"] == 5.0
    assert edited["items"][0]["interval_not_at_target_days"] == 21
    response, edited_again = _call(
        client,
        admin,
        "patch",
        f"/admin/monitoring-panels/{panel['id']}",
        {"items": [{**edited["items"][0], "target_low": 5.5}]},
    )
    assert response.status_code == 200, response.get_json()
    assert edited_again["items"][0]["target_low"] == 5.5
    assert MonitoringPanelItem.query.filter_by(panel_id=UUID(panel["id"])).count() == 1
    _approve(client, admin, panel["id"])
    response, v2 = _call(
        client,
        admin,
        "patch",
        f"/admin/monitoring-panels/{panel['id']}",
        {"items": [{**item, "target_low": 6.0, "display_order": 10}]},
    )
    assert response.status_code == 200, response.get_json()
    assert v2["version"] == 2 and v2["status"] == "draft"
    assert v2["supersedes_id"] == panel["id"]
    _approve(client, admin, v2["id"])
    response, panels = _call(client, admin, "get", "/admin/monitoring-panels")
    assert response.status_code == 200
    versions = sorted(
        (row["version"], row["status"]) for row in panels["items"] if row["code"] == panel["code"]
    )
    assert versions == [(1, "superseded"), (2, "approved")]
    _add_condition(client, doctor, patient_id)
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
            },
        )
        assert response.status_code == 201
    response, trends = _call(
        client, doctor, "get", f"/patients/{patient_id}/trends?panels={panel['code']}"
    )
    assert response.status_code == 200
    assert len(trends["panels"]) == 1
    assert trends["panels"][0]["panel"]["version"] == 2
    assert trends["panels"][0]["measurements"][0]["target"]["low"] == 6.0


def test_reviewer_can_list_and_approve_panels(client, lab):
    admin = lab["tokens"]["admin"]
    doctor = lab["tokens"]["doctor"]
    settings, _ = _call(
        client,
        admin,
        "patch",
        "/admin/trend-settings",
        {"clinical_reviewer_id": str(lab["ids"]["doctor_user_id"])},
    )
    assert settings.status_code == 200
    response, panel = _call(
        client, admin, "post", "/admin/monitoring-panels", _panel_body("REVIEW1")
    )
    assert response.status_code == 201
    response, listed = _call(client, doctor, "get", "/admin/monitoring-panels?status=draft")
    assert response.status_code == 200, response.get_json()
    assert any(row["id"] == panel["id"] for row in listed["items"])
    other = make_user(
        "otherdoctor@test.local", "0700000091", "Doctor12345!", Role.DOCTOR, "Other", "Doctor"
    )
    db.session.commit()
    other_token = login(client, other.email, "Doctor12345!")
    response, _ = _call(client, other_token, "get", "/admin/monitoring-panels")
    assert response.status_code == 403
    response, _ = _call(
        client, other_token, "post", f"/admin/monitoring-panels/{panel['id']}/approve", {}
    )
    assert response.status_code == 403
    response, _ = _call(client, admin, "get", "/admin/monitoring-panels")
    assert response.status_code == 200
    response, _ = _call(
        client, admin, "post", f"/admin/monitoring-panels/{panel['id']}/approve", {}
    )
    assert response.status_code == 403
    response, approved = _call(
        client, doctor, "post", f"/admin/monitoring-panels/{panel['id']}/approve", {}
    )
    assert response.status_code == 200, response.get_json()
    assert approved["approved_by"] == str(lab["ids"]["doctor_user_id"])


def test_condition_resolve_by_status_only(client, lab):
    admin = lab["tokens"]["admin"]
    doctor = lab["tokens"]["doctor"]
    patient_id = _patient_id(lab)
    panel = _create_panel(client, admin, doctor, code="RESOLVE1")
    _approve(client, admin, panel["id"])
    condition = _add_condition(client, doctor, patient_id)
    response, _ = _call(
        client,
        doctor,
        "post",
        f"/patients/{patient_id}/observations",
        {
            "measurement_code": "HBA1C",
            "display_name": "HbA1c",
            "value": 6.5,
            "unit": "%",
            "observed_at": "2026-02-01T09:00:00+00:00",
            "source": "external",
        },
    )
    assert response.status_code == 201
    response, before = _call(client, doctor, "get", f"/patients/{patient_id}/trends")
    assert len(before["panels"]) == 1
    response, resolved = _call(
        client,
        doctor,
        "patch",
        f"/patients/conditions/{condition['id']}",
        {"status": "resolved"},
    )
    assert response.status_code == 200, response.get_json()
    assert resolved["status"] == "resolved" and resolved["resolved_at"]
    response, listed = _call(client, doctor, "get", f"/patients/{patient_id}/conditions")
    assert [row["status"] for row in listed["items"]] == ["resolved"]
    response, after = _call(client, doctor, "get", f"/patients/{patient_id}/trends")
    assert after["panels"] == [] and after["conditions"] == []
    audit = (
        AuditLog.query.filter_by(action="trends.condition_update")
        .order_by(AuditLog.created_at.desc())
        .first()
    )
    assert audit is not None and audit.after["status"] == "resolved"
    response, reopened = _call(
        client,
        doctor,
        "patch",
        f"/patients/conditions/{condition['id']}",
        {"status": "active", "name": "Type 2 diabetes mellitus"},
    )
    assert response.status_code == 200
    assert reopened["status"] == "active" and reopened["resolved_at"] is None
    assert reopened["name"] == "Type 2 diabetes mellitus"


def test_mixed_units_disable_change_direction_and_chart_series(client, lab):
    admin = lab["tokens"]["admin"]
    doctor = lab["tokens"]["doctor"]
    patient_id = _patient_id(lab)
    body = _panel_body(
        "UNITMIX",
        items=[
            {
                "measurement_code": "UNITMIX",
                "display_name": "Unit mix test",
                "unit": "mmol/L",
                "better_direction": "lower",
                "target_low": 4,
                "target_high": 6,
                "interval_not_at_target_days": 30,
                "meaningful_change_threshold": 0.5,
                "threshold_unit": "mmol/L",
                "source_note": "Test configuration only.",
            }
        ],
    )
    response, panel = _call(client, admin, "post", "/admin/monitoring-panels", body)
    assert response.status_code == 201
    _approve(client, admin, panel["id"])
    _add_condition(client, doctor, patient_id)
    for value, unit, when in (
        (7.0, "mmol/L", "2026-01-01T09:00:00+00:00"),
        (110.0, "mg/dL", "2026-02-01T09:00:00+00:00"),
    ):
        response, _ = _call(
            client,
            doctor,
            "post",
            f"/patients/{patient_id}/observations",
            {
                "measurement_code": "UNITMIX",
                "display_name": "Unit mix test",
                "value": value,
                "unit": unit,
                "observed_at": when,
                "source": "external",
            },
        )
        assert response.status_code == 201
    response, trends = _call(client, doctor, "get", f"/patients/{patient_id}/trends?panels=UNITMIX")
    assert response.status_code == 200
    measurement = trends["panels"][0]["measurements"][0]
    assert measurement["latest"]["value"] == 110.0
    assert measurement["latest"]["unit"] == "mg/dL"
    assert measurement["latest"]["unit_differs"] is True
    assert measurement["change"] is None
    assert measurement["change_reason"] == "unit changed"
    assert measurement["direction"] is None
    assert measurement["at_target"] is None
    assert [point["value"] for point in measurement["comparable_series"]] == [110.0]
    assert measurement["series"][1]["change_marker"]["unit_changed"] is True


def test_sensitive_observation_marked_and_excluded_from_due(client, lab):
    admin = lab["tokens"]["admin"]
    doctor = lab["tokens"]["doctor"]
    patient_id = _patient_id(lab)
    body = _panel_body(
        "SENSDUE",
        items=[
            {
                "measurement_code": "k",
                "display_name": "Potassium",
                "unit": "mmol/L",
                "interval_not_at_target_days": 1,
                "source_note": "Test configuration only.",
            }
        ],
    )
    response, panel = _call(client, admin, "post", "/admin/monitoring-panels", body)
    assert response.status_code == 201
    _approve(client, admin, panel["id"])
    _add_condition(client, doctor, patient_id)
    _release(client, lab, _in_processing(client, lab, key="hiv")[1], k=3.3)
    sensitive = (
        Observation.query.filter_by(
            patient_id=patient_id, source="lab_result", sensitive=True, display_code="k"
        )
        .order_by(Observation.created_at.desc())
        .first()
    )
    assert sensitive is not None and sensitive.value_numeric == 3.3
    response, due = _call(client, doctor, "get", "/doctor/monitoring-due")
    assert response.status_code == 200
    assert not any(
        row["patient_id"] == patient_id and row["measurement_code"] == "k" for row in due["items"]
    )
    response, trends = _call(client, doctor, "get", f"/patients/{patient_id}/trends?panels=SENSDUE")
    assert response.status_code == 200
    measurement = trends["panels"][0]["measurements"][0]
    assert measurement["latest"]["sensitive"] is True
    assert measurement["latest"]["value"] == 3.3
    other = make_user(
        "otherdoctor2@test.local", "0700000092", "Doctor12345!", Role.DOCTOR, "Other", "Doctor"
    )
    db.session.commit()
    other_token = login(client, other.email, "Doctor12345!")
    response, _ = _call(client, other_token, "get", f"/patients/{patient_id}/trends")
    assert response.status_code == 403


def test_trends_authorization_includes_admin_and_non_related_doctor(client, lab):
    admin = lab["tokens"]["admin"]
    doctor = lab["tokens"]["doctor"]
    patient_id = _patient_id(lab)
    other = make_user(
        "otherdoctor3@test.local", "0700000093", "Doctor12345!", Role.DOCTOR, "Other", "Doctor"
    )
    db.session.commit()
    other_token = login(client, other.email, "Doctor12345!")
    condition = _add_condition(client, doctor, patient_id)
    response, pregnancy = _call(
        client,
        doctor,
        "post",
        f"/patients/{patient_id}/pregnancies",
        {"last_menstrual_period": (hospital_today() - timedelta(days=70)).isoformat()},
    )
    assert response.status_code == 201
    for path in (
        f"/patients/{patient_id}/trends",
        f"/patients/{patient_id}/conditions",
        f"/patients/{patient_id}/pregnancies",
        f"/patients/{patient_id}/clinical-events",
    ):
        for token in (admin, other_token):
            response, _ = _call(client, token, "get", path)
            assert response.status_code == 403, (path, response.get_json())
    for token in (admin, other_token):
        response, _ = _call(
            client,
            token,
            "patch",
            f"/patients/conditions/{condition['id']}",
            {"status": "resolved"},
        )
        assert response.status_code == 403
        response, _ = _call(
            client,
            token,
            "patch",
            f"/patients/pregnancies/{pregnancy['id']}",
            {"status": "ended"},
        )
        assert response.status_code == 403


def test_trends_list_reads_are_audited_and_backfill_has_system_reference(client, lab):
    doctor = lab["tokens"]["doctor"]
    patient_id = _patient_id(lab)
    for path in (
        f"/patients/{patient_id}/conditions",
        f"/patients/{patient_id}/pregnancies",
        f"/patients/{patient_id}/clinical-events",
    ):
        response, _ = _call(client, doctor, "get", path)
        assert response.status_code == 200
    expected_actions = (
        "trends.conditions_read",
        "trends.pregnancies_read",
        "trends.events_read",
    )
    for action in expected_actions:
        audit = AuditLog.query.filter_by(action=action).order_by(AuditLog.created_at.desc()).first()
        assert audit is not None, action
        assert str(audit.entity_id) == str(patient_id)
        assert audit.actor_user_id is not None
        assert audit.actor_role == "DOCTOR"
    from app.trends.service import backfill_observations

    result = backfill_observations()
    audit = (
        AuditLog.query.filter_by(action="trends.backfill")
        .order_by(AuditLog.created_at.desc())
        .first()
    )
    assert audit is not None
    assert audit.actor_user_id is None and audit.actor_role == "SYSTEM"
    assert audit.entity_id is not None
    assert str(audit.entity_id) == result["reference"]
    assert audit.after["reference"] == result["reference"]


def test_draft_panel_waits_for_approval(client, lab):
    admin = lab["tokens"]["admin"]
    doctor = lab["tokens"]["doctor"]
    patient_id = _patient_id(lab)
    response, panel = _call(
        client, admin, "post", "/admin/monitoring-panels", _panel_body("DRAFTONLY")
    )
    assert response.status_code == 201
    _add_condition(client, doctor, patient_id)
    response, trends = _call(client, doctor, "get", f"/patients/{patient_id}/trends")
    assert response.status_code == 200
    assert trends["panels"] == []
    assert [row["code"] for row in trends["pending_panels"]] == ["DRAFTONLY"]
    assert trends["pending_panels"][0]["status"] == "draft"
    _approve(client, admin, panel["id"])
    response, trends = _call(client, doctor, "get", f"/patients/{patient_id}/trends")
    assert trends["pending_panels"] == []
    assert [row["panel"]["code"] for row in trends["panels"]] == ["DRAFTONLY"]


def test_validation_errors_are_422_and_ranges_checked(client, lab):
    admin = lab["tokens"]["admin"]
    doctor = lab["tokens"]["doctor"]
    patient_id = _patient_id(lab)
    for body in (
        {"measurement_code": "HBA1C", "target_low": "abc", "reason": "test"},
        {"measurement_code": "HBA1C", "target_low": 9, "target_high": 2, "reason": "test"},
        {"measurement_code": "HBA1C", "reason": "test"},
    ):
        response, _ = _call(client, doctor, "post", f"/patients/{patient_id}/targets", body)
        assert response.status_code == 422, response.get_json()
    invalid_items = [
        [{"measurement_code": "X", "display_name": "X", "display_order": "abc"}],
        [{"measurement_code": "X", "display_name": "X", "interval_at_target_days": -5}],
        [{"measurement_code": "X", "display_name": "X", "target_low": 9, "target_high": 1}],
        [{"measurement_code": "X", "display_name": "X", "meaningful_change_threshold": -1}],
        [
            {"measurement_code": "X", "display_name": "X"},
            {"measurement_code": "X", "display_name": "X duplicate"},
        ],
        [{"measurement_code": "X", "display_name": "X", "applies_from_gestational_week": -2}],
    ]
    for items in invalid_items:
        response, _ = _call(
            client,
            admin,
            "post",
            "/admin/monitoring-panels",
            _panel_body(f"BAD{uuid4().hex[:6]}", items=items),
        )
        assert response.status_code == 422, (items, response.get_json())
    response, _ = _call(
        client,
        admin,
        "post",
        "/admin/monitoring-panels",
        {**_panel_body("NOSOURCE"), "source_note": ""},
    )
    assert response.status_code == 422
    response, panel = _call(
        client, admin, "post", "/admin/monitoring-panels", _panel_body("DUPCODE")
    )
    assert response.status_code == 201
    response, _ = _call(client, admin, "post", "/admin/monitoring-panels", _panel_body("DUPCODE"))
    assert response.status_code == 409
    response, _ = _call(
        client, admin, "patch", f"/admin/monitoring-panels/{panel['id']}", {"items": "nope"}
    )
    assert response.status_code == 422
    response, _ = _call(client, doctor, "get", f"/patients/{patient_id}/trends?from=not-a-date")
    assert response.status_code == 422


def test_pregnancy_validation_and_single_active(client, lab):
    doctor = lab["tokens"]["doctor"]
    patient_id = _patient_id(lab)
    today = hospital_today()
    for body in (
        {"last_menstrual_period": (today + timedelta(days=1)).isoformat()},
        {"last_menstrual_period": (today - timedelta(days=300)).isoformat()},
        {
            "last_menstrual_period": (today - timedelta(days=70)).isoformat(),
            "estimated_due_date": (today + timedelta(days=10)).isoformat(),
        },
    ):
        response, _ = _call(client, doctor, "post", f"/patients/{patient_id}/pregnancies", body)
        assert response.status_code == 422, response.get_json()
    response, first = _call(
        client,
        doctor,
        "post",
        f"/patients/{patient_id}/pregnancies",
        {"estimated_due_date": (today + timedelta(days=10)).isoformat()},
    )
    assert response.status_code == 201, response.get_json()
    assert first["gestational_age"]["weeks"] == 38
    response, _ = _call(
        client,
        doctor,
        "post",
        f"/patients/{patient_id}/pregnancies",
        {"last_menstrual_period": (today - timedelta(days=70)).isoformat()},
    )
    assert response.status_code == 409
    response, _ = _call(
        client,
        doctor,
        "patch",
        f"/patients/pregnancies/{first['id']}",
        {
            "last_menstrual_period": (today - timedelta(days=70)).isoformat(),
            "estimated_due_date": (today + timedelta(days=10)).isoformat(),
        },
    )
    assert response.status_code == 422
    response, ended = _call(
        client,
        doctor,
        "patch",
        f"/patients/pregnancies/{first['id']}",
        {"status": "ended"},
    )
    assert response.status_code == 200 and ended["status"] == "ended"
    response, second = _call(
        client,
        doctor,
        "post",
        f"/patients/{patient_id}/pregnancies",
        {"last_menstrual_period": (today - timedelta(days=70)).isoformat()},
    )
    assert response.status_code == 201
    response, _ = _call(
        client,
        doctor,
        "patch",
        f"/patients/pregnancies/{first['id']}",
        {"status": "active"},
    )
    assert response.status_code == 409
    assert (
        PregnancyRecord.query.filter_by(patient_id=UUID(str(patient_id)), status="active").count()
        == 1
    )
    assert second["status"] == "active"


def test_stale_vitals_marked_entered_in_error_and_event_visit_validated(client, lab):
    doctor = lab["tokens"]["doctor"]
    visit_id = lab["visit"]["id"]
    patient_id = _patient_id(lab)
    response, _ = _call(
        client,
        doctor,
        "patch",
        f"/visits/{visit_id}",
        {"vitals": {"weight_kg": 70, "height_cm": 175}},
    )
    assert response.status_code == 200
    weight = Observation.query.filter_by(
        patient_id=patient_id, source="vitals", measurement_code="WEIGHT"
    ).one()
    bmi = Observation.query.filter_by(
        patient_id=patient_id, source="vitals", measurement_code="BMI"
    ).one()
    assert weight.status == "final" and bmi.status == "final"
    response, _ = _call(
        client, doctor, "patch", f"/visits/{visit_id}", {"vitals": {"height_cm": 175}}
    )
    assert response.status_code == 200
    db.session.expire_all()
    assert db.session.get(Observation, weight.id).status == "entered_in_error"
    assert db.session.get(Observation, bmi.id).status == "entered_in_error"
    response, _ = _call(
        client,
        doctor,
        "patch",
        f"/visits/{visit_id}",
        {"vitals": {"weight_kg": 72, "height_cm": 175}},
    )
    assert response.status_code == 200
    db.session.expire_all()
    assert db.session.get(Observation, weight.id).status == "final"
    assert round(db.session.get(Observation, bmi.id).value_numeric, 1) == 23.5
    response, _ = _call(
        client,
        doctor,
        "post",
        f"/patients/{patient_id}/clinical-events",
        {"type": "other", "text": "Bad visit link", "visit_id": str(uuid4())},
    )
    assert response.status_code == 422


def test_overdue_uses_hospital_calendar_day(client, lab):
    from app.trends.service import _measurement

    patient_id = _patient_id(lab)
    observation = Observation(
        patient_id=UUID(str(patient_id)),
        measurement_code="TZTEST",
        display_code="TZTEST",
        display_name="Timezone test",
        value_numeric=5,
        unit="u",
        observed_at=datetime(2026, 1, 31, 21, 30, tzinfo=timezone.utc),
        source="manual",
        source_id="tz:test",
        status="final",
        recorded_by_id=lab["ids"]["doctor_user_id"],
    )
    db.session.add(observation)
    db.session.commit()
    item = SimpleNamespace(
        measurement_code="TZTEST",
        display_name="Timezone test",
        unit="u",
        target_low=None,
        target_high=None,
        better_direction="none",
        meaningful_change_threshold=None,
        interval_at_target_days=None,
        interval_not_at_target_days=1,
        threshold_unit=None,
        applies_from_gestational_week=None,
    )
    measurement = _measurement(patient_id, item, [observation], [], None)
    assert measurement["next_due"].startswith("2026-02-01T21:00:00")
    assert measurement["overdue"] is True


def test_backfill_restores_amended_history(client, lab):
    from app.trends.service import backfill_observations

    patient_id = _patient_id(lab)
    _release(client, lab, _in_processing(client, lab)[1], k=4.2)
    senior = lab["tokens"]["senior"]
    first_item = (
        Observation.query.filter_by(patient_id=patient_id, source="lab_result", display_code="k")
        .order_by(Observation.created_at.asc())
        .first()
    )
    assert first_item is not None
    response, amendment = _call(
        client,
        senior,
        "post",
        f"/lab/items/{first_item.lab_item_id}/amendments",
        {"reason_code": "transcription_error", "reason": "Incorrect transcription of result"},
    )
    assert response.status_code == 201, response.get_json()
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
    Observation.query.filter_by(patient_id=patient_id, source="lab_result").delete()
    db.session.commit()
    backfill_observations()
    rows = (
        Observation.query.filter_by(patient_id=patient_id, source="lab_result", display_code="k")
        .order_by(Observation.value_numeric)
        .all()
    )
    assert [(row.value_numeric, row.status) for row in rows] == [
        (4.2, "amended"),
        (4.4, "final"),
    ]
    before = len(rows)
    backfill_observations()
    assert (
        Observation.query.filter_by(
            patient_id=patient_id, source="lab_result", display_code="k"
        ).count()
        == before
    )


def test_snapshot_is_used_after_catalog_edit(client, lab):
    from app.lab.models import LabParameter

    patient_id = _patient_id(lab)
    _release(client, lab, _in_processing(client, lab)[1], k=4.2)
    observation = (
        Observation.query.filter_by(patient_id=patient_id, source="lab_result", display_code="k")
        .order_by(Observation.created_at.desc())
        .first()
    )
    assert observation is not None
    original_unit = observation.unit
    parameter = LabParameter.query.filter_by(
        test_id=UUID(lab["tests"]["chem"]["id"]), code="k"
    ).one()
    parameter.unit = "changed-unit"
    db.session.commit()
    db.session.expire_all()
    assert db.session.get(Observation, observation.id).unit == original_unit
    response, trends = _call(
        client, lab["tokens"]["doctor"], "get", f"/patients/{patient_id}/trends"
    )
    measurement = next(
        item for item in trends["all_measurements"] if item["measurement_code"] == "k"
    )
    assert measurement["latest"]["unit"] == original_unit


def test_interval_choice_and_never_recorded(client, lab):
    admin = lab["tokens"]["admin"]
    doctor = lab["tokens"]["doctor"]
    patient_id = _patient_id(lab)
    body = _panel_body(
        "INTERVAL1",
        items=[
            {
                "measurement_code": "HBA1C",
                "display_name": "HbA1c",
                "unit": "%",
                "better_direction": "none",
                "target_low": 4,
                "target_high": 7,
                "interval_at_target_days": 30,
                "interval_not_at_target_days": 14,
                "source_note": "Test configuration only.",
            }
        ],
    )
    response, panel = _call(client, admin, "post", "/admin/monitoring-panels", body)
    assert response.status_code == 201
    _approve(client, admin, panel["id"])
    _add_condition(client, doctor, patient_id)
    response, trends = _call(
        client, doctor, "get", f"/patients/{patient_id}/trends?panels=INTERVAL1"
    )
    measurement = trends["panels"][0]["measurements"][0]
    assert measurement["never_recorded"] is True
    assert measurement["next_due"] is None and measurement["overdue"] is False
    response, _ = _call(
        client,
        doctor,
        "post",
        f"/patients/{patient_id}/observations",
        {
            "measurement_code": "HBA1C",
            "display_name": "HbA1c",
            "value": 8,
            "unit": "%",
            "observed_at": "2026-01-01T09:00:00+00:00",
            "source": "external",
        },
    )
    assert response.status_code == 201
    response, trends = _call(
        client, doctor, "get", f"/patients/{patient_id}/trends?panels=INTERVAL1"
    )
    measurement = trends["panels"][0]["measurements"][0]
    assert measurement["at_target"] is False
    assert measurement["next_due"].startswith("2026-01-14T21:00:00")
    response, _ = _call(
        client,
        doctor,
        "post",
        f"/patients/{patient_id}/observations",
        {
            "measurement_code": "HBA1C",
            "display_name": "HbA1c",
            "value": 6,
            "unit": "%",
            "observed_at": "2026-02-01T09:00:00+00:00",
            "source": "external",
        },
    )
    assert response.status_code == 201
    response, trends = _call(
        client, doctor, "get", f"/patients/{patient_id}/trends?panels=INTERVAL1"
    )
    measurement = trends["panels"][0]["measurements"][0]
    assert measurement["at_target"] is True
    assert measurement["next_due"].startswith("2026-03-02T21:00:00")
