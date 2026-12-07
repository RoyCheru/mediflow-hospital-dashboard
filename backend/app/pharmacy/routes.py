"""Pharmacy API (PHM-1 to PHM-8, ADM-6). Every route checks the role on the server.

Pharmacist: everything, including dispensing.
Admin: everything except dispensing (separation of duties), plus settings and
reconciliation.
Doctor: the read-only availability lookup only.
Reception, cashier, patient: nothing (403).
"""

import csv
import io
from datetime import date

from flask import Blueprint, Response, request

from app.common.decorators import auth_required, current_user
from app.common.enums import Role
from app.common.errors import bad_request, not_found
from app.common.pagination import paginated
from app.common.responses import created, ok
from app.extensions import db
from app.pharmacy import service
from app.pharmacy.models import DispensingRecord, Drug, StockBatch, StockMovement

bp = Blueprint("pharmacy", __name__)

STOCK_ROLES = (Role.PHARMACIST, Role.ADMIN)


def _drug_or_404(drug_id):
    drug = db.session.get(Drug, drug_id)
    if drug is None:
        raise not_found("Drug not found")
    return drug


def _date_arg(name):
    value = request.args.get(name)
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise bad_request("Invalid date", {name: ["Use YYYY-MM-DD"]}) from exc


def _body():
    return request.get_json(silent=True) or {}


# --- catalog -------------------------------------------------------------------


@bp.get("/pharmacy/drugs")
@auth_required(*STOCK_ROLES)
def list_drugs():
    active_only = request.args.get("include_inactive") != "true"
    query = service.search_drugs(request.args.get("q"), active_only=active_only)
    if request.args.get("category"):
        query = query.filter(Drug.category == request.args["category"])
    settings = service.get_settings()
    items = [service.serialize_drug(drug, with_stock=True, settings=settings) for drug in query]
    status = request.args.get("status")
    if status:
        items = [item for item in items if item["stock"]["status"] == status]
    return ok({"items": items})


@bp.post("/pharmacy/drugs")
@auth_required(*STOCK_ROLES)
def create_drug():
    drug = service.create_drug(_body(), current_user())
    return created(service.serialize_drug(drug, with_stock=True))


@bp.get("/pharmacy/drugs/<uuid:drug_id>")
@auth_required(*STOCK_ROLES)
def get_drug(drug_id):
    drug = _drug_or_404(drug_id)
    batches = (
        StockBatch.query.filter_by(drug_id=drug.id)
        .order_by(StockBatch.expiry_date, StockBatch.id)
        .all()
    )
    movements = (
        StockMovement.query.filter_by(drug_id=drug.id)
        .order_by(StockMovement.created_at.desc())
        .limit(200)
        .all()
    )
    return ok(
        {
            **service.serialize_drug(drug, with_stock=True),
            "batches": [service.serialize_batch(batch) for batch in batches],
            "movements": [service.serialize_movement(item) for item in movements],
            "prices": [service.serialize_price(item) for item in service.price_history(drug.id)],
        }
    )


@bp.patch("/pharmacy/drugs/<uuid:drug_id>")
@auth_required(*STOCK_ROLES)
def update_drug(drug_id):
    drug = service.update_drug(_drug_or_404(drug_id), _body(), current_user())
    return ok(service.serialize_drug(drug, with_stock=True))


@bp.get("/pharmacy/drugs/<uuid:drug_id>/prices")
@auth_required(*STOCK_ROLES)
def drug_prices(drug_id):
    drug = _drug_or_404(drug_id)
    return ok({"items": [service.serialize_price(item) for item in service.price_history(drug.id)]})


@bp.post("/pharmacy/drugs/<uuid:drug_id>/prices")
@auth_required(*STOCK_ROLES)
def change_drug_price(drug_id):
    price = service.change_drug_price(_drug_or_404(drug_id), _body(), current_user())
    return created(service.serialize_price(price))


@bp.get("/pharmacy/prices/export")
@auth_required(*STOCK_ROLES)
def export_prices():
    """ADM-6: current price of every drug as CSV."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["drug", "strength", "form", "category", "price_kes", "since", "active"])
    for drug in service.search_drugs(active_only=False):
        price = service.current_drug_price(drug.id)
        writer.writerow(
            [
                drug.generic_name,
                drug.strength,
                drug.dosage_form,
                drug.category or "",
                f"{price.price_minor / 100:.2f}" if price else "",
                service._iso(price.effective_from) if price else "",
                "yes" if drug.is_active else "no",
            ]
        )
    return Response(
        buffer.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=drug-prices.csv"},
    )


@bp.get("/pharmacy/availability")
@auth_required(Role.DOCTOR, *STOCK_ROLES)
def availability():
    """Doctors see availability only (in stock, low, out), never quantities."""
    query = service.search_drugs(request.args.get("q"))
    items = []
    for drug in query.limit(25):
        price = service.current_drug_price(drug.id)
        items.append(
            {
                "id": str(drug.id),
                "display_name": drug.display_name,
                "generic_name": drug.generic_name,
                "brand_name": drug.brand_name,
                "strength": drug.strength,
                "dosage_form": drug.dosage_form,
                "requires_prescription": drug.requires_prescription,
                "availability": service.availability_label(drug),
                "price_minor": int(price.price_minor) if price else None,
            }
        )
    return ok({"items": items})


# --- stock ---------------------------------------------------------------------


@bp.get("/pharmacy/stock")
@auth_required(*STOCK_ROLES)
def stock_summary():
    settings = service.get_settings()
    return ok(
        {
            "items": [
                {
                    "drug_id": str(drug.id),
                    "display_name": drug.display_name,
                    "reorder_level": drug.reorder_level,
                    **service.stock_summary(drug, settings=settings),
                }
                for drug in service.search_drugs()
            ]
        }
    )


@bp.get("/pharmacy/batches")
@auth_required(*STOCK_ROLES)
def list_batches():
    query = StockBatch.query
    if request.args.get("drug_id"):
        query = query.filter(
            StockBatch.drug_id == service.parse_uuid(request.args["drug_id"], "drug_id")
        )
    if request.args.get("status"):
        query = query.filter(StockBatch.status == request.args["status"])
    query = query.order_by(StockBatch.expiry_date, StockBatch.id)
    return ok({"items": [service.serialize_batch(batch) for batch in query.limit(500)]})


@bp.post("/pharmacy/batches")
@auth_required(*STOCK_ROLES)
def receive_batch():
    return created(service.serialize_batch(service.receive_batch(_body(), current_user())))


@bp.post("/pharmacy/batches/<uuid:batch_id>/adjust")
@auth_required(*STOCK_ROLES)
def adjust_batch(batch_id):
    return ok(service.serialize_batch(service.adjust_batch(batch_id, _body(), current_user())))


@bp.post("/pharmacy/batches/<uuid:batch_id>/write-off")
@auth_required(*STOCK_ROLES)
def write_off_batch(batch_id):
    return ok(service.serialize_batch(service.write_off_batch(batch_id, _body(), current_user())))


# --- dispensing ----------------------------------------------------------------


@bp.get("/pharmacy/queue")
@auth_required(*STOCK_ROLES)
def dispensing_queue():
    return ok({"items": service.dispensing_queue()})


@bp.post("/pharmacy/dispense")
@auth_required(Role.PHARMACIST)
def dispense():
    # The dispensing user and the timestamp come from the session and the
    # database, never from the request body.
    body, replayed = service.dispense(
        _body(), current_user(), request.headers.get("Idempotency-Key")
    )
    response, status = created({**body, "replayed": replayed})
    return response, (200 if replayed else status)


@bp.post("/pharmacy/dispensing/<uuid:record_id>/reverse")
@auth_required(*STOCK_ROLES)
def reverse_dispense(record_id):
    reversal, written_off = service.reverse_dispense(record_id, _body(), current_user())
    return created({**service.serialize_record(reversal), "written_off": written_off})


@bp.get("/pharmacy/dispensing")
@auth_required(*STOCK_ROLES)
def dispensing_records():
    query = DispensingRecord.query
    if request.args.get("prescription_item_id"):
        item_id = service.parse_uuid(request.args["prescription_item_id"], "prescription_item_id")
        query = query.filter(DispensingRecord.prescription_item_id == item_id)
    query = query.order_by(DispensingRecord.dispensed_at.desc())
    return ok(paginated(query, service.serialize_record))


@bp.get("/pharmacy/dispensing-log")
@auth_required(*STOCK_ROLES)
def dispensing_log():
    filters = {
        "drug_id": request.args.get("drug_id"),
        "batch_number": request.args.get("batch_number"),
        "patient_id": request.args.get("patient_id"),
        "dispensed_by": request.args.get("dispensed_by"),
        "date_from": _date_arg("date_from"),
        "date_to": _date_arg("date_to"),
    }
    query = service.dispensing_log_query(filters)
    if request.args.get("format") == "csv":
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "timestamp",
                "drug",
                "batch_number",
                "qty",
                "patient",
                "prescription_id",
                "dispensed_by",
                "unit_price_kes",
                "reversal_of",
            ]
        )
        for row in query.limit(50000):
            item = service.serialize_log(row)
            writer.writerow(
                [
                    item["timestamp"],
                    item["drug_name"],
                    item["batch_number"],
                    item["qty"],
                    item["patient_name"],
                    item["prescription_id"],
                    item["dispensed_by_name"],
                    f"{item['unit_price_snapshot'] / 100:.2f}",
                    item["reversal_of"] or "",
                ]
            )
        return Response(
            buffer.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=dispensing-log.csv"},
        )
    return ok(paginated(query, service.serialize_log))


# --- alerts, reconciliation, settings -------------------------------------------


@bp.get("/pharmacy/alerts")
@auth_required(*STOCK_ROLES)
def alerts():
    items = service.list_alerts(
        kind=request.args.get("kind"),
        include_resolved=request.args.get("include_resolved") == "true",
        admin=current_user().role == Role.ADMIN,
    )
    return ok({"items": [service.serialize_alert(item) for item in items]})


@bp.get("/pharmacy/reconciliation")
@auth_required(Role.ADMIN)
def reconciliation():
    return ok(service.reconciliation_report())


@bp.get("/admin/pharmacy-settings")
@auth_required(Role.ADMIN)
def get_pharmacy_settings():
    return ok(service.get_settings())


@bp.patch("/admin/pharmacy-settings")
@auth_required(Role.ADMIN)
def update_pharmacy_settings():
    return ok(service.update_settings(request.get_json(silent=True), current_user()))
