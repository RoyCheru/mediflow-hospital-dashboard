"""Pharmacy catalog, prices, stock ledger, dispensing and alerts (PHM-1 to PHM-8).

Every stock change goes through ``_move()``: a guarded UPDATE of the cached
``quantity_on_hand`` plus one ``stock_movements`` row, in the caller's
transaction. Dispensing locks the prescription item, then the eligible batches
in first-expiry-first-out order, and fails whole when stock is short.
"""

import time
from datetime import date, timedelta

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.exc import IntegrityError, OperationalError

from app.common.audit import record_audit
from app.common.base import as_utc, utcnow
from app.common.enums import PrescriptionStatus, Role
from app.common.errors import ApiError, bad_request, conflict, not_found, unprocessable
from app.common.locking import lock_row
from app.common.time import hospital_day_bounds, hospital_today
from app.extensions import db
from app.pharmacy.models import (
    AlertKind,
    BatchStatus,
    DispenseStatus,
    DispensingRecord,
    Drug,
    DrugPrice,
    MovementType,
    PharmacyAlert,
    PharmacyDispensingAuditLog,
    StockBatch,
    StockMovement,
)

REASON_MIN = 5
DISPENSE_SCOPE = "pharmacy.dispense"
DISPENSE_RETRIES = 3
LOCK_TIMEOUT = "5s"
IDENTITY_FIELDS = ("generic_name", "strength", "dosage_form")
SETTINGS_DEFAULTS = {
    "expiry_warning_days": 90,
    "expiry_critical_days": 30,
    "low_stock_alerts_enabled": True,
}


def parse_uuid(value, field="id"):
    """A UUID from a request value; 422 when malformed (never a 500)."""
    from uuid import UUID

    if isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise unprocessable("Invalid identifier", {field: ["Not a valid id"]}) from exc


def _error(status, code, message, details=None):
    return ApiError(status, code, message, details)


def _reason(value, field="reason"):
    reason = value.strip() if isinstance(value, str) else ""
    if len(reason) < REASON_MIN:
        raise unprocessable(
            "A reason is required", {field: [f"Give a reason of at least {REASON_MIN} characters"]}
        )
    return reason


def _iso(value):
    value = as_utc(value) if value is not None and hasattr(value, "tzinfo") else value
    return value.isoformat() if value is not None else None


# --- settings -------------------------------------------------------------------


def get_settings():
    from app.notifications.models import SystemSetting

    rows = {
        row.key: row.value
        for row in SystemSetting.query.filter(SystemSetting.key.in_(list(SETTINGS_DEFAULTS))).all()
    }
    return {key: rows.get(key, default) for key, default in SETTINGS_DEFAULTS.items()}


def update_settings(values, actor):
    from app.notifications.models import SystemSetting

    if not isinstance(values, dict) or not values:
        raise unprocessable("Send at least one setting")
    errors = {key: ["Unknown setting"] for key in set(values) - set(SETTINGS_DEFAULTS)}
    for key in ("expiry_warning_days", "expiry_critical_days"):
        if key in values:
            value = values[key]
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 730:
                errors[key] = ["Use a whole number of days from 1 to 730"]
    if "low_stock_alerts_enabled" in values and not isinstance(
        values["low_stock_alerts_enabled"], bool
    ):
        errors["low_stock_alerts_enabled"] = ["Use true or false"]
    current = get_settings()
    merged = {**current, **{k: v for k, v in values.items() if k in current}}
    if not errors and merged["expiry_critical_days"] > merged["expiry_warning_days"]:
        errors["expiry_critical_days"] = ["Must not exceed the warning window"]
    if errors:
        raise unprocessable("Invalid pharmacy settings", errors)
    changed = {key: value for key, value in values.items() if current[key] != value}
    for key, value in changed.items():
        row = SystemSetting.query.filter_by(key=key).first()
        if row is None:
            db.session.add(SystemSetting(key=key, value=value, updated_by_id=actor.id))
        else:
            row.value = value
            row.updated_by_id = actor.id
    if changed:
        record_audit(
            "pharmacy_settings.update",
            "system_setting",
            None,
            actor=actor,
            before={key: current[key] for key in changed},
            after=changed,
        )
    db.session.commit()
    return get_settings()


# --- catalog and prices ------------------------------------------------------------


def current_drug_price(drug_id):
    return DrugPrice.query.filter(
        DrugPrice.drug_id == drug_id, DrugPrice.effective_to.is_(None)
    ).first()


def drug_is_referenced(drug_id):
    from app.clinical_records.models import PrescriptionItem

    return (
        db.session.query(PrescriptionItem.id).filter_by(drug_id=drug_id).first() is not None
        or db.session.query(StockBatch.id).filter_by(drug_id=drug_id).first() is not None
    )


def available_quantity(drug_id, today=None):
    """Dispensable stock: active batches that have not expired (expiry after today)."""
    today = today or hospital_today()
    return int(
        db.session.query(func.coalesce(func.sum(StockBatch.quantity_on_hand), 0))
        .filter(
            StockBatch.drug_id == drug_id,
            StockBatch.status == BatchStatus.ACTIVE,
            StockBatch.expiry_date > today,
        )
        .scalar()
    )


def stock_summary(drug, today=None, settings=None):
    today = today or hospital_today()
    settings = settings or get_settings()
    available = available_quantity(drug.id, today)
    on_hand = int(
        db.session.query(func.coalesce(func.sum(StockBatch.quantity_on_hand), 0))
        .filter(StockBatch.drug_id == drug.id)
        .scalar()
    )
    nearest = (
        db.session.query(func.min(StockBatch.expiry_date))
        .filter(
            StockBatch.drug_id == drug.id,
            StockBatch.status == BatchStatus.ACTIVE,
            StockBatch.quantity_on_hand > 0,
            StockBatch.expiry_date > today,
        )
        .scalar()
    )
    if available <= 0:
        status = "OUT_OF_STOCK"
    elif available <= drug.reorder_level:
        status = "LOW"
    elif nearest and (nearest - today).days <= settings["expiry_warning_days"]:
        status = "EXPIRING_SOON"
    else:
        status = "IN_STOCK"
    return {
        "available": available,
        "on_hand": on_hand,
        "nearest_expiry": nearest.isoformat() if nearest else None,
        "status": status,
    }


def availability_label(drug, today=None):
    """What a doctor may see: no quantities."""
    available = available_quantity(drug.id, today)
    if available <= 0:
        return "OUT_OF_STOCK"
    if available <= drug.reorder_level:
        return "LOW"
    return "IN_STOCK"


def serialize_price(price):
    return {
        "id": str(price.id),
        "drug_id": str(price.drug_id),
        "price_minor": int(price.price_minor),
        "effective_from": _iso(price.effective_from),
        "effective_to": _iso(price.effective_to),
        "reason": price.reason,
        "changed_by": price.changed_by.full_name if price.changed_by else None,
    }


def serialize_drug(drug, with_stock=False, settings=None):
    price = current_drug_price(drug.id)
    data = {
        "id": str(drug.id),
        "generic_name": drug.generic_name,
        "brand_name": drug.brand_name,
        "strength": drug.strength,
        "dosage_form": drug.dosage_form,
        "display_name": drug.display_name,
        "unit_of_measure": drug.unit_of_measure,
        "category": drug.category,
        "reorder_level": drug.reorder_level,
        "requires_prescription": drug.requires_prescription,
        "is_active": drug.is_active,
        "price_minor": int(price.price_minor) if price else None,
        "price_changed_at": _iso(price.effective_from) if price else None,
        "identity_locked": drug_is_referenced(drug.id),
        "created_at": _iso(drug.created_at),
    }
    if with_stock:
        data["stock"] = stock_summary(drug, settings=settings)
    return data


def _validate_drug_fields(data, partial=False):
    errors = {}
    for field in ("generic_name", "strength", "dosage_form"):
        if field in data or not partial:
            value = data.get(field)
            if not isinstance(value, str) or not value.strip():
                errors[field] = ["Required"]
    if "reorder_level" in data:
        value = data["reorder_level"]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            errors["reorder_level"] = ["Use a whole number, 0 or more"]
    for field in ("requires_prescription", "is_active"):
        if field in data and not isinstance(data[field], bool):
            errors[field] = ["Use true or false"]
    if errors:
        raise unprocessable("Invalid drug", errors)


def _validate_price(value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise unprocessable(
            "Invalid price", {"price_minor": ["Use whole cents (minor units), 0 or more"]}
        )
    return value


def create_drug(data, actor):
    _validate_drug_fields(data)
    price = _validate_price(data.get("price_minor"))
    drug = Drug(
        generic_name=data["generic_name"].strip(),
        strength=data["strength"].strip(),
        dosage_form=data["dosage_form"].strip(),
        brand_name=(data.get("brand_name") or "").strip() or None,
        unit_of_measure=(data.get("unit_of_measure") or "unit").strip(),
        category=(data.get("category") or "").strip() or None,
        reorder_level=data.get("reorder_level", 0),
        requires_prescription=data.get("requires_prescription", True),
    )
    db.session.add(drug)
    try:
        db.session.flush()
    except IntegrityError as exc:
        db.session.rollback()
        raise conflict("A drug with this name, strength and form already exists") from exc
    db.session.add(
        DrugPrice(
            drug_id=drug.id,
            price_minor=price,
            effective_from=utcnow(),
            reason="Initial price",
            changed_by_id=actor.id,
        )
    )
    record_audit(
        "drug.create",
        "drug",
        drug.id,
        actor=actor,
        after={"name": drug.display_name, "price_minor": price},
    )
    db.session.commit()
    return drug


def update_drug(drug, data, actor):
    _validate_drug_fields(data, partial=True)
    changing_identity = [
        field
        for field in IDENTITY_FIELDS
        if field in data and data[field].strip() != getattr(drug, field)
    ]
    if changing_identity and drug_is_referenced(drug.id):
        raise _error(
            409,
            "DRUG_IDENTITY_LOCKED",
            "This drug is already prescribed or stocked; its name, strength and form cannot "
            "change. Create a new drug and deactivate this one.",
            {"fields": changing_identity},
        )
    before = serialize_drug(drug)
    for field in (*IDENTITY_FIELDS, "brand_name", "unit_of_measure", "category"):
        if field in data:
            value = data[field].strip() if isinstance(data[field], str) else data[field]
            if field in ("brand_name", "category") and not value:
                value = None
            setattr(drug, field, value)
    for field in ("reorder_level", "requires_prescription", "is_active"):
        if field in data:
            setattr(drug, field, data[field])
    try:
        db.session.flush()
    except IntegrityError as exc:
        db.session.rollback()
        raise conflict("A drug with this name, strength and form already exists") from exc
    record_audit("drug.update", "drug", drug.id, actor=actor, before=before, after=data)
    db.session.commit()
    _check_low_stock(drug.id)
    return drug


def change_drug_price(drug, data, actor):
    """Close the current price and open a new one, in one transaction (PHM-5)."""
    price = _validate_price(data.get("price_minor"))
    reason = _reason(data.get("reason"))
    lock_row(Drug, drug.id)
    current = current_drug_price(drug.id)
    if current is not None and int(current.price_minor) == price:
        raise conflict("That is already the current price")
    now = utcnow()
    if current is not None:
        current.effective_to = now
        db.session.flush()
    new = DrugPrice(
        drug_id=drug.id,
        price_minor=price,
        effective_from=now,
        reason=reason,
        changed_by_id=actor.id,
    )
    db.session.add(new)
    record_audit(
        "drug.price_change",
        "drug",
        drug.id,
        actor=actor,
        before={"price_minor": int(current.price_minor) if current else None},
        after={"price_minor": price, "reason": reason},
    )
    db.session.commit()
    return new


def price_history(drug_id):
    return (
        DrugPrice.query.filter_by(drug_id=drug_id)
        .order_by(DrugPrice.effective_from.desc(), DrugPrice.created_at.desc())
        .all()
    )


# --- stock ledger ------------------------------------------------------------------


def serialize_batch(batch, today=None):
    today = today or hospital_today()
    return {
        "id": str(batch.id),
        "drug_id": str(batch.drug_id),
        "drug_name": batch.drug.display_name if batch.drug else None,
        "batch_number": batch.batch_number,
        "supplier": batch.supplier,
        "received_date": batch.received_date.isoformat(),
        "expiry_date": batch.expiry_date.isoformat(),
        "days_to_expiry": (batch.expiry_date - today).days,
        "quantity_received": batch.quantity_received,
        "quantity_on_hand": batch.quantity_on_hand,
        "unit_cost_minor": int(batch.unit_cost_minor),
        "status": batch.status,
        "dispensable": batch.status == BatchStatus.ACTIVE
        and batch.expiry_date > today
        and batch.quantity_on_hand > 0,
        "created_at": _iso(batch.created_at),
    }


def serialize_movement(movement):
    return {
        "id": str(movement.id),
        "batch_id": str(movement.batch_id),
        "drug_id": str(movement.drug_id),
        "movement_type": movement.movement_type,
        "quantity_delta": movement.quantity_delta,
        "reason": movement.reason,
        "reference_type": movement.reference_type,
        "reference_id": str(movement.reference_id) if movement.reference_id else None,
        "actor": movement.actor.full_name if movement.actor else None,
        "created_at": _iso(movement.created_at),
    }


def _move(batch_id, drug_id, movement_type, delta, actor, reason=None, reference=None):
    """Apply a signed delta to a batch and append the ledger row, atomically.

    The guarded UPDATE refuses to go below zero even if a caller's earlier
    read was stale; the CHECK constraint is the last line of defence.
    """
    result = db.session.execute(
        update(StockBatch)
        .where(StockBatch.id == batch_id, StockBatch.quantity_on_hand + delta >= 0)
        .values(quantity_on_hand=StockBatch.quantity_on_hand + delta, updated_at=utcnow())
        .returning(StockBatch.quantity_on_hand)
        .execution_options(synchronize_session=False)
    ).first()
    if result is None:
        raise _error(409, "INSUFFICIENT_STOCK", "Not enough stock in this batch")
    on_hand = int(result[0])
    reference_type, reference_id = reference if reference else (None, None)
    db.session.add(
        StockMovement(
            batch_id=batch_id,
            drug_id=drug_id,
            movement_type=movement_type,
            quantity_delta=delta,
            reason=reason,
            reference_type=reference_type,
            reference_id=reference_id,
            actor_id=getattr(actor, "id", None),
        )
    )
    return on_hand


def _set_status(batch_id, status):
    db.session.execute(
        update(StockBatch)
        .where(StockBatch.id == batch_id)
        .values(status=status)
        .execution_options(synchronize_session=False)
    )


def _batch_or_404(batch_id):
    batch = db.session.get(StockBatch, batch_id)
    if batch is None:
        raise not_found("Batch not found")
    return batch


def receive_batch(data, actor):
    drug = (
        db.session.get(Drug, parse_uuid(data["drug_id"], "drug_id"))
        if data.get("drug_id")
        else None
    )
    if drug is None:
        raise not_found("Drug not found")
    if not drug.is_active:
        raise conflict("This drug is deactivated")
    errors = {}
    batch_number = (data.get("batch_number") or "").strip()
    if not batch_number:
        errors["batch_number"] = ["Required"]
    quantity = data.get("quantity")
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        errors["quantity"] = ["Use a whole number above zero"]
    unit_cost = data.get("unit_cost_minor", 0)
    if isinstance(unit_cost, bool) or not isinstance(unit_cost, int) or unit_cost < 0:
        errors["unit_cost_minor"] = ["Use whole cents, 0 or more"]
    today = hospital_today()
    try:
        expiry = date.fromisoformat(str(data.get("expiry_date")))
        if expiry <= today:
            errors["expiry_date"] = ["The expiry date must be in the future"]
    except ValueError:
        errors["expiry_date"] = ["Use YYYY-MM-DD"]
        expiry = None
    try:
        received = (
            date.fromisoformat(str(data["received_date"])) if data.get("received_date") else today
        )
        if received > today:
            errors["received_date"] = ["Cannot be in the future"]
    except ValueError:
        errors["received_date"] = ["Use YYYY-MM-DD"]
        received = today
    if errors:
        raise unprocessable("Invalid stock receipt", errors)
    if StockBatch.query.filter_by(drug_id=drug.id, batch_number=batch_number).first():
        raise conflict("This batch number is already recorded for this drug")
    batch = StockBatch(
        drug_id=drug.id,
        batch_number=batch_number,
        supplier=(data.get("supplier") or "").strip() or None,
        received_date=received,
        expiry_date=expiry,
        quantity_received=quantity,
        quantity_on_hand=0,
        unit_cost_minor=unit_cost,
        status=BatchStatus.ACTIVE,
        created_by_id=actor.id,
    )
    db.session.add(batch)
    try:
        db.session.flush()
    except IntegrityError as exc:
        db.session.rollback()
        raise conflict("This batch number is already recorded for this drug") from exc
    _move(
        batch.id,
        drug.id,
        MovementType.RECEIPT,
        quantity,
        actor,
        reason=data.get("reason") or "Stock received",
        reference=("batch", batch.id),
    )
    record_audit(
        "stock.receive",
        "stock_batch",
        batch.id,
        actor=actor,
        after={
            "drug_id": str(drug.id),
            "batch_number": batch_number,
            "quantity": quantity,
            "expiry_date": expiry.isoformat(),
        },
    )
    db.session.commit()
    db.session.refresh(batch)
    _check_low_stock(drug.id)
    return batch


def adjust_batch(batch_id, data, actor):
    delta = data.get("quantity_delta")
    if isinstance(delta, bool) or not isinstance(delta, int) or delta == 0:
        raise unprocessable(
            "Invalid adjustment", {"quantity_delta": ["Use a non-zero whole number"]}
        )
    reason = _reason(data.get("reason"))
    batch = _batch_or_404(batch_id)
    lock_row(StockBatch, batch.id)
    db.session.refresh(batch)
    if delta < 0 and -delta > batch.quantity_on_hand:
        raise _error(
            409,
            "INSUFFICIENT_STOCK",
            "A negative adjustment cannot exceed the quantity on hand",
            {"available": batch.quantity_on_hand},
        )
    on_hand = _move(
        batch.id,
        batch.drug_id,
        MovementType.ADJUSTMENT,
        delta,
        actor,
        reason=reason,
        reference=("adjustment", None),
    )
    today = hospital_today()
    if on_hand == 0 and batch.status == BatchStatus.ACTIVE:
        _set_status(batch.id, BatchStatus.DEPLETED)
    elif on_hand > 0 and batch.status == BatchStatus.DEPLETED and batch.expiry_date > today:
        _set_status(batch.id, BatchStatus.ACTIVE)
    record_audit(
        "stock.adjust",
        "stock_batch",
        batch.id,
        actor=actor,
        before={"quantity_on_hand": on_hand - delta},
        after={"quantity_on_hand": on_hand, "delta": delta, "reason": reason},
    )
    db.session.commit()
    db.session.refresh(batch)
    _check_low_stock(batch.drug_id)
    return batch


def write_off_batch(batch_id, data, actor):
    reason = _reason(data.get("reason"))
    batch = _batch_or_404(batch_id)
    lock_row(StockBatch, batch.id)
    db.session.refresh(batch)
    today = hospital_today()
    if batch.status != BatchStatus.EXPIRED and batch.expiry_date > today:
        raise conflict("Only an expired batch can be written off; use an adjustment otherwise")
    if batch.quantity_on_hand <= 0:
        raise conflict("Nothing left on hand to write off")
    quantity = batch.quantity_on_hand
    _move(
        batch.id,
        batch.drug_id,
        MovementType.EXPIRY_WRITEOFF,
        -quantity,
        actor,
        reason=reason,
        reference=("write_off", None),
    )
    _set_status(batch.id, BatchStatus.EXPIRED)
    record_audit(
        "stock.write_off",
        "stock_batch",
        batch.id,
        actor=actor,
        after={"quantity": quantity, "reason": reason},
    )
    _resolve_alerts(batch.drug_id, batch_id=batch.id)
    db.session.commit()
    db.session.refresh(batch)
    return batch


# --- dispensing ----------------------------------------------------------------------


def _remaining(item_id, prescribed):
    rows = (
        db.session.query(
            DispensingRecord.status, func.coalesce(func.sum(DispensingRecord.quantity), 0)
        )
        .filter(DispensingRecord.prescription_item_id == item_id)
        .group_by(DispensingRecord.status)
        .all()
    )
    totals = {status: int(total) for status, total in rows}
    dispensed = totals.get(DispenseStatus.DISPENSED, 0) - totals.get(DispenseStatus.REVERSAL, 0)
    return max(int(prescribed or 0) - dispensed, 0), dispensed


def _eligible_batches(drug_id, today, lock):
    statement = (
        select(
            StockBatch.id,
            StockBatch.batch_number,
            StockBatch.quantity_on_hand,
            StockBatch.expiry_date,
        )
        .where(
            StockBatch.drug_id == drug_id,
            StockBatch.status == BatchStatus.ACTIVE,
            StockBatch.expiry_date > today,
            StockBatch.quantity_on_hand > 0,
        )
        # First expiry, first out; the id makes the lock order deterministic.
        .order_by(StockBatch.expiry_date, StockBatch.id)
    )
    if lock:
        # Never SKIP LOCKED: a skipped batch would look like a shortage.
        statement = statement.with_for_update()
    return db.session.execute(statement).all()


def allocate(batches, quantity):
    """Split ``quantity`` across batches in the given (FEFO) order."""
    plan, left = [], quantity
    for batch in batches:
        if left <= 0:
            break
        take = min(int(batch.quantity_on_hand), left)
        if take > 0:
            plan.append((batch, take))
            left -= take
    return plan, left


def dispense_preview(item):
    """The batches a dispense of the remaining quantity would use (no locks)."""
    if item.drug_id is None:
        return []
    remaining, _ = _remaining(item.id, item.quantity)
    plan, _ = allocate(_eligible_batches(item.drug_id, hospital_today(), lock=False), remaining)
    return [
        {
            "batch_id": str(batch.id),
            "batch_number": batch.batch_number,
            "expiry_date": batch.expiry_date.isoformat(),
            "quantity": take,
        }
        for batch, take in plan
    ]


def _is_retryable(error):
    code = getattr(getattr(error, "orig", None), "sqlstate", None)
    # 40P01 deadlock, 40001 serialization failure, 55P03 lock not available (lock_timeout)
    return code in {"40P01", "40001", "55P03"}


def dispense(payload, actor, idempotency_key):
    from app.common.idempotency import begin, complete, find_existing

    if actor.role != Role.PHARMACIST:
        from app.common.errors import forbidden

        raise forbidden("Only pharmacists dispense")
    key = (idempotency_key or "").strip()
    if not key or len(key) > 128:
        raise bad_request("An Idempotency-Key header (up to 128 characters) is required")
    item_id = payload.get("prescription_item_id")
    quantity = payload.get("quantity")
    if not item_id:
        raise unprocessable("Invalid dispense", {"prescription_item_id": ["Required"]})
    item_id = parse_uuid(item_id, "prescription_item_id")
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise unprocessable("Invalid dispense", {"quantity": ["Use a whole number above zero"]})
    fingerprint = {"prescription_item_id": str(item_id), "quantity": quantity}

    for attempt in range(DISPENSE_RETRIES):
        try:
            if db.engine.dialect.name == "postgresql":
                db.session.execute(text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))
            record, cached = begin(DISPENSE_SCOPE, key, fingerprint)
            if cached is not None:
                db.session.rollback()
                return cached["body"], True
            body = _dispense_locked(item_id, quantity, actor, key)
            complete(record, 201, body)
            db.session.commit()
        except IntegrityError:
            # A concurrent request with the same key committed first: replay it.
            db.session.rollback()
            existing = find_existing(DISPENSE_SCOPE, key)
            if existing is not None and existing.response_body is not None:
                return existing.response_body, True
            raise
        except OperationalError as error:
            db.session.rollback()
            if _is_retryable(error) and attempt + 1 < DISPENSE_RETRIES:
                time.sleep(0.05 * (attempt + 1))
                continue
            if _is_retryable(error):
                raise _error(
                    409, "STOCK_BUSY", "Stock is busy; try again", {"retryable": True}
                ) from error
            raise
        except Exception:
            db.session.rollback()
            raise
        _check_low_stock(body["drug_id"])
        return body, False
    raise _error(409, "STOCK_BUSY", "Stock is busy; try again")  # pragma: no cover


def _dispense_locked(item_id, quantity, actor, key):
    from app.clinical_records.models import Prescription, PrescriptionItem

    lock_row(PrescriptionItem, item_id)
    item = db.session.get(PrescriptionItem, item_id)
    if item is None:
        raise not_found("Prescription item not found")
    db.session.refresh(item)
    prescription = db.session.get(Prescription, item.prescription_id)
    if prescription.status != PrescriptionStatus.ISSUED:
        raise _error(409, "PRESCRIPTION_NOT_ACTIVE", "This prescription is not active")
    if item.drug_id is None:
        raise _error(
            409,
            "NOT_IN_CATALOG",
            "This item was prescribed as free text; map it to a catalog drug before dispensing",
        )
    if not item.quantity:
        raise _error(409, "NO_PRESCRIBED_QUANTITY", "The prescription has no quantity")
    remaining, _ = _remaining(item.id, item.quantity)
    if quantity > remaining:
        raise _error(
            409,
            "EXCEEDS_PRESCRIBED",
            f"Only {remaining} remain to dispense on this prescription",
            {"remaining": remaining},
        )
    unit_price = item.unit_price_minor
    if unit_price is None:
        price = current_drug_price(item.drug_id)
        if price is None:
            raise _error(409, "NO_PRICE", "This drug has no selling price")
        unit_price = int(price.price_minor)

    today = hospital_today()
    batches = _eligible_batches(item.drug_id, today, lock=True)
    plan, short = allocate(batches, quantity)
    if short > 0:
        available = sum(int(batch.quantity_on_hand) for batch in batches)
        raise _error(
            409,
            "INSUFFICIENT_STOCK",
            f"Only {available} in stock",
            {"available": available, "requested": quantity},
        )

    patient_id = prescription.visit.patient_id
    allocations = []
    for index, (batch, take) in enumerate(plan):
        record = DispensingRecord(
            prescription_id=prescription.id,
            prescription_item_id=item.id,
            patient_id=patient_id,
            drug_id=item.drug_id,
            batch_id=batch.id,
            batch_number=batch.batch_number,
            quantity=take,
            unit_price_minor=unit_price,
            status=DispenseStatus.DISPENSED,
            idempotency_key=f"{key}:{index}",
            request_key=key,
            dispensed_by_id=actor.id,
        )
        db.session.add(record)
        db.session.flush()
        on_hand = _move(
            batch.id,
            item.drug_id,
            MovementType.DISPENSE,
            -take,
            actor,
            reference=("dispensing_record", record.id),
        )
        if on_hand == 0:
            _set_status(batch.id, BatchStatus.DEPLETED)
        db.session.add(
            PharmacyDispensingAuditLog(
                drug_id=item.drug_id,
                batch_number=batch.batch_number,
                qty=take,
                patient_id=patient_id,
                prescription_id=prescription.id,
                dispensed_by=actor.id,
                dispensing_record_id=record.id,
                prescription_item_id=item.id,
                unit_price_snapshot=unit_price,
            )
        )
        allocations.append(
            {
                "dispensing_record_id": str(record.id),
                "batch_id": str(batch.id),
                "batch_number": batch.batch_number,
                "expiry_date": batch.expiry_date.isoformat(),
                "quantity": take,
            }
        )
    record_audit(
        "pharmacy.dispense",
        "prescription_item",
        item.id,
        actor=actor,
        after={"quantity": quantity, "batches": [a["batch_number"] for a in allocations]},
    )
    db.session.flush()
    return {
        "prescription_id": str(prescription.id),
        "prescription_item_id": str(item.id),
        "drug_id": str(item.drug_id),
        "quantity": quantity,
        "unit_price_minor": unit_price,
        "remaining": remaining - quantity,
        "allocations": allocations,
    }


def reverse_dispense(record_id, data, actor):
    """PHM-7: return a dispensed batch quantity, never editing the original rows.

    Stock goes back into the original batch while it is still dispensable. If
    that batch has expired or is quarantined, the return is recorded and written
    off in the same transaction, so it never re-enters sellable stock.
    """
    reason = _reason(data.get("reason"))
    original = db.session.get(DispensingRecord, record_id)
    if original is None:
        raise not_found("Dispensing record not found")
    if original.status != DispenseStatus.DISPENSED:
        raise conflict("Only a dispense can be reversed")
    try:
        lock_row(DispensingRecord, original.id)
        lock_row(StockBatch, original.batch_id)
        batch = db.session.get(StockBatch, original.batch_id)
        db.session.refresh(batch)
        if DispensingRecord.query.filter_by(reversal_of=original.id).first() is not None:
            raise conflict("This dispense was already reversed")
        reversal = DispensingRecord(
            prescription_id=original.prescription_id,
            prescription_item_id=original.prescription_item_id,
            patient_id=original.patient_id,
            drug_id=original.drug_id,
            batch_id=original.batch_id,
            batch_number=original.batch_number,
            quantity=original.quantity,
            unit_price_minor=original.unit_price_minor,
            status=DispenseStatus.REVERSAL,
            reversal_of=original.id,
            reason=reason,
            dispensed_by_id=actor.id,
        )
        db.session.add(reversal)
        db.session.flush()
        reference = ("dispensing_record", reversal.id)
        on_hand = _move(
            batch.id,
            batch.drug_id,
            MovementType.DISPENSE_REVERSAL,
            original.quantity,
            actor,
            reason=reason,
            reference=reference,
        )
        today = hospital_today()
        unusable = batch.status in {BatchStatus.EXPIRED, BatchStatus.QUARANTINED} or (
            batch.expiry_date <= today
        )
        if unusable:
            _move(
                batch.id,
                batch.drug_id,
                MovementType.EXPIRY_WRITEOFF,
                -original.quantity,
                actor,
                reason=f"Returned to an unusable batch: {reason}",
                reference=reference,
            )
        elif on_hand > 0 and batch.status == BatchStatus.DEPLETED:
            _set_status(batch.id, BatchStatus.ACTIVE)
        db.session.add(
            PharmacyDispensingAuditLog(
                drug_id=original.drug_id,
                batch_number=original.batch_number,
                qty=-original.quantity,
                patient_id=original.patient_id,
                prescription_id=original.prescription_id,
                dispensed_by=actor.id,
                dispensing_record_id=reversal.id,
                prescription_item_id=original.prescription_item_id,
                unit_price_snapshot=original.unit_price_minor,
                reversal_of=original.id,
            )
        )
        record_audit(
            "pharmacy.dispense_reversal",
            "dispensing_record",
            original.id,
            actor=actor,
            after={
                "quantity": original.quantity,
                "reason": reason,
                "written_off": unusable,
            },
        )
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise conflict("This dispense was already reversed") from exc
    except Exception:
        db.session.rollback()
        raise
    _check_low_stock(original.drug_id)
    return reversal, unusable


def serialize_record(record):
    return {
        "id": str(record.id),
        "prescription_id": str(record.prescription_id),
        "prescription_item_id": str(record.prescription_item_id),
        "patient_id": str(record.patient_id),
        "drug_id": str(record.drug_id),
        "drug_name": record.drug.display_name if record.drug else None,
        "batch_id": str(record.batch_id),
        "batch_number": record.batch_number,
        "quantity": record.quantity,
        "unit_price_minor": int(record.unit_price_minor),
        "status": record.status,
        "reversal_of": str(record.reversal_of) if record.reversal_of else None,
        "reason": record.reason,
        "dispensed_by": record.dispensed_by.full_name if record.dispensed_by else None,
        "dispensed_at": _iso(record.dispensed_at),
    }


# --- queue and log -----------------------------------------------------------------


def dispensing_queue(limit=100):
    """Issued prescriptions with something left to dispense, oldest first."""
    from app.clinical_records.models import Prescription, PrescriptionItem

    prescriptions = (
        Prescription.query.filter(Prescription.status == PrescriptionStatus.ISSUED)
        .filter(
            Prescription.id.in_(
                db.session.query(PrescriptionItem.prescription_id).filter(
                    PrescriptionItem.quantity.isnot(None)
                )
            )
        )
        .order_by(Prescription.issued_at)
        .limit(limit * 3)
        .all()
    )
    entries = []
    for prescription in prescriptions:
        items = []
        for item in prescription.items:
            remaining, dispensed = _remaining(item.id, item.quantity)
            items.append(
                {
                    "id": str(item.id),
                    "drug_id": str(item.drug_id) if item.drug_id else None,
                    "drug_name": item.drug_name,
                    "strength": item.drug_strength,
                    "form": item.drug_form,
                    "dose": item.dose,
                    "frequency": item.frequency,
                    "duration": item.duration,
                    "prescribed": item.quantity,
                    "dispensed": dispensed,
                    "remaining": remaining,
                    "in_catalog": item.drug_id is not None,
                    "available": available_quantity(item.drug_id) if item.drug_id else None,
                    "plan": dispense_preview(item) if item.drug_id and remaining else [],
                }
            )
        if not any(entry["remaining"] > 0 for entry in items):
            continue
        visit = prescription.visit
        patient = visit.patient if visit else None
        entries.append(
            {
                "prescription_id": str(prescription.id),
                "issued_at": _iso(prescription.issued_at),
                "patient_id": str(patient.id) if patient else None,
                "patient_name": f"{patient.first_name} {patient.last_name}" if patient else None,
                "patient_number": patient.patient_number if patient else None,
                "allergies": patient.allergies if patient else None,
                "items": items,
            }
        )
        if len(entries) >= limit:
            break
    return entries


def dispensing_log_query(filters):
    query = PharmacyDispensingAuditLog.query
    if filters.get("drug_id"):
        query = query.filter(
            PharmacyDispensingAuditLog.drug_id == parse_uuid(filters["drug_id"], "drug_id")
        )
    if filters.get("batch_number"):
        query = query.filter(PharmacyDispensingAuditLog.batch_number == filters["batch_number"])
    if filters.get("patient_id"):
        query = query.filter(
            PharmacyDispensingAuditLog.patient_id == parse_uuid(filters["patient_id"], "patient_id")
        )
    if filters.get("dispensed_by"):
        query = query.filter(
            PharmacyDispensingAuditLog.dispensed_by
            == parse_uuid(filters["dispensed_by"], "dispensed_by")
        )
    if filters.get("date_from"):
        query = query.filter(
            PharmacyDispensingAuditLog.timestamp >= hospital_day_bounds(filters["date_from"])[0]
        )
    if filters.get("date_to"):
        query = query.filter(
            PharmacyDispensingAuditLog.timestamp < hospital_day_bounds(filters["date_to"])[1]
        )
    return query.order_by(
        PharmacyDispensingAuditLog.timestamp.desc(), PharmacyDispensingAuditLog.id
    )


def serialize_log(row):
    from app.patients.models import PatientProfile

    patient = db.session.get(PatientProfile, row.patient_id)
    return {
        "id": str(row.id),
        "drug_id": str(row.drug_id),
        "drug_name": row.drug.display_name if row.drug else None,
        "batch_number": row.batch_number,
        "qty": row.qty,
        "patient_id": str(row.patient_id),
        "patient_name": f"{patient.first_name} {patient.last_name}" if patient else None,
        "prescription_id": str(row.prescription_id),
        "prescription_item_id": str(row.prescription_item_id),
        "dispensed_by": str(row.dispensed_by),
        "dispensed_by_name": row.dispenser.full_name if row.dispenser else None,
        "timestamp": _iso(row.timestamp),
        "dispensing_record_id": str(row.dispensing_record_id),
        "unit_price_snapshot": int(row.unit_price_snapshot),
        "reversal_of": str(row.reversal_of) if row.reversal_of else None,
    }


# --- alerts ------------------------------------------------------------------------


def _open_alert(kind, drug_id, batch_id=None, detail=None):
    """Open an alert once; returns it only when newly opened."""
    drug_id = parse_uuid(drug_id, "drug_id")
    batch_id = parse_uuid(batch_id, "batch_id") if batch_id else None
    batch_key = str(batch_id) if batch_id else ""
    existing = PharmacyAlert.query.filter_by(
        kind=kind, drug_id=drug_id, batch_key=batch_key, resolved_at=None
    ).first()
    if existing is not None:
        return None
    alert = PharmacyAlert(
        kind=kind, drug_id=drug_id, batch_id=batch_id, batch_key=batch_key, detail=detail or {}
    )
    try:
        with db.session.begin_nested():
            db.session.add(alert)
            db.session.flush()
    except IntegrityError:
        return None
    return alert


def _resolve_alerts(drug_id, kinds=None, batch_id=None):
    query = PharmacyAlert.query.filter(
        PharmacyAlert.drug_id == drug_id, PharmacyAlert.resolved_at.is_(None)
    )
    if kinds:
        query = query.filter(PharmacyAlert.kind.in_(kinds))
    if batch_id is not None:
        query = query.filter(PharmacyAlert.batch_key == str(batch_id))
    count = query.update({"resolved_at": utcnow()}, synchronize_session=False)
    return count


def _notify(event_type, alert, context):
    from app.notifications.service import notify

    try:
        notify(
            event_type,
            {"entity_type": "drug", "entity_id": str(alert.drug_id)},
            {**context, "dedupe_key": f"{event_type}:{alert.id}"},
        )
    except Exception:  # an alert must never undo the stock change
        db.session.rollback()


def _check_low_stock(drug_id):
    """Open a low-stock alert once per crossing; resolve it on restock (PHM-6)."""
    from app.notifications.service import resolve_notifications

    drug = db.session.get(Drug, parse_uuid(drug_id, "drug_id"))
    if drug is None:
        return None
    available = available_quantity(drug.id)
    if available > drug.reorder_level:
        if _resolve_alerts(drug.id, [AlertKind.LOW_STOCK]):
            resolve_notifications("drug", drug.id, event_prefix="pharmacy.low_stock")
        db.session.commit()
        return None
    if not drug.is_active or not get_settings()["low_stock_alerts_enabled"]:
        return None
    alert = _open_alert(
        AlertKind.LOW_STOCK,
        drug.id,
        detail={"available": available, "reorder_level": drug.reorder_level},
    )
    db.session.commit()
    if alert is not None:
        _notify(
            "pharmacy.low_stock",
            alert,
            {
                "drug_name": drug.display_name,
                "available": available,
                "reorder_level": drug.reorder_level,
                "severity": "WARNING" if available > 0 else "CRITICAL",
            },
        )
    return alert


def run_expiry_check(today=None):
    """Daily (hospital day): mark expired batches and alert on the windows."""
    today = today or hospital_today()
    settings = get_settings()
    expired = StockBatch.query.filter(
        StockBatch.status.in_([BatchStatus.ACTIVE, BatchStatus.QUARANTINED, BatchStatus.DEPLETED]),
        StockBatch.expiry_date <= today,
    ).all()
    touched = set()
    opened = []
    for batch in expired:
        _set_status(batch.id, BatchStatus.EXPIRED)
        _resolve_alerts(
            batch.drug_id, [AlertKind.EXPIRY_WARNING, AlertKind.EXPIRY_CRITICAL], batch.id
        )
        touched.add(batch.drug_id)
        if batch.quantity_on_hand > 0:
            alert = _open_alert(
                AlertKind.EXPIRED,
                batch.drug_id,
                batch.id,
                {"batch_number": batch.batch_number, "quantity": batch.quantity_on_hand},
            )
            if alert:
                opened.append((alert, batch, None))
    warning_until = today + timedelta(days=settings["expiry_warning_days"])
    critical_until = today + timedelta(days=settings["expiry_critical_days"])
    soon = StockBatch.query.filter(
        StockBatch.status == BatchStatus.ACTIVE,
        StockBatch.quantity_on_hand > 0,
        StockBatch.expiry_date > today,
        StockBatch.expiry_date <= warning_until,
    ).all()
    for batch in soon:
        kind = (
            AlertKind.EXPIRY_CRITICAL
            if batch.expiry_date <= critical_until
            else AlertKind.EXPIRY_WARNING
        )
        alert = _open_alert(
            kind,
            batch.drug_id,
            batch.id,
            {
                "batch_number": batch.batch_number,
                "expiry_date": batch.expiry_date.isoformat(),
                "days": (batch.expiry_date - today).days,
                "quantity": batch.quantity_on_hand,
            },
        )
        if alert:
            opened.append((alert, batch, (batch.expiry_date - today).days))
    # Batches with nothing left no longer need expiry alerts.
    for batch in StockBatch.query.filter(StockBatch.quantity_on_hand == 0).all():
        _resolve_alerts(
            batch.drug_id,
            [AlertKind.EXPIRY_WARNING, AlertKind.EXPIRY_CRITICAL, AlertKind.EXPIRED],
            batch.id,
        )
    db.session.commit()
    for alert, batch, _days in opened:
        _notify(
            "pharmacy.expiry",
            alert,
            {
                "drug_name": batch.drug.display_name,
                "batch_number": batch.batch_number,
                "expiry_date": batch.expiry_date.isoformat(),
                "window": alert.kind.replace("_", " ").lower(),
                "severity": "CRITICAL"
                if alert.kind in (AlertKind.EXPIRED, AlertKind.EXPIRY_CRITICAL)
                else "WARNING",
            },
        )
    for drug_id in touched:
        _check_low_stock(drug_id)
    return {"expired": len(expired), "alerts_opened": len(opened)}


def reconciliation_report():
    """Cached quantity_on_hand against the ledger sum, per batch (PHM-8)."""
    ledger = dict(
        db.session.query(
            StockMovement.batch_id, func.coalesce(func.sum(StockMovement.quantity_delta), 0)
        )
        .group_by(StockMovement.batch_id)
        .all()
    )
    rows = []
    for batch in StockBatch.query.order_by(StockBatch.drug_id, StockBatch.expiry_date).all():
        total = int(ledger.get(batch.id, 0))
        if total != batch.quantity_on_hand:
            rows.append(
                {
                    "batch_id": str(batch.id),
                    "drug_id": str(batch.drug_id),
                    "drug_name": batch.drug.display_name if batch.drug else None,
                    "batch_number": batch.batch_number,
                    "cached_on_hand": batch.quantity_on_hand,
                    "ledger_on_hand": total,
                    "difference": batch.quantity_on_hand - total,
                }
            )
    return {
        "checked_batches": StockBatch.query.count(),
        "mismatches": rows,
        "generated_at": _iso(utcnow()),
    }


def run_reconciliation():
    """Daily: report mismatches to admin; never auto-correct."""
    report = reconciliation_report()
    mismatched = {row["batch_id"] for row in report["mismatches"]}
    opened = []
    for row in report["mismatches"]:
        alert = _open_alert(AlertKind.RECONCILIATION, row["drug_id"], row["batch_id"], row)
        if alert:
            opened.append((alert, row))
    for alert in PharmacyAlert.query.filter(
        PharmacyAlert.kind == AlertKind.RECONCILIATION, PharmacyAlert.resolved_at.is_(None)
    ).all():
        if alert.batch_key not in mismatched:
            alert.resolved_at = utcnow()
    db.session.commit()
    for alert, row in opened:
        _notify(
            "pharmacy.reconciliation",
            alert,
            {
                "drug_name": row["drug_name"],
                "batch_number": row["batch_number"],
                "difference": row["difference"],
                "severity": "CRITICAL",
            },
        )
    return {"mismatches": len(report["mismatches"]), "alerts_opened": len(opened)}


def serialize_alert(alert):
    return {
        "id": str(alert.id),
        "kind": alert.kind,
        "drug_id": str(alert.drug_id),
        "drug_name": alert.drug.display_name if alert.drug else None,
        "batch_id": str(alert.batch_id) if alert.batch_id else None,
        "detail": alert.detail or {},
        "opened_at": _iso(alert.opened_at),
        "resolved_at": _iso(alert.resolved_at),
    }


def list_alerts(kind=None, include_resolved=False, admin=False):
    query = PharmacyAlert.query
    if not include_resolved:
        query = query.filter(PharmacyAlert.resolved_at.is_(None))
    if kind:
        query = query.filter(PharmacyAlert.kind == kind)
    if not admin:
        query = query.filter(PharmacyAlert.kind != AlertKind.RECONCILIATION)
    return query.order_by(PharmacyAlert.opened_at.desc()).limit(500).all()


def search_drugs(q=None, active_only=True):
    query = Drug.query
    if active_only:
        query = query.filter(Drug.is_active.is_(True))
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(
                Drug.generic_name.ilike(like),
                Drug.brand_name.ilike(like),
                Drug.category.ilike(like),
            )
        )
    return query.order_by(Drug.generic_name, Drug.strength)
