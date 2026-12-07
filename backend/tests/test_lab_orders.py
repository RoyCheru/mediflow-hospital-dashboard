"""Lab phase 2: orders, order invoice and clearance, specimens, worklist.

Covers the item and specimen state machines, the order's own invoice (finalized
at signing with frozen prices), every clearance path (paid, partial, credit,
SHA, STAT override), collection locking, accession IDs, rejection and
recollection, the sensitive-test flag, and the authorization matrix.
"""

import os
import threading
import uuid
from datetime import timedelta

import pytest

from app.audit.models import AuditLog
from app.billing.models import Invoice
from app.common.base import utcnow
from app.common.enums import InvoiceStatus, Role
from app.extensions import db
from app.lab.order_models import LabOrder, Specimen
from app.notifications.models import Notification
from tests.conftest import login, make_user
from tests.helpers import auth, create_visit_flow, priced_service

POSTGRES = "postgresql" in os.getenv("MEDIFLOW_TEST_DATABASE_URL", "")
PASSWORD = "LabUser12345!"
LAB_USERS = {
    "lab_manager": ("labmanager@test.local", "0700000011", Role.LAB_MANAGER),
    "senior": ("senior@test.local", "0700000012", Role.SENIOR_LAB_TECHNOLOGIST),
    "technician": ("tech@test.local", "0700000013", Role.LAB_TECHNICIAN),
}
API = "/api/v1"


def _call(client, token, method, url, body=None):
    response = getattr(client, method)(f"{API}{url}", json=body or {}, headers=auth(token))
    return response, (response.get_json() or {}).get("data")


def _ok(response, data, status=200):
    assert response.status_code == status, response.get_json()
    return data


def _approved_test(client, token, ids, code, specimen_code, price=None, sensitive=False):
    ref = _call(client, token, "get", "/lab/reference-data")[1]
    dept = next(d for d in ref["departments"] if d["code"] == "BIOCHEM")
    specimen = next(s for s in ref["specimen_types"] if s["code"] == specimen_code)
    test = _ok(
        *_call(
            client,
            token,
            "post",
            "/lab/tests",
            {
                "code": code,
                "name": f"Test {code}",
                "department_id": dept["id"],
                "specimen_type_id": specimen["id"],
                "is_sensitive": sensitive,
            },
        ),
        status=201,
    )
    _ok(
        *_call(
            client,
            token,
            "post",
            f"/lab/tests/{test['id']}/parameters",
            {"code": "res", "name": "Result", "result_type": "text"},
        ),
        status=201,
    )
    _ok(*_call(client, token, "post", f"/lab/tests/{test['id']}/submit"))
    _ok(*_call(client, token, "post", f"/lab/tests/{test['id']}/approve"), status=201)
    if price is not None:
        from app.lab.models import LabTest

        service = priced_service(ids, f"SVC-{code}", f"Lab {code}", price)
        row = db.session.get(LabTest, uuid.UUID(test["id"]))
        row.service_id = service.id
        db.session.commit()
    return test


@pytest.fixture()
def lab(client, tokens, ids, app):
    from app.lab.seed import _reference, load_spec

    for email, phone, role in LAB_USERS.values():
        make_user(email, phone, PASSWORD, role, "Lab", role.value.title())
    _reference(load_spec())
    db.session.commit()
    toks = {
        **tokens,
        **{key: login(client, value[0], PASSWORD) for key, value in LAB_USERS.items()},
    }
    manager = toks["lab_manager"]
    tests = {
        "k": _approved_test(client, manager, ids, "K1", "SERUM", price=80000),
        "na": _approved_test(client, manager, ids, "NA1", "SERUM", price=70000),
        "ua": _approved_test(client, manager, ids, "UA1", "URINE", price=50000),
        "hiv": _approved_test(client, manager, ids, "HIV1", "SERUM", price=90000, sensitive=True),
        "unpriced": _approved_test(client, manager, ids, "NOPRICE", "SERUM"),
    }
    ref = _call(client, manager, "get", "/lab/reference-data")[1]
    dept = next(d for d in ref["departments"] if d["code"] == "BIOCHEM")
    panel = _ok(
        *_call(
            client,
            manager,
            "post",
            "/lab/panels",
            {
                "code": "ELEC",
                "name": "Electrolytes",
                "department_id": dept["id"],
                "test_ids": [tests["k"]["id"], tests["na"]["id"]],
            },
        ),
        status=201,
    )
    _ok(*_call(client, manager, "post", f"/lab/panels/{panel['id']}/submit"))
    _ok(*_call(client, manager, "post", f"/lab/panels/{panel['id']}/approve"), status=201)
    _price_panel(ids, panel["id"], "SVC-ELEC", 120000)
    _, visit = create_visit_flow(client, tokens, ids)
    return {"tokens": toks, "tests": tests, "panel": panel, "visit": visit}


def _price_panel(ids, panel_id, code, price):
    from app.lab.models import LabPanel

    service = priced_service(ids, code, f"Lab {code}", price)
    row = db.session.get(LabPanel, uuid.UUID(panel_id))
    row.service_id = service.id
    db.session.commit()
    return service


def _order(client, lab, items, priority="routine", sign=True):
    token = lab["tokens"]["doctor"]
    order = _ok(
        *_call(
            client,
            token,
            "post",
            "/lab/orders",
            {"visit_id": lab["visit"]["id"], "priority": priority, "items": items},
        ),
        status=201,
    )
    if sign:
        order = _ok(*_call(client, token, "post", f"/lab/orders/{order['id']}/sign"))
    return order


def _t(lab, key):
    return {"kind": "test", "id": lab["tests"][key]["id"]}


def _pay(client, lab, invoice_id, amount):
    response = client.post(
        f"{API}/invoices/{invoice_id}/transactions",
        json={"method": "CASH", "amount_minor": amount, "tendered_minor": amount},
        headers=auth(lab["tokens"]["cashier"]),
    )
    assert response.status_code == 201, response.get_json()


def _specimen(order, code=None):
    return next(
        s
        for s in order["specimens"]
        if s["status"] == "awaiting_collection"
        and (code is None or s["specimen_type_code"] == code)
    )


# --- orders and the invoice ----------------------------------------------------------------


def test_sign_creates_own_finalized_invoice_with_frozen_prices(client, lab, ids):
    order = _order(client, lab, [_t(lab, "k"), _t(lab, "ua")])
    assert order["status"] == "ordered" and order["clearance"] == "not_cleared"
    assert order["locked"] and "Awaiting payment" in order["lock_reason"]
    invoice = db.session.get(Invoice, uuid.UUID(order["invoice"]["id"]))
    assert invoice.lab_order_id == uuid.UUID(order["id"]) and invoice.visit_id is None
    assert invoice.status == InvoiceStatus.ISSUED and invoice.invoice_number
    assert invoice.total_minor == 130000
    # One specimen per specimen type.
    assert sorted(s["specimen_type_code"] for s in order["specimens"]) == ["SERUM", "URINE"]

    # A later price change never alters the finalized invoice.
    from app.lab.models import LabTest
    from app.scheduling.models import ServicePrice

    test = db.session.get(LabTest, uuid.UUID(lab["tests"]["k"]["id"]))
    current = ServicePrice.query.filter_by(service_id=test.service_id, effective_to=None).one()
    current.effective_to = utcnow()
    db.session.add(ServicePrice(service_id=test.service_id, amount_minor=999999))
    db.session.commit()
    db.session.refresh(invoice)
    assert invoice.total_minor == 130000

    # The consultation flow still has its own single invoice (separate bill).
    audit = AuditLog.query.filter_by(action="lab.order_signed").one()
    assert audit.after["invoice_number"] == invoice.invoice_number


def test_signed_order_is_immutable_and_items_are_pinned(client, lab):
    order = _order(client, lab, [_t(lab, "k")])
    token = lab["tokens"]["doctor"]
    for method, url, body in (
        ("post", f"/lab/orders/{order['id']}/items", _t(lab, "na")),
        ("patch", f"/lab/orders/{order['id']}", {"priority": "stat"}),
        ("post", f"/lab/orders/{order['id']}/sign", None),
    ):
        response, _ = _call(client, token, method, url, body)
        assert response.status_code == 409, (url, response.get_json())
    assert order["items"][0]["version_number"] == 1


def test_panel_expands_into_member_tests(client, lab):
    order = _order(client, lab, [{"kind": "panel", "id": lab["panel"]["id"]}], sign=False)
    assert sorted(item["code"] for item in order["items"]) == ["K1", "NA1"]
    # Adding a member again is refused (already on the order).
    response, _ = _call(
        client, lab["tokens"]["doctor"], "post", f"/lab/orders/{order['id']}/items", _t(lab, "k")
    )
    assert response.status_code == 409


def test_only_approved_active_tests_are_orderable(client, lab, ids):
    manager = lab["tokens"]["lab_manager"]
    ref = _call(client, manager, "get", "/lab/reference-data")[1]
    dept = next(d for d in ref["departments"] if d["code"] == "BIOCHEM")
    serum = next(s for s in ref["specimen_types"] if s["code"] == "SERUM")
    draft = _ok(
        *_call(
            client,
            manager,
            "post",
            "/lab/tests",
            {
                "code": "DRAFTY",
                "name": "Draft",
                "department_id": dept["id"],
                "specimen_type_id": serum["id"],
            },
        ),
        status=201,
    )
    response, _ = _call(
        client,
        lab["tokens"]["doctor"],
        "post",
        "/lab/orders",
        {"visit_id": lab["visit"]["id"], "items": [{"kind": "test", "id": draft["id"]}]},
    )
    assert response.status_code == 409


def _search(client, lab, q):
    return {
        item["code"]
        for item in _ok(*_call(client, lab["tokens"]["doctor"], "get", f"/lab/search?q={q}"))[
            "items"
        ]
    }


def test_unpriced_test_is_not_offered_or_accepted_until_priced(client, lab, ids):
    """UAT POT-1: approved but unpriced is not orderable; the doctor never reaches signing."""
    doctor, admin = lab["tokens"]["doctor"], lab["tokens"]["admin"]
    unpriced = lab["tests"]["unpriced"]["id"]
    detail = _ok(*_call(client, lab["tokens"]["lab_manager"], "get", f"/lab/tests/{unpriced}"))
    assert detail["orderable"] is False and detail["needs_price"] is True
    assert "NOPRICE" not in _search(client, lab, "NOPRICE")
    # Rejected when the order is created with it, and when it is added to a draft.
    response, _ = _call(
        client,
        doctor,
        "post",
        "/lab/orders",
        {"visit_id": lab["visit"]["id"], "items": [_t(lab, "unpriced")]},
    )
    assert response.status_code == 409
    error = response.get_json()["error"]
    assert error["details"]["code"] == "LAB_TEST_NO_PRICE"
    assert error["details"]["hint"] == "An administrator must link this test to a priced service"
    db.session.rollback()  # the test shares the session: check nothing was committed
    assert LabOrder.query.count() == 0
    draft = _order(client, lab, [_t(lab, "k")], sign=False)
    response, _ = _call(
        client, doctor, "post", f"/lab/orders/{draft['id']}/items", _t(lab, "unpriced")
    )
    assert response.status_code == 409
    assert response.get_json()["error"]["details"]["code"] == "LAB_TEST_NO_PRICE"

    # Only the admin links a price (unchanged); then the test is offered and accepted.
    service = priced_service(ids, "SVC-NOPRICE", "Lab NOPRICE", 30000)
    body = {"service_id": str(service.id)}
    url = f"/lab/tests/{unpriced}/billing"
    assert _call(client, lab["tokens"]["lab_manager"], "put", url, body)[0].status_code == 403
    _ok(*_call(client, admin, "put", url, body))
    assert "NOPRICE" in _search(client, lab, "NOPRICE")
    order = _ok(
        *_call(client, doctor, "post", f"/lab/orders/{draft['id']}/items", _t(lab, "unpriced"))
    )
    assert {item["code"] for item in order["items"]} == {"K1", "NOPRICE"}
    signed = _ok(*_call(client, doctor, "post", f"/lab/orders/{draft['id']}/sign"))
    assert signed["invoice"]["total_minor"] == 80000 + 30000


def test_signing_still_checks_the_price(client, lab):
    """The check at signing stays as a last-resort guard (price withdrawn after drafting)."""
    from app.scheduling.models import Service

    order = _order(client, lab, [_t(lab, "na")], sign=False)
    service = Service.query.filter_by(code="SVC-NA1").one()
    service.is_active = False
    db.session.commit()
    response, _ = _call(client, lab["tokens"]["doctor"], "post", f"/lab/orders/{order['id']}/sign")
    assert response.status_code == 409
    assert response.get_json()["error"]["details"]["code"] == "LAB_TEST_NO_PRICE"
    db.session.expire_all()
    assert db.session.get(LabOrder, uuid.UUID(order["id"])).status == "draft"


def test_panel_is_orderable_only_with_its_own_price(client, lab, ids):
    manager, doctor = lab["tokens"]["lab_manager"], lab["tokens"]["doctor"]
    dept = next(
        d
        for d in _call(client, manager, "get", "/lab/reference-data")[1]["departments"]
        if d["code"] == "BIOCHEM"
    )
    # Every member is priced, but the panel itself is not.
    panel = _ok(
        *_call(
            client,
            manager,
            "post",
            "/lab/panels",
            {
                "code": "RENAL",
                "name": "Renal mini",
                "department_id": dept["id"],
                "test_ids": [lab["tests"]["na"]["id"], lab["tests"]["ua"]["id"]],
            },
        ),
        status=201,
    )
    _ok(*_call(client, manager, "post", f"/lab/panels/{panel['id']}/submit"))
    _ok(*_call(client, manager, "post", f"/lab/panels/{panel['id']}/approve"), status=201)
    detail = _ok(*_call(client, manager, "get", f"/lab/panels/{panel['id']}"))
    assert detail["orderable"] is False and detail["needs_price"] is True
    assert detail["billing_service"] is None
    assert "RENAL" not in _search(client, lab, "RENAL")
    response, _ = _call(
        client,
        doctor,
        "post",
        "/lab/orders",
        {"visit_id": lab["visit"]["id"], "items": [{"kind": "panel", "id": panel["id"]}]},
    )
    assert response.status_code == 409
    assert response.get_json()["error"]["details"]["code"] == "LAB_PANEL_NO_PRICE"

    # The admin links the panel's own service: it is offered and billed as one line.
    service = priced_service(ids, "SVC-RENAL", "Lab renal mini", 100000)
    url = f"/lab/panels/{panel['id']}/billing"
    body = {"service_id": str(service.id)}
    assert _call(client, manager, "put", url, body)[0].status_code == 403
    linked = _ok(*_call(client, lab["tokens"]["admin"], "put", url, body))
    assert linked["billing_service"]["code"] == "SVC-RENAL"
    assert "RENAL" in _search(client, lab, "RENAL")
    order = _order(client, lab, [{"kind": "panel", "id": panel["id"]}])
    invoice = db.session.get(Invoice, uuid.UUID(order["invoice"]["id"]))
    assert [(line.service_id, line.line_total_minor) for line in invoice.lines] == [
        (service.id, 100000)
    ]
    assert order["invoice"]["total_minor"] == 100000
    assert AuditLog.query.filter_by(action="lab.panel_billing_link").count() == 1


# --- clearance -----------------------------------------------------------------------------


def test_full_payment_clears_atomically_and_partial_does_not(client, lab):
    order = _order(client, lab, [_t(lab, "k")])
    tech = lab["tokens"]["technician"]
    specimen = _specimen(order)
    response, _ = _call(client, tech, "post", f"/lab/specimens/{specimen['id']}/collect")
    assert response.status_code == 409  # locked: unpaid

    _pay(client, lab, order["invoice"]["id"], 30000)
    state = _call(client, tech, "get", f"/lab/orders/{order['id']}")[1]
    assert state["clearance"] == "not_cleared" and state["items"][0]["status"] == "ordered"

    _pay(client, lab, order["invoice"]["id"], 50000)
    state = _call(client, tech, "get", f"/lab/orders/{order['id']}")[1]
    assert state["clearance"] == "cleared" and state["status"] == "cleared_for_lab"
    assert state["items"][0]["cleared_at"]
    assert Notification.query.filter_by(event_type="lab.order_cleared").count() >= 1
    _ok(*_call(client, tech, "post", f"/lab/specimens/{specimen['id']}/collect"))


def _clearance_audits(order):
    from app.lab.order_models import LabOrderItem

    item_ids = [i.id for i in LabOrderItem.query.filter_by(order_id=uuid.UUID(order["id"]))]
    clearance = AuditLog.query.filter_by(
        action="lab.clearance", entity_id=uuid.UUID(order["id"])
    ).all()
    items = AuditLog.query.filter(
        AuditLog.action == "lab.item_status", AuditLog.entity_id.in_(item_ids)
    ).all()
    cleared = [a for a in items if a.after.get("status") == "cleared_for_lab"]
    return clearance, cleared


def test_payment_clearance_audits_the_cashier_and_the_payment(client, lab):
    """UAT K-2: clearance by payment names who paid and which payment."""
    from app.auth.models import User
    from app.billing.models import Transaction
    from app.common.enums import Role

    order = _order(client, lab, [_t(lab, "k")])
    _pay(client, lab, order["invoice"]["id"], 80000)
    payment = Transaction.query.filter_by(invoice_id=uuid.UUID(order["invoice"]["id"])).one()
    cashier = User.query.filter_by(role=Role.CASHIER).first()
    clearance, cleared = _clearance_audits(order)
    assert len(clearance) == 1 and len(cleared) == 1
    for entry in (clearance[0], cleared[0]):
        assert entry.actor_user_id == cashier.id and entry.actor_role == "CASHIER"
        assert entry.after["triggered_by"] == {
            "type": "payment",
            "id": str(payment.id),
            "reference": payment.reference,
        }
    # The audit API shows the cashier by name.
    _, events = _call(
        client, lab["tokens"]["admin"], "get", f"/admin/audit-events?entity_id={order['id']}"
    )
    shown = next(e for e in events["items"] if e["action"] == "lab.clearance")
    assert shown["actor_name"] == cashier.full_name


def test_automatic_clearance_is_recorded_as_system_with_its_reference(client, lab):
    """A provider callback (no user) clears as SYSTEM, never with an empty actor."""
    from app.billing.models import Invoice, Transaction
    from app.billing.service import payment_trigger, recompute_invoice
    from app.common.enums import PaymentMethod, TransactionStatus

    order = _order(client, lab, [_t(lab, "k")])
    invoice = db.session.get(Invoice, uuid.UUID(order["invoice"]["id"]))
    transaction = Transaction(
        invoice_id=invoice.id,
        method=PaymentMethod.MPESA,
        amount_minor=invoice.balance_minor,
        status=TransactionStatus.SUCCESS,
        reference="MPESA-UATK2TEST",
        paid_at=utcnow(),
    )
    db.session.add(transaction)
    db.session.flush()
    recompute_invoice(
        invoice, trigger=payment_trigger("mpesa_callback", transaction.id, "MPESA-UATK2TEST")
    )
    db.session.commit()
    clearance, cleared = _clearance_audits(order)
    assert len(clearance) == 1 and len(cleared) == 1
    for entry in (clearance[0], cleared[0]):
        assert entry.actor_user_id is None and entry.actor_role == "SYSTEM"
        assert entry.after["triggered_by"] == {
            "type": "mpesa_callback",
            "id": str(transaction.id),
            "reference": "MPESA-UATK2TEST",
        }
    _, events = _call(
        client, lab["tokens"]["admin"], "get", f"/admin/audit-events?entity_id={order['id']}"
    )
    shown = next(e for e in events["items"] if e["action"] == "lab.clearance")
    assert shown["actor_name"] == "System" and shown["actor_role"] == "SYSTEM"


def test_no_lab_clearance_audit_has_an_empty_actor(client, lab):
    order = _order(client, lab, [_t(lab, "k")])
    _ok(
        *_call(
            client,
            lab["tokens"]["technician"],
            "post",
            f"/lab/orders/{order['id']}/override",
            {"justification": "Emergency, patient deteriorating"},
        )
    )
    _pay(client, lab, order["invoice"]["id"], 80000)
    entries = AuditLog.query.filter(AuditLog.action.in_(["lab.clearance", "lab.item_status"]))
    assert all(e.actor_user_id or e.actor_role == "SYSTEM" for e in entries)


def test_failed_clearance_rolls_back_the_payment(client, lab, monkeypatch):
    """Clearance runs in the payment's transaction: if it fails, nothing is saved."""
    from app.lab import orders

    order = _order(client, lab, [_t(lab, "k")])

    def boom(*args, **kwargs):
        raise RuntimeError("clearance failed")

    monkeypatch.setattr(orders, "refresh_clearance_for_invoice", boom)
    with pytest.raises(RuntimeError):
        client.post(
            f"{API}/invoices/{order['invoice']['id']}/transactions",
            json={"method": "CASH", "amount_minor": 80000, "tendered_minor": 80000},
            headers=auth(lab["tokens"]["cashier"]),
        )
    db.session.rollback()
    invoice = db.session.get(Invoice, uuid.UUID(order["invoice"]["id"]))
    assert invoice.amount_paid_minor == 0 and invoice.status == InvoiceStatus.ISSUED


def test_credit_patient_is_exempt(client, lab, ids):
    response = client.patch(
        f"{API}/patients/{ids['patient_id']}",
        json={"is_credit_patient": True},
        headers=auth(lab["tokens"]["reception"]),
    )
    assert response.status_code == 403  # admin only
    response = client.patch(
        f"{API}/patients/{ids['patient_id']}",
        json={"is_credit_patient": True},
        headers=auth(lab["tokens"]["admin"]),
    )
    assert response.status_code == 200 and response.get_json()["data"]["is_credit_patient"]
    order = _order(client, lab, [_t(lab, "k")])
    assert order["clearance"] == "exempt" and not order["locked"]
    assert order["invoice"]["status"] == "ISSUED"  # still billed


def test_sha_verified_claim_makes_the_order_exempt(client, lab):
    order = _order(client, lab, [_t(lab, "k")])
    token = lab["tokens"]["reception"]
    check = client.post(
        f"{API}/invoices/{order['invoice']['id']}/claims/eligibility-check",
        json={"member_reference": "SHA-DEMO-ACTIVE"},
        headers=auth(token),
    )
    assert check.status_code == 201, check.get_json()
    claim = client.post(
        f"{API}/invoices/{order['invoice']['id']}/claims",
        json={"eligibility_check_id": check.get_json()["data"]["id"], "amount_minor": 80000},
        headers=auth(token),
    )
    assert claim.status_code == 201, claim.get_json()
    state = _call(client, lab["tokens"]["technician"], "get", f"/lab/orders/{order['id']}")[1]
    assert state["clearance"] == "exempt"
    assert "SHA" in state["clearance_reason"]


def test_stat_override_requires_justification_and_notifies(client, lab, ids):
    order = _order(client, lab, [_t(lab, "k")], priority="stat")
    url = f"/lab/orders/{order['id']}/override"
    tech = lab["tokens"]["technician"]
    response, _ = _call(client, tech, "post", url, {"justification": "urgent"})
    assert response.status_code == 422
    response, _ = _call(
        client, lab["tokens"]["lab_manager"], "post", url, {"justification": "x" * 20}
    )
    assert response.status_code == 403
    for role in ("cashier", "reception"):
        response, _ = _call(client, lab["tokens"][role], "post", url, {"justification": "x" * 20})
        assert response.status_code == 403, role
    done = _ok(
        *_call(client, tech, "post", url, {"justification": "Suspected sepsis, cannot wait"})
    )
    assert done["clearance"] == "override" and done["override_justification"]
    assert done["invoice"]["status"] == "ISSUED"  # billed afterwards
    audit = AuditLog.query.filter_by(action="lab.override").one()
    assert audit.after["justification"] == "Suspected sepsis, cannot wait"
    recipients = {
        n.recipient_user_id for n in Notification.query.filter_by(event_type="lab.stat_override")
    }
    assert {ids["doctor_user_id"], ids["admin_id"], ids["cashier_id"]} <= recipients
    # Unpaid list: the invoice is still payable for the cashier.
    unpaid = client.get(
        f"{API}/invoices?payable=true", headers=auth(lab["tokens"]["cashier"])
    ).get_json()["data"]
    items = unpaid["items"] if isinstance(unpaid, dict) else unpaid
    assert order["invoice"]["id"] in {item["id"] for item in items}
    # Paying later upgrades the override to cleared.
    _pay(client, lab, order["invoice"]["id"], 80000)
    assert _call(client, tech, "get", f"/lab/orders/{order['id']}")[1]["clearance"] == "cleared"


# --- specimens and the state machine -------------------------------------------------------


def _cleared(client, lab, items, priority="routine"):
    order = _order(client, lab, items, priority=priority)
    _pay(client, lab, order["invoice"]["id"], order["invoice"]["total_minor"])
    return _call(client, lab["tokens"]["technician"], "get", f"/lab/orders/{order['id']}")[1]


def test_specimen_flow_and_invalid_transitions(client, lab):
    order = _cleared(client, lab, [_t(lab, "k"), _t(lab, "ua")])
    tech = lab["tokens"]["technician"]
    specimen = _specimen(order, "SERUM")
    base = f"/lab/specimens/{specimen['id']}"
    # Cannot receive or process before collection.
    assert _call(client, tech, "post", f"{base}/receive")[0].status_code == 409
    assert _call(client, tech, "post", f"{base}/process")[0].status_code == 409
    collected = _ok(*_call(client, tech, "post", f"{base}/collect"))
    assert collected["accession_id"].startswith("LAB-") and collected["collected_by"]
    assert _call(client, tech, "post", f"{base}/collect")[0].status_code == 409
    assert _call(client, tech, "post", f"{base}/process")[0].status_code == 409
    _ok(*_call(client, tech, "post", f"{base}/receive"))
    _ok(*_call(client, tech, "post", f"{base}/process"))
    state = _call(client, tech, "get", f"/lab/orders/{order['id']}")[1]
    by_code = {item["code"]: item for item in state["items"]}
    assert by_code["K1"]["status"] == "in_processing" and by_code["K1"]["processing_at"]
    assert by_code["UA1"]["status"] == "cleared_for_lab"
    assert state["status"] == "cleared_for_lab"  # least advanced live item
    # Cannot cancel after collection.
    response, _ = _call(
        client,
        lab["tokens"]["senior"],
        "post",
        f"/lab/orders/{order['id']}/cancel",
        {"reason": "Not needed"},
    )
    assert response.status_code == 409
    label = _ok(*_call(client, tech, "get", f"{base}/label"))
    assert label["barcode"] == label["accession_id"] and label["patient_number"]
    assert label["date_of_birth"] == "1990-01-01" and label["sex"] == "FEMALE"


def test_accession_ids_are_sequential_per_day(app):
    from app.lab.orders import next_accession_id

    first = next_accession_id()
    second = next_accession_id()
    db.session.commit()
    day = first.split("-")[1]
    assert first == f"LAB-{day}-0001" and second == f"LAB-{day}-0002"
    tomorrow = next_accession_id(utcnow() + timedelta(days=1))
    assert tomorrow.endswith("-0001") and tomorrow != first


@pytest.mark.skipif(not POSTGRES, reason="row locks need PostgreSQL")
def test_accession_ids_unique_under_concurrent_collection(app):
    from app.lab.orders import next_accession_id

    results, errors = [], []

    def worker():
        with app.app_context():
            try:
                value = next_accession_id()
                db.session.commit()
                results.append(value)
            except Exception as exc:  # pragma: no cover - reported below
                errors.append(exc)
            finally:
                db.session.remove()

    threads = [threading.Thread(target=worker) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors and len(results) == 12 and len(set(results)) == 12


def test_accession_column_is_unique(app):
    from sqlalchemy.exc import IntegrityError

    order_id = None  # a duplicate accession is refused by the database itself
    del order_id
    with pytest.raises(IntegrityError):
        for _ in range(2):
            db.session.execute(
                Specimen.__table__.insert().values(
                    id=uuid.uuid4(),
                    accession_id="LAB-20990101-0001",
                    order_id=uuid.uuid4(),
                    specimen_type_code="SERUM",
                    specimen_type_name="Serum",
                    status="collected",
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
        db.session.flush()
    db.session.rollback()


def test_rejection_creates_recollection_notifies_doctor_and_audits(client, lab, ids):
    order = _cleared(client, lab, [_t(lab, "k")])
    tech = lab["tokens"]["technician"]
    specimen = _specimen(order)
    base = f"/lab/specimens/{specimen['id']}"
    _ok(*_call(client, tech, "post", f"{base}/collect"))
    assert _call(client, tech, "post", f"{base}/reject", {"code": "bad"})[0].status_code == 422
    assert _call(client, tech, "post", f"{base}/reject", {"code": "other"})[0].status_code == 422
    result = _ok(*_call(client, tech, "post", f"{base}/reject", {"code": "hemolyzed"}))
    assert result["rejected"]["status"] == "rejected"
    assert result["recollection"]["status"] == "awaiting_collection"
    assert result["recollection"]["recollection_of"] == specimen["id"]
    state = _call(client, tech, "get", f"/lab/orders/{order['id']}")[1]
    assert state["items"][0]["status"] == "cleared_for_lab"
    assert state["items"][0]["specimen_id"] == result["recollection"]["id"]
    note = Notification.query.filter_by(event_type="lab.sample_rejected").one()
    assert note.recipient_user_id == ids["doctor_user_id"]
    assert AuditLog.query.filter_by(action="lab.specimen_rejected").count() == 1
    assert AuditLog.query.filter_by(action="lab.recollection_requested").count() == 1
    # The recollection can be collected (new accession ID).
    again = _ok(
        *_call(client, tech, "post", f"/lab/specimens/{result['recollection']['id']}/collect")
    )
    assert again["accession_id"] != result["rejected"]["accession_id"]


def test_cancel_needs_reason_and_voids_an_unpaid_invoice(client, lab):
    order = _order(client, lab, [_t(lab, "k"), _t(lab, "ua")])
    doctor = lab["tokens"]["doctor"]
    item = next(i for i in order["items"] if i["code"] == "UA1")
    url = f"/lab/orders/{order['id']}/items/{item['id']}/cancel"
    assert _call(client, doctor, "post", url, {})[0].status_code == 422
    state = _ok(*_call(client, doctor, "post", url, {"reason": "Duplicate request"}))
    assert {s["specimen_type_code"]: s["status"] for s in state["specimens"]}["URINE"] == (
        "cancelled"
    )
    done = _ok(
        *_call(
            client, doctor, "post", f"/lab/orders/{order['id']}/cancel", {"reason": "Not needed"}
        )
    )
    assert done["status"] == "cancelled" and done["invoice"] is None
    invoice = db.session.get(Invoice, uuid.UUID(order["invoice"]["id"]))
    assert invoice.status == InvoiceStatus.VOIDED
    assert AuditLog.query.filter_by(action="lab.order_cancelled").count() == 1


# --- sensitive tests -----------------------------------------------------------------------


def test_sensitive_test_hidden_from_generic_views(client, lab):
    order = _order(client, lab, [_t(lab, "hiv")], priority="stat")
    # The ordering doctor and lab roles see it.
    assert order["items"][0]["name"] == "Test HIV1"
    tech_view = _call(client, lab["tokens"]["technician"], "get", f"/lab/orders/{order['id']}")[1]
    assert tech_view["items"][0]["name"] == "Test HIV1"
    # The admin (not a lab role) does not.
    admin_view = _call(client, lab["tokens"]["admin"], "get", f"/lab/orders/{order['id']}")[1]
    assert admin_view["items"][0]["name"] == "Restricted test"
    assert admin_view["items"][0]["code"] is None
    # Cashier's invoice line hides it.
    invoice = client.get(
        f"{API}/invoices/{order['invoice']['id']}", headers=auth(lab["tokens"]["cashier"])
    ).get_json()["data"]
    assert all("HIV" not in (line["description"] or "") for line in invoice["lines"])
    # Notifications never carry test names.
    for note in Notification.query.filter(Notification.event_type.like("lab.%")):
        assert "HIV" not in (note.title + note.body)
        assert "HIV" not in str(note.payload)


# --- authorization matrix ------------------------------------------------------------------


def test_authorization_matrix(client, lab, ids):
    t = lab["tokens"]
    body = {"visit_id": lab["visit"]["id"], "items": [_t(lab, "k")]}
    for role in ("technician", "senior", "lab_manager", "cashier", "reception", "admin", "patient"):
        response, _ = _call(client, t[role], "post", "/lab/orders", body)
        assert response.status_code == 403, role

    # Another doctor cannot see or order on this doctor's visit.
    other_user = make_user(
        "doc2@test.local", "0700000021", "Doctor12345!", Role.DOCTOR, "Other", "Doc"
    )
    from app.scheduling.models import DoctorProfile

    db.session.add(
        DoctorProfile(
            user_id=other_user.id,
            department_id=ids["department_id"],
            specialty="GP",
            license_number="LIC-TEST-002",
            consultation_fee_minor=1000,
        )
    )
    db.session.commit()
    other = login(client, "doc2@test.local", "Doctor12345!")
    assert _call(client, other, "post", "/lab/orders", body)[0].status_code == 404

    order = _order(client, lab, [_t(lab, "k")])
    assert _call(client, other, "get", f"/lab/orders/{order['id']}")[0].status_code == 404
    assert _call(client, other, "get", "/lab/orders")[1]["items"] == []
    for role in ("cashier", "reception", "patient"):
        assert _call(client, t[role], "get", f"/lab/orders/{order['id']}")[0].status_code == 403
        assert _call(client, t[role], "get", "/lab/worklist/incoming")[0].status_code == 403
    for role in ("technician", "senior", "lab_manager", "admin"):
        assert _call(client, t[role], "get", "/lab/worklist/summary")[0].status_code == 200, role

    # Cancel: doctor (own), senior, lab manager, admin; not the technician.
    reason = {"reason": "Ordered in error"}
    url = f"/lab/orders/{order['id']}/cancel"
    assert _call(client, t["technician"], "post", url, reason)[0].status_code == 403
    assert _call(client, other, "post", url, reason)[0].status_code == 404
    for role in ("cashier", "reception"):
        assert _call(client, t[role], "post", url, reason)[0].status_code == 403

    # Collect, receive, process, reject: technician and senior only.
    _pay(client, lab, order["invoice"]["id"], order["invoice"]["total_minor"])
    specimen = _specimen(order)
    for role in ("doctor", "lab_manager", "admin", "cashier", "reception"):
        response, _ = _call(client, t[role], "post", f"/lab/specimens/{specimen['id']}/collect")
        assert response.status_code == 403, role
    _ok(*_call(client, t["senior"], "post", f"/lab/specimens/{specimen['id']}/collect"))
    for role in ("doctor", "lab_manager", "admin"):
        response, _ = _call(
            client, t[role], "post", f"/lab/specimens/{specimen['id']}/reject", {"code": "clotted"}
        )
        assert response.status_code == 403, role
    for action in ("receive", "process"):
        _ok(*_call(client, t["senior"], "post", f"/lab/specimens/{specimen['id']}/{action}"))

    # Billing link: admin only.
    link = f"/lab/tests/{lab['tests']['unpriced']['id']}/billing"
    assert _call(client, t["lab_manager"], "put", link, {"service_id": None})[0].status_code == 403
    _ok(*_call(client, t["admin"], "put", link, {"service_id": str(ids["service_id"])}))


def test_worklist_orders_stat_first_and_shows_locks(client, lab):
    routine = _order(client, lab, [_t(lab, "k")])
    stat = _order(client, lab, [_t(lab, "na")], priority="stat")
    tech = lab["tokens"]["technician"]
    incoming = _call(client, tech, "get", "/lab/worklist/incoming")[1]["items"]
    assert [row["id"] for row in incoming][:2] == [stat["id"], routine["id"]]
    assert all(row["locked"] for row in incoming)
    summary = _call(client, tech, "get", "/lab/worklist/summary")[1]
    assert summary["stat"] == 1 and summary["awaiting_collection"] == 2
    assert summary["pending_verification"] == 0 and summary["critical_alerts"] == 0
    assert Notification.query.filter_by(event_type="lab.stat_order").count() >= 1
    only_stat = _call(client, tech, "get", "/lab/worklist/incoming?filter=stat")[1]["items"]
    assert [row["id"] for row in only_stat] == [stat["id"]]

    _pay(client, lab, stat["invoice"]["id"], stat["invoice"]["total_minor"])
    specimen = _specimen(stat)
    _ok(*_call(client, tech, "post", f"/lab/specimens/{specimen['id']}/collect"))
    processing = _call(client, tech, "get", "/lab/worklist/processing")[1]["items"]
    assert [row["id"] for row in processing] == [specimen["id"]]
    assert processing[0]["priority"] == "stat" and processing[0]["collected_at"]


def test_lab_notifications_work_without_a_seeded_rule(client, lab, ids):
    """Databases seeded before phase 2 have no lab rule rows: the default applies."""
    from app.notifications.models import NotificationRule, NotificationTemplate

    NotificationRule.query.filter(NotificationRule.event_type.like("lab.%")).delete(
        synchronize_session=False
    )
    NotificationTemplate.query.filter(NotificationTemplate.key.like("lab_%")).delete(
        synchronize_session=False
    )
    db.session.commit()
    _order(client, lab, [_t(lab, "k")], priority="stat")
    note = Notification.query.filter_by(event_type="lab.stat_order").first()
    assert note is not None and note.title == "STAT lab order"
    assert "STAT lab order" in note.body and "for Pam Patient" in note.body
