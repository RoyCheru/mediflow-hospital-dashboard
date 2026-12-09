"""Doctor dashboard: lab invoices stay off the encounter bill, and the "Lab results"
widget's feed shows released results only, to the ordering doctor only.

LAB-6 and BIL-17: a lab test or panel is billed on its lab order's own invoice,
so the encounter bill's add-service endpoint refuses it and the service picker
(``GET /services?exclude_lab=true``) leaves it out. LAB-12 and LAB-13: the feed
behind ``GET /lab/results/recent`` holds released results only, with a flag
summary and the unacknowledged-critical marker.
"""

import uuid

import pytest

from app.common.enums import Role
from app.extensions import db
from app.lab.result_models import LabCriticalAlert
from app.scheduling.models import DoctorProfile
from tests import test_lab_results
from tests.conftest import login, make_user
from tests.helpers import priced_service
from tests.test_lab_results import _call, _complete, _in_processing, _post, _release

# The lab fixture (users, reference data, approved tests, a visit) of the results tests.
lab = test_lab_results.lab


def _bill(client, lab):
    url = f"/visits/{lab['visit']['id']}/invoice"
    response, data = _call(client, lab["tokens"]["doctor"], "get", url)
    assert response.status_code == 200, data
    return data


def _service_of_test(lab, key="chem"):
    from app.lab.models import LabTest

    test = db.session.get(LabTest, uuid.UUID(lab["tests"][key]["id"]))
    return str(test.service_id)


@pytest.fixture()
def panel(client, lab, ids):
    """A panel of the chemistry test, linked by the admin to its own priced service."""
    t = lab["tokens"]
    ref = _call(client, t["lab_manager"], "get", "/lab/reference-data")[1]
    dept = next(d for d in ref["departments"] if d["code"] == "BIOCHEM")
    created = _post(
        client,
        t["lab_manager"],
        "/lab/panels",
        {
            "code": "CHEM-PANEL",
            "name": "Chemistry panel",
            "department_id": dept["id"],
            "test_ids": [lab["tests"]["chem"]["id"]],
        },
        status=201,
    )
    service = priced_service(ids, "SVC-CHEM-PANEL", "Lab chemistry panel", 90000)
    db.session.commit()
    response, data = _call(
        client,
        t["admin"],
        "put",
        f"/lab/panels/{created['id']}/billing",
        {"service_id": str(service.id)},
    )
    assert response.status_code == 200, data
    return str(service.id)


def _other_doctor(client, ids):
    other = make_user("doc5@test.local", "0700000051", "Doctor12345!", Role.DOCTOR, "O", "D")
    db.session.add(
        DoctorProfile(
            user_id=other.id,
            department_id=ids["department_id"],
            specialty="GP",
            license_number="LIC-5",
            consultation_fee_minor=1000,
        )
    )
    db.session.commit()
    return login(client, "doc5@test.local", "Doctor12345!")


# --- 1. lab tests are not encounter-bill services -------------------------------------------


def test_encounter_bill_refuses_lab_tests_and_panels(client, lab, ids, panel):
    t = lab["tokens"]
    bill = _bill(client, lab)
    url = f"/invoices/{bill['id']}/lines"
    for service_id in (_service_of_test(lab), panel):
        response, _ = _call(client, t["doctor"], "post", url, {"service_id": service_id})
        assert response.status_code == 409
        error = response.get_json()["error"]
        assert error["message"] == "Order lab tests from the Lab orders section"
        assert error["details"]["code"] == "LAB_SERVICE_NOT_ON_ENCOUNTER"
    assert _bill(client, lab)["total_minor"] == bill["total_minor"]

    # Other services are still billed on the encounter.
    xray = priced_service(ids, "SVC-XRAY", "Chest X-ray", 35000)
    db.session.commit()
    added = _post(client, t["doctor"], url, {"service_id": str(xray.id)}, status=201)
    assert added["total_minor"] == bill["total_minor"] + 35000

    # The bill's picker leaves lab services out; the full list (admin) keeps them.
    def ids_listed(query=""):
        return {s["id"] for s in _call(client, t["doctor"], "get", f"/services{query}")[1]["items"]}

    lab_ids = {_service_of_test(lab), _service_of_test(lab, "hiv"), panel}
    assert lab_ids <= ids_listed()
    picker = ids_listed("?exclude_lab=true")
    assert not lab_ids & picker and str(xray.id) in picker


def test_lab_invoices_stay_out_of_the_encounter_total(client, lab):
    t = lab["tokens"]
    before = _bill(client, lab)
    order, _ = _in_processing(client, lab)
    after = _bill(client, lab)
    assert after["id"] == before["id"]
    assert after["total_minor"] == before["total_minor"]
    assert {line["description"] for line in after["lines"]} == {
        line["description"] for line in before["lines"]
    }
    listed = _call(client, t["doctor"], "get", f"/lab/orders?visit_id={lab['visit']['id']}")[1]
    invoices = [o["invoice"] for o in listed["items"] if o["invoice"]]
    assert [i["id"] for i in invoices] == [order["invoice"]["id"]]
    assert invoices[0]["id"] != before["id"] and invoices[0]["total_minor"] == 60000


# --- 2. the "Lab results" widget feed ----------------------------------------------------


def _feed(client, token):
    response, data = _call(client, token, "get", "/lab/results/recent")
    assert response.status_code == 200, data
    return data["items"]


def test_feed_shows_released_results_to_the_ordering_doctor_only(client, lab, ids):
    t = lab["tokens"]
    order, item = _in_processing(client, lab)
    _complete(client, t["technician"], item, k=4.2)
    assert _feed(client, t["doctor"]) == []  # entered, not submitted
    _post(client, t["technician"], f"/lab/items/{item}/submit")
    assert _feed(client, t["doctor"]) == []  # awaiting verification
    _post(client, t["senior"], f"/lab/items/{item}/verify")

    [row] = _feed(client, t["doctor"])
    assert row["order_id"] == order["id"] and row["visit_id"] == lab["visit"]["id"]
    assert row["tests"] == ["Chemistry CHEM1"]
    assert row["patient_name"] and row["released_at"]
    assert row["flags"].get("critical") is None and row["unacknowledged_critical"] is False
    assert sum(row["flags"].values()) >= 1

    # Another doctor sees nothing; other roles cannot read the feed.
    assert _feed(client, _other_doctor(client, ids)) == []
    for role in ("technician", "senior", "lab_manager", "admin", "cashier", "reception", "patient"):
        assert _call(client, t[role], "get", "/lab/results/recent")[0].status_code == 403, role


def test_feed_orders_newest_first_and_marks_unacknowledged_criticals(client, lab):
    t = lab["tokens"]
    first, item1 = _in_processing(client, lab)
    _release(client, lab, item1)
    second, item2 = _in_processing(client, lab, "hiv")
    _complete(client, t["technician"], item2, k=2.1)
    _post(client, t["technician"], f"/lab/items/{item2}/submit")
    record = {
        "notified_name": "Dr Dan",
        "notified_role": "Ordering doctor",
        "method": "phone",
        "read_back_confirmed": True,
    }
    _post(client, t["technician"], f"/lab/items/{item2}/communications", record, status=201)
    _post(client, t["senior"], f"/lab/items/{item2}/verify")

    rows = _feed(client, t["doctor"])
    assert [row["order_id"] for row in rows] == [second["id"], first["id"]]
    critical = rows[0]
    # The sensitive test is named for its ordering doctor, as on the consultation page.
    assert critical["tests"] == ["Chemistry HIVX"]
    assert critical["flags"]["critical"] == 1
    assert list(critical["flags"])[0] == "critical"
    assert critical["unacknowledged_critical"] is True

    alert = LabCriticalAlert.query.one()
    _post(client, t["doctor"], f"/lab/critical-alerts/{alert.id}/acknowledge")
    assert _feed(client, t["doctor"])[0]["unacknowledged_critical"] is False
