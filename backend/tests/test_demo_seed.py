"""The demo seed produces billing data the app itself could have produced."""

import pytest

from app import create_app
from app.config import TestConfig
from app.extensions import db


@pytest.fixture()
def seeded_app():
    application = create_app(TestConfig)
    with application.app_context():
        db.drop_all()
        db.create_all()
        result = application.test_cli_runner().invoke(args=["seed"])
        assert result.exit_code == 0, result.output
        yield application
        db.session.rollback()
        db.session.remove()
        db.drop_all()


def test_seeded_claims_match_their_outcomes(seeded_app):
    from app.billing.models import InvoiceAllocation
    from app.claims.models import Claim
    from app.common.enums import AllocationPayer, AllocationStatus, ClaimStatus

    claims = Claim.query.all()
    assert {claim.status for claim in claims} >= {
        ClaimStatus.SUBMITTED,
        ClaimStatus.APPROVED,
        ClaimStatus.REJECTED,
        ClaimStatus.PAID,
    }
    for claim in claims:
        sha = InvoiceAllocation.query.get(claim.allocation_id)
        active = [a for a in claim.invoice.allocations if a.status != AllocationStatus.VOIDED]
        patient_share = sum(a.amount_minor for a in active if a.payer == AllocationPayer.PATIENT)
        if claim.status == ClaimStatus.REJECTED:
            # SHA will not pay: the share is released and the patient owes the balance.
            assert sha.status == AllocationStatus.VOIDED
            assert patient_share == claim.invoice.balance_minor > 0
        elif claim.status == ClaimStatus.PAID:
            assert sha.status == AllocationStatus.PAID
        else:
            # Submitted, under review or approved: SHA has not paid yet.
            assert sha.status == AllocationStatus.PENDING


def test_seeded_invoices_agree_with_their_transactions(seeded_app):
    from app.billing.models import Invoice, Transaction
    from app.common.enums import InvoiceStatus, TransactionStatus

    for invoice in Invoice.query.filter(Invoice.status != InvoiceStatus.DRAFT).all():
        paid = sum(
            t.amount_minor
            for t in Transaction.query.filter_by(invoice_id=invoice.id)
            if t.status == TransactionStatus.SUCCESS
        )
        assert invoice.amount_paid_minor == paid, invoice.invoice_number
        assert invoice.balance_minor == invoice.total_minor - paid, invoice.invoice_number


def test_seeded_pending_void_targets_an_unpaid_invoice(seeded_app):
    from app.billing.models import VoidRequest
    from app.common.enums import VoidRequestStatus

    pending = VoidRequest.query.filter_by(status=VoidRequestStatus.PENDING).all()
    assert pending
    for request in pending:
        assert request.invoice.amount_paid_minor == 0


def test_seed_covers_every_invoice_state_consistently(seeded_app):
    from app.billing.lifecycle import encounter_of, invoice_rule_violations
    from app.billing.models import Invoice
    from app.common.enums import InvoiceStatus

    statuses = {invoice.status for invoice in Invoice.query.all()}
    assert statuses >= {
        InvoiceStatus.DRAFT,
        InvoiceStatus.ISSUED,
        InvoiceStatus.PARTIALLY_PAID,
        InvoiceStatus.PAID,
        InvoiceStatus.VOIDED,
    }
    for draft in Invoice.query.filter_by(status=InvoiceStatus.DRAFT):
        _, appointment = encounter_of(draft)
        assert draft.invoice_number is None
        assert appointment is not None and appointment.status.value in {
            "CHECKED_IN",
            "IN_CONSULTATION",
        }
    in_progress = [
        draft
        for draft in Invoice.query.filter_by(status=InvoiceStatus.DRAFT)
        if encounter_of(draft)[0] is not None
    ]
    assert in_progress and all(encounter_of(d)[0].completed_at is None for d in in_progress)
    # The seed itself breaks none of the BIL-16/17 rules.
    assert invoice_rule_violations() == []


def test_seed_covers_every_pharmacy_state(seeded_app):
    """PHM seed: in stock, low, out, near expiry, expired, a price change, catalog
    prescriptions and dispenses, with a ledger that reconciles."""
    from app.clinical_records.models import PrescriptionItem
    from app.pharmacy import service
    from app.pharmacy.models import BatchStatus, DispensingRecord, Drug, DrugPrice, StockBatch

    with seeded_app.app_context():
        statuses = {
            drug.generic_name: service.stock_summary(drug)["status"] for drug in Drug.query.all()
        }
        assert statuses["Omeprazole"] == "OUT_OF_STOCK"
        assert statuses["Ibuprofen"] == "LOW"
        assert "IN_STOCK" in statuses.values() and "EXPIRING_SOON" in statuses.values()
        assert StockBatch.query.filter_by(status=BatchStatus.EXPIRED).count() == 1
        assert DrugPrice.query.filter(DrugPrice.effective_to.isnot(None)).count() == 1
        assert PrescriptionItem.query.filter(PrescriptionItem.drug_id.isnot(None)).count() >= 3
        assert DispensingRecord.query.count() >= 2
        assert service.reconciliation_report()["mismatches"] == []
        kinds = {alert.kind for alert in service.list_alerts(admin=True)}
        assert {"LOW_STOCK", "EXPIRED", "EXPIRY_CRITICAL", "EXPIRY_WARNING"} <= kinds


def test_seed_has_a_laboratory_department_once_and_moves_nothing(seeded_app):
    """UAT finding: lab services need a Laboratory department to be billed under."""
    from app.scheduling.models import Department, Service

    lab = Department.query.filter_by(code="LAB").one()
    assert lab.name == "Laboratory" and lab.is_active
    general = Department.query.filter_by(code="GEN").one()
    # Existing records are not renamed or moved.
    assert Service.query.filter_by(code="LAB-CBC").one().department_id == general.id
    result = seeded_app.test_cli_runner().invoke(args=["seed"])
    assert result.exit_code == 0, result.output
    assert Department.query.filter_by(code="LAB").count() == 1
    assert Department.query.filter_by(name="Laboratory").count() == 1


def test_seed_adds_the_laboratory_department_to_an_existing_database(seeded_app):
    from app.scheduling.models import Department

    Department.query.filter_by(code="LAB").delete()
    db.session.commit()
    result = seeded_app.test_cli_runner().invoke(args=["seed"])
    assert result.exit_code == 0 and "already present" in result.output
    assert Department.query.filter_by(code="LAB").count() == 1
