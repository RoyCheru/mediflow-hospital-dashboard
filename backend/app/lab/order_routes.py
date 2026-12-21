"""Lab orders, specimens and worklist API (phase 2). Roles: app/lab/permissions.py.

Every endpoint checks the role here and ownership in the service (doctors act
only on their own visits and orders; others get 404, never a hint).
"""

from flask import request

from app.common.decorators import auth_required, current_user
from app.common.responses import created, ok
from app.lab import orders
from app.lab import permissions as P
from app.lab.models import LabPanel, LabTest
from app.lab.order_models import REJECTION_CODES
from app.lab.routes import _body, bp


def _order(order):
    return orders.serialize_order(order, current_user())


# --- orders ---------------------------------------------------------------------------


@bp.post("/lab/orders")
@auth_required(*P.ORDER_CREATE)
def create_order():
    return created(_order(orders.create_draft(_body(), current_user())))


@bp.get("/lab/orders")
@auth_required(*P.ORDER_VIEW)
def list_orders():
    user = current_user()
    items = orders.list_orders(
        user, visit_id=request.args.get("visit_id"), patient_id=request.args.get("patient_id")
    )
    return ok({"items": [orders.serialize_order(item, user) for item in items]})


@bp.get("/lab/orders/<uuid:order_id>")
@auth_required(*P.ORDER_VIEW)
def get_order(order_id):
    return ok(_order(orders.get_order_for(order_id, current_user(), "view")))


@bp.patch("/lab/orders/<uuid:order_id>")
@auth_required(*P.ORDER_CREATE)
def update_order(order_id):
    user = current_user()
    order = orders.get_order_for(order_id, user)
    return ok(_order(orders.update_draft(order, _body(), user)))


@bp.post("/lab/orders/<uuid:order_id>/items")
@auth_required(*P.ORDER_CREATE)
def add_order_items(order_id):
    user = current_user()
    order = orders.get_order_for(order_id, user)
    return ok(_order(orders.add_items(order, _body(), user)))


@bp.delete("/lab/orders/<uuid:order_id>/items/<uuid:item_id>")
@auth_required(*P.ORDER_CREATE)
def remove_order_item(order_id, item_id):
    user = current_user()
    order = orders.get_order_for(order_id, user)
    return ok(_order(orders.remove_item(order, item_id, user)))


@bp.post("/lab/orders/<uuid:order_id>/sign")
@auth_required(*P.ORDER_CREATE)
def sign_order(order_id):
    user = current_user()
    order = orders.get_order_for(order_id, user)
    return ok(_order(orders.sign_order(order, user)))


@bp.post("/lab/orders/<uuid:order_id>/cancel")
@auth_required(*P.ORDER_CANCEL)
def cancel_order(order_id):
    user = current_user()
    order = orders.get_order_for(order_id, user)
    return ok(_order(orders.cancel_order(order, _body(), user)))


@bp.post("/lab/orders/<uuid:order_id>/items/<uuid:item_id>/cancel")
@auth_required(*P.ORDER_CANCEL)
def cancel_order_item(order_id, item_id):
    user = current_user()
    order = orders.get_order_for(order_id, user)
    return ok(_order(orders.cancel_item(order, item_id, _body(), user)))


@bp.post("/lab/orders/<uuid:order_id>/pregnancy-status")
@auth_required(*P.ORDER_CREATE)
def change_pregnancy_status(order_id):
    """UAT round 2: the ordering doctor changes it after signing, with a reason."""
    user = current_user()
    order = orders.get_order_for(order_id, user)
    return ok(_order(orders.change_pregnancy_status(order, _body(), user)))


@bp.get("/lab/order-context")
@auth_required(*P.ORDER_CREATE)
def order_context():
    """Whether the order form asks for a pregnancy status (the visit's patient)."""
    return ok(orders.order_context(request.args.get("visit_id"), current_user()))


@bp.post("/lab/orders/<uuid:order_id>/override")
@auth_required(*P.ORDER_OVERRIDE)
def override_order(order_id):
    user = current_user()
    order = orders.get_order_for(order_id, user)
    return ok(_order(orders.override_clearance(order, _body(), user)))


# --- specimens ------------------------------------------------------------------------


def _specimen_result(specimen):
    user = current_user()
    return orders.serialize_specimen(specimen, orders.can_see_sensitive(specimen.order, user))


@bp.post("/lab/specimens/<uuid:specimen_id>/collect")
@auth_required(*P.SPECIMEN_HANDLE)
def collect_specimen(specimen_id):
    specimen = orders.get_specimen_or_404(specimen_id)
    return ok(_specimen_result(orders.collect_specimen(specimen, current_user())))


@bp.post("/lab/specimens/<uuid:specimen_id>/receive")
@auth_required(*P.SPECIMEN_HANDLE)
def receive_specimen(specimen_id):
    specimen = orders.get_specimen_or_404(specimen_id)
    return ok(_specimen_result(orders.receive_specimen(specimen, current_user())))


@bp.post("/lab/specimens/<uuid:specimen_id>/process")
@auth_required(*P.SPECIMEN_HANDLE)
def process_specimen(specimen_id):
    specimen = orders.get_specimen_or_404(specimen_id)
    return ok(_specimen_result(orders.process_specimen(specimen, current_user())))


@bp.post("/lab/specimens/<uuid:specimen_id>/reject")
@auth_required(*P.SPECIMEN_HANDLE)
def reject_specimen(specimen_id):
    specimen = orders.get_specimen_or_404(specimen_id)
    recollection = orders.reject_specimen(specimen, _body(), current_user())
    return ok(
        {"rejected": _specimen_result(specimen), "recollection": _specimen_result(recollection)}
    )


@bp.get("/lab/specimens/<uuid:specimen_id>/label")
@auth_required(*P.WORKLIST_VIEW)
def specimen_label(specimen_id):
    return ok(orders.label_for(orders.get_specimen_or_404(specimen_id)))


@bp.get("/lab/rejection-reasons")
@auth_required(*P.WORKLIST_VIEW)
def rejection_reasons():
    return ok({"items": [{"code": k, "label": v} for k, v in REJECTION_CODES.items()]})


# --- worklist -------------------------------------------------------------------------


@bp.get("/lab/worklist/summary")
@auth_required(*P.WORKLIST_VIEW)
def worklist_summary():
    return ok(orders.worklist_summary())


@bp.get("/lab/worklist/incoming")
@auth_required(*P.WORKLIST_VIEW)
def worklist_incoming():
    return ok({"items": orders.incoming_orders(current_user(), request.args.get("filter"))})


@bp.get("/lab/worklist/processing")
@auth_required(*P.WORKLIST_VIEW)
def worklist_processing():
    return ok({"items": orders.processing_specimens(current_user(), request.args.get("filter"))})


# --- billing link ---------------------------------------------------------------------


@bp.put("/lab/<any(test, panel):kind>s/<uuid:item_id>/billing")
@auth_required(*P.BILLING_LINK)
def link_billing(kind, item_id):
    from app.common.errors import not_found
    from app.extensions import db

    item = db.session.get(LabTest if kind == "test" else LabPanel, item_id)
    if item is None:
        raise not_found(f"Lab {kind} not found")
    item = orders.link_billing_service(item, _body(), current_user())
    from app.lab.routes import _billing_service

    return ok({"id": str(item.id), "billing_service": _billing_service(item)})
