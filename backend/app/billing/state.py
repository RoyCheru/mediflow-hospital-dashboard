"""The single rule for a visit's billing state (BIL-18).

Every billing consumer asks this module, never the invoice status directly:
reception's Unbilled visits, the cashier and admin invoice screens, the patient
invoice view, dashboard totals and the payment guard (lifecycle.ensure_payable).

States and how they map to stored invoice statuses:

==================== ================================================ =========
billing_state        Meaning                                          Payable
==================== ================================================ =========
awaiting_completion  Visit not completed (draft, or a legacy invoice  no
                     finalized at the desk before the visit), or the
                     patient was never seen (appointment, no visit)
ready_for_payment    Finalized (ISSUED), visit completed, balance > 0  yes
partially_paid       PARTIALLY_PAID, visit completed                  yes
paid                 PAID (or ISSUED with nothing left to collect)    no
no_charge            Finalized at zero total (nothing billable)       no
refunded             REFUNDED                                         no
needs_reissue        Visit completed, no active invoice: its invoice  no
                     was voided (INVOICE_VOIDED) or never created
                     (NO_INVOICE, a failure)
voided               Invoice-level only: this invoice is VOIDED.      no
                     ``active_invoice_id`` names its replacement, if any
==================== ================================================ =========

An invoice belongs to a visit through ``visit_id`` *or* through the visit's
appointment (``appointment_id``): legacy invoices finalized at the desk before the
visit existed were never given the visit's id (the BIL-18 root cause), so a
lookup by ``visit_id`` alone misses them.
"""

from dataclasses import dataclass, replace

from sqlalchemy import and_, exists, or_

from app.common.enums import InvoiceStatus, VoidRequestStatus

S = InvoiceStatus

AWAITING_COMPLETION = "awaiting_completion"
READY_FOR_PAYMENT = "ready_for_payment"
PARTIALLY_PAID = "partially_paid"
PAID = "paid"
NO_CHARGE = "no_charge"
REFUNDED = "refunded"
NEEDS_REISSUE = "needs_reissue"
VOIDED = "voided"

PAYABLE_STATES = {READY_FOR_PAYMENT, PARTIALLY_PAID}

# Why money cannot be taken, by reason code (the 409 INVOICE_NOT_PAYABLE message).
NOT_PAYABLE_MESSAGES = {
    "DRAFT_OPEN": "Awaiting visit completion: the invoice is still a draft",
    "DRAFT_AFTER_COMPLETION": "Awaiting visit completion: the invoice is still a draft",
    "NO_INVOICE_YET": "Awaiting visit completion: the invoice is still a draft",
    "FINALIZED_BEFORE_COMPLETION": "The visit is not completed",
    "NOT_SEEN": "The patient has not been seen: no completed visit for this appointment",
    "PAID": "The invoice is paid",
    "NOTHING_DUE": "The invoice has no balance to collect",
    "ZERO_TOTAL": "Nothing to collect: the invoice was finalized at zero",
    "REFUNDED": "The invoice is refunded",
    "VOIDED": "The invoice is voided",
    "REPLACED": "The invoice is voided and was replaced by a reissued invoice",
    "NOT_ACTIVE": "Another invoice is the active bill for this visit",
}


@dataclass(frozen=True)
class BillingState:
    billing_state: str
    reason_code: str
    active_invoice_id: object = None  # UUID or None
    visit_id: object = None
    payable: bool = False
    void_pending: bool = False

    def as_dict(self):
        return {
            "billing_state": self.billing_state,
            "reason_code": self.reason_code,
            "active_invoice_id": str(self.active_invoice_id) if self.active_invoice_id else None,
            "visit_id": str(self.visit_id) if self.visit_id else None,
            "payable": self.payable,
            "void_pending": self.void_pending,
        }

    @property
    def message(self):
        """Why this invoice is not payable (None when it is)."""
        if self.payable:
            return None
        return NOT_PAYABLE_MESSAGES.get(self.reason_code, "The invoice is not payable")


def _visit_links(visit):
    from app.billing.models import Invoice

    clauses = [Invoice.visit_id == visit.id]
    if visit.appointment_id:
        clauses.append(Invoice.appointment_id == visit.appointment_id)
    return or_(*clauses)


def invoices_of_visit(visit):
    """Every invoice billing this visit, newest first (any status)."""
    from app.billing.models import Invoice

    return (
        Invoice.query.filter(_visit_links(visit))
        .order_by(Invoice.created_at.desc(), Invoice.id.desc())
        .all()
    )


def active_invoice_of_visit(visit):
    """The visit's one non-voided invoice (at most one: uq_invoices_active_*)."""
    return next((item for item in invoices_of_visit(visit) if item.status != S.VOIDED), None)


def _void_pending(invoice):
    from app.billing.models import VoidRequest

    return (
        VoidRequest.query.filter_by(invoice_id=invoice.id, status=VoidRequestStatus.PENDING).first()
        is not None
    )


def _from_status(invoice, visit_id=None):
    """State of a finalized, active invoice whose patient was seen (or that has no
    encounter at all: legacy standalone invoices)."""
    status = invoice.status
    if status == S.PARTIALLY_PAID:
        state, code = PARTIALLY_PAID, "BALANCE_DUE"
    elif status == S.ISSUED:
        if int(invoice.balance_minor or 0) > 0:
            state, code = READY_FOR_PAYMENT, "FINALIZED"
        elif int(invoice.total_minor or 0) == 0:
            state, code = NO_CHARGE, "ZERO_TOTAL"
        else:
            state, code = PAID, "NOTHING_DUE"
    elif status == S.PAID:
        state, code = PAID, "PAID"
    elif status == S.REFUNDED:
        state, code = REFUNDED, "REFUNDED"
    else:  # DRAFT without an encounter
        state, code = AWAITING_COMPLETION, "DRAFT_OPEN"
    return BillingState(
        state,
        code,
        active_invoice_id=invoice.id,
        visit_id=visit_id,
        payable=state in PAYABLE_STATES,
        void_pending=_void_pending(invoice),
    )


def visit_billing_state(visit, invoices=None):
    """The billing state of a visit. ``payable`` refers to its active invoice."""
    invoices = invoices_of_visit(visit) if invoices is None else invoices
    active = next((item for item in invoices if item.status != S.VOIDED), None)
    if visit.completed_at is None:
        if active is None:
            code = "NO_INVOICE_YET"
        elif active.status == S.DRAFT:
            code = "DRAFT_OPEN"
        else:
            code = "FINALIZED_BEFORE_COMPLETION"
        return BillingState(
            AWAITING_COMPLETION,
            code,
            active_invoice_id=active.id if active else None,
            visit_id=visit.id,
        )
    if active is None:
        return BillingState(
            NEEDS_REISSUE,
            "INVOICE_VOIDED" if invoices else "NO_INVOICE",
            visit_id=visit.id,
        )
    if active.status == S.DRAFT:
        # Legacy only: a completed visit whose draft was never finalized.
        return BillingState(
            AWAITING_COMPLETION, "DRAFT_AFTER_COMPLETION", active.id, visit_id=visit.id
        )
    return _from_status(active, visit_id=visit.id)


def invoice_billing_state(invoice):
    """The billing state as seen from one invoice; ``payable`` is about this invoice."""
    from app.billing.lifecycle import encounter_of
    from app.billing.models import Invoice

    visit, appointment = encounter_of(invoice)
    if invoice.status == S.VOIDED:
        replacement = Invoice.query.filter_by(replaces_invoice_id=invoice.id).first()
        active_id = None
        if visit is not None:
            active = active_invoice_of_visit(visit)
            active_id = active.id if active else None
        elif replacement is not None and replacement.status != S.VOIDED:
            active_id = replacement.id
        return BillingState(
            VOIDED,
            "REPLACED" if replacement is not None else "VOIDED",
            active_invoice_id=active_id,
            visit_id=visit.id if visit else None,
        )
    if visit is not None:
        state = visit_billing_state(visit)
        if state.active_invoice_id != invoice.id:
            # Only possible on data predating uq_invoices_active_*: reported by
            # invoice_rule_violations; never payable.
            return replace(state, reason_code="NOT_ACTIVE", payable=False)
        return state
    if appointment is not None:
        return BillingState(
            AWAITING_COMPLETION,
            "DRAFT_OPEN" if invoice.status == S.DRAFT else "NOT_SEEN",
            active_invoice_id=invoice.id,
        )
    return _from_status(invoice)


def payable_invoice_clause():
    """SQL filter equal to ``invoice_billing_state(invoice).payable``, for list
    queries. tests/test_billing_state.py checks the two agree on every row."""
    from app.billing.models import Invoice
    from app.clinical_records.models import Visit

    completed_visit = exists().where(
        Visit.completed_at.isnot(None),
        or_(
            Visit.id == Invoice.visit_id,
            and_(
                Invoice.appointment_id.isnot(None), Visit.appointment_id == Invoice.appointment_id
            ),
        ),
    )
    no_encounter = and_(Invoice.visit_id.is_(None), Invoice.appointment_id.is_(None))
    return and_(
        or_(
            Invoice.status == S.PARTIALLY_PAID,
            and_(Invoice.status == S.ISSUED, Invoice.balance_minor > 0),
        ),
        or_(no_encounter, completed_visit),
    )


def needs_reissue_visits_query():
    """Completed visits with no active (non-voided) invoice, newest first."""
    from app.billing.models import Invoice
    from app.clinical_records.models import Visit

    active = exists().where(
        Invoice.status != S.VOIDED,
        or_(
            Invoice.visit_id == Visit.id,
            and_(Visit.appointment_id.isnot(None), Invoice.appointment_id == Visit.appointment_id),
        ),
    )
    return Visit.query.filter(Visit.completed_at.isnot(None), ~active).order_by(
        Visit.completed_at.desc()
    )
