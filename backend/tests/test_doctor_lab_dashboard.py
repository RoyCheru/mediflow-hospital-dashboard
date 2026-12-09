"""Doctor dashboard: lab invoices stay off the encounter bill.

LAB-6 and BIL-17: a lab test or panel is billed on its lab order's own invoice,
so the encounter bill's add-service endpoint refuses it and the service picker
(``GET /services?exclude_lab=true``) leaves it out.
"""

import uuid

import pytest

from app.extensions import db
from tests import test_lab_results
from tests.helpers import priced_service
from tests.test_lab_results import _call, _in_processing, _post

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
