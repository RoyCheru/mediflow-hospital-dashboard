"""Lab results API (phase 3). Roles: app/lab/permissions.py.

Every endpoint checks the role here and ownership and visibility in the
service. Unreleased values are served only to lab roles (and to the admin as a
logged audit view); clinicians read released results through the order
endpoints, which return release snapshots only.
"""

from flask import Response, request

from app.common.decorators import auth_required, current_user
from app.common.errors import unprocessable
from app.common.responses import created, ok
from app.lab import orders, results
from app.lab import permissions as P
from app.lab.report_models import AMENDMENT_REASONS
from app.lab.routes import _body, bp


def _sheet(item):
    return results.worksheet(item, current_user())


def _lab_item(item_id):
    """An item for lab-side endpoints (sensitive tests: lab roles only)."""
    user = current_user()
    item = results.get_item_for(item_id, user)
    results._require_sensitive_access(item, user)
    return item


# --- entry ----------------------------------------------------------------------------


@bp.get("/lab/items/<uuid:item_id>/worksheet")
@auth_required(*P.RESULT_VIEW_UNRELEASED)
def get_worksheet(item_id):
    return ok(_sheet(_lab_item(item_id)))


@bp.put("/lab/items/<uuid:item_id>/results")
@auth_required(*P.RESULT_ENTER)
def save_results(item_id):
    item = _lab_item(item_id)
    return ok(_sheet(results.save_results(item, _body(), current_user())))


@bp.post("/lab/items/<uuid:item_id>/submit")
@auth_required(*P.RESULT_ENTER)
def submit_results(item_id):
    item = _lab_item(item_id)
    return ok(_sheet(results.submit_item(item, current_user())))


@bp.post("/lab/items/<uuid:item_id>/attachments")
@auth_required(*P.RESULT_ENTER)
def add_attachment(item_id):
    item = _lab_item(item_id)
    attachment = results.add_attachment(
        item, request.files.get("file"), request.form.get("result_code"), current_user()
    )
    return created(results.serialize_attachment(attachment))


@bp.get("/lab/attachments/<uuid:attachment_id>")
@auth_required(*P.RESULT_VIEW)
def get_attachment(attachment_id):
    attachment, data = results.attachment_for(attachment_id, current_user())
    return Response(
        data,
        mimetype=attachment.content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{attachment.file_name}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


# --- phase 4: amendments ----------------------------------------------------------------


@bp.get("/lab/amendment-reasons")
@auth_required(*P.WORKLIST_VIEW)
def amendment_reasons():
    return ok(
        {"items": [{"code": key, "label": value} for key, value in AMENDMENT_REASONS.items()]}
    )


@bp.get("/lab/items/<uuid:item_id>/amendments")
@auth_required(*P.RESULT_VIEW)
def list_amendments(item_id):
    item = _lab_item(item_id)
    from app.lab.report_models import LabResultAmendment

    rows = (
        LabResultAmendment.query.filter_by(item_id=item.id)
        .order_by(LabResultAmendment.created_at.desc())
        .all()
    )
    return ok({"items": [results.serialize_amendment(item) for item in rows]})


@bp.post("/lab/items/<uuid:item_id>/amendments")
@auth_required(*P.AMENDMENT_START)
def start_amendment(item_id):
    item = _lab_item(item_id)
    amendment = results.start_amendment(item, _body(), current_user())
    return created(results.serialize_amendment(amendment))


@bp.get("/lab/items/<uuid:item_id>/result-versions")
@auth_required(*P.RESULT_VIEW)
def result_versions(item_id):
    item = _lab_item(item_id)
    return ok({"items": results.result_versions(item, current_user())})


@bp.get("/lab/amendments/<uuid:amendment_id>/worksheet")
@auth_required(*P.RESULT_VIEW_UNRELEASED)
def amendment_worksheet(amendment_id):
    amendment = results.get_amendment_for(amendment_id, current_user())
    results._require_sensitive_access(amendment.item, current_user())
    return ok(results.amendment_worksheet(amendment, current_user()))


@bp.put("/lab/amendments/<uuid:amendment_id>/results")
@auth_required(*P.AMENDMENT_ENTER)
def save_amendment(amendment_id):
    amendment = results.get_amendment_for(amendment_id, current_user())
    results._require_sensitive_access(amendment.item, current_user())
    amendment = results.save_amendment(amendment, _body(), current_user())
    return ok(results.amendment_worksheet(amendment, current_user()))


@bp.post("/lab/amendments/<uuid:amendment_id>/submit")
@auth_required(*P.AMENDMENT_ENTER)
def submit_amendment(amendment_id):
    amendment = results.get_amendment_for(amendment_id, current_user())
    results._require_sensitive_access(amendment.item, current_user())
    amendment = results.submit_amendment(amendment, current_user())
    return ok(results.amendment_worksheet(amendment, current_user()))


@bp.post("/lab/amendments/<uuid:amendment_id>/verify")
@auth_required(*P.AMENDMENT_VERIFY)
def verify_amendment(amendment_id):
    amendment = results.get_amendment_for(amendment_id, current_user())
    results._require_sensitive_access(amendment.item, current_user())
    amendment = results.verify_amendment(amendment, current_user())
    return ok(results.amendment_worksheet(amendment, current_user()))


@bp.post("/lab/amendments/<uuid:amendment_id>/cancel")
@auth_required(*P.AMENDMENT_START)
def cancel_amendment(amendment_id):
    amendment = results.get_amendment_for(amendment_id, current_user())
    results._require_sensitive_access(amendment.item, current_user())
    amendment = results.cancel_amendment(amendment, _body(), current_user())
    return ok(results.serialize_amendment(amendment))


@bp.post("/lab/amendments/<uuid:amendment_id>/communications")
@auth_required(*P.CRITICAL_COMMUNICATE)
def amendment_communication(amendment_id):
    amendment = results.get_amendment_for(amendment_id, current_user())
    results._require_sensitive_access(amendment.item, current_user())
    record = results.record_communication(
        amendment.item, _body(), current_user(), amendment=amendment
    )
    return created(results.serialize_communication(record))


# --- verification and release ----------------------------------------------------------


@bp.post("/lab/items/<uuid:item_id>/verify")
@auth_required(*P.RESULT_VERIFY)
def verify_item(item_id):
    item = _lab_item(item_id)
    results.verify_items([item], current_user())
    return ok(_sheet(item))


@bp.post("/lab/orders/<uuid:order_id>/verify")
@auth_required(*P.RESULT_VERIFY)
def verify_order(order_id):
    user = current_user()
    order = orders.get_order_for(order_id, user)
    items = [item for item in order.items if item.status == orders.ItemStatus.RESULTS_ENTERED]
    results.verify_items(items, user)
    return ok(orders.serialize_order(order, user))


@bp.post("/lab/results/bulk-verify")
@auth_required(*P.RESULT_VERIFY)
def bulk_verify():
    ids = _body().get("item_ids")
    if not isinstance(ids, list) or not ids or len(ids) > 100:
        raise unprocessable("Choose results to verify", {"item_ids": ["1 to 100 ids"]})
    items = [_lab_item(item_id) for item_id in dict.fromkeys(ids)]
    results.verify_items(items, current_user(), require_unflagged=True)
    return ok({"verified": [str(item.id) for item in items]})


@bp.post("/lab/items/<uuid:item_id>/return")
@auth_required(*P.RESULT_VERIFY)
def return_results(item_id):
    item = _lab_item(item_id)
    return ok(_sheet(results.return_item(item, _body(), current_user())))


# --- critical values ------------------------------------------------------------------


@bp.post("/lab/items/<uuid:item_id>/communications")
@auth_required(*P.CRITICAL_COMMUNICATE)
def record_communication(item_id):
    item = _lab_item(item_id)
    record = results.record_communication(item, _body(), current_user())
    return created(results.serialize_communication(record))


@bp.get("/lab/results/recent")
@auth_required(*P.RESULT_FEED)
def recent_results():
    """The doctor dashboard's "Lab results" widget (own orders, released only)."""
    return ok({"items": results.recent_released(current_user())})


@bp.get("/lab/critical-alerts")
@auth_required(*P.RESULT_VIEW)
def list_critical_alerts():
    include = request.args.get("include_acknowledged") in ("1", "true")
    filter_name = request.args.get("filter") or request.args.get("state")
    delivery_state = request.args.get("delivery_state")
    return ok(
        {
            "items": results.list_alerts(
                current_user(),
                include_acknowledged=include,
                filter_name=filter_name,
                delivery_state=delivery_state,
            )
        }
    )


@bp.post("/lab/critical-alerts/<uuid:alert_id>/acknowledge")
@auth_required(*P.CRITICAL_ACK)
def acknowledge_critical(alert_id):
    user = current_user()
    alert = results.get_alert_for(alert_id, user)
    return ok(
        results.serialize_alert(
            results.acknowledge_alert(alert, _body(), user), user, mask_sensitive=True
        )
    )


# --- worklist -------------------------------------------------------------------------


@bp.get("/lab/worklist/verification")
@auth_required(*P.WORKLIST_VIEW)
def worklist_verification():
    return ok({"items": results.verification_queue(current_user(), request.args.get("filter"))})


@bp.get("/lab/worklist/completed")
@auth_required(*P.WORKLIST_VIEW)
def worklist_completed():
    return ok({"items": results.completed(current_user())})
