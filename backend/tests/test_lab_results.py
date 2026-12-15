"""Lab phase 3: result entry, safeguards, verification, release, critical values.

Covers range selection by age and sex (boundaries included), flags and critical
thresholds, calculated fields, alternative units, plausibility, delta and
differential safeguards, completeness, separation of duties and the
self-verified marker, visibility of unreleased results, critical-value
communication, acknowledgment and escalation, the release snapshot after a
catalog edit, sensitive tests in external messages, attachments, and the
authorization matrix.
"""

import io
import re
import uuid
from datetime import date, timedelta

import pytest

from app.audit.models import AuditLog
from app.common.base import utcnow
from app.common.enums import Role
from app.common.time import hospital_today
from app.extensions import db
from app.lab.order_models import LabOrderItem
from app.lab.result_models import LabCriticalAlert, LabResult
from app.notifications.models import ChannelConfig, Notification, NotificationDelivery
from tests.conftest import login, make_user
from tests.helpers import create_visit_flow, priced_service
from tests.test_lab_orders import LAB_USERS, PASSWORD, _call, _ok, _pay

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _post(client, token, url, body=None, status=200):
    return _ok(*_call(client, token, "post", url, body), status=status)


def _catalog_test(client, manager, ids, code, specimen="SERUM", sensitive=False, price=60000):
    """An approved chemistry test with every phase 3 feature in its catalog version."""
    ref = _call(client, manager, "get", "/lab/reference-data")[1]
    dept = next(d for d in ref["departments"] if d["code"] == "BIOCHEM")
    spec = next(s for s in ref["specimen_types"] if s["code"] == specimen)
    test = _post(
        client,
        manager,
        "/lab/tests",
        {
            "code": code,
            "name": f"Chemistry {code}",
            "department_id": dept["id"],
            "specimen_type_id": spec["id"],
            "is_sensitive": sensitive,
        },
        status=201,
    )
    tid = test["id"]

    def param(body):
        return _post(client, manager, f"/lab/tests/{tid}/parameters", body, status=201)

    k = param(
        {
            "code": "k",
            "name": "Potassium",
            "unit": "mmol/L",
            "decimals": 1,
            "plausibility_low": 1,
            "plausibility_high": 12,
            "delta_mode": "absolute",
            "delta_value": 1.0,
            "delta_window_hours": 720,
        }
    )
    creat = param(
        {
            "code": "creat",
            "name": "Creatinine",
            "unit": "umol/L",
            "decimals": 0,
            "alternate_units": [{"unit": "mg/dL", "factor": 88.4, "offset": 0}],
        }
    )
    calc = param({"code": "egfr", "name": "eGFR", "unit": "mL/min", "result_type": "calculated"})
    param(
        {
            "code": "strip",
            "name": "Strip",
            "result_type": "coded",
            "value_set": [
                {"value": "Negative", "normal": True},
                {"value": "Positive", "normal": False},
            ],
        }
    )

    def range_(pid, body):
        _post(client, manager, f"/lab/parameters/{pid}/ranges", body, status=201)

    # Potassium: children and adults (female), adults (male).
    range_(
        k["id"],
        {
            "sex": "female",
            "age_unit": "years",
            "age_low_value": 0,
            "age_high_value": 18,
            "low": 3.4,
            "high": 4.7,
            "critical_low": 2.5,
            "critical_high": 6.5,
        },
    )
    range_(
        k["id"],
        {
            "sex": "female",
            "age_unit": "years",
            "age_low_value": 18,
            "age_high_value": None,
            "low": 3.5,
            "high": 5.1,
            "critical_low": 2.5,
            "critical_high": 6.5,
        },
    )
    range_(
        k["id"],
        {
            "sex": "male",
            "age_unit": "years",
            "age_low_value": 18,
            "age_high_value": None,
            "low": 3.6,
            "high": 5.2,
            "critical_low": 2.8,
            "critical_high": 6.2,
        },
    )
    range_(creat["id"], {"sex": "any", "age_low_value": 0, "low": 45, "high": 90})
    range_(calc["id"], {"sex": "any", "age_low_value": 0, "low": 60, "high": None})
    formula = _ok(
        *_call(
            client,
            manager,
            "put",
            f"/lab/parameters/{calc['id']}/formula",
            {"expression": "creat * 2", "output_decimals": 0, "method": "demo"},
        )
    )
    _post(
        client,
        manager,
        f"/lab/formulas/{formula['id']}/test-cases",
        {"inputs": {"creat": 50}, "expected": 100},
        status=201,
    )
    for condition, text in (
        ("flag_k == 'high'", "Potassium above range."),
        ("k > 5 and creat > 100", "Consider renal causes."),
    ):
        _post(
            client,
            manager,
            "/lab/rules",
            {"test_id": tid, "condition": condition, "text": text, "severity": "info"},
            status=201,
        )
    _post(client, manager, f"/lab/tests/{tid}/submit")
    _post(client, manager, f"/lab/tests/{tid}/approve", status=201)
    _link_price(ids, tid, code, price)
    return test


def _diff_test(client, manager, ids):
    ref = _call(client, manager, "get", "/lab/reference-data")[1]
    dept = next(d for d in ref["departments"] if d["code"] == "BIOCHEM")
    spec = next(s for s in ref["specimen_types"] if s["code"] == "SERUM")
    test = _post(
        client,
        manager,
        "/lab/tests",
        {
            "code": "DIFF1",
            "name": "Differential",
            "department_id": dept["id"],
            "specimen_type_id": spec["id"],
        },
        status=201,
    )
    for code in ("n_pct", "l_pct", "m_pct"):
        _post(
            client,
            manager,
            f"/lab/tests/{test['id']}/parameters",
            {
                "code": code,
                "name": code,
                "unit": "%",
                "plausibility_low": 0,
                "plausibility_high": 100,
            },
            status=201,
        )
    _ok(
        *_call(
            client,
            manager,
            "patch",
            f"/lab/tests/{test['id']}",
            {"differential": {"codes": ["n_pct", "l_pct", "m_pct"], "total": 100, "tolerance": 2}},
        )
    )
    _post(client, manager, f"/lab/tests/{test['id']}/submit")
    _post(client, manager, f"/lab/tests/{test['id']}/approve", status=201)
    _link_price(ids, test["id"], "DIFF1", 40000)
    return test


def _link_price(ids, test_id, code, price):
    from app.lab.models import LabTest

    service = priced_service(ids, f"SVC-{code}", f"Lab {code}", price)
    db.session.get(LabTest, uuid.UUID(test_id)).service_id = service.id
    db.session.commit()


@pytest.fixture()
def lab(client, tokens, ids, app):
    from app.lab.seed import _reference, load_spec

    for email, phone, role in LAB_USERS.values():
        make_user(email, phone, PASSWORD, role, "Lab", role.value.title())
    make_user(
        "senior2@test.local",
        "0700000014",
        PASSWORD,
        Role.SENIOR_LAB_TECHNOLOGIST,
        "Second",
        "Senior",
    )
    _reference(load_spec())
    db.session.commit()
    toks = {
        **tokens,
        **{key: login(client, value[0], PASSWORD) for key, value in LAB_USERS.items()},
        "senior2": login(client, "senior2@test.local", PASSWORD),
    }
    manager = toks["lab_manager"]
    tests = {
        "chem": _catalog_test(client, manager, ids, "CHEM1"),
        "hiv": _catalog_test(client, manager, ids, "HIVX", sensitive=True),
        "diff": _diff_test(client, manager, ids),
    }
    _, visit = create_visit_flow(client, tokens, ids)
    return {"tokens": toks, "tests": tests, "visit": visit, "ids": ids}


def _in_processing(client, lab, key="chem", pregnancy=None):
    """Order, pay, collect, receive and process: returns (order, item_id)."""
    t = lab["tokens"]
    order = _post(
        client,
        t["doctor"],
        "/lab/orders",
        {
            "visit_id": lab["visit"]["id"],
            "priority": "routine",
            "items": [{"kind": "test", "id": lab["tests"][key]["id"]}],
            **({"pregnancy_status": pregnancy} if pregnancy else {}),
        },
        status=201,
    )
    order = _post(client, t["doctor"], f"/lab/orders/{order['id']}/sign")
    _pay(client, lab, order["invoice"]["id"], order["invoice"]["total_minor"])
    specimen = order["specimens"][0]["id"]
    for step in ("collect", "receive", "process"):
        _post(client, t["technician"], f"/lab/specimens/{specimen}/{step}")
    return order, order["items"][0]["id"]


def _save(client, token, item_id, results, status=200, **extra):
    return _ok(
        *_call(
            client, token, "put", f"/lab/items/{item_id}/results", {"results": results, **extra}
        ),
        status=status,
    )


def _rows(sheet):
    return {row["code"]: row for row in sheet["rows"]}


def _complete(client, token, item_id, k=4.2, creat=70):
    return _save(
        client,
        token,
        item_id,
        [
            {"code": "k", "value": k},
            {"code": "creat", "value": creat},
            {"code": "strip", "value": "Negative"},
        ],
    )


def _release(client, lab, item_id, k=4.2):
    t = lab["tokens"]
    _complete(client, t["technician"], item_id, k=k)
    _post(client, t["technician"], f"/lab/items/{item_id}/submit")
    return _post(client, t["senior"], f"/lab/items/{item_id}/verify")


def _set_dob(lab, value):
    from app.patients.models import PatientProfile

    patient = db.session.get(PatientProfile, uuid.UUID(lab["visit"]["patient_id"]))
    patient.date_of_birth = value
    db.session.commit()
    return patient


# --- ranges and flags ------------------------------------------------------------------------


def test_range_selection_by_age_and_sex_with_boundaries(client, lab):
    from app.common.enums import Sex

    t = lab["tokens"]
    today = hospital_today()
    # Exactly 18 today: the adult band starts at its lower bound (inclusive).
    _set_dob(lab, today.replace(year=today.year - 18))
    _, item = _in_processing(client, lab)
    sheet = _complete(client, t["technician"], item)
    assert _rows(sheet)["k"]["range"]["low"] == 3.5
    assert sheet["patient"]["sex"] == "female"

    # One day short of 18: still the paediatric band (upper bound exclusive).
    _set_dob(lab, today.replace(year=today.year - 18) + timedelta(days=1))
    sheet = _complete(client, t["technician"], item, k=4.3)
    assert _rows(sheet)["k"]["range"]["low"] == 3.4

    # Male adult: the male range.
    patient = _set_dob(lab, date(1980, 5, 5))
    patient.sex = Sex.MALE
    db.session.commit()
    sheet = _complete(client, t["technician"], item, k=4.4)
    assert _rows(sheet)["k"]["range"]["low"] == 3.6
    assert _rows(sheet)["k"]["range"]["critical_low"] == 2.8


@pytest.mark.parametrize(
    ("value", "flag"),
    [
        (2.5, "critical_low"),  # <= critical low
        (2.6, "low"),
        (3.4, "low"),
        (3.5, "normal"),  # the limits themselves are normal
        (5.1, "normal"),
        (5.2, "high"),
        (6.4, "high"),
        (6.5, "critical_high"),  # >= critical high
    ],
)
def test_flags_including_critical_thresholds(client, lab, value, flag):
    _set_dob(lab, date(1990, 1, 1))
    _, item = _in_processing(client, lab)
    sheet = _save(client, lab["tokens"]["technician"], item, [{"code": "k", "value": value}])
    assert _rows(sheet)["k"]["flag"] == flag
    assert sheet["flags"]["critical"] is flag.startswith("critical")


def test_coded_values_and_interpretation_prefill(client, lab):
    t = lab["tokens"]
    _, item = _in_processing(client, lab)
    sheet = _save(client, t["technician"], item, [{"code": "strip", "value": "positive"}])
    assert _rows(sheet)["strip"]["value"] == "Positive"
    assert _rows(sheet)["strip"]["flag"] == "abnormal"
    response, _ = _call(
        client,
        t["technician"],
        "put",
        f"/lab/items/{item}/results",
        {"results": [{"code": "strip", "value": "Maybe"}]},
    )
    assert response.status_code == 422
    # A rule on one parameter prefills that result; a rule on two, the item.
    sheet = _save(
        client,
        t["technician"],
        item,
        [{"code": "k", "value": 5.6}, {"code": "creat", "value": 120}],
    )
    assert _rows(sheet)["k"]["interpretation_system"] == "Potassium above range."
    assert sheet["item"]["interpretation_system"] == "Consider renal causes."
    # The technician edits it; the audit keeps the system text beside the edit.
    _save(
        client,
        t["technician"],
        item,
        [{"code": "k", "interpretation_text": "Repeat on a fresh sample."}],
    )
    entry = (
        AuditLog.query.filter_by(action="lab.result_draft_saved")
        .order_by(AuditLog.created_at.desc())
        .first()
    )
    assert entry.after["interpretation_text"] == "Repeat on a fresh sample."
    assert entry.after["interpretation_system"] == "Potassium above range."


# --- calculated fields and units --------------------------------------------------------------


def test_formula_awaits_inputs_recomputes_and_is_read_only(client, lab):
    t = lab["tokens"]
    _, item = _in_processing(client, lab)
    sheet = _save(client, t["technician"], item, [{"code": "k", "value": 4.0}])
    egfr = _rows(sheet)["egfr"]
    assert egfr["value"] is None and egfr["calculation"]["status"] == "awaiting_inputs"
    assert egfr["calculation"]["missing"] == ["creat"]
    assert egfr["calculation"]["reason"] == "Awaiting inputs: creat"
    sheet = _save(client, t["technician"], item, [{"code": "creat", "value": 40}])
    egfr = _rows(sheet)["egfr"]
    assert egfr["value"] == 80 and egfr["calculation"]["formula_version"] == 1
    sheet = _save(client, t["technician"], item, [{"code": "creat", "value": 25}])
    assert _rows(sheet)["egfr"]["value"] == 50 and _rows(sheet)["egfr"]["flag"] == "low"
    # Clearing an input returns to "awaiting inputs" (never a guess).
    sheet = _save(client, t["technician"], item, [{"code": "creat", "value": None}])
    assert _rows(sheet)["egfr"]["value"] is None
    response, _ = _call(
        client,
        t["technician"],
        "put",
        f"/lab/items/{item}/results",
        {"results": [{"code": "egfr", "value": 99}]},
    )
    assert response.status_code == 422


CKD_EPI_2021 = (
    "142 * pow(min((creat / 88.4) / (0.7 if female else 0.9), 1), "
    "(-0.241 if female else -0.302)) * pow(max((creat / 88.4) / (0.7 if female else 0.9), 1), "
    "-1.2) * pow(0.9938, age) * (1.012 if female else 1)"
)


def _egfr_test(client, manager, ids):
    """Creatinine with a CKD-EPI 2021 eGFR (1 decimal), approved and priced."""
    ref = _call(client, manager, "get", "/lab/reference-data")[1]
    dept = next(d for d in ref["departments"] if d["code"] == "BIOCHEM")
    spec = next(s for s in ref["specimen_types"] if s["code"] == "SERUM")
    test = _post(
        client,
        manager,
        "/lab/tests",
        {
            "code": "EGFR21",
            "name": "Creatinine with eGFR",
            "department_id": dept["id"],
            "specimen_type_id": spec["id"],
        },
        status=201,
    )
    tid = test["id"]
    _post(
        client,
        manager,
        f"/lab/tests/{tid}/parameters",
        {"code": "creat", "name": "Creatinine", "unit": "µmol/L", "decimals": 0},
        status=201,
    )
    egfr = _post(
        client,
        manager,
        f"/lab/tests/{tid}/parameters",
        {
            "code": "egfr",
            "name": "eGFR",
            "unit": "mL/min/1.73m²",
            "result_type": "calculated",
            "decimals": 1,
        },
        status=201,
    )
    formula = _ok(
        *_call(
            client,
            manager,
            "put",
            f"/lab/parameters/{egfr['id']}/formula",
            {
                "expression": CKD_EPI_2021,
                "applicability": "age >= 18",
                "output_decimals": 1,
                "method": "CKD-EPI 2021",
            },
        )
    )
    _post(
        client,
        manager,
        f"/lab/formulas/{formula['id']}/test-cases",
        {"inputs": {"creat": 88.4, "age": 40, "sex": "male"}, "expected": 97.6, "tolerance": 0.05},
        status=201,
    )
    _post(client, manager, f"/lab/tests/{tid}/submit")
    _post(client, manager, f"/lab/tests/{tid}/approve", status=201)
    _link_price(ids, tid, "EGFR21", 50000)
    return test


def _set_patient(lab, sex, dob):
    from app.patients.models import PatientProfile

    patient = db.session.get(PatientProfile, uuid.UUID(lab["visit"]["patient_id"]))
    patient.sex = sex
    patient.date_of_birth = dob
    db.session.commit()


def _years_ago(years):
    """A birth date making the patient ``years`` old today (birthday yesterday)."""
    today = hospital_today() - timedelta(days=1)
    return today.replace(year=today.year - years)


@pytest.mark.parametrize(
    ("sex", "age", "expected"),
    [("FEMALE", 30, 77.7), ("MALE", 40, 97.6)],
)
def test_egfr_for_known_sex(client, lab, sex, age, expected):
    from app.common.enums import Sex

    lab["tests"]["egfr"] = _egfr_test(client, lab["tokens"]["lab_manager"], lab["ids"])
    _set_patient(lab, Sex[sex], _years_ago(age))
    _, item = _in_processing(client, lab, "egfr")
    sheet = _save(client, lab["tokens"]["technician"], item, [{"code": "creat", "value": 88.4}])
    egfr = _rows(sheet)["egfr"]
    assert egfr["value"] == expected and egfr["calculation"]["status"] == "ok"


def test_unknown_sex_awaits_input_and_blocks_submission(client, lab):
    """UAT B-6: unknown sex is never computed as male; the technician is told why."""
    from app.common.enums import Sex

    t = lab["tokens"]
    lab["tests"]["egfr"] = _egfr_test(client, t["lab_manager"], lab["ids"])
    _set_patient(lab, Sex.UNKNOWN, _years_ago(40))
    _, item = _in_processing(client, lab, "egfr")
    sheet = _save(client, t["technician"], item, [{"code": "creat", "value": 88.4}])
    egfr = _rows(sheet)["egfr"]
    assert egfr["value"] is None and egfr["display_value"] is None
    assert egfr["calculation"]["status"] == "awaiting_inputs"
    assert egfr["calculation"]["missing"] == ["patient sex"]
    assert egfr["calculation"]["reason"] == "Awaiting inputs: patient sex"
    # Stored the same way: no value, the reason kept on the row.
    stored = LabResult.query.filter_by(item_id=uuid.UUID(item), parameter_code="egfr").one()
    assert stored.value_numeric is None and stored.calculation["status"] == "awaiting_inputs"

    response, body = _call(client, t["technician"], "post", f"/lab/items/{item}/submit")
    assert response.status_code == 409
    error = response.get_json()["error"]
    assert error["details"]["code"] == "LAB_RESULTS_AWAITING_INPUTS"
    assert error["details"]["parameters"] == {"egfr": ["patient sex"]}
    assert "patient sex" in error["message"]

    # Resolved by marking it not performed (with a reason) ...
    _save(
        client,
        t["technician"],
        item,
        [{"code": "egfr", "not_performed_reason": "Patient sex not recorded"}],
    )
    sheet = _post(client, t["technician"], f"/lab/items/{item}/submit")
    assert sheet["item"]["status"] == "results_entered"


def test_correcting_the_patient_sex_resolves_awaiting_inputs(client, lab):
    from app.common.enums import Sex

    t = lab["tokens"]
    lab["tests"]["egfr"] = _egfr_test(client, t["lab_manager"], lab["ids"])
    _set_patient(lab, Sex.UNKNOWN, _years_ago(30))
    _, item = _in_processing(client, lab, "egfr")
    _save(client, t["technician"], item, [{"code": "creat", "value": 88.4}])
    # A not-performed calculated result can be calculated again.
    _save(client, t["technician"], item, [{"code": "egfr", "not_performed_reason": "Sex unknown"}])
    _set_patient(lab, Sex.FEMALE, _years_ago(30))
    sheet = _save(client, t["technician"], item, [{"code": "egfr", "value": None}])
    egfr = _rows(sheet)["egfr"]
    assert egfr["value"] == 77.7 and egfr["calculation"]["status"] == "ok"
    _post(client, t["technician"], f"/lab/items/{item}/submit")


def _worksheet(client, token, item_id):
    return _ok(*_call(client, token, "get", f"/lab/items/{item_id}/worksheet"))


def _recomputed(item_id):
    return AuditLog.query.filter_by(
        action="lab.results_recomputed", entity_id=uuid.UUID(item_id)
    ).all()


def test_opening_the_worksheet_picks_up_a_corrected_patient_record(client, lab):
    """UAT round 2: no save needed after the patient record is corrected."""
    from app.common.enums import Sex

    t = lab["tokens"]
    lab["tests"]["egfr"] = _egfr_test(client, t["lab_manager"], lab["ids"])
    _set_patient(lab, Sex.UNKNOWN, _years_ago(30))
    _, item = _in_processing(client, lab, "egfr")
    _save(client, t["technician"], item, [{"code": "creat", "value": 88.4}])
    assert _rows(_worksheet(client, t["technician"], item))["egfr"]["value"] is None

    _set_patient(lab, Sex.FEMALE, _years_ago(30))
    egfr = _rows(_worksheet(client, t["technician"], item))["egfr"]
    assert egfr["value"] == 77.7 and egfr["calculation"]["status"] == "ok"
    stored = LabResult.query.filter_by(item_id=uuid.UUID(item), parameter_code="egfr").one()
    assert stored.value_numeric == 77.7
    entries = _recomputed(item)
    assert len(entries) == 1 and "egfr" in entries[0].after["results"]
    # Opening it again changes nothing and logs nothing more.
    _worksheet(client, t["technician"], item)
    assert len(_recomputed(item)) == 1
    _post(client, t["technician"], f"/lab/items/{item}/submit")

    # A corrected date of birth is picked up the same way (age 30 -> 40).
    _set_patient(lab, Sex.MALE, _years_ago(30))
    _, second = _in_processing(client, lab, "egfr")
    _save(client, t["technician"], second, [{"code": "creat", "value": 88.4}])
    _set_patient(lab, Sex.MALE, _years_ago(40))
    assert _rows(_worksheet(client, t["technician"], second))["egfr"]["value"] == 97.6


def test_opening_the_worksheet_keeps_not_performed_and_submitted_results(client, lab):
    from app.common.enums import Sex

    t = lab["tokens"]
    lab["tests"]["egfr"] = _egfr_test(client, t["lab_manager"], lab["ids"])
    _set_patient(lab, Sex.UNKNOWN, _years_ago(30))
    _, item = _in_processing(client, lab, "egfr")
    _save(client, t["technician"], item, [{"code": "creat", "value": 88.4}])
    _save(client, t["technician"], item, [{"code": "egfr", "not_performed_reason": "Sex unknown"}])
    _set_patient(lab, Sex.FEMALE, _years_ago(30))
    egfr = _rows(_worksheet(client, t["technician"], item))["egfr"]
    assert egfr["not_performed_reason"] == "Sex unknown" and egfr["value"] is None

    # Submitted results are not recomputed when the worksheet opens.
    _post(client, t["technician"], f"/lab/items/{item}/submit")
    _set_patient(lab, Sex.MALE, _years_ago(40))
    sheet = _worksheet(client, t["senior"], item)
    assert _rows(sheet)["egfr"]["not_performed_reason"] == "Sex unknown"
    assert _recomputed(item) == []


# --- pregnancy status (UAT round 2) ----------------------------------------------------


def _pregnancy_test(client, manager, ids):
    """hCG-like test: a female "Pregnant" range and a non-pregnant female range."""
    ref = _call(client, manager, "get", "/lab/reference-data")[1]
    dept = next(d for d in ref["departments"] if d["code"] == "BIOCHEM")
    serum = next(x for x in ref["specimen_types"] if x["code"] == "SERUM")
    test = _post(
        client,
        manager,
        "/lab/tests",
        {
            "code": "PREG1",
            "name": "Pregnancy marker",
            "department_id": dept["id"],
            "specimen_type_id": serum["id"],
        },
        status=201,
    )
    tid = test["id"]
    p = _post(
        client,
        manager,
        f"/lab/tests/{tid}/parameters",
        {"code": "pm", "name": "Marker", "unit": "IU/L", "decimals": 0},
        status=201,
    )
    for body in (
        {
            "sex": "female",
            "condition": "pregnant",
            "age_low_value": 12,
            "age_high_value": 56,
            "low": 10,
            "high": 20,
        },
        {"sex": "female", "age_low_value": 12, "age_high_value": 150, "low": 1, "high": 5},
        {"sex": "male", "age_low_value": 12, "age_high_value": 150, "low": 1, "high": 5},
    ):
        _post(
            client,
            manager,
            f"/lab/parameters/{p['id']}/ranges",
            {"age_unit": "years", **body},
            status=201,
        )
    _post(client, manager, f"/lab/tests/{tid}/submit")
    _post(client, manager, f"/lab/tests/{tid}/approve", status=201)
    _link_price(ids, tid, "PREG1", 40000)
    return test


@pytest.fixture()
def preg(client, lab):
    lab["tests"]["preg"] = _pregnancy_test(client, lab["tokens"]["lab_manager"], lab["ids"])
    return lab


def _pm(client, lab, item, value=15):
    return _rows(
        _save(client, lab["tokens"]["technician"], item, [{"code": "pm", "value": value}])
    )["pm"]


@pytest.mark.parametrize(
    ("status", "flag", "range_text"),
    [("yes", "normal", "10 – 20"), ("no", "high", "1 – 5")],
)
def test_pregnancy_status_selects_the_range(client, preg, status, flag, range_text):
    from app.common.enums import Sex

    _set_patient(preg, Sex.FEMALE, _years_ago(30))
    order, item = _in_processing(client, preg, "preg", pregnancy=status)
    assert order["pregnancy"]["status"] == status
    assert order["items"][0]["pregnancy_status"] == status
    row = _pm(client, preg, item)
    assert row["flag"] == flag and row["range"]["text"] == range_text
    sheet = _worksheet(client, preg["tokens"]["technician"], item)
    assert sheet["patient"]["pregnancy_status"] == status
    _post(client, preg["tokens"]["technician"], f"/lab/items/{item}/submit")


def test_unknown_pregnancy_awaits_and_blocks_submission(client, preg):
    from app.common.enums import Sex

    t = preg["tokens"]
    _set_patient(preg, Sex.FEMALE, _years_ago(30))
    order, item = _in_processing(client, preg, "preg", pregnancy="unknown")
    row = _pm(client, preg, item)
    assert row["value"] == 15 and row["flag"] == "none" and row["range"] is None
    assert row["range_status"] == "awaiting_inputs"
    assert row["range_missing"] == ["pregnancy status"]
    response, _ = _call(client, t["technician"], "post", f"/lab/items/{item}/submit")
    assert response.status_code == 409
    error = response.get_json()["error"]
    assert error["details"]["code"] == "LAB_RESULTS_AWAITING_INPUTS"
    assert error["details"]["parameters"] == {"pm": ["pregnancy status"]}
    assert "pregnancy status" in error["message"]

    # Way out 1: the ordering doctor records the status (with a reason); the
    # worksheet picks it up when it opens.
    _post(
        client,
        t["doctor"],
        f"/lab/orders/{order['id']}/pregnancy-status",
        {"pregnancy_status": "no", "reason": "Patient confirms not pregnant"},
    )
    row = _rows(_worksheet(client, t["technician"], item))["pm"]
    assert row["range_status"] == "found" and row["flag"] == "high"
    _post(client, t["technician"], f"/lab/items/{item}/submit")

    # Way out 2: mark the parameter not performed with a reason.
    _, second = _in_processing(client, preg, "preg", pregnancy="unknown")
    _pm(client, preg, second)
    _save(
        client, t["technician"], second, [{"code": "pm", "not_performed_reason": "Status unknown"}]
    )
    _post(client, t["technician"], f"/lab/items/{second}/submit")


def test_signing_needs_a_deliberate_pregnancy_status_only_when_it_matters(client, preg):
    from app.common.enums import Sex

    t = preg["tokens"]
    _set_patient(preg, Sex.FEMALE, _years_ago(30))
    context = _ok(
        *_call(client, t["doctor"], "get", f"/lab/order-context?visit_id={preg['visit']['id']}")
    )
    assert context == {
        "pregnancy_applicable": True,
        "pregnancy_age_band": [12, 55],
        "pregnancy_suggested_status": None,
    }
    found = _ok(*_call(client, t["doctor"], "get", "/lab/search?q=PREG1"))["items"]
    assert [i["pregnancy_sensitive"] for i in found] == [True]
    chem = _ok(*_call(client, t["doctor"], "get", "/lab/search?q=CHEM1"))["items"]
    assert [i["pregnancy_sensitive"] for i in chem] == [False]

    draft = _post(
        client,
        t["doctor"],
        "/lab/orders",
        {
            "visit_id": preg["visit"]["id"],
            "items": [{"kind": "test", "id": preg["tests"]["preg"]["id"]}],
        },
        status=201,
    )
    assert draft["pregnancy"] == {"status": None, "applicable": True, "required": True}
    response, _ = _call(client, t["doctor"], "post", f"/lab/orders/{draft['id']}/sign")
    assert response.status_code == 409
    assert response.get_json()["error"]["details"]["code"] == "LAB_PREGNANCY_STATUS_REQUIRED"
    # "Unknown" is a valid deliberate choice.
    _ok(
        *_call(
            client,
            t["doctor"],
            "patch",
            f"/lab/orders/{draft['id']}",
            {"pregnancy_status": "unknown"},
        )
    )
    signed = _post(client, t["doctor"], f"/lab/orders/{draft['id']}/sign")
    assert signed["pregnancy"]["status"] == "unknown"

    # A test without pregnancy-specific ranges never asks, and is not affected.
    order, item = _in_processing(client, preg, "chem")
    assert order["pregnancy"]["status"] == "unknown"
    sheet = _complete(client, t["technician"], item)
    assert all(row["range_status"] != "awaiting_inputs" for row in sheet["rows"])
    _post(client, t["technician"], f"/lab/items/{item}/submit")


@pytest.mark.parametrize(("sex", "age"), [("MALE", 30), ("FEMALE", 60), ("FEMALE", 11)])
def test_pregnancy_not_applicable_outside_the_group(client, preg, sex, age):
    from app.common.enums import Sex

    t = preg["tokens"]
    _set_patient(preg, Sex[sex], _years_ago(age))
    context = _ok(
        *_call(client, t["doctor"], "get", f"/lab/order-context?visit_id={preg['visit']['id']}")
    )
    assert context["pregnancy_applicable"] is False
    response, _ = _call(
        client,
        t["doctor"],
        "post",
        "/lab/orders",
        {
            "visit_id": preg["visit"]["id"],
            "pregnancy_status": "yes",
            "items": [{"kind": "test", "id": preg["tests"]["preg"]["id"]}],
        },
    )
    assert response.status_code == 422
    order, item = _in_processing(client, preg, "preg")
    assert order["pregnancy"]["status"] == "not_applicable"
    row = _pm(client, preg, item, 3)
    if age >= 12:
        assert row["range_status"] == "found" and row["range"]["text"] == "1 – 5"
        assert row["flag"] == "normal"
    _post(client, t["technician"], f"/lab/items/{item}/submit")


def test_pregnancy_change_after_signing_is_reasoned_audited_and_snapshotted(client, preg):
    from app.common.enums import Sex

    t = preg["tokens"]
    _set_patient(preg, Sex.FEMALE, _years_ago(30))
    order, item = _in_processing(client, preg, "preg", pregnancy="yes")
    url = f"/lab/orders/{order['id']}/pregnancy-status"
    body = {"pregnancy_status": "no", "reason": "Test result negative"}
    # The technician sees it but cannot change it; another doctor cannot find it.
    assert _call(client, t["technician"], "post", url, body)[0].status_code == 403
    from app.scheduling.models import DoctorProfile

    other = make_user("doc4@test.local", "0700000041", "Doctor12345!", Role.DOCTOR, "O", "D")
    db.session.add(
        DoctorProfile(
            user_id=other.id,
            department_id=preg["ids"]["department_id"],
            specialty="GP",
            license_number="LIC-4",
            consultation_fee_minor=1000,
        )
    )
    db.session.commit()
    other_token = login(client, "doc4@test.local", "Doctor12345!")
    assert _call(client, other_token, "post", url, body)[0].status_code == 404
    response, _ = _call(client, t["doctor"], "post", url, {"pregnancy_status": "no"})
    assert response.status_code == 422  # a reason is required

    _pm(client, preg, item)
    _post(client, t["technician"], f"/lab/items/{item}/submit")
    response, _ = _call(client, t["doctor"], "post", url, body)
    assert response.status_code == 409  # awaiting verification: the lab returns it first
    assert response.get_json()["error"]["details"]["code"] == "LAB_PREGNANCY_LOCKED"

    released = _post(client, t["senior"], f"/lab/items/{item}/verify")
    snapshot = (
        LabResult.query.filter_by(item_id=uuid.UUID(item), parameter_code="pm").one().snapshot
    )
    assert snapshot["patient"]["pregnancy_status"] == "yes"
    assert snapshot["range"]["condition"] == "pregnant" and snapshot["flag"] == "normal"
    assert released

    # A change after release is recorded on the order; the released item keeps its status.
    changed = _post(client, t["doctor"], url, body)
    assert changed["pregnancy"]["status"] == "no"
    assert changed["items"][0]["pregnancy_status"] == "yes"
    entry = AuditLog.query.filter_by(action="lab.pregnancy_status_changed").one()
    assert entry.before == {"pregnancy_status": "yes"}
    assert entry.after["pregnancy_status"] == "no" and entry.after["reason"] == body["reason"]
    db.session.expire_all()
    again = LabResult.query.filter_by(item_id=uuid.UUID(item), parameter_code="pm").one().snapshot
    assert again == snapshot


def test_alternative_units_convert_only_through_approved_factors(client, lab):
    t = lab["tokens"]
    _, item = _in_processing(client, lab)
    sheet = _save(client, t["technician"], item, [{"code": "creat", "value": 1.0, "unit": "mg/dL"}])
    row = _rows(sheet)["creat"]
    assert row["value"] == pytest.approx(88.4)
    assert row["entered_value"] == 1.0 and row["entered_unit"] == "mg/dL"
    response, body = _call(
        client,
        t["technician"],
        "put",
        f"/lab/items/{item}/results",
        {"results": [{"code": "creat", "value": 1.0, "unit": "mg%"}]},
    )
    assert response.status_code == 422
    response, _ = _call(
        client,
        t["technician"],
        "put",
        f"/lab/items/{item}/results",
        {"results": [{"code": "k", "value": 4, "unit": "mEq/L"}]},
    )
    assert response.status_code == 422


# --- safeguards ---------------------------------------------------------------------------------


def test_plausibility_blocks_until_confirmed_with_a_reason(client, lab):
    t = lab["tokens"]
    _, item = _in_processing(client, lab)
    response = client.put(
        f"/api/v1/lab/items/{item}/results",
        json={"results": [{"code": "k", "value": 50}]},
        headers={"Authorization": f"Bearer {t['technician']}"},
    )
    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "LAB_IMPLAUSIBLE"
    assert LabResult.query.filter_by(parameter_code="k").count() == 0
    sheet = _save(
        client,
        t["technician"],
        item,
        [{"code": "k", "value": 50, "plausibility_reason": "Rechecked on analyzer"}],
    )
    row = _rows(sheet)["k"]
    assert row["plausibility_override_reason"] == "Rechecked on analyzer"
    assert sheet["flags"]["plausibility"] is True
    assert AuditLog.query.filter_by(action="lab.result_plausibility_override").count() == 1
    # The same confirmed value can be saved again without a new reason.
    _save(client, t["technician"], item, [{"code": "k", "value": 50}])


def test_delta_check_against_previous_released_result(client, lab):
    t = lab["tokens"]
    _, first = _in_processing(client, lab)
    _release(client, lab, first, k=4.0)
    _, second = _in_processing(client, lab)
    sheet = _complete(client, t["technician"], second, k=5.5)
    row = _rows(sheet)["k"]
    assert row["delta_failed"] is True
    assert row["delta_previous"]["value"] == 4.0 and row["delta_previous"]["released_at"]
    response, _ = _call(client, t["technician"], "post", f"/lab/items/{second}/submit")
    assert response.status_code == 409
    assert response.get_json()["error"]["details"]["code"] == "LAB_DELTA_UNACKNOWLEDGED"
    _save(client, t["technician"], second, [{"code": "k", "acknowledge_delta": True}])
    assert AuditLog.query.filter_by(action="lab.result_delta_acknowledged").count() == 1
    _post(client, t["technician"], f"/lab/items/{second}/submit")
    queue = _call(client, t["senior"], "get", "/lab/worklist/verification")[1]["items"]
    assert queue[0]["item_id"] == second and queue[0]["flags"]["delta"] is True
    # Within the limit: no flag.
    _, third = _in_processing(client, lab)
    sheet = _complete(client, t["technician"], third, k=4.5)
    assert _rows(sheet)["k"]["delta_failed"] is False


def test_differential_must_add_up(client, lab):
    t = lab["tokens"]
    _, item = _in_processing(client, lab, "diff")
    sheet = _save(
        client,
        t["technician"],
        item,
        [
            {"code": "n_pct", "value": 60},
            {"code": "l_pct", "value": 25},
            {"code": "m_pct", "value": 5},
        ],
    )
    assert sheet["differential"]["sum"] == 90 and sheet["differential"]["ok"] is False
    response, _ = _call(client, t["technician"], "post", f"/lab/items/{item}/submit")
    assert response.status_code == 409
    assert response.get_json()["error"]["details"]["code"] == "LAB_DIFFERENTIAL_TOTAL"
    sheet = _save(client, t["technician"], item, [{"code": "l_pct", "value": 33.5}])
    assert sheet["differential"]["ok"] is True  # 98.5 is within +/- 2
    _post(client, t["technician"], f"/lab/items/{item}/submit")


def test_completeness_before_submission_and_lock_after(client, lab):
    t = lab["tokens"]
    _, item = _in_processing(client, lab)
    _save(client, t["technician"], item, [{"code": "k", "value": 4.0}])
    response, _ = _call(client, t["technician"], "post", f"/lab/items/{item}/submit")
    details = response.get_json()["error"]["details"]
    assert response.status_code == 409 and details["code"] == "LAB_RESULTS_INCOMPLETE"
    assert sorted(details["missing"]) == ["creat", "strip"]
    response, _ = _call(
        client,
        t["technician"],
        "put",
        f"/lab/items/{item}/results",
        {"results": [{"code": "strip", "not_performed_reason": "x"}]},
    )
    assert response.status_code == 422  # a real reason is required
    _save(
        client,
        t["technician"],
        item,
        [
            {"code": "strip", "not_performed_reason": "Strip expired"},
            {"code": "creat", "value": 60},
        ],
    )
    sheet = _post(client, t["technician"], f"/lab/items/{item}/submit")
    assert sheet["item"]["status"] == "results_entered" and sheet["can_enter"] is False
    # Locked: no more edits, no attachment.
    response, _ = _call(
        client,
        t["technician"],
        "put",
        f"/lab/items/{item}/results",
        {"results": [{"code": "k", "value": 4.1}]},
    )
    assert response.status_code == 409
    # Return to technician reopens entry and flags the item when resubmitted.
    response, _ = _call(client, t["senior"], "post", f"/lab/items/{item}/return", {"reason": ""})
    assert response.status_code == 422
    _post(client, t["senior"], f"/lab/items/{item}/return", {"reason": "Check potassium"})
    note = Notification.query.filter_by(event_type="lab.results_returned").one()
    assert "Check potassium" in note.body
    _save(client, t["technician"], item, [{"code": "k", "value": 4.1}])
    _post(client, t["technician"], f"/lab/items/{item}/submit")
    row = _call(client, t["senior"], "get", "/lab/worklist/verification")[1]["items"][0]
    assert row["flags"]["resubmitted"] is True
    item_row = db.session.get(LabOrderItem, uuid.UUID(item))
    assert item_row.processing_at < item_row.returned_at  # the first step time is kept


# --- verification -------------------------------------------------------------------------------


def test_separation_of_duties_and_self_verification_setting(client, lab):
    t = lab["tokens"]
    _, item = _in_processing(client, lab)
    _complete(client, t["senior"], item)
    _post(client, t["senior"], f"/lab/items/{item}/submit")
    response, _ = _call(client, t["senior"], "post", f"/lab/items/{item}/verify")
    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "LAB_SELF_VERIFICATION"

    # The admin may change only this setting; the lab manager may change any.
    response, _ = _call(client, t["admin"], "patch", "/lab/settings", {"ldl_method": "friedewald"})
    assert response.status_code == 403
    for role in ("technician", "senior", "doctor"):
        response, _ = _call(
            client, t[role], "patch", "/lab/settings", {"require_separate_verifier": False}
        )
        assert response.status_code == 403, role
    _ok(*_call(client, t["admin"], "patch", "/lab/settings", {"require_separate_verifier": False}))
    sheet = _post(client, t["senior"], f"/lab/items/{item}/verify")
    assert sheet["item"]["self_verified"] is True and sheet["item"]["status"] == "verified"
    assert all(r.self_verified for r in LabResult.query.filter_by(item_id=uuid.UUID(item)))
    assert AuditLog.query.filter_by(action="lab.results_self_verified").count() == 1
    assert AuditLog.query.filter_by(action="lab.settings.update").count() == 1

    # Relaxed, but a different verifier is not marked self-verified.
    _, other = _in_processing(client, lab)
    _release(client, lab, other)
    assert db.session.get(LabOrderItem, uuid.UUID(other)).self_verified is False


def test_bulk_verify_only_unflagged_and_verify_per_order(client, lab):
    t = lab["tokens"]
    _, clean = _in_processing(client, lab)
    _complete(client, t["technician"], clean, k=4.0)
    _post(client, t["technician"], f"/lab/items/{clean}/submit")
    _, flagged = _in_processing(client, lab)
    _complete(client, t["technician"], flagged, k=5.6)  # high
    _post(client, t["technician"], f"/lab/items/{flagged}/submit")
    response, _ = _call(
        client, t["senior"], "post", "/lab/results/bulk-verify", {"item_ids": [clean, flagged]}
    )
    assert response.status_code == 409
    assert LabResult.query.filter_by(status="released").count() == 0  # all or nothing
    _post(client, t["senior"], "/lab/results/bulk-verify", {"item_ids": [clean]})
    order = db.session.get(LabOrderItem, uuid.UUID(flagged)).order
    data = _post(client, t["senior"], f"/lab/orders/{order.id}/verify")
    assert data["items"][0]["result_state"] == "released"


# --- visibility ---------------------------------------------------------------------------------


def test_unreleased_results_are_invisible_to_clinicians(client, lab):
    t = lab["tokens"]
    order, item = _in_processing(client, lab)
    _complete(client, t["technician"], item, k=4.9)
    response = client.post(
        f"/api/v1/lab/items/{item}/attachments",
        data={"file": (io.BytesIO(PNG), "slip.png", "image/png")},
        headers={"Authorization": f"Bearer {t['technician']}"},
        content_type="multipart/form-data",
    )
    assert response.status_code == 201, response.get_json()
    attachment = response.get_json()["data"]["id"]
    _post(client, t["technician"], f"/lab/items/{item}/submit")

    def doctor_sees():
        seen = _call(client, t["doctor"], "get", f"/lab/orders/{order['id']}")[1]
        listed = _call(client, t["doctor"], "get", f"/lab/orders?visit_id={lab['visit']['id']}")
        return seen, listed[1]

    seen, listed = doctor_sees()
    assert seen["items"][0]["result_state"] == "awaiting_verification"
    assert seen["items"][0]["results"] == []
    assert all(i["results"] == [] for o in listed["items"] for i in o["items"])
    # The value as a number, not digits inside a timestamp such as "10:12:14.943".
    value = re.compile(r"(?<![\d:.])4\.9(?!\d)")
    assert not value.search(str(seen)) and not value.search(str(listed))
    for role in ("doctor", "cashier", "reception", "patient"):
        response, _ = _call(client, t[role], "get", f"/lab/items/{item}/worksheet")
        assert response.status_code == 403, role
    response, _ = _call(client, t["doctor"], "get", f"/lab/attachments/{attachment}")
    assert response.status_code == 404
    for role in ("patient", "cashier", "reception"):
        response, _ = _call(client, t[role], "get", f"/lab/attachments/{attachment}")
        assert response.status_code == 403, role
    assert Notification.query.filter(Notification.body.contains("4.9")).count() == 0

    # Admin: an audit view, logged.
    _ok(*_call(client, t["admin"], "get", f"/lab/items/{item}/worksheet"))
    assert AuditLog.query.filter_by(action="lab.results_audit_view").count() == 1

    _post(client, t["senior"], f"/lab/items/{item}/verify")
    seen, _ = doctor_sees()
    results = {r["parameter"]["code"]: r for r in seen["items"][0]["results"]}
    assert results["k"]["display_value"] == "4.9" and results["k"]["range"]["low"] == 3.5
    response = client.get(
        f"/api/v1/lab/attachments/{attachment}", headers={"Authorization": f"Bearer {t['doctor']}"}
    )
    assert response.status_code == 200 and response.data == PNG
    released = Notification.query.filter_by(event_type="lab.results_released").one()
    assert "4.9" not in released.body and "Chemistry" not in released.body


def test_attachment_type_size_and_content_checks(client, lab):
    t = lab["tokens"]
    _, item = _in_processing(client, lab)

    def upload(data, name, mime):
        return client.post(
            f"/api/v1/lab/items/{item}/attachments",
            data={"file": (io.BytesIO(data), name, mime)},
            headers={"Authorization": f"Bearer {t['technician']}"},
            content_type="multipart/form-data",
        )

    assert upload(b"MZ" + b"\x00" * 10, "tool.exe", "application/octet-stream").status_code == 422
    assert upload(PNG, "slip.pdf", "application/pdf").status_code == 422  # content mismatch
    assert upload(PNG, "slip.png", "application/pdf").status_code == 422  # MIME mismatch
    assert upload(b"", "slip.png", "image/png").status_code == 422
    assert upload(b"%PDF-1.4 test", "slip.pdf", "application/pdf").status_code == 201
    for role in ("doctor", "lab_manager", "admin"):
        response = client.post(
            f"/api/v1/lab/items/{item}/attachments",
            data={"file": (io.BytesIO(PNG), "s.png", "image/png")},
            headers={"Authorization": f"Bearer {t[role]}"},
            content_type="multipart/form-data",
        )
        assert response.status_code == 403, role


# --- critical values ----------------------------------------------------------------------------


def _enable_external_channels():
    from app.notifications.service import set_setting

    set_setting("quiet_hours_start", "00:00")
    set_setting("quiet_hours_end", "00:00")
    for channel in ("WHATSAPP", "SMS", "EMAIL"):
        config = ChannelConfig.query.filter_by(channel=channel).first()
        if config is None:
            db.session.add(ChannelConfig(channel=channel, provider="console", enabled=True))
        else:
            config.enabled = True
            config.provider = "console"
    db.session.commit()


def test_critical_release_needs_communication_then_acknowledgment(client, lab, ids):
    t = lab["tokens"]
    _enable_external_channels()
    _, item = _in_processing(client, lab)
    _complete(client, t["technician"], item, k=2.1)
    _post(client, t["technician"], f"/lab/items/{item}/submit")
    response, _ = _call(client, t["senior"], "post", f"/lab/items/{item}/verify")
    assert response.status_code == 409
    assert response.get_json()["error"]["details"]["code"] == "LAB_CRITICAL_NOT_COMMUNICATED"
    record = {
        "notified_name": "Dr Dan",
        "notified_role": "Ordering doctor",
        "method": "phone",
        "read_back_confirmed": True,
    }
    for role in ("doctor", "lab_manager", "admin"):
        response, _ = _call(client, t[role], "post", f"/lab/items/{item}/communications", record)
        assert response.status_code == 403, role
    response, _ = _call(
        client,
        t["technician"],
        "post",
        f"/lab/items/{item}/communications",
        {**record, "method": "fax"},
    )
    assert response.status_code == 422
    _post(client, t["technician"], f"/lab/items/{item}/communications", record, status=201)
    assert AuditLog.query.filter_by(action="lab.critical_communication").count() == 1
    _post(client, t["senior"], f"/lab/items/{item}/verify")

    alert = LabCriticalAlert.query.one()
    summary = _call(client, t["technician"], "get", "/lab/worklist/summary")[1]
    assert summary["critical_alerts"] == 1
    mine = _call(client, t["doctor"], "get", "/lab/critical-alerts")[1]["items"]
    assert [a["id"] for a in mine] == [str(alert.id)]
    note = Notification.query.filter_by(event_type="lab.critical_result").one()
    assert "2.1" not in note.body and "Chemistry" not in note.body
    deliveries = NotificationDelivery.query.filter(
        NotificationDelivery.template_key == "lab_critical_result"
    ).all()
    assert deliveries and all(d.patient_id is None for d in deliveries)
    for delivery in NotificationDelivery.query.all():
        assert "2.1" not in str(delivery.payload) and "Chemistry" not in str(delivery.payload)

    # Another doctor cannot see or acknowledge it; the admin acknowledges only with a note.
    other_user = make_user("doc3@test.local", "0700000031", "Doctor12345!", Role.DOCTOR, "O", "D")
    from app.scheduling.models import DoctorProfile

    db.session.add(
        DoctorProfile(
            user_id=other_user.id,
            department_id=ids["department_id"],
            specialty="GP",
            license_number="LIC-3",
            consultation_fee_minor=1000,
        )
    )
    db.session.commit()
    other = login(client, "doc3@test.local", "Doctor12345!")
    assert _call(client, other, "get", "/lab/critical-alerts")[1]["items"] == []
    url = f"/lab/critical-alerts/{alert.id}/acknowledge"
    assert _call(client, other, "post", url)[0].status_code == 404
    for role in ("technician", "senior", "lab_manager"):
        assert _call(client, t[role], "post", url)[0].status_code == 403, role
    assert _call(client, t["admin"], "post", url)[0].status_code == 422
    data = _post(client, t["doctor"], url)
    assert data["acknowledged_by"] and data["acknowledged_on_behalf"] is False
    assert _call(client, t["doctor"], "get", "/lab/critical-alerts")[1]["items"] == []
    assert _call(client, t["doctor"], "post", url)[0].status_code == 409
    assert AuditLog.query.filter_by(action="lab.critical_acknowledged").count() == 1


def test_admin_acknowledges_on_behalf_logged(client, lab):
    t = lab["tokens"]
    _, item = _in_processing(client, lab)
    _complete(client, t["technician"], item, k=6.9)
    _post(client, t["technician"], f"/lab/items/{item}/submit")
    _post(
        client,
        t["technician"],
        f"/lab/items/{item}/communications",
        {
            "notified_name": "Nurse Amy",
            "notified_role": "Ward nurse",
            "method": "in_person",
            "read_back_confirmed": False,
        },
        status=201,
    )
    _post(client, t["senior"], f"/lab/items/{item}/verify")
    alert = LabCriticalAlert.query.one()
    data = _post(
        client,
        t["admin"],
        f"/lab/critical-alerts/{alert.id}/acknowledge",
        {"note": "Doctor in theatre; informed by phone"},
    )
    assert data["acknowledged_on_behalf"] is True
    assert AuditLog.query.filter_by(action="lab.critical_acknowledged_on_behalf").count() == 1


def test_escalation_timer_fires_once_and_is_logged(client, lab):
    from app.lab.results import run_critical_escalations

    t = lab["tokens"]
    _, item = _in_processing(client, lab)
    _complete(client, t["technician"], item, k=2.0)
    _post(client, t["technician"], f"/lab/items/{item}/submit")
    _post(
        client,
        t["technician"],
        f"/lab/items/{item}/communications",
        {
            "notified_name": "Dr Dan",
            "notified_role": "Doctor",
            "method": "phone",
            "read_back_confirmed": True,
        },
        status=201,
    )
    _post(client, t["senior"], f"/lab/items/{item}/verify")
    assert run_critical_escalations()["escalated"] == 0  # not yet due (default 30 minutes)
    later = utcnow() + timedelta(minutes=31)
    assert run_critical_escalations(later) == {"escalated": 1, "minutes": 30}
    assert run_critical_escalations(later)["escalated"] == 0  # fires once
    alert = LabCriticalAlert.query.one()
    assert alert.escalated_at is not None and alert.escalated_to
    assert AuditLog.query.filter_by(action="lab.critical_escalated").count() == 1
    admin_note = Notification.query.filter_by(event_type="lab.critical_escalated").one()
    assert "30 minutes" in admin_note.body and "2.0" not in admin_note.body
    # The timeout is a lab setting.
    _ok(
        *_call(
            client, t["lab_manager"], "patch", "/lab/settings", {"critical_escalation_minutes": 5}
        )
    )
    response, _ = _call(
        client, t["lab_manager"], "patch", "/lab/settings", {"critical_escalation_minutes": 0}
    )
    assert response.status_code == 422


# --- release snapshot (LAB-14) ------------------------------------------------------------------


def test_release_snapshot_survives_catalog_edits(client, lab):
    t = lab["tokens"]
    order, item = _in_processing(client, lab)
    _release(client, lab, item, k=5.0)
    before = _call(client, t["doctor"], "get", f"/lab/orders/{order['id']}")[1]
    stored = {r.parameter_code: dict(r.snapshot) for r in LabResult.query.all()}
    assert stored["k"]["range"]["high"] == 5.1 and stored["k"]["flag"] == "normal"
    assert stored["egfr"]["formula"]["formula_version"] == 1
    assert stored["k"]["catalog"]["version_number"] == 1
    assert stored["k"]["verified_by"]["name"] and stored["k"]["performed_by"]["name"]

    # The lab manager narrows the range, renames the parameter and approves v2.
    from app.lab.models import LabParameter, LabReferenceRange

    manager = t["lab_manager"]
    test_id = lab["tests"]["chem"]["id"]
    parameter = LabParameter.query.filter_by(test_id=uuid.UUID(test_id), code="k").one()
    adult = LabReferenceRange.query.filter_by(
        parameter_id=parameter.id, sex="female", age_low_value=18
    ).one()
    _ok(*_call(client, manager, "patch", f"/lab/ranges/{adult.id}", {"high": 4.8}))
    _ok(
        *_call(
            client,
            manager,
            "patch",
            f"/lab/parameters/{parameter.id}",
            {"name": "Serum potassium", "unit": "mEq/L"},
        )
    )
    _post(client, manager, f"/lab/tests/{test_id}/submit")
    _post(client, manager, f"/lab/tests/{test_id}/approve", status=201)

    db.session.expire_all()
    after = _call(client, t["doctor"], "get", f"/lab/orders/{order['id']}")[1]
    assert after["items"][0]["results"] == before["items"][0]["results"]
    for row in LabResult.query.all():
        assert row.snapshot == stored[row.parameter_code]
    # A released row refuses any change at the model level.
    row = LabResult.query.filter_by(parameter_code="k").one()
    row.value_numeric = 9.9
    with pytest.raises(ValueError):
        db.session.flush()
    db.session.rollback()


# --- sensitive tests ----------------------------------------------------------------------------


def test_sensitive_results_never_leave_the_app(client, lab):
    t = lab["tokens"]
    _enable_external_channels()
    order, item = _in_processing(client, lab, "hiv")
    _complete(client, t["technician"], item, k=2.2)  # critical too
    _post(client, t["technician"], f"/lab/items/{item}/submit")
    _post(
        client,
        t["technician"],
        f"/lab/items/{item}/communications",
        {
            "notified_name": "Dr Dan",
            "notified_role": "Doctor",
            "method": "phone",
            "read_back_confirmed": True,
        },
        status=201,
    )
    _post(client, t["senior"], f"/lab/items/{item}/verify")
    deliveries = NotificationDelivery.query.all()
    assert {d.channel.value for d in deliveries} >= {"WHATSAPP"}
    for delivery in deliveries:
        text = str(delivery.payload)
        assert "HIVX" not in text and "Chemistry" not in text and "2.2" not in text
        if delivery.template_key.startswith("lab_"):
            assert delivery.patient_id is None  # lab messages never go to the patient
    for note in Notification.query.all():
        assert "HIVX" not in note.body and "2.2" not in note.body
    # Ordering doctor and lab see it; the admin sees "Restricted test", no values.
    mine = _call(client, t["doctor"], "get", f"/lab/orders/{order['id']}")[1]
    assert mine["items"][0]["results"]
    theirs = _call(client, t["admin"], "get", f"/lab/orders/{order['id']}")[1]
    assert theirs["items"][0]["name"] == "Restricted test" and theirs["items"][0]["results"] == []
    assert _call(client, t["admin"], "get", f"/lab/items/{item}/worksheet")[0].status_code == 403
    completed = _call(client, t["admin"], "get", "/lab/worklist/completed")[1]["items"]
    assert completed[0]["test_name"] == "Restricted test"


def test_dispatch_uses_default_template_when_not_seeded(client, lab, app):
    """External lab messages still send on databases seeded before phase 3."""
    from app.notifications.models import NotificationTemplate
    from app.notifications.service import dispatch_delivery

    _enable_external_channels()
    NotificationTemplate.query.filter(NotificationTemplate.key.like("lab_%")).delete(
        synchronize_session=False
    )
    db.session.commit()
    _, item = _in_processing(client, lab)
    _release(client, lab, item)
    delivery = NotificationDelivery.query.filter_by(template_key="lab_results_released").one()
    dispatch_delivery(delivery.id)
    db.session.refresh(delivery)
    assert delivery.status.value == "SENT", delivery.last_error


# --- authorization and worklist -------------------------------------------------------------


def test_authorization_matrix(client, lab):
    t = lab["tokens"]
    _, item = _in_processing(client, lab)
    body = {"results": [{"code": "k", "value": 4.0}]}
    for role in ("doctor", "lab_manager", "admin", "cashier", "reception", "patient"):
        response, _ = _call(client, t[role], "put", f"/lab/items/{item}/results", body)
        assert response.status_code == 403, role
        response, _ = _call(client, t[role], "post", f"/lab/items/{item}/submit")
        assert response.status_code == 403, role
    for role in ("technician", "senior"):
        _save(client, t[role], item, [{"code": "k", "value": 4.0}])
    _complete(client, t["technician"], item)
    _post(client, t["technician"], f"/lab/items/{item}/submit")
    for role in ("doctor", "technician", "lab_manager", "admin", "cashier", "patient"):
        for action in ("verify", "return"):
            response, _ = _call(
                client,
                t[role],
                "post",
                f"/lab/items/{item}/{action}",
                {"reason": "Not allowed here"},
            )
            assert response.status_code == 403, (role, action)
        response, _ = _call(
            client, t[role], "post", "/lab/results/bulk-verify", {"item_ids": [item]}
        )
        assert response.status_code == 403, role
    for role in ("technician", "senior", "lab_manager", "admin"):
        assert _call(client, t[role], "get", f"/lab/items/{item}/worksheet")[0].status_code == 200
        for path in ("verification", "completed"):
            response, _ = _call(client, t[role], "get", f"/lab/worklist/{path}")
            assert response.status_code == 200, (role, path)
    for role in ("doctor", "cashier", "reception", "patient"):
        for path in ("verification", "completed"):
            response, _ = _call(client, t[role], "get", f"/lab/worklist/{path}")
            assert response.status_code == 403, (role, path)
    for role in ("cashier", "reception", "patient"):
        assert _call(client, t[role], "get", "/lab/critical-alerts")[0].status_code == 403
    # The second senior (did not perform) verifies.
    _post(client, t["senior2"], f"/lab/items/{item}/verify")


def test_worklist_tabs_and_kpis(client, lab):
    t = lab["tokens"]
    _, item = _in_processing(client, lab)
    rows = _call(client, t["technician"], "get", "/lab/worklist/processing")[1]["items"]
    assert rows[0]["items"][0]["id"] == item
    assert _call(client, t["technician"], "get", "/lab/worklist/summary")[1]["in_processing"] == 1
    _complete(client, t["technician"], item)
    _post(client, t["technician"], f"/lab/items/{item}/submit")
    summary = _call(client, t["technician"], "get", "/lab/worklist/summary")[1]
    assert summary["pending_verification"] == 1 and summary["in_processing"] == 0
    assert _call(client, t["technician"], "get", "/lab/worklist/processing")[1]["items"] == []
    queue = _call(client, t["senior"], "get", "/lab/worklist/verification")[1]["items"]
    assert queue[0]["technician"] and queue[0]["accession_id"].startswith("LAB-")
    _post(client, t["senior"], f"/lab/items/{item}/verify")
    done = _call(client, t["senior"], "get", "/lab/worklist/completed")[1]["items"]
    assert done[0]["item_id"] == item and done[0]["released_at"]
    summary = _call(client, t["technician"], "get", "/lab/worklist/summary")[1]
    assert summary["pending_verification"] == 0


def test_rejected_sample_discards_drafts_but_not_submitted_results(client, lab):
    t = lab["tokens"]
    order, item = _in_processing(client, lab)
    _save(client, t["technician"], item, [{"code": "k", "value": 4.0}])
    specimen = order["specimens"][0]["id"]
    _post(client, t["technician"], f"/lab/specimens/{specimen}/reject", {"code": "hemolyzed"})
    assert LabResult.query.count() == 0
    # Potassium and the calculated eGFR row (awaiting inputs): each discard audited.
    assert AuditLog.query.filter_by(action="lab.result_draft_discarded").count() == 2
    # Recollect and submit; now rejection is refused.
    order = _call(client, t["doctor"], "get", f"/lab/orders/{order['id']}")[1]
    fresh = next(s for s in order["specimens"] if s["status"] == "awaiting_collection")["id"]
    for step in ("collect", "receive", "process"):
        _post(client, t["technician"], f"/lab/specimens/{fresh}/{step}")
    _complete(client, t["technician"], item)
    _post(client, t["technician"], f"/lab/items/{item}/submit")
    response, _ = _call(
        client, t["technician"], "post", f"/lab/specimens/{fresh}/reject", {"code": "clotted"}
    )
    assert response.status_code == 409
