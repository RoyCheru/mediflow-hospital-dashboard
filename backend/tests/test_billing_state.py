"""One billing state per visit (BIL-18): reception, cashier and admin agree.

Reproduces the reported contradiction: reception's "Unbilled visits" called a
visit's bill "cancelled" while the cashier showed the same invoice as ready for
payment. See docs/changes/billing-state-notes.md for the investigation.
"""

from uuid import UUID

import pytest
import sqlalchemy as sa

from app.audit.models import AuditLog
from app.auth.models import User
from app.billing.models import Invoice
from app.common.enums import InvoiceStatus
from app.extensions import db
from tests.helpers import auth, book_appointment, create_invoice_flow

REASON = "Voided in error: patient was seen and must be billed"


@pytest.fixture()
def seeded_client():
    """The demo seed, which includes the legacy Amina-style encounter."""
    from app import create_app
    from app.config import TestConfig

    application = create_app(TestConfig)
    with application.app_context():
        db.drop_all()
        db.create_all()
        result = application.test_cli_runner().invoke(args=["seed"])
        assert result.exit_code == 0, result.output
        client = application.test_client()
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@mediflow.test", "password": "Admin12345!"},
        )
        yield client, login.get_json()["data"]["access_token"]
        db.session.rollback()
        db.session.remove()
        db.drop_all()


def _legacy_desk_finalized_visit(client, tokens, ids):
    """Amina's case: the desk finalized the draft before the doctor saw the patient
    (the pre-BIL-17 flow), then the doctor opened and completed the visit."""
    from app.billing.service import finalize_invoice

    appointment = book_appointment(client, tokens, ids)
    client.post(
        f"/api/v1/appointments/{appointment['id']}/check-in", headers=auth(tokens["reception"])
    )
    draft = Invoice.query.filter_by(
        appointment_id=UUID(appointment["id"]), status=InvoiceStatus.DRAFT
    ).one()
    finalize_invoice(draft, User.query.filter_by(email="cashier@test.local").one())
    visit = client.post(
        f"/api/v1/appointments/{appointment['id']}/visits",
        json={"presenting_complaint": "Cough"},
        headers=auth(tokens["doctor"]),
    ).get_json()["data"]
    completed = client.post(
        f"/api/v1/visits/{visit['id']}/complete", headers=auth(tokens["doctor"])
    )
    assert completed.status_code == 200, completed.get_json()
    return visit, str(draft.id)


def _void(client, tokens, invoice_id):
    requested = client.post(
        f"/api/v1/invoices/{invoice_id}/void-requests",
        json={"reason": "Entered against the wrong service"},
        headers=auth(tokens["reception"]),
    )
    assert requested.status_code == 201, requested.get_json()
    decided = client.post(
        f"/api/v1/void-requests/{requested.get_json()['data']['id']}/decision",
        json={"approve": True, "reason": "Confirmed"},
        headers=auth(tokens["admin"]),
    )
    assert decided.status_code == 200, decided.get_json()


def _unbilled(client, tokens, role="reception"):
    response = client.get("/api/v1/billing/ready-to-bill", headers=auth(tokens[role]))
    assert response.status_code == 200
    return {item["visit_id"]: item for item in response.get_json()["data"]["items"]}


def _views(client, tokens, visit_id, invoice_id):
    """(billing_state, active_invoice_id) as each billing screen's API reports it."""
    seen = {}
    for role in ("reception", "cashier", "admin"):
        state = client.get(
            f"/api/v1/visits/{visit_id}/billing-state", headers=auth(tokens[role])
        ).get_json()["data"]
        seen[f"{role}:visit"] = (state["billing_state"], state["active_invoice_id"])
        invoice = client.get(
            f"/api/v1/invoices/{invoice_id}", headers=auth(tokens[role])
        ).get_json()["data"]
        seen[f"{role}:invoice"] = (invoice["billing_state"], invoice["active_invoice_id"])
    return seen


def test_finalized_invoice_linked_by_appointment_is_not_unbilled(client, tokens, ids):
    """The reported bug: a payable invoice must never be listed as a cancelled bill."""
    visit, invoice_id = _legacy_desk_finalized_visit(client, tokens, ids)

    cashier_view = client.get(
        f"/api/v1/invoices/{invoice_id}", headers=auth(tokens["cashier"])
    ).get_json()["data"]
    assert cashier_view["status"] == "ISSUED"  # the cashier sees "Ready for payment"
    # Reception's "Unbilled visits" must not list it (it did, as "Bill cancelled").
    assert visit["id"] not in _unbilled(client, tokens)
    assert cashier_view["billing_state"] == "ready_for_payment"
    assert cashier_view["active_invoice_id"] == invoice_id


def test_every_billing_view_reports_the_same_state(client, tokens, ids):
    _, visit, invoice = create_invoice_flow(client, tokens, ids)
    views = _views(client, tokens, visit["id"], invoice["id"])
    assert set(views.values()) == {("ready_for_payment", invoice["id"])}, views


def test_voided_bill_needs_reissue_then_admin_reissues(client, tokens, ids):
    _, visit, invoice = create_invoice_flow(client, tokens, ids)
    _void(client, tokens, invoice["id"])

    row = _unbilled(client, tokens)[visit["id"]]
    assert (row["billing_state"], row["reason_code"]) == ("needs_reissue", "INVOICE_VOIDED")
    assert row["active_invoice_id"] is None
    voided = client.get(
        f"/api/v1/invoices/{invoice['id']}", headers=auth(tokens["cashier"])
    ).get_json()["data"]
    assert voided["payable"] is False
    refused = client.post(
        f"/api/v1/invoices/{invoice['id']}/transactions",
        json={"method": "CASH", "amount_minor": 1000, "tendered_minor": 1000},
        headers=auth(tokens["cashier"]),
    )
    assert refused.status_code == 409

    reissued = client.post(
        f"/api/v1/admin/visits/{visit['id']}/reissue-invoice",
        json={"reason": REASON},
        headers=auth(tokens["admin"]),
    )
    assert reissued.status_code == 201, reissued.get_json()
    new = reissued.get_json()["data"]
    assert new["replaces_invoice_id"] == invoice["id"]
    assert new["invoice_number"] and new["invoice_number"] != invoice["invoice_number"]
    assert visit["id"] not in _unbilled(client, tokens)
    views = _views(client, tokens, visit["id"], new["id"])
    assert set(views.values()) == {("ready_for_payment", new["id"])}, views
    assert AuditLog.query.filter_by(action="invoice.reissue", entity_id=UUID(new["id"])).count()


@pytest.mark.parametrize("role", ["reception", "cashier", "doctor", "patient"])
def test_only_admin_reissues(client, tokens, ids, role):
    _, visit, invoice = create_invoice_flow(client, tokens, ids)
    _void(client, tokens, invoice["id"])
    response = client.post(
        f"/api/v1/admin/visits/{visit['id']}/reissue-invoice",
        json={"reason": REASON},
        headers=auth(tokens[role]),
    )
    assert response.status_code == 403
    assert _unbilled(client, tokens)[visit["id"]]["billing_state"] == "needs_reissue"


def test_a_second_active_invoice_for_a_visit_is_rejected(client, tokens, ids):
    _, visit, invoice = create_invoice_flow(client, tokens, ids)
    original = db.session.get(Invoice, UUID(invoice["id"]))
    db.session.add(
        Invoice(
            patient_id=original.patient_id,
            visit_id=original.visit_id,
            status=InvoiceStatus.DRAFT,
        )
    )
    with pytest.raises(sa.exc.IntegrityError):
        db.session.flush()
    db.session.rollback()


def test_seeded_visits_with_an_active_invoice_are_not_unbilled(seeded_client):
    client, admin_token = seeded_client
    response = client.get("/api/v1/billing/ready-to-bill", headers=auth(admin_token))
    for row in response.get_json()["data"]["items"]:
        assert row["billing_state"] == "needs_reissue", row


def _seeded_tokens(client):
    tokens = {}
    for role, email, password in (
        ("admin", "admin@mediflow.test", "Admin12345!"),
        ("reception", "reception@mediflow.test", "Reception12345!"),
        ("cashier", "cashier@mediflow.test", "Cashier12345!"),
    ):
        response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
        tokens[role] = response.get_json()["data"]["access_token"]
    return tokens


def test_every_seeded_state_is_reported_identically_by_reception_cashier_and_admin(
    seeded_client,
):
    from app.billing.state import invoices_of_visit
    from app.clinical_records.models import Visit

    client, _ = seeded_client
    tokens = _seeded_tokens(client)
    seen_states = set()
    for visit in Visit.query.all():
        answers = set()
        for role in ("reception", "cashier", "admin"):
            state = client.get(
                f"/api/v1/visits/{visit.id}/billing-state", headers=auth(tokens[role])
            ).get_json()["data"]
            answers.add((state["billing_state"], state["active_invoice_id"]))
            if state["active_invoice_id"]:
                invoice = client.get(
                    f"/api/v1/invoices/{state['active_invoice_id']}", headers=auth(tokens[role])
                ).get_json()["data"]
                answers.add((invoice["billing_state"], invoice["active_invoice_id"]))
        assert len(answers) == 1, (visit.id, answers)
        state, active_id = answers.pop()
        seen_states.add(state)
        unbilled = _unbilled(client, tokens, "reception")
        assert (str(visit.id) in unbilled) == (state == "needs_reissue")
        if active_id:
            assert all(
                item.status == InvoiceStatus.VOIDED
                for item in invoices_of_visit(visit)
                if str(item.id) != active_id
            )
    assert seen_states >= {
        "awaiting_completion",
        "ready_for_payment",
        "partially_paid",
        "paid",
        "needs_reissue",
    }, seen_states


def test_payable_list_filter_matches_the_billing_state_rule(seeded_client):
    """The SQL filter behind "Awaiting payment" agrees with the Python rule on every row."""
    from app.billing.state import invoice_billing_state, payable_invoice_clause

    client, admin_token = seeded_client
    payable_ids = {item.id for item in Invoice.query.filter(payable_invoice_clause())}
    for invoice in Invoice.query.all():
        assert (invoice.id in payable_ids) == invoice_billing_state(invoice).payable, (
            invoice.invoice_number,
            invoice.status,
        )
    listed = client.get(
        "/api/v1/invoices?payable=true&page_size=100", headers=auth(admin_token)
    ).get_json()["data"]["items"]
    assert {item["id"] for item in listed} == {str(item) for item in payable_ids}
    assert all(item["payable"] for item in listed)


def test_seeded_reissue_links_the_old_and_new_invoices(seeded_client):
    client, admin_token = seeded_client
    replacement = Invoice.query.filter(Invoice.replaces_invoice_id.isnot(None)).one()
    old = client.get(
        f"/api/v1/invoices/{replacement.replaces_invoice_id}", headers=auth(admin_token)
    ).get_json()["data"]
    assert (old["billing_state"], old["reason_code"]) == ("voided", "REPLACED")
    assert old["replaced_by_invoice_id"] == str(replacement.id)
    assert old["active_invoice_id"] == str(replacement.id)
    assert old["payable"] is False


def test_reissue_validation(client, tokens, ids):
    # Open visit: force-complete is the action, not reissue.
    appointment = book_appointment(client, tokens, ids, start="2030-01-07T11:00:00+00:00")
    client.post(
        f"/api/v1/appointments/{appointment['id']}/check-in", headers=auth(tokens["reception"])
    )
    open_visit = client.post(
        f"/api/v1/appointments/{appointment['id']}/visits",
        json={"presenting_complaint": "Cough"},
        headers=auth(tokens["doctor"]),
    ).get_json()["data"]
    response = client.post(
        f"/api/v1/admin/visits/{open_visit['id']}/reissue-invoice",
        json={"reason": REASON},
        headers=auth(tokens["admin"]),
    )
    assert response.status_code == 409
    assert response.get_json()["error"]["details"]["code"] == "VISIT_NOT_COMPLETED"

    # Completed visit with an active invoice: nothing to reissue.
    _, visit, invoice = create_invoice_flow(client, tokens, ids)
    url = f"/api/v1/admin/visits/{visit['id']}/reissue-invoice"
    response = client.post(url, json={"reason": REASON}, headers=auth(tokens["admin"]))
    assert response.status_code == 409
    assert response.get_json()["error"]["details"]["code"] == "ACTIVE_INVOICE_EXISTS"

    _void(client, tokens, invoice["id"])
    short = client.post(url, json={"reason": "oops"}, headers=auth(tokens["admin"]))
    assert short.status_code == 400
    first = client.post(url, json={"reason": REASON}, headers=auth(tokens["admin"]))
    assert first.status_code == 201
    again = client.post(url, json={"reason": REASON}, headers=auth(tokens["admin"]))
    assert again.status_code == 409  # one active invoice per visit
    assert (
        Invoice.query.filter(
            Invoice.visit_id == UUID(visit["id"]), Invoice.status != InvoiceStatus.VOIDED
        ).count()
        == 1
    )


def test_reissue_copies_the_services_and_audits_both_invoices(client, tokens, ids):
    _, visit, invoice = create_invoice_flow(client, tokens, ids)
    _void(client, tokens, invoice["id"])
    new = client.post(
        f"/api/v1/admin/visits/{visit['id']}/reissue-invoice",
        json={"reason": REASON},
        headers=auth(tokens["admin"]),
    ).get_json()["data"]
    assert [line["description"] for line in new["lines"]] == [
        line["description"] for line in invoice["lines"]
    ]
    assert new["status"] == "ISSUED" and new["payable"] is True
    reissue = AuditLog.query.filter_by(action="invoice.reissue", entity_id=UUID(new["id"])).one()
    assert reissue.after["reason"] == REASON
    assert reissue.before["replaces_invoice_id"] == invoice["id"]
    assert AuditLog.query.filter_by(
        action="invoice.replaced", entity_id=UUID(invoice["id"])
    ).count()


def test_force_complete_refuses_a_completed_visit_and_points_to_reissue(client, tokens, ids):
    _, visit, invoice = create_invoice_flow(client, tokens, ids)
    _void(client, tokens, invoice["id"])
    response = client.post(
        f"/api/v1/admin/visits/{visit['id']}/force-complete",
        json={"reason": REASON},
        headers=auth(tokens["admin"]),
    )
    assert response.status_code == 409
    body = response.get_json()["error"]
    assert body["details"]["code"] == "VISIT_ALREADY_COMPLETED"
    assert "Reissue invoice" in body["message"]


@pytest.mark.parametrize("role", ["reception", "cashier", "doctor", "patient"])
def test_only_admin_force_completes(client, tokens, ids, role):
    from tests.helpers import create_visit_flow

    _, visit = create_visit_flow(client, tokens, ids)
    response = client.post(
        f"/api/v1/admin/visits/{visit['id']}/force-complete",
        json={"reason": REASON},
        headers=auth(tokens[role]),
    )
    assert response.status_code == 403


def test_a_new_visit_adopts_its_appointments_finalized_invoice(client, tokens, ids):
    """Root cause: the visit id is written onto a bill finalized before the visit."""
    visit, invoice_id = _legacy_desk_finalized_visit(client, tokens, ids)
    assert str(db.session.get(Invoice, UUID(invoice_id)).visit_id) == visit["id"]


@pytest.mark.skipif(
    not __import__("os").getenv("MEDIFLOW_TEST_DATABASE_URL", "").startswith("postgresql"),
    reason="row locks and concurrent transactions need Postgres",
)
def test_concurrent_reissues_create_one_invoice(app, client, tokens, ids):
    import threading

    from app.clinical_records.models import Visit

    _, visit, invoice = create_invoice_flow(client, tokens, ids)
    _void(client, tokens, invoice["id"])
    visit_id = UUID(visit["id"])
    admin_id = User.query.filter_by(email="admin@test.local").one().id
    db.session.remove()

    outcomes = []
    barrier = threading.Barrier(4)

    def reissue():
        from app.billing.service import reissue_visit_invoice
        from app.common.errors import ApiError

        with app.app_context():
            try:
                actor = db.session.get(User, admin_id)
                target = db.session.get(Visit, visit_id)
                barrier.wait()
                reissue_visit_invoice(target, actor, REASON)
                outcomes.append("created")
            except ApiError as error:
                outcomes.append(error.status_code)
            finally:
                db.session.remove()

    threads = [threading.Thread(target=reissue) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(outcomes, key=str) == sorted(["created", 409, 409, 409], key=str), outcomes
    assert (
        Invoice.query.filter(
            Invoice.visit_id == visit_id, Invoice.status != InvoiceStatus.VOIDED
        ).count()
        == 1
    )
