"""Lab phase 1 API: roles, catalog workflow, immutable versions, seed, LOINC."""

import csv
import json
import os

import pytest
from sqlalchemy import text

from app.common.enums import Role
from app.extensions import db
from tests.conftest import login, make_user
from tests.helpers import auth

POSTGRES = "postgresql" in os.getenv("MEDIFLOW_TEST_DATABASE_URL", "")
LAB_USERS = {
    "lab_manager": ("labmanager@test.local", "0700000011", Role.LAB_MANAGER),
    "senior": ("senior@test.local", "0700000012", Role.SENIOR_LAB_TECHNOLOGIST),
    "technician": ("tech@test.local", "0700000013", Role.LAB_TECHNICIAN),
}
PASSWORD = "LabUser12345!"


@pytest.fixture()
def ltokens(client, tokens, app):
    from app.lab.seed import _reference, load_spec

    for email, phone, role in LAB_USERS.values():
        make_user(email, phone, PASSWORD, role, "Lab", role.value.title())
    _reference(load_spec())  # departments, specimen types and units only
    db.session.commit()
    return {
        **tokens,
        **{key: login(client, value[0], PASSWORD) for key, value in LAB_USERS.items()},
    }


@pytest.fixture()
def seeded(app):
    from app.lab.seed import seed_lab_catalog

    seed_lab_catalog()


def _ref(client, token):
    return client.get("/api/v1/lab/reference-data", headers=auth(token)).get_json()["data"]


def _call(client, token, method, url, body=None):
    response = getattr(client, method)(url, json=body or {}, headers=auth(token))
    return response, (response.get_json() or {}).get("data")


def _make_test(client, token, code="K-TEST"):
    ref = _ref(client, token)
    dept = next(d for d in ref["departments"] if d["code"] == "BIOCHEM")
    specimen = next(s for s in ref["specimen_types"] if s["code"] == "SERUM")
    response, data = _call(
        client,
        token,
        "post",
        "/api/v1/lab/tests",
        {
            "code": code,
            "name": "Potassium only",
            "department_id": dept["id"],
            "specimen_type_id": specimen["id"],
            "tat_routine_minutes": 60,
        },
    )
    assert response.status_code == 201, response.get_json()
    return data


def _add_param(client, token, test_id, **body):
    response, data = _call(client, token, "post", f"/api/v1/lab/tests/{test_id}/parameters", body)
    assert response.status_code == 201, response.get_json()
    return data


def _approve(client, token, kind, item_id):
    response, _ = _call(client, token, "post", f"/api/v1/lab/{kind}s/{item_id}/submit")
    assert response.status_code == 200, response.get_json()
    response, data = _call(client, token, "post", f"/api/v1/lab/{kind}s/{item_id}/approve")
    assert response.status_code == 201, response.get_json()
    return data


def _potassium(client, token):
    test = _make_test(client, token)
    param = _add_param(client, token, test["id"], code="k", name="Potassium", unit="mmol/L")
    response, _ = _call(
        client,
        token,
        "post",
        f"/api/v1/lab/parameters/{param['id']}/ranges",
        {"low": 3.5, "high": 5.1, "critical_low": 2.5, "critical_high": 6.5, "age_low_value": 18},
    )
    assert response.status_code == 201, response.get_json()
    return test, param


# --- authorization -------------------------------------------------------------------

READ = ["lab_manager", "admin", "senior", "technician"]


def test_authorization_matrix(client, ltokens, seeded):
    from app.lab.models import LabFormula, LabParameter, LabReferenceRange, LabTest

    test = LabTest.query.filter_by(code="UEC").one()
    parameter = LabParameter.query.filter_by(test_id=test.id, code="k").one()
    range_ = LabReferenceRange.query.filter_by(parameter_id=parameter.id).first()
    formula = LabFormula.query.first()
    t, p, r, f = test.id, parameter.id, range_.id, formula.id
    endpoints = [
        ("get", "/api/v1/lab/reference-data", READ),
        ("get", "/api/v1/lab/catalog", READ),
        ("get", f"/api/v1/lab/tests/{t}", READ),
        ("get", f"/api/v1/lab/tests/{t}/versions", READ),
        ("post", f"/api/v1/lab/tests/{t}/preview", READ),
        ("get", "/api/v1/lab/approvals", READ),
        ("get", f"/api/v1/lab/formulas/{f}/run-tests", READ),
        ("get", "/api/v1/lab/loinc/search", READ),
        ("get", "/api/v1/lab/loinc/status", READ),
        ("get", "/api/v1/lab/settings", ["lab_manager", "admin"]),
        ("get", "/api/v1/lab/coag-calibrations", ["lab_manager", "admin"]),
        ("get", "/api/v1/lab/search", [*READ, "doctor"]),
        ("post", "/api/v1/lab/tests", ["lab_manager"]),
        ("patch", f"/api/v1/lab/tests/{t}", ["lab_manager"]),
        ("post", f"/api/v1/lab/tests/{t}/duplicate", ["lab_manager"]),
        ("post", f"/api/v1/lab/tests/{t}/deactivate", ["lab_manager"]),
        ("post", f"/api/v1/lab/tests/{t}/parameters", ["lab_manager"]),
        ("patch", f"/api/v1/lab/parameters/{p}", ["lab_manager"]),
        ("post", f"/api/v1/lab/parameters/{p}/ranges", ["lab_manager"]),
        ("patch", f"/api/v1/lab/ranges/{r}", ["lab_manager"]),
        ("put", f"/api/v1/lab/parameters/{p}/formula", ["lab_manager"]),
        ("post", f"/api/v1/lab/formulas/{f}/test-cases", ["lab_manager"]),
        ("post", "/api/v1/lab/rules", ["lab_manager"]),
        ("post", "/api/v1/lab/panels", ["lab_manager"]),
        ("put", f"/api/v1/lab/tests/{t}/loinc", ["lab_manager"]),
        ("post", f"/api/v1/lab/tests/{t}/submit", ["lab_manager"]),
        ("post", f"/api/v1/lab/tests/{t}/approve", ["lab_manager"]),
        ("post", f"/api/v1/lab/tests/{t}/discard", ["lab_manager"]),
        ("post", "/api/v1/lab/approvals/bulk", ["lab_manager"]),
        # Phase 3: the admin may change the self-verify setting only (other keys 403).
        ("patch", "/api/v1/lab/settings", ["lab_manager", "admin"]),
        ("post", "/api/v1/lab/coag-calibrations", ["lab_manager"]),
    ]
    roles = [
        "lab_manager",
        "admin",
        "senior",
        "technician",
        "doctor",
        "reception",
        "cashier",
        "patient",
    ]
    for method, url, allowed in endpoints:
        for role in roles:
            response = getattr(client, method)(url, json={}, headers=auth(ltokens[role]))
            if role in allowed:
                assert response.status_code != 403, (method, url, role)
            else:
                assert response.status_code == 403, (method, url, role, response.status_code)
            db.session.rollback()


def test_admin_creates_lab_staff_accounts(client, tokens):
    response = client.post(
        "/api/v1/admin/users",
        json={
            "email": "newtech@test.local",
            "phone": "0700000099",
            "password": "LabTech12345!",
            "first_name": "New",
            "last_name": "Tech",
            "role": "LAB_TECHNICIAN",
        },
        headers=auth(tokens["admin"]),
    )
    assert response.status_code == 201, response.get_json()
    assert response.get_json()["data"]["role"] == "LAB_TECHNICIAN"


# --- workflow and versions ----------------------------------------------------------------


def test_draft_approve_snapshot_and_immutability(client, ltokens, app):
    from app.lab import service

    token = ltokens["lab_manager"]
    test, param = _potassium(client, token)
    assert test["orderable"] is False
    _, detail = _call(client, token, "get", f"/api/v1/lab/tests/{test['id']}")
    assert detail["workflow_status"] == "draft"

    version = _approve(client, token, "test", test["id"])
    assert version["version_number"] == 1
    _, detail = _call(client, token, "get", f"/api/v1/lab/tests/{test['id']}")
    assert detail["orderable"] is True and detail["workflow_status"] == "approved"

    # Editing creates a draft; the approved snapshot does not change.
    response, _ = _call(
        client, token, "patch", f"/api/v1/lab/tests/{test['id']}", {"name": "Potassium (renamed)"}
    )
    assert response.status_code == 200
    v1 = service.active_snapshot("test", test["id"])
    assert v1["snapshot"]["name"] == "Potassium only" and v1["version_number"] == 1
    _, history = _call(client, token, "get", f"/api/v1/lab/tests/{test['id']}/versions")
    assert history["workflow_status"] == "draft"
    assert any(change["path"] == "name" for change in history["draft_changes"])

    v2 = _approve(client, token, "test", test["id"])
    assert v2["version_number"] == 2
    assert service.get_version("test", test["id"], 1)["snapshot"]["name"] == "Potassium only"
    assert service.active_snapshot("test", test["id"])["snapshot"]["name"] == "Potassium (renamed)"
    _, diff = _call(client, token, "get", f"/api/v1/lab/tests/{test['id']}/diff?from=1&to=2")
    assert diff["changes"] == [
        {"path": "name", "before": "Potassium only", "after": "Potassium (renamed)"}
    ]

    # Discard restores the approved definition.
    _call(client, token, "patch", f"/api/v1/lab/tests/{test['id']}", {"name": "Temporary"})
    response, _ = _call(client, token, "post", f"/api/v1/lab/tests/{test['id']}/discard")
    assert response.status_code == 200
    _, detail = _call(client, token, "get", f"/api/v1/lab/tests/{test['id']}")
    assert detail["name"] == "Potassium (renamed)" and detail["workflow_status"] == "approved"

    # Deactivated tests are not orderable.
    _call(client, token, "post", f"/api/v1/lab/tests/{test['id']}/deactivate")
    _, detail = _call(client, token, "get", f"/api/v1/lab/tests/{test['id']}")
    assert detail["orderable"] is False

    # Approved versions cannot be changed or deleted (application and database).
    from app.lab.models import LabCatalogVersion

    row = LabCatalogVersion.query.filter_by(version_number=1).first()
    row.note = "tampered"
    with pytest.raises(ValueError, match="append-only"):
        db.session.flush()
    db.session.rollback()
    key = row.id if POSTGRES else row.id.hex
    for statement in (
        "UPDATE lab_catalog_versions SET note = 'x' WHERE id = :id",
        "DELETE FROM lab_catalog_versions WHERE id = :id",
    ):
        with pytest.raises(Exception, match="append-only"):  # noqa: B017
            db.session.execute(text(statement), {"id": key})
        db.session.rollback()


def test_ranges_overlap_is_blocked_gaps_are_warned(client, ltokens):
    token = ltokens["lab_manager"]
    test, param = _potassium(client, token)
    url = f"/api/v1/lab/parameters/{param['id']}/ranges"
    response, _ = _call(client, token, "post", url, {"low": 3.0, "high": 5.0, "age_low_value": 30})
    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "RANGE_OVERLAP"
    response, _ = _call(
        client,
        token,
        "post",
        url,
        {"sex": "female", "condition": "pregnant", "low": 3.3, "high": 5.0, "age_low_value": 18},
    )
    assert response.status_code == 201
    _, detail = _call(client, token, "get", f"/api/v1/lab/tests/{test['id']}")
    assert any("from 0 to" in warning for warning in detail["validation"]["warnings"])
    assert detail["validation"]["errors"] == []


def test_formulas_need_passing_test_cases_and_safe_expressions(client, ltokens):
    token = ltokens["lab_manager"]
    test = _make_test(client, token, "BIL")
    _add_param(client, token, test["id"], code="tbil", name="Total bilirubin", unit="umol/L")
    _add_param(client, token, test["id"], code="dbil", name="Direct bilirubin", unit="umol/L")
    ibil = _add_param(
        client, token, test["id"], code="ibil", name="Indirect", result_type="calculated"
    )
    url = f"/api/v1/lab/parameters/{ibil['id']}/formula"
    for bad in ("__import__('os')", "tbil.real", "open('x')", "tbil - unknown", "10 ** 'a'"):
        response, _ = _call(client, token, "put", url, {"expression": bad})
        assert response.status_code == 422, bad
    response, formula = _call(client, token, "put", url, {"expression": "tbil - dbil"})
    assert response.status_code == 200 and formula["inputs"] == ["dbil", "tbil"]

    submit, _ = _call(client, token, "post", f"/api/v1/lab/tests/{test['id']}/submit")
    assert submit.status_code == 409
    assert any("test case" in e for e in submit.get_json()["error"]["details"]["errors"])

    cases = f"/api/v1/lab/formulas/{formula['id']}/test-cases"
    response, run = _call(
        client, token, "post", cases, {"inputs": {"tbil": 20, "dbil": 5}, "expected": 99}
    )
    assert response.status_code == 201 and run["passed"] is False
    assert (
        _call(client, token, "post", f"/api/v1/lab/tests/{test['id']}/submit")[0].status_code == 409
    )


def test_preview_shows_values_flags_and_interpretation(client, ltokens):
    token = ltokens["lab_manager"]
    test, param = _potassium(client, token)
    response, _ = _call(
        client,
        token,
        "post",
        "/api/v1/lab/rules",
        {
            "test_id": test["id"],
            "condition": "flag_k == 'critical_high'",
            "text": "Call the ward",
            "severity": "critical",
        },
    )
    assert response.status_code == 201, response.get_json()
    response, result = _call(
        client,
        token,
        "post",
        f"/api/v1/lab/tests/{test['id']}/preview",
        {"age_years": 40, "sex": "male", "values": {"k": 6.8}},
    )
    assert response.status_code == 200, response.get_json()
    assert result["parameters"][0]["flag"] == "critical_high"
    assert result["interpretations"] == [{"text": "Call the ward", "severity": "critical"}]
    # A 10-year-old has no range: reported, never guessed.
    _, child = _call(
        client,
        token,
        "post",
        f"/api/v1/lab/tests/{test['id']}/preview",
        {"age_years": 10, "sex": "male", "values": {"k": 4.0}},
    )
    assert child["parameters"][0]["range_status"] == "no_range"
    assert child["parameters"][0]["flag"] == "unclassified"


def test_every_change_is_audited_with_before_and_after(client, ltokens):
    from app.audit.models import AuditLog

    token = ltokens["lab_manager"]
    test, param = _potassium(client, token)
    _call(client, token, "patch", f"/api/v1/lab/parameters/{param['id']}", {"decimals": 2})
    _approve(client, token, "test", test["id"])
    _call(client, token, "patch", "/api/v1/lab/settings", {"require_separate_verifier": False})
    actions = {entry.action: entry for entry in AuditLog.query.all()}
    for action in (
        "lab.test.create",
        "lab.parameter.create",
        "lab.parameter.update",
        "lab.range.create",
        "lab.test.submit",
        "lab.test.approve",
        "lab.settings.update",
    ):
        assert action in actions, action
    update = actions["lab.parameter.update"]
    assert update.before["decimals"] == 1 and update.after["decimals"] == 2
    assert actions["lab.settings.update"].before == {"require_separate_verifier": True}


def test_settings_validation(client, ltokens):
    token = ltokens["lab_manager"]
    _, current = _call(client, token, "get", "/api/v1/lab/settings")
    assert current == {
        "require_separate_verifier": True,
        "ldl_method": "friedewald",
        "critical_escalation_minutes": 30,
    }
    for bad in (
        {"require_separate_verifier": "no"},
        {"ldl_method": "martin"},
        {"x": 1},
        {"critical_escalation_minutes": 0},
        {"critical_escalation_minutes": 1441},
    ):
        assert _call(client, token, "patch", "/api/v1/lab/settings", bad)[0].status_code == 422


def test_panel_needs_approved_members_and_doctor_search(client, ltokens):
    token = ltokens["lab_manager"]
    test, _ = _potassium(client, token)
    ref = _ref(client, token)
    dept = next(d for d in ref["departments"] if d["code"] == "BIOCHEM")
    response, panel = _call(
        client,
        token,
        "post",
        "/api/v1/lab/panels",
        {
            "code": "K-PANEL",
            "name": "Potassium panel",
            "department_id": dept["id"],
            "test_ids": [test["id"]],
        },
    )
    assert response.status_code == 201, response.get_json()
    blocked, _ = _call(client, token, "post", f"/api/v1/lab/panels/{panel['id']}/submit")
    assert blocked.status_code == 409
    _approve(client, token, "test", test["id"])
    version = _approve(client, token, "panel", panel["id"])
    assert version["version_number"] == 1

    found = client.get("/api/v1/lab/search?q=potassium", headers=auth(ltokens["doctor"]))
    items = found.get_json()["data"]["items"]
    assert {item["code"] for item in items} == {"K-TEST", "K-PANEL"}
    assert all("ranges" not in item and "parameters" not in item for item in items)


def test_seed_is_idempotent_and_never_overwrites_lab_edits(client, ltokens, seeded):
    from app.lab.models import LabTest
    from app.lab.seed import seed_lab_catalog

    token = ltokens["lab_manager"]
    hiv = LabTest.query.filter_by(code="HIV").one()
    assert hiv.is_sensitive and hiv.workflow_status == "draft" and hiv.loinc_status == "pending"
    esr = LabTest.query.filter_by(code="ESR").one()
    _call(client, token, "patch", f"/api/v1/lab/tests/{esr.id}", {"name": "ESR (our method)"})
    fbs = LabTest.query.filter_by(code="FBS").one()
    _approve(client, token, "test", fbs.id)

    report = seed_lab_catalog()
    assert "ESR: edited or approved by the lab" in report["skipped"]
    assert "FBS: edited or approved by the lab" in report["skipped"]
    assert "HIV" in report["refreshed"] and report["created"] == []
    db.session.expire_all()
    assert LabTest.query.filter_by(code="ESR").one().name == "ESR (our method)"
    assert LabTest.query.filter_by(code="FBS").one().current_version_number == 1
    assert LabTest.query.count() == 28


def test_bulk_approve_by_department(client, ltokens, seeded):
    token = ltokens["lab_manager"]
    ref = _ref(client, token)
    serology = next(d for d in ref["departments"] if d["code"] == "SERO")
    response, result = _call(
        client,
        token,
        "post",
        "/api/v1/lab/approvals/bulk",
        {"department_id": serology["id"], "codes": ["HIV", "HBSAG"]},
    )
    assert response.status_code == 200, response.get_json()
    assert sorted(item["code"] for item in result["approved"]) == ["HBSAG", "HIV"]
    wrong, _ = _call(
        client,
        token,
        "post",
        "/api/v1/lab/approvals/bulk",
        {"department_id": serology["id"], "codes": ["FHG"]},
    )
    assert wrong.status_code == 422


def test_seeded_formulas_are_valid_and_inr_needs_calibration(client, ltokens, seeded):
    from app.lab.models import LabTest

    token = ltokens["lab_manager"]
    uec = LabTest.query.filter_by(code="UEC").one()
    _, result = _call(
        client,
        token,
        "post",
        f"/api/v1/lab/tests/{uec.id}/preview",
        {
            "age_years": 50,
            "sex": "male",
            "values": {"creat": 88.4, "urea": 5, "na": 140, "k": 4.2, "cl": 101},
        },
    )
    egfr = next(row for row in result["parameters"] if row["code"] == "egfr")
    assert egfr["value"] == 92 and egfr["flag"] == "normal"  # draft range, preview of the draft
    inr_test = LabTest.query.filter_by(code="PT-INR").one()
    _, inr = _call(
        client,
        token,
        "post",
        f"/api/v1/lab/tests/{inr_test.id}/preview",
        {"age_years": 50, "sex": "male", "values": {"pt": 24}},
    )
    row = next(r for r in inr["parameters"] if r["code"] == "inr")
    assert row["calculation"] == {
        "status": "not_calculable",
        "reason": "Not configured: mean_normal_pt, isi",
    }
    response, _ = _call(
        client,
        token,
        "post",
        "/api/v1/lab/coag-calibrations",
        {"analyzer": "Coag-1", "reagent_lot": "LOT-7", "isi": 1.0, "mean_normal_pt": 12.0},
    )
    assert response.status_code == 201
    _, inr = _call(
        client,
        token,
        "post",
        f"/api/v1/lab/tests/{inr_test.id}/preview",
        {"age_years": 50, "sex": "male", "values": {"pt": 24}},
    )
    assert next(r for r in inr["parameters"] if r["code"] == "inr")["value"] == 2.0


# --- LOINC ------------------------------------------------------------------------------

LOINC_FIXTURE = [
    # Synthetic rows only (NOT real LOINC content): numbers prefixed 99999.
    [
        "99999-1",
        "Potassium",
        "SCnc",
        "Pt",
        "Ser/Plas",
        "Qn",
        "",
        "CHEM",
        "ACTIVE",
        "Potassium [Moles/volume] in Serum or Plasma",
        "K SerPl-sCnc",
        "",
        "2.80",
    ],
    [
        "99999-2",
        "Sodium",
        "SCnc",
        "Pt",
        "Ser/Plas",
        "Qn",
        "",
        "CHEM",
        "ACTIVE",
        "Sodium [Moles/volume] in Serum or Plasma",
        "Na SerPl-sCnc",
        "",
        "2.80",
    ],
    [
        "99999-3",
        "Sodium",
        "SCnc",
        "Pt",
        "Ser/Plas",
        "Qn",
        "",
        "CHEM",
        "ACTIVE",
        "Sodium duplicate synthetic",
        "Na dup",
        "",
        "2.80",
    ],
    [
        "99999-4",
        "Chloride",
        "SCnc",
        "Pt",
        "Ser/Plas",
        "Qn",
        "",
        "CHEM",
        "ACTIVE",
        "Chloride third-party",
        "Cl",
        "Copyright (c) Someone",
        "2.80",
    ],
]
HEADER = [
    "LOINC_NUM",
    "COMPONENT",
    "PROPERTY",
    "TIME_ASPCT",
    "SYSTEM",
    "SCALE_TYP",
    "METHOD_TYP",
    "CLASS",
    "STATUS",
    "LONG_COMMON_NAME",
    "SHORTNAME",
    "EXTERNAL_COPYRIGHT_NOTICE",
    "VersionLastChanged",
]


def test_loinc_import_and_mapping_with_a_synthetic_table(client, ltokens, seeded, tmp_path):
    from app.lab.loinc import import_loinc, map_loinc
    from app.lab.models import LabParameter, LabTest

    token = ltokens["lab_manager"]
    assert map_loinc()["note"].startswith("No LOINC table")
    path = tmp_path / "Loinc.csv"
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        writer.writerows(LOINC_FIXTURE)
    info = import_loinc(path)
    assert info["rows"] == 4 and info["excluded_copyright_rows"] == 1 and info["version"] == "2.80"
    assert import_loinc(path)["table_count"] == 4  # idempotent

    report = map_loinc()
    uec = LabTest.query.filter_by(code="UEC").one()
    params = {p.code: p for p in LabParameter.query.filter_by(test_id=uec.id)}
    assert params["k"].loinc_status == "mapped" and params["k"].loinc_code == "99999-1"
    assert params["na"].loinc_status == "ambiguous"
    assert params["cl"].loinc_status == "pending"  # only a copyright row matches
    assert {
        c["loinc"]
        for c in next(a for a in report["ambiguous"] if a["item"] == "UEC.na")["candidates"]
    } == {"99999-2", "99999-3"}

    found = client.get("/api/v1/lab/loinc/search?q=Chloride", headers=auth(token))
    assert found.get_json()["data"]["items"] == []  # copyright rows never offered
    response, data = _call(
        client,
        token,
        "put",
        f"/api/v1/lab/parameters/{params['na'].id}/loinc",
        {"loinc_num": "99999-2"},
    )
    assert response.status_code == 200 and data == {
        "loinc_code": "99999-2",
        "loinc_status": "manual",
    }
    _, status = _call(client, token, "get", "/api/v1/lab/loinc/status")
    assert status["imported"] and "Regenstrief" in status["notice"]


def test_app_works_without_loinc(client, ltokens, seeded):
    _, status = _call(client, ltokens["lab_manager"], "get", "/api/v1/lab/loinc/status")
    assert status["imported"] is False and status["item_counts"]["pending"] > 0
    response, _ = _call(
        client, ltokens["lab_manager"], "get", "/api/v1/lab/catalog?loinc_status=pending"
    )
    assert response.status_code == 200


def test_seed_file_has_no_loinc_numbers():
    from app.lab.seed import SEED_FILE

    raw = SEED_FILE.read_text(encoding="utf-8")
    data = json.loads(raw)
    for test in data["tests"]:
        assert "loinc_code" not in test
        for parameter in test["parameters"]:
            assert "loinc_code" not in parameter
