"""Lab orders, clearance and specimens (LAB-6 to LAB-9, LAB-18; phase 2).

Order lifecycle: a doctor builds a draft, then signs it. Signing pins every
item to an approved catalog version, creates the order's own invoice
(finalized at once, priced from the effective-dated price list) and creates the
specimens to collect, one per specimen type. Clearance then decides whether the
lab may collect: paid, exempt (credit patient or SHA cover) or an audited STAT
override. Uncleared orders are locked.

Every status change goes through ``_set_item_status`` or ``_set_specimen_status``,
which refuse transitions outside the tables below and timestamp each step.
"""

from collections import OrderedDict
from datetime import datetime

from flask import current_app

from app.common.audit import record_audit
from app.common.base import as_utc, utcnow
from app.common.enums import Role
from app.common.errors import conflict, forbidden, not_found, unprocessable
from app.common.locking import lock_row
from app.common.sequences import next_sequence_value
from app.common.time import hospital_today, hospital_tz
from app.extensions import db
from app.lab import engine
from app.lab.models import LabPanel, LabSpecimenType, LabTest
from app.lab.order_models import (
    REJECTION_CODES,
    Clearance,
    ItemStatus,
    LabOrder,
    LabOrderItem,
    OrderStatus,
    Specimen,
    SpecimenStatus,
)
from app.lab.stage_constants import ITEM_STATUS_STAGE, SPECIMEN_STATUS_STAGE, Stage
from app.lab.stage_events import record_stage_event
from app.lab.stage_tat import expected_ready_at as calculate_expected_ready_at

MIN_JUSTIFICATION = 10
MIN_REASON = 5
RESTRICTED_NAME = "Restricted test"

# Item transitions (server-enforced). Phase 3 adds results entered (submitted for
# verification), the return to the technician, and verified (verified and
# released). Amended stays reserved for phase 4.
ITEM_TRANSITIONS = {
    ItemStatus.ORDERED: {ItemStatus.CLEARED_FOR_LAB, ItemStatus.CANCELLED},
    ItemStatus.CLEARED_FOR_LAB: {ItemStatus.SAMPLE_COLLECTED, ItemStatus.CANCELLED},
    # A rejected specimen sends its items back to awaiting (re)collection.
    ItemStatus.SAMPLE_COLLECTED: {ItemStatus.SAMPLE_RECEIVED, ItemStatus.CLEARED_FOR_LAB},
    ItemStatus.SAMPLE_RECEIVED: {ItemStatus.IN_PROCESSING, ItemStatus.CLEARED_FOR_LAB},
    ItemStatus.IN_PROCESSING: {ItemStatus.CLEARED_FOR_LAB, ItemStatus.RESULTS_ENTERED},
    ItemStatus.RESULTS_ENTERED: {ItemStatus.IN_PROCESSING, ItemStatus.VERIFIED},
    # Phase 4: a verified result may receive an amendment version.
    ItemStatus.VERIFIED: {ItemStatus.AMENDED},
    ItemStatus.AMENDED: set(),
    ItemStatus.CANCELLED: set(),
}
SPECIMEN_TRANSITIONS = {
    SpecimenStatus.AWAITING_COLLECTION: {SpecimenStatus.COLLECTED, SpecimenStatus.CANCELLED},
    SpecimenStatus.COLLECTED: {SpecimenStatus.RECEIVED, SpecimenStatus.REJECTED},
    SpecimenStatus.RECEIVED: {SpecimenStatus.IN_PROCESSING, SpecimenStatus.REJECTED},
    SpecimenStatus.IN_PROCESSING: {SpecimenStatus.REJECTED},
    SpecimenStatus.REJECTED: set(),
    SpecimenStatus.CANCELLED: set(),
}
_ITEM_TIMESTAMP = {
    ItemStatus.CLEARED_FOR_LAB: "cleared_at",
    ItemStatus.SAMPLE_COLLECTED: "collected_at",
    ItemStatus.SAMPLE_RECEIVED: "received_at",
    ItemStatus.IN_PROCESSING: "processing_at",
    ItemStatus.RESULTS_ENTERED: "results_entered_at",
    ItemStatus.VERIFIED: "verified_at",
    ItemStatus.CANCELLED: "cancelled_at",
}
BEFORE_COLLECTION = (ItemStatus.ORDERED, ItemStatus.CLEARED_FOR_LAB)
_UNSET = object()


# --- helpers --------------------------------------------------------------------------


def _iso(value):
    return as_utc(value).isoformat() if isinstance(value, datetime) else value


def _uuid(value, field="id"):
    from uuid import UUID

    try:
        return value if isinstance(value, UUID) else UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise unprocessable("Invalid id", {field: ["Not a valid id"]}) from exc


def _text(data, field, minimum):
    value = (data.get(field) or "").strip() if isinstance(data.get(field), str) else ""
    if len(value) < minimum:
        raise unprocessable(
            f"A {field.replace('_', ' ')} is required",
            {field: [f"Write at least {minimum} characters"]},
        )
    return value


def doctor_for(user):
    from app.scheduling.models import DoctorProfile

    if user is None or user.role != Role.DOCTOR:
        return None
    return DoctorProfile.query.filter_by(user_id=user.id).first()


def _is_own(order, user):
    from app.lab.access import can_act_for_order

    return (
        user is not None and user.role == Role.DOCTOR and can_act_for_order(user, order, "manage")
    )


def can_see_sensitive(order, user):
    from app.lab.access import can_act_for_order

    return can_act_for_order(user, order, "sensitive")


def get_order_or_404(order_id):
    order = db.session.get(LabOrder, _uuid(order_id))
    if order is None:
        raise not_found("Lab order not found")
    return order


def get_order_for(order_id, user, action="view"):
    """The order, if this user may see/act on it (including active delegates)."""
    from app.common.audit import record_audit
    from app.lab.access import can_act_for_order, delegation_acting_for

    order = get_order_or_404(order_id)
    if not can_act_for_order(user, order, action):
        raise not_found("Lab order not found")
    if user.role == Role.DOCTOR and action in {"view", "review", "share", "unshare"}:
        delegation = delegation_acting_for(user, order, "sensitive")
        if delegation is not None and any(item.is_sensitive for item in order.items):
            record_audit(
                "lab.sensitive_result_view",
                "lab_order",
                order.id,
                actor=user,
                after={
                    "on_behalf_of": str(delegation.delegator_id),
                    "delegation_id": str(delegation.id),
                },
            )
            db.session.commit()
    return order


def get_specimen_or_404(specimen_id):
    specimen = db.session.get(Specimen, _uuid(specimen_id))
    if specimen is None:
        raise not_found("Specimen not found")
    return specimen


def _lock_order(order):
    lock_row(LabOrder, order.id)
    db.session.refresh(order)
    return order


SYSTEM_ACTOR = "SYSTEM"


def _actor_fields(actor, trigger=None):
    """Audit actor for a lab change: the user, or ``SYSTEM`` when the change is
    automatic. Never empty (UAT K-2). ``trigger`` (what caused it, for example
    a payment) is added to the entry as ``triggered_by``."""
    fields = {"actor": actor}
    if actor is None:
        fields["actor_role"] = SYSTEM_ACTOR
    return fields, ({"triggered_by": trigger} if trigger else {})


def _set_item_status(
    item,
    new_status,
    actor=None,
    when=None,
    stamp=True,
    trigger=None,
    *,
    event_stage=_UNSET,
    reason_code=None,
):
    """``stamp=False`` keeps the step's first timestamp (a return to the
    technician must not rewrite when processing started). Without an actor the
    change is recorded as made by the system."""
    allowed = ITEM_TRANSITIONS.get(item.status, set())
    if new_status not in allowed:
        raise conflict(
            f"A lab item cannot move from {item.status} to {new_status}",
            {"code": "INVALID_LAB_TRANSITION", "from": item.status, "to": new_status},
        )
    when = when or utcnow()
    before = item.status
    item.status = new_status
    item.status_changed_at = when
    column = _ITEM_TIMESTAMP.get(new_status)
    if column and stamp:
        setattr(item, column, when)
    who, extra = _actor_fields(actor, trigger)
    record_audit(
        "lab.item_status",
        "lab_order_item",
        item.id,
        **who,
        before={"status": before},
        after={"status": new_status, "order_id": str(item.order_id), "at": _iso(when), **extra},
    )
    if event_stage is _UNSET:
        event_stage = ITEM_STATUS_STAGE.get(new_status)
    if event_stage is not None:
        record_stage_event(
            item,
            event_stage,
            occurred_at=when,
            actor=actor,
            specimen_id=item.specimen_id,
            reason_code=reason_code,
        )


def _set_specimen_status(specimen, new_status, *, actor=None, when=None, reason_code=None):
    allowed = SPECIMEN_TRANSITIONS.get(specimen.status, set())
    if new_status not in allowed:
        raise conflict(
            f"A specimen cannot move from {specimen.status} to {new_status}",
            {"code": "INVALID_SPECIMEN_TRANSITION", "from": specimen.status, "to": new_status},
        )
    specimen.status = new_status
    stage = SPECIMEN_STATUS_STAGE.get(new_status)
    if stage is not None:
        moment = when or utcnow()
        for item in _specimen_items(specimen):
            record_stage_event(
                item,
                stage,
                occurred_at=moment,
                actor=actor,
                specimen_id=specimen.id,
                reason_code=reason_code,
            )


def refresh_order_status(order):
    """The order's status is the least advanced status of its live items."""
    if order.status == OrderStatus.DRAFT:
        return order
    live = [item.status for item in order.items if item.status != ItemStatus.CANCELLED]
    if not live:
        order.status = ItemStatus.CANCELLED
        return order
    ranked = [status for status in ItemStatus.PROGRESS if status in live]
    order.status = ranked[0] if ranked else live[0]
    return order


# --- catalog resolution ---------------------------------------------------------------


def _approved_version(item_type, item_id, version_number):
    from app.lab.models import LabCatalogVersion

    return LabCatalogVersion.query.filter_by(
        item_type=item_type, item_id=item_id, version_number=version_number
    ).first()


def _item_from_test(test, version, panel=None, panel_version=None):
    snapshot = version.snapshot or {}
    specimen = snapshot.get("specimen_type") or {}
    specimen_row = (
        db.session.get(LabSpecimenType, _uuid(specimen["id"])) if specimen.get("id") else None
    )
    if specimen_row is None:
        raise conflict(
            f"{snapshot.get('name', test.name)} has no specimen type in its approved version",
            {"code": "LAB_TEST_NO_SPECIMEN"},
        )
    return LabOrderItem(
        test_id=test.id,
        catalog_version_id=version.id,
        version_number=version.version_number,
        panel_id=panel.id if panel else None,
        panel_version_id=panel_version.id if panel_version else None,
        code=snapshot.get("code") or test.code,
        name=snapshot.get("name") or test.name,
        specimen_type_code=specimen_row.code,
        specimen_type_name=specimen.get("name") or specimen_row.name,
        container=specimen.get("container"),
        is_sensitive=bool(snapshot.get("is_sensitive"))
        or bool(panel_version and (panel_version.snapshot or {}).get("is_sensitive")),
        status=ItemStatus.ORDERED,
    )


NO_PRICE_HINT = "An administrator must link this test to a priced service"


def _no_price(name, kind, item_id):
    return conflict(
        f"{name} has no price configured, so it cannot be ordered",
        {
            "code": "LAB_TEST_NO_PRICE" if kind == "test" else "LAB_PANEL_NO_PRICE",
            f"{kind}_id": str(item_id),
            "hint": NO_PRICE_HINT
            if kind == "test"
            else "An administrator must link this panel to a priced service",
        },
    )


def _orderable_test(test_id, require_price=True):
    """An approved, active test; priced too unless it is billed through its panel
    (POT-1: an unpriced test is never accepted on an order)."""
    from app.lab.service import is_priced

    test = db.session.get(LabTest, _uuid(test_id))
    if test is None:
        raise not_found("Lab test not found")
    if not test.is_active or test.current_version_number is None:
        raise conflict(
            f"{test.name} is not orderable: only approved, active tests can be ordered",
            {"code": "LAB_NOT_ORDERABLE"},
        )
    if require_price and not is_priced(test):
        raise _no_price(test.name, "test", test.id)
    return test


def _resolve_items(kind, item_id):
    """New (unsaved) items for a test or a panel, pinned to approved versions."""
    if kind == "test":
        test = _orderable_test(item_id)
        version = _approved_version("test", test.id, test.current_version_number)
        return [_item_from_test(test, version)]
    if kind != "panel":
        raise unprocessable("Invalid kind", {"kind": ["Use test or panel"]})
    panel = db.session.get(LabPanel, _uuid(item_id))
    if panel is None:
        raise not_found("Lab panel not found")
    if not panel.is_active or panel.current_version_number is None:
        raise conflict(
            f"{panel.name} is not orderable: only approved, active panels can be ordered",
            {"code": "LAB_NOT_ORDERABLE"},
        )
    from app.lab.service import is_priced

    # A panel is billed at its own price, not its members' prices.
    if not is_priced(panel):
        raise _no_price(panel.name, "panel", panel.id)
    panel_version = _approved_version("panel", panel.id, panel.current_version_number)
    items = []
    for member in (panel_version.snapshot or {}).get("members", []):
        test = _orderable_test(member["test_id"], require_price=False)
        # The member version pinned by the panel's approval (else the current one).
        number = member.get("version_number") or test.current_version_number
        version = _approved_version("test", test.id, number)
        if version is None:
            raise conflict(f"{test.name} has no approved version", {"code": "LAB_NOT_ORDERABLE"})
        items.append(_item_from_test(test, version, panel, panel_version))
    if not items:
        raise conflict(f"{panel.name} has no member tests", {"code": "LAB_NOT_ORDERABLE"})
    return items


# --- drafts ---------------------------------------------------------------------------


def _visit_for_doctor(visit_id, user):
    from app.clinical_records.models import Visit

    visit = db.session.get(Visit, _uuid(visit_id, "visit_id"))
    doctor = doctor_for(user)
    if visit is None or doctor is None or visit.doctor_id != doctor.id:
        # Never reveal another doctor's visit.
        raise not_found("Visit not found")
    return visit, doctor


def _priority(value):
    value = value or "routine"
    if value not in ("routine", "stat"):
        raise unprocessable("Invalid priority", {"priority": ["Use routine or stat"]})
    return value


# --- pregnancy status (UAT round 2) ---------------------------------------------------


def patient_age_years(patient, on_date=None):

    birth = getattr(patient, "date_of_birth", None)
    on_date = on_date or hospital_today()
    if birth is None or birth > on_date:
        return None
    return engine.age_parts(birth, on_date)["years"]


def patient_sex(patient):
    raw = getattr(getattr(patient, "sex", None), "value", None) or ""
    return raw.lower() if raw in ("MALE", "FEMALE") else "unknown"


def pregnancy_applicable(patient):
    """Female and aged 12 to 55 today (``engine.PREGNANCY_AGE_BAND``)."""

    return engine.pregnancy_applicable(patient_sex(patient), patient_age_years(patient))


def pregnancy_required(order):
    """The doctor must choose a status before signing: the patient is in the
    pregnancy group and a test on the order has a pregnancy-specific range or a
    formula that reads ``pregnant`` (from its pinned approved version)."""
    from app.lab.models import LabCatalogVersion

    if not pregnancy_applicable(order.patient):
        return False
    for item in order.items:
        version = db.session.get(LabCatalogVersion, item.catalog_version_id)
        if version is not None and engine.pregnancy_sensitive(version.snapshot):
            return True
    return False


def _pregnancy_choice(order, value):
    """Validate the doctor's choice for this order's patient (None: not chosen)."""

    if value in (None, ""):
        return None
    if value not in engine.PREGNANCY_STATUSES:
        raise unprocessable(
            "Invalid pregnancy status", {"pregnancy_status": ["Use yes, no or unknown"]}
        )
    if not pregnancy_applicable(order.patient):
        low, high = engine.PREGNANCY_AGE_BAND
        raise unprocessable(
            "Pregnancy status does not apply to this patient",
            {"pregnancy_status": [f"Only for female patients aged {low} to {high}"]},
        )
    return value


def order_context(visit_id, actor):
    """What the order form needs before a draft exists (the visit's patient)."""

    from app.patients.models import PatientProfile

    visit, _ = _visit_for_doctor(visit_id, actor)
    patient = db.session.get(PatientProfile, visit.patient_id)
    from app.trends.service import active_pregnancy

    pregnancy = active_pregnancy(patient.id)
    return {
        "pregnancy_applicable": pregnancy_applicable(patient),
        "pregnancy_age_band": list(engine.PREGNANCY_AGE_BAND),
        # A current pregnancy suggests "yes", but the doctor still chooses it
        # explicitly on the order form (never applied silently).
        "pregnancy_suggested_status": "yes" if pregnancy is not None else None,
    }


def change_pregnancy_status(order, data, actor):
    """After signing: the ordering doctor changes the status with a reason
    (audited). Items already released keep the status their results used; an
    item awaiting verification must be returned to the lab first."""
    if not _is_own(order, actor):
        raise forbidden("Only the ordering doctor can change the pregnancy status")
    if order.status == OrderStatus.DRAFT:
        raise conflict(
            "Set the pregnancy status on the draft before signing",
            {"code": "LAB_ORDER_NOT_SIGNED"},
        )
    if order.status == ItemStatus.CANCELLED:
        raise conflict("This order is cancelled", {"code": "LAB_ORDER_CANCELLED"})
    _lock_order(order)
    value = _pregnancy_choice(order, data.get("pregnancy_status"))
    if value is None:
        raise unprocessable(
            "Choose a pregnancy status", {"pregnancy_status": ["Use yes, no or unknown"]}
        )
    reason = _text(data, "reason", MIN_REASON)
    if value == order.pregnancy_status:
        raise conflict("The pregnancy status is already set to that", {"code": "LAB_UNCHANGED"})
    if any(item.status == ItemStatus.RESULTS_ENTERED for item in order.items):
        raise conflict(
            "Results are awaiting verification: ask the lab to return the test first",
            {"code": "LAB_PREGNANCY_LOCKED"},
        )
    before = order.pregnancy_status
    order.pregnancy_status = value
    changed = []
    for item in order.items:
        if item.status in (ItemStatus.VERIFIED, ItemStatus.CANCELLED):
            continue
        item.pregnancy_status = value
        changed.append(str(item.id))
    record_audit(
        "lab.pregnancy_status_changed",
        "lab_order",
        order.id,
        actor=actor,
        before={"pregnancy_status": before},
        after={"pregnancy_status": value, "reason": reason, "items": changed},
    )
    db.session.commit()
    return order


def create_draft(data, actor):
    visit, doctor = _visit_for_doctor(data.get("visit_id"), actor)
    order = LabOrder(
        visit_id=visit.id,
        patient_id=visit.patient_id,
        ordering_doctor_id=doctor.id,
        ordered_by_id=actor.id,
        priority=_priority(data.get("priority")),
        clinical_notes=(data.get("clinical_notes") or "").strip() or None,
        status=OrderStatus.DRAFT,
        clearance=Clearance.NOT_CLEARED,
    )
    db.session.add(order)
    db.session.flush()
    order.pregnancy_status = _pregnancy_choice(order, data.get("pregnancy_status"))
    for entry in data.get("items") or []:
        _add_items(order, entry)
    record_audit(
        "lab.order_draft",
        "lab_order",
        order.id,
        actor=actor,
        after={
            "visit_id": str(visit.id),
            "priority": order.priority,
            "pregnancy_status": order.pregnancy_status,
        },
    )
    db.session.commit()
    return order


def _draft_for_doctor(order, actor):
    if not _is_own(order, actor):
        raise forbidden("Only the ordering doctor can change this order")
    if order.status != OrderStatus.DRAFT:
        raise conflict("A signed order cannot be changed", {"code": "LAB_ORDER_SIGNED"})


def update_draft(order, data, actor):
    _draft_for_doctor(order, actor)
    if "priority" in data:
        order.priority = _priority(data.get("priority"))
    if "clinical_notes" in data:
        order.clinical_notes = (data.get("clinical_notes") or "").strip() or None
    if "pregnancy_status" in data:
        order.pregnancy_status = _pregnancy_choice(order, data.get("pregnancy_status"))
    db.session.commit()
    return order


def _add_items(order, entry):
    if not isinstance(entry, dict):
        raise unprocessable("Invalid item", {"items": ["Use {kind, id}"]})
    existing = {item.test_id for item in order.items}
    added = []
    for item in _resolve_items(entry.get("kind"), entry.get("id")):
        if item.test_id in existing:
            continue  # already ordered (directly or through another panel)
        item.order_id = order.id
        db.session.add(item)
        order.items.append(item)
        existing.add(item.test_id)
        added.append(item)
    if not added:
        raise conflict("Those tests are already on this order", {"code": "LAB_DUPLICATE_ITEM"})
    db.session.flush()
    return added


def add_items(order, data, actor):
    _draft_for_doctor(order, actor)
    _add_items(order, data)
    db.session.commit()
    return order


def remove_item(order, item_id, actor):
    _draft_for_doctor(order, actor)
    item = next((row for row in order.items if row.id == _uuid(item_id)), None)
    if item is None:
        raise not_found("Item not found")
    # Removing a panel member removes the whole panel (panels are ordered whole).
    doomed = [row for row in order.items if item.panel_id and row.panel_id == item.panel_id] or [
        item
    ]
    for row in doomed:
        order.items.remove(row)
        db.session.delete(row)
    db.session.commit()
    return order


# --- signing: invoice, specimens, clearance -------------------------------------------


def _price_for(item):
    """The service and price billing this item: its panel's when it came from a
    panel (one line per panel), else the test's own. Last-resort guard at signing."""
    from app.scheduling.models import Service
    from app.scheduling.service import current_price

    if item.panel_id:
        owner, kind = db.session.get(LabPanel, item.panel_id), "panel"
    else:
        owner, kind = db.session.get(LabTest, item.test_id), "test"
    service = db.session.get(Service, owner.service_id) if owner.service_id else None
    price = current_price(service.id) if service is not None and service.is_active else None
    if price is None:
        raise _no_price(owner.name if kind == "panel" else item.name, kind, owner.id)
    return service, price


def _create_invoice(order, actor):
    from app.billing.models import Invoice, InvoiceLine
    from app.billing.service import finalize_invoice
    from app.common.enums import InvoiceStatus

    invoice = Invoice(
        patient_id=order.patient_id,
        lab_order_id=order.id,
        issued_by_id=actor.id,
        status=InvoiceStatus.DRAFT,
    )
    db.session.add(invoice)
    db.session.flush()
    panel_lines = {}
    for item in order.items:
        if item.panel_id and item.panel_id in panel_lines:
            # One line per panel: its members share it.
            item.invoice_line_id = panel_lines[item.panel_id].id
            continue
        service, price = _price_for(item)
        if item.panel_id:
            members = [row for row in order.items if row.panel_id == item.panel_id]
            sensitive = any(row.is_sensitive for row in members)
            name = db.session.get(LabPanel, item.panel_id).name
        else:
            sensitive, name = item.is_sensitive, item.name
        line = InvoiceLine(
            invoice_id=invoice.id,
            service_id=service.id,
            # Generic billing views never show a sensitive test's name.
            description=("Laboratory test (restricted)" if sensitive else f"Lab: {name}")[:255],
            service_code=None if sensitive else service.code,
            quantity=1,
            unit_price_minor=int(price.amount_minor),
            line_total_minor=int(price.amount_minor),
        )
        db.session.add(line)
        db.session.flush()
        item.invoice_line_id = line.id
        if item.panel_id:
            panel_lines[item.panel_id] = line
    db.session.refresh(invoice)
    # Finalized at signing (BIL-17): number, frozen prices, posted totals.
    return finalize_invoice(invoice, actor, commit=False)


def _create_specimens(order):
    groups = OrderedDict()
    for item in order.items:
        if item.status == ItemStatus.CANCELLED:
            continue
        groups.setdefault(item.specimen_type_code, []).append(item)
    for code, items in groups.items():
        specimen = Specimen(
            order_id=order.id,
            specimen_type_code=code,
            specimen_type_name=items[0].specimen_type_name,
            container=items[0].container,
            status=SpecimenStatus.AWAITING_COLLECTION,
        )
        db.session.add(specimen)
        db.session.flush()
        for item in items:
            item.specimen_id = specimen.id


def sign_order(order, actor):
    _draft_for_doctor(order, actor)
    _lock_order(order)
    if order.status != OrderStatus.DRAFT:
        raise conflict("This order is already signed", {"code": "LAB_ORDER_SIGNED"})
    if not order.items:
        raise unprocessable("Add at least one test", {"items": ["The order is empty"]})
    # Re-check before changing anything: every item must still be approved,
    # active and priced at signing.
    for item in order.items:
        _orderable_test(item.test_id, require_price=item.panel_id is None)
        _price_for(item)
    # UAT round 2: a deliberate pregnancy status when a test depends on it, and
    # TRD-11: confirm/change the status suggested by an active pregnancy record.
    if pregnancy_applicable(order.patient):
        from app.trends.service import active_pregnancy

        suggested = active_pregnancy(order.patient_id) is not None
        if order.pregnancy_status is None and (pregnancy_required(order) or suggested):
            if suggested:
                message = (
                    "Confirm or change the pregnancy status (yes, no or unknown) before "
                    "signing: an active pregnancy record suggests Pregnant"
                )
            else:
                message = (
                    "Choose the pregnancy status (yes, no or unknown) before signing: "
                    "a test on this order has pregnancy-specific ranges or calculations"
                )
            raise conflict(message, {"code": "LAB_PREGNANCY_STATUS_REQUIRED"})
        pregnancy = order.pregnancy_status or "unknown"
    else:
        pregnancy = "not_applicable"
    now = utcnow()
    order.signed_at = now
    order.status = ItemStatus.ORDERED
    order.pregnancy_status = pregnancy
    for item in order.items:
        item.status_changed_at = now
        item.pregnancy_status = pregnancy
        record_stage_event(item, Stage.ORDERED, occurred_at=now, actor=actor)
    invoice = _create_invoice(order, actor)
    _create_specimens(order)
    record_audit(
        "lab.order_signed",
        "lab_order",
        order.id,
        actor=actor,
        after={
            "priority": order.priority,
            "items": [
                {"test_id": str(i.test_id), "version": i.version_number} for i in order.items
            ],
            "invoice_id": str(invoice.id),
            "invoice_number": invoice.invoice_number,
            "total_minor": invoice.total_minor,
            "pregnancy_status": order.pregnancy_status,
        },
    )
    refresh_clearance(
        order,
        actor=actor,
        invoice=invoice,
        trigger={
            "type": "order_signed",
            "id": str(order.id),
            "reference": str(order.id)[:8].upper(),
        },
    )
    db.session.commit()
    _after_sign_notifications(order)
    return order


# --- clearance ------------------------------------------------------------------------


def order_invoice(order):
    from app.billing.models import Invoice
    from app.common.enums import InvoiceStatus

    return (
        Invoice.query.filter(
            Invoice.lab_order_id == order.id, Invoice.status != InvoiceStatus.VOIDED
        )
        .order_by(Invoice.created_at.desc())
        .first()
    )


def _sha_cover(invoice):
    """SHA verified and an approved (or, in simulated mode, submitted) claim covers it."""
    from app.claims.models import Claim, EligibilityCheck
    from app.common.enums import ClaimStatus, EligibilityStatus

    statuses = [ClaimStatus.APPROVED, ClaimStatus.PAID]
    if current_app.config.get("SHA_MODE", "simulated") != "http":
        statuses += [ClaimStatus.SUBMITTED, ClaimStatus.UNDER_REVIEW]
    claims = Claim.query.filter(Claim.invoice_id == invoice.id, Claim.status.in_(statuses)).all()
    if not claims:
        return None
    verified = (
        EligibilityCheck.query.filter_by(patient_id=invoice.patient_id)
        .order_by(EligibilityCheck.checked_at.desc())
        .first()
    )
    if verified is None or verified.status != EligibilityStatus.ACTIVE:
        return None
    covered = sum(int(c.approved_amount_minor or c.claimed_amount_minor) for c in claims)
    if covered + int(invoice.amount_paid_minor or 0) < int(invoice.total_minor):
        return None
    return claims[0]


def _clear_items(order, actor, when, trigger=None):
    for item in order.items:
        if item.status == ItemStatus.ORDERED:
            _set_item_status(
                item, ItemStatus.CLEARED_FOR_LAB, actor=actor, when=when, trigger=trigger
            )
    refresh_order_status(order)


def _set_clearance(order, value, reason, actor, trigger=None):
    before = order.clearance
    when = utcnow()
    order.clearance = value
    order.clearance_reason = reason
    order.cleared_at = when
    who, extra = _actor_fields(actor, trigger)
    record_audit(
        "lab.clearance",
        "lab_order",
        order.id,
        **who,
        before={"clearance": before},
        after={"clearance": value, "reason": reason, "at": _iso(when), **extra},
    )
    _clear_items(order, actor, when, trigger)


def refresh_clearance(order, actor=None, invoice=None, trigger=None):
    """Re-evaluate clearance. It only ever moves up (never auto-revoked); an
    override becomes ``cleared`` once the invoice is paid. Runs inside the
    caller's transaction (a payment, a claim, or signing)."""
    from app.common.enums import InvoiceStatus

    if order.status in (OrderStatus.DRAFT, ItemStatus.CANCELLED):
        return order.clearance
    if order.clearance in (Clearance.CLEARED, Clearance.EXEMPT):
        return order.clearance
    invoice = invoice or order_invoice(order)
    if invoice is not None and invoice.status == InvoiceStatus.PAID:
        _set_clearance(order, Clearance.CLEARED, "Invoice paid in full", actor, trigger)
    elif order.clearance == Clearance.OVERRIDE:
        return order.clearance
    elif order.patient is not None and order.patient.is_credit_patient:
        _set_clearance(order, Clearance.EXEMPT, "Credit patient", actor, trigger)
    elif invoice is not None and _sha_cover(invoice) is not None:
        _set_clearance(order, Clearance.EXEMPT, "Covered by a verified SHA claim", actor, trigger)
    return order.clearance


def refresh_clearance_for_invoice(invoice, actor=None, trigger=None):
    """Billing hook: called from recompute_invoice and claim changes, with the
    user and the payment or claim that caused it (UAT K-2)."""
    if getattr(invoice, "lab_order_id", None) is None:
        return None
    order = db.session.get(LabOrder, invoice.lab_order_id)
    if order is None:
        return None
    return refresh_clearance(order, actor=actor, invoice=invoice, trigger=trigger)


def override_clearance(order, data, actor):
    justification = _text(data, "justification", MIN_JUSTIFICATION)
    if actor.role == Role.DOCTOR and not _is_own(order, actor):
        raise not_found("Lab order not found")
    _lock_order(order)
    if order.status == OrderStatus.DRAFT:
        raise conflict("Sign the order first", {"code": "LAB_ORDER_DRAFT"})
    if order.status == ItemStatus.CANCELLED:
        raise conflict("This order is cancelled", {"code": "LAB_ORDER_CANCELLED"})
    if order.clearance != Clearance.NOT_CLEARED:
        raise conflict(
            f"This order is already {order.clearance.replace('_', ' ')}",
            {"code": "LAB_ALREADY_CLEARED", "clearance": order.clearance},
        )
    order.override_by_id = actor.id
    order.override_justification = justification
    _set_clearance(
        order,
        Clearance.OVERRIDE,
        justification,
        actor,
        {"type": "override", "id": str(order.id), "reference": str(order.id)[:8].upper()},
    )
    record_audit(
        "lab.override",
        "lab_order",
        order.id,
        actor=actor,
        after={"justification": justification, "priority": order.priority},
    )
    db.session.commit()
    _notify_override(order, actor)
    return order


# --- cancellation ---------------------------------------------------------------------


def _check_cancel_rights(order, actor):
    if actor.role == Role.DOCTOR and not _is_own(order, actor):
        raise not_found("Lab order not found")
    if order.status == OrderStatus.DRAFT:
        raise conflict("Remove items from a draft instead", {"code": "LAB_ORDER_DRAFT"})


def _close_empty_specimens(order):
    for specimen in order.specimens:
        if specimen.status != SpecimenStatus.AWAITING_COLLECTION:
            continue
        live = [
            item
            for item in order.items
            if item.specimen_id == specimen.id and item.status != ItemStatus.CANCELLED
        ]
        if not live:
            _set_specimen_status(specimen, SpecimenStatus.CANCELLED)


def _cancel_item(item, reason, actor):
    if item.status not in BEFORE_COLLECTION:
        raise conflict(
            "Only items not yet collected can be cancelled",
            {"code": "LAB_ALREADY_COLLECTED", "status": item.status},
        )
    item.cancel_reason = reason
    item.cancelled_by_id = actor.id
    _set_item_status(item, ItemStatus.CANCELLED, actor=actor)


def cancel_item(order, item_id, data, actor):
    reason = _text(data, "reason", MIN_REASON)
    _check_cancel_rights(order, actor)
    _lock_order(order)
    item = next((row for row in order.items if row.id == _uuid(item_id)), None)
    if item is None:
        raise not_found("Item not found")
    _cancel_item(item, reason, actor)
    _close_empty_specimens(order)
    refresh_order_status(order)
    if order.status == ItemStatus.CANCELLED:
        _finish_order_cancel(order, reason, actor)
    record_audit(
        "lab.item_cancelled",
        "lab_order",
        order.id,
        actor=actor,
        after={"item_id": str(item.id), "test_id": str(item.test_id), "reason": reason},
    )
    db.session.commit()
    return order


def _finish_order_cancel(order, reason, actor):
    from app.billing.lifecycle import ALLOWED_TRANSITIONS, set_invoice_status
    from app.common.enums import InvoiceStatus

    order.cancel_reason = reason
    order.cancelled_at = utcnow()
    order.cancelled_by_id = actor.id
    invoice = order_invoice(order)
    # Nothing collected and nothing paid: the order's own invoice is voided.
    # Money already taken goes back through the existing refund workflow.
    if invoice is not None and int(invoice.amount_paid_minor or 0) == 0:
        if InvoiceStatus.VOIDED in ALLOWED_TRANSITIONS.get(invoice.status, set()):
            set_invoice_status(invoice, InvoiceStatus.VOIDED)
            invoice.void_reason = f"Lab order cancelled: {reason}"[:500]
            record_audit(
                "invoice.void",
                "invoice",
                invoice.id,
                actor=actor,
                after={"reason": invoice.void_reason, "lab_order_id": str(order.id)},
            )


def cancel_order(order, data, actor):
    reason = _text(data, "reason", MIN_REASON)
    _check_cancel_rights(order, actor)
    _lock_order(order)
    if order.status == ItemStatus.CANCELLED:
        raise conflict("This order is already cancelled", {"code": "LAB_ORDER_CANCELLED"})
    live = [item for item in order.items if item.status != ItemStatus.CANCELLED]
    if any(item.status not in BEFORE_COLLECTION for item in live):
        raise conflict(
            "A sample has been collected: the order can no longer be cancelled",
            {"code": "LAB_ALREADY_COLLECTED"},
        )
    for item in live:
        _cancel_item(item, reason, actor)
    _close_empty_specimens(order)
    refresh_order_status(order)
    _finish_order_cancel(order, reason, actor)
    record_audit(
        "lab.order_cancelled", "lab_order", order.id, actor=actor, after={"reason": reason}
    )
    db.session.commit()
    return order


# --- specimens ------------------------------------------------------------------------


def next_accession_id(now=None):
    """LAB-YYYYMMDD-NNNN, the sequence restarting each hospital day.

    The per-day counter row is locked (SELECT ... FOR UPDATE) and the column is
    unique, so concurrent collections can never share an ID.
    """
    day = hospital_today(now).strftime("%Y%m%d")
    return next_sequence_value(f"lab_accession:{day}", prefix=f"LAB-{day}-", width=4)


def _specimen_items(specimen):
    return [
        item
        for item in specimen.order.items
        if item.specimen_id == specimen.id and item.status != ItemStatus.CANCELLED
    ]


def _lock_specimen(specimen):
    lock_row(Specimen, specimen.id)
    db.session.refresh(specimen)
    _lock_order(specimen.order)
    return specimen


def collect_specimen(specimen, actor):
    _lock_specimen(specimen)
    order = specimen.order
    if order.clearance not in Clearance.COLLECTABLE:
        raise conflict(
            "This order is not cleared: collect payment, confirm an exemption or use a "
            "STAT override first",
            {"code": "LAB_NOT_CLEARED", "clearance": order.clearance},
        )
    if specimen.status != SpecimenStatus.AWAITING_COLLECTION:
        _set_specimen_status(specimen, SpecimenStatus.COLLECTED, actor=actor)  # raises the 409
    now = utcnow()
    # The ID first: the row must never be "collected" without one (DB check).
    specimen.accession_id = next_accession_id(now)
    _set_specimen_status(specimen, SpecimenStatus.COLLECTED, actor=actor, when=now)
    specimen.collected_by_id = actor.id
    specimen.collected_at = now
    for item in _specimen_items(specimen):
        _set_item_status(item, ItemStatus.SAMPLE_COLLECTED, actor=actor, when=now)
        item.expected_ready_at = calculate_expected_ready_at(item, now)
    refresh_order_status(order)
    record_audit(
        "lab.specimen_collected",
        "lab_specimen",
        specimen.id,
        actor=actor,
        after={"accession_id": specimen.accession_id, "at": _iso(now)},
    )
    db.session.commit()
    return specimen


def receive_specimen(specimen, actor):
    _lock_specimen(specimen)
    now = utcnow()
    _set_specimen_status(specimen, SpecimenStatus.RECEIVED, actor=actor, when=now)
    specimen.received_by_id = actor.id
    specimen.received_at = now
    for item in _specimen_items(specimen):
        _set_item_status(item, ItemStatus.SAMPLE_RECEIVED, actor=actor, when=now)
    refresh_order_status(specimen.order)
    record_audit(
        "lab.specimen_received",
        "lab_specimen",
        specimen.id,
        actor=actor,
        after={"accession_id": specimen.accession_id, "at": _iso(now)},
    )
    db.session.commit()
    return specimen


def process_specimen(specimen, actor):
    _lock_specimen(specimen)
    now = utcnow()
    _set_specimen_status(specimen, SpecimenStatus.IN_PROCESSING, actor=actor, when=now)
    specimen.processing_by_id = actor.id
    specimen.processing_at = now
    for item in _specimen_items(specimen):
        _set_item_status(item, ItemStatus.IN_PROCESSING, actor=actor, when=now)
    refresh_order_status(specimen.order)
    record_audit(
        "lab.specimen_processing",
        "lab_specimen",
        specimen.id,
        actor=actor,
        after={"accession_id": specimen.accession_id, "at": _iso(now)},
    )
    db.session.commit()
    return specimen


def reject_specimen(specimen, data, actor):
    code = data.get("code")
    if code not in REJECTION_CODES:
        raise unprocessable("Choose a rejection reason", {"code": [", ".join(REJECTION_CODES)]})
    detail = (data.get("reason") or "").strip() if isinstance(data.get("reason"), str) else ""
    if code == "other" and len(detail) < MIN_REASON:
        raise unprocessable(
            "Describe the reason", {"reason": [f"At least {MIN_REASON} characters"]}
        )
    _lock_specimen(specimen)
    now = utcnow()
    affected = _specimen_items(specimen)
    _set_specimen_status(specimen, SpecimenStatus.REJECTED, actor=actor, when=now, reason_code=code)
    specimen.rejection_code = code
    specimen.rejection_reason = detail or REJECTION_CODES[code]
    specimen.rejected_by_id = actor.id
    specimen.rejected_at = now
    recollection = Specimen(
        order_id=specimen.order_id,
        specimen_type_code=specimen.specimen_type_code,
        specimen_type_name=specimen.specimen_type_name,
        container=specimen.container,
        status=SpecimenStatus.AWAITING_COLLECTION,
        recollection_of=specimen.id,
    )
    db.session.add(recollection)
    db.session.flush()
    from app.lab.results import discard_drafts_for_rejection

    # Submitted or released results block the rejection (the transition refuses);
    # unsubmitted drafts are void with the sample.
    discard_drafts_for_rejection(
        [i for i in _specimen_items(specimen) if i.status == ItemStatus.IN_PROCESSING], actor
    )
    for item in affected:
        _set_item_status(
            item,
            ItemStatus.CLEARED_FOR_LAB,
            actor=actor,
            when=now,
            event_stage=None,
        )
        item.specimen_id = recollection.id
    for item in affected:
        record_stage_event(
            item,
            Stage.RECOLLECTION_REQUESTED,
            occurred_at=now,
            actor=actor,
            specimen_id=recollection.id,
            reason_code=code,
        )
    refresh_order_status(specimen.order)
    record_audit(
        "lab.specimen_rejected",
        "lab_specimen",
        specimen.id,
        actor=actor,
        after={
            "accession_id": specimen.accession_id,
            "code": code,
            "reason": specimen.rejection_reason,
            "recollection_id": str(recollection.id),
            "at": _iso(now),
        },
    )
    record_audit(
        "lab.recollection_requested",
        "lab_specimen",
        recollection.id,
        actor=actor,
        after={"recollection_of": str(specimen.id), "at": _iso(now)},
    )
    db.session.commit()
    _notify_rejected(specimen)
    return recollection


def label_for(specimen):
    if specimen.accession_id is None:
        raise conflict("The label is printed at collection", {"code": "LAB_NOT_COLLECTED"})
    patient = specimen.order.patient
    collected = as_utc(specimen.collected_at)
    return {
        "accession_id": specimen.accession_id,
        "barcode": specimen.accession_id,
        "patient_name": " ".join(
            part for part in (patient.first_name, patient.middle_name, patient.last_name) if part
        ),
        "patient_number": patient.patient_number,
        "date_of_birth": patient.date_of_birth.isoformat() if patient.date_of_birth else None,
        "sex": patient.sex.value if getattr(patient, "sex", None) else None,
        "specimen_type": specimen.specimen_type_name,
        "container": specimen.container,
        "collected_at": _iso(collected),
        "collected_at_local": collected.astimezone(hospital_tz()).strftime("%Y-%m-%d %H:%M")
        if collected
        else None,
    }


# --- serialization --------------------------------------------------------------------


def _user_name(user_id):
    from app.auth.models import User

    user = db.session.get(User, user_id) if user_id else None
    return user.full_name if user else None


def serialize_item(item, show_sensitive):
    from app.lab.results import clinician_view

    hidden = item.is_sensitive and not show_sensitive
    return {
        # Phase 3: result state, and released results only (from their snapshots).
        **clinician_view(item, show_sensitive),
        "id": str(item.id),
        "test_id": None if hidden else str(item.test_id),
        "code": None if hidden else item.code,
        "name": RESTRICTED_NAME if hidden else item.name,
        "is_sensitive": item.is_sensitive,
        "version_number": item.version_number,
        "panel_id": str(item.panel_id) if item.panel_id and not hidden else None,
        "specimen_type": item.specimen_type_name,
        "specimen_id": str(item.specimen_id) if item.specimen_id else None,
        "status": item.status,
        "pregnancy_status": item.pregnancy_status,
        "status_changed_at": _iso(item.status_changed_at),
        "cleared_at": _iso(item.cleared_at),
        "collected_at": _iso(item.collected_at),
        "received_at": _iso(item.received_at),
        "processing_at": _iso(item.processing_at),
        "cancel_reason": item.cancel_reason,
        "cancelled_at": _iso(item.cancelled_at),
        "results_entered_at": _iso(item.results_entered_at),
        "expected_ready_at": _iso(item.expected_ready_at),
    }


def serialize_specimen(specimen, show_sensitive=True):
    items = [item for item in specimen.order.items if item.specimen_id == specimen.id]
    return {
        "id": str(specimen.id),
        "order_id": str(specimen.order_id),
        "accession_id": specimen.accession_id,
        "specimen_type": specimen.specimen_type_name,
        "specimen_type_code": specimen.specimen_type_code,
        "container": specimen.container,
        "status": specimen.status,
        "collected_by": _user_name(specimen.collected_by_id),
        "collected_at": _iso(specimen.collected_at),
        "received_by": _user_name(specimen.received_by_id),
        "received_at": _iso(specimen.received_at),
        "processing_at": _iso(specimen.processing_at),
        "rejection_code": specimen.rejection_code,
        "rejection_reason": specimen.rejection_reason,
        "rejected_at": _iso(specimen.rejected_at),
        "recollection_of": str(specimen.recollection_of) if specimen.recollection_of else None,
        "created_at": _iso(specimen.created_at),
        "tests": [
            RESTRICTED_NAME if item.is_sensitive and not show_sensitive else item.name
            for item in items
            if item.status != ItemStatus.CANCELLED
        ],
    }


def _lock_reason(order):
    if order.clearance in Clearance.COLLECTABLE:
        return None
    if order.status == OrderStatus.DRAFT:
        return "Not signed yet"
    invoice = order_invoice(order)
    if invoice is None:
        return "No invoice"
    return (
        f"Awaiting payment: invoice {invoice.invoice_number} has a balance of "
        f"{int(invoice.balance_minor) / 100:,.2f} {invoice.currency}"
    )


def serialize_order(order, user):
    from app.lab import reports
    from app.lab.access import delegation_acting_for

    show = can_see_sensitive(order, user)
    patient = order.patient
    doctor_user = order.doctor.user if order.doctor is not None else None
    invoice = order_invoice(order) if order.status != OrderStatus.DRAFT else None
    latest_report = reports.latest_report(order.id)
    delegation = (
        delegation_acting_for(user, order, "view")
        if user is not None and user.role == Role.DOCTOR
        else None
    )
    covering_for = _user_name(delegation.delegator_id) if delegation else None
    return {
        "id": str(order.id),
        "reference": str(order.id)[:8].upper(),
        "visit_id": str(order.visit_id),
        "patient_id": str(order.patient_id),
        "patient_name": f"{patient.first_name} {patient.last_name}".strip() if patient else None,
        "patient_number": patient.patient_number if patient else None,
        "ordering_doctor_id": str(order.ordering_doctor_id),
        "ordering_doctor": doctor_user.full_name if doctor_user else None,
        "covering_for": covering_for,
        "covers_delegator_id": str(delegation.delegator_id) if delegation else None,
        "reviewed_at": _iso(order.reviewed_at),
        "reviewed_by": _user_name(order.reviewed_by_id),
        "reviewed_on_behalf_of_id": str(order.reviewed_on_behalf_of_id)
        if order.reviewed_on_behalf_of_id
        else None,
        "review_note": order.review_note,
        "priority": order.priority,
        "status": order.status,
        "clinical_notes": order.clinical_notes,
        "pregnancy": {
            "status": order.pregnancy_status,
            "applicable": pregnancy_applicable(patient) if patient else False,
            "required": pregnancy_required(order) if order.status == OrderStatus.DRAFT else None,
        },
        "signed_at": _iso(order.signed_at),
        "created_at": _iso(order.created_at),
        "clearance": order.clearance,
        "clearance_reason": order.clearance_reason,
        "cleared_at": _iso(order.cleared_at),
        "locked": (
            order.status != OrderStatus.DRAFT and order.clearance not in Clearance.COLLECTABLE
        ),
        "lock_reason": _lock_reason(order) if order.status != OrderStatus.DRAFT else None,
        "override_by": _user_name(order.override_by_id),
        "override_justification": order.override_justification,
        "cancel_reason": order.cancel_reason,
        "cancelled_at": _iso(order.cancelled_at),
        "invoice": {
            "id": str(invoice.id),
            "invoice_number": invoice.invoice_number,
            "status": invoice.status.value,
            "total_minor": invoice.total_minor,
            "balance_minor": invoice.balance_minor,
            "currency": invoice.currency,
        }
        if invoice is not None
        else None,
        "items": [serialize_item(item, show) for item in order.items],
        "specimens": [serialize_specimen(item, show) for item in order.specimens],
        "report": reports.serialize_report(latest_report) if latest_report else None,
        "share": reports.serialize_share(reports.share_for_order(order)),
    }


def list_orders(user, visit_id=None, patient_id=None):
    from app.lab.access import audit_sensitive_delegated_view, can_act_for_order

    query = LabOrder.query
    if visit_id:
        query = query.filter(LabOrder.visit_id == _uuid(visit_id, "visit_id"))
    if patient_id:
        query = query.filter(LabOrder.patient_id == _uuid(patient_id, "patient_id"))
    rows = query.order_by(LabOrder.created_at.desc()).limit(500).all()
    if user.role == Role.DOCTOR:
        rows = [order for order in rows if can_act_for_order(user, order, "view")]
        audited = False
        for order in rows:
            if can_act_for_order(user, order, "sensitive") and any(
                item.is_sensitive for item in order.items
            ):
                if audit_sensitive_delegated_view(user, order) is not None:
                    audited = True
        if audited:
            db.session.commit()
    return rows[:200]


# --- worklist (LAB-18) ----------------------------------------------------------------


def _active_signed():
    return LabOrder.query.filter(LabOrder.status.notin_([OrderStatus.DRAFT, ItemStatus.CANCELLED]))


def worklist_summary():
    awaiting = (
        Specimen.query.join(LabOrder, Specimen.order_id == LabOrder.id)
        .filter(
            Specimen.status == SpecimenStatus.AWAITING_COLLECTION,
            LabOrder.status != ItemStatus.CANCELLED,
        )
        .count()
    )
    # Samples with a test still being worked on (phase 3: submitted ones are done).
    processing = Specimen.query.filter(
        Specimen.status == SpecimenStatus.IN_PROCESSING,
        Specimen.id.in_(
            db.session.query(LabOrderItem.specimen_id).filter(
                LabOrderItem.status == ItemStatus.IN_PROCESSING
            )
        ),
    ).count()
    stat = (
        _active_signed()
        .filter(
            LabOrder.priority == "stat",
            # Still in the lab: a released (verified) order no longer counts.
            LabOrder.status.in_(
                [
                    s
                    for s in ItemStatus.PROGRESS
                    if s not in (ItemStatus.VERIFIED, ItemStatus.AMENDED)
                ]
            ),
        )
        .count()
    )
    from app.lab.results import open_alert_count, pending_verification_count

    return {
        "stat": stat,
        "awaiting_collection": awaiting,
        "in_processing": processing,
        "pending_verification": pending_verification_count(),
        "critical_alerts": open_alert_count(),
    }


def incoming_orders(user, filter_=None):
    """Signed orders with a specimen awaiting collection: STAT first, oldest first."""
    orders = (
        _active_signed()
        .join(Specimen, Specimen.order_id == LabOrder.id)
        .filter(Specimen.status == SpecimenStatus.AWAITING_COLLECTION)
        .distinct()
        .all()
    )
    if filter_ == "stat":
        orders = [order for order in orders if order.priority == "stat"]
    orders.sort(key=lambda order: (order.priority != "stat", as_utc(order.signed_at)))
    return [serialize_order(order, user) for order in orders]


def processing_specimens(user, filter_=None):
    statuses = [SpecimenStatus.COLLECTED, SpecimenStatus.RECEIVED, SpecimenStatus.IN_PROCESSING]
    if filter_ == "in_processing":
        statuses = [SpecimenStatus.IN_PROCESSING]
    specimens = (
        Specimen.query.filter(Specimen.status.in_(statuses))
        .order_by(Specimen.collected_at.asc())
        .limit(500)
        .all()
    )
    if filter_ == "stat":
        specimens = [item for item in specimens if item.order.priority == "stat"]
    rows = []
    done = (ItemStatus.RESULTS_ENTERED, ItemStatus.VERIFIED, ItemStatus.AMENDED)
    for specimen in specimens:
        order = specimen.order
        patient = order.patient
        show = can_see_sensitive(order, user)
        items = _specimen_items(specimen)
        # Phase 3: a sample leaves this tab once every test is submitted.
        if items and all(item.status in done for item in items):
            continue
        rows.append(
            {
                **serialize_specimen(specimen, show),
                "items": [
                    {
                        "id": str(item.id),
                        "name": RESTRICTED_NAME if item.is_sensitive and not show else item.name,
                        "status": item.status,
                        "return_reason": item.return_reason
                        if item.status == ItemStatus.IN_PROCESSING
                        else None,
                    }
                    for item in items
                ],
                "priority": order.priority,
                "order_reference": str(order.id)[:8].upper(),
                "patient_name": f"{patient.first_name} {patient.last_name}".strip(),
                "patient_number": patient.patient_number,
                "signed_at": _iso(order.signed_at),
            }
        )
    rows.sort(key=lambda row: (row["priority"] != "stat", row["collected_at"] or ""))
    return rows


# --- notifications (central service; in-app only; never test names) ------------------


def _safe_notify(event_type, entity, context):
    from app.notifications.service import notify

    try:
        notify(event_type, entity, context)
    except Exception:  # an alert must never undo the business change
        db.session.rollback()


def _order_context(order):
    return {
        "entity_type": "lab_order",
        "entity_id": str(order.id),
        "patient_id": str(order.patient_id),
        "order_reference": str(order.id)[:8].upper(),
        "priority": order.priority.upper(),
        "test_count": len([i for i in order.items if i.status != ItemStatus.CANCELLED]),
    }


def _after_sign_notifications(order):
    if order.priority == "stat":
        _safe_notify(
            "lab.stat_order",
            order,
            {**_order_context(order), "dedupe_key": f"lab.stat_order:{order.id}"},
        )
    notify_if_cleared(order)


def notify_if_cleared(order):
    if order.clearance in Clearance.COLLECTABLE:
        _safe_notify(
            "lab.order_cleared",
            order,
            {**_order_context(order), "dedupe_key": f"lab.order_cleared:{order.id}"},
        )


def notify_cleared_for_invoice(invoice):
    """After a payment commits (payment_received emitter)."""
    if getattr(invoice, "lab_order_id", None) is None:
        return
    order = db.session.get(LabOrder, invoice.lab_order_id)
    if order is not None:
        notify_if_cleared(order)


def _users_with_roles(*roles):
    from app.auth.models import User
    from app.common.enums import UserStatus

    return [
        user.id
        for user in User.query.filter(User.role.in_(roles), User.status == UserStatus.ACTIVE)
    ]


def _notify_override(order, actor):
    doctor_user_id = order.doctor.user_id if order.doctor is not None else None
    recipients = [
        value
        for value in (doctor_user_id, *_users_with_roles(Role.ADMIN, Role.CASHIER))
        if value and value != actor.id
    ]
    _safe_notify(
        "lab.stat_override",
        order,
        {
            **_order_context(order),
            "actor_name": actor.full_name,
            "recipient_user_ids": [str(value) for value in recipients],
            "severity": "WARNING",
            "dedupe_key": f"lab.stat_override:{order.id}",
        },
    )
    notify_if_cleared(order)


def _notify_rejected(specimen):
    from app.lab.access import active_delegates_for_order

    order = specimen.order
    if order.doctor is None or order.doctor.user_id is None:
        return
    recipients = [str(order.doctor.user_id)] + [
        str(user.id) for user in active_delegates_for_order(order, "view")
    ]
    _safe_notify(
        "lab.sample_rejected",
        order,
        {
            **_order_context(order),
            "accession_id": specimen.accession_id,
            "specimen_type": specimen.specimen_type_name,
            "rejection_reason": REJECTION_CODES.get(specimen.rejection_code, "Other"),
            "recipient_user_ids": sorted(set(recipients)),
            "severity": "WARNING",
            "dedupe_key": f"lab.sample_rejected:{specimen.id}",
        },
    )


# --- billing link ---------------------------------------------------------------------


def link_billing_service(test, data, actor):
    """Link a test or panel to its price-list service (admin only).

    The service may be named by id or by its existing service code (optionally
    narrowed by department_id).
    """
    from app.scheduling.models import Service

    kind = "panel" if isinstance(test, LabPanel) else "test"
    value = data.get("service_id")
    service = db.session.get(Service, _uuid(value, "service_id")) if value else None
    if value and service is None:
        raise not_found("Service not found")
    if service is None and data.get("service_code"):
        query = Service.query.filter(Service.code == str(data["service_code"]).strip())
        if data.get("department_id"):
            query = query.filter(
                Service.department_id == _uuid(data["department_id"], "department_id")
            )
        matches = query.all()
        if len(matches) > 1:
            raise unprocessable(
                "Service code matches more than one service; give department_id or service_id",
                {"service_code": ["Ambiguous service code"]},
            )
        service = matches[0] if matches else None
        if service is None:
            raise not_found("Service not found")
    before = str(test.service_id) if test.service_id else None
    test.service_id = service.id if service else None
    record_audit(
        f"lab.{kind}_billing_link",
        f"lab_{kind}",
        test.id,
        actor=actor,
        before={"service_id": before},
        after={"service_id": str(service.id) if service else None},
    )
    db.session.commit()
    return test
