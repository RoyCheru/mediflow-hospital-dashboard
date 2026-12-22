from flask import Blueprint, request
from sqlalchemy import or_

from app.admin import service
from app.common.decorators import auth_required
from app.common.enums import Role
from app.common.pagination import paginated
from app.common.responses import ok

bp = Blueprint("admin", __name__)


@bp.get("/admin/visits")
@auth_required(Role.ADMIN)
def list_visits():
    from app.clinical_records.models import Visit
    from app.clinical_records.service import serialize_visit
    from app.patients.models import PatientProfile

    query = Visit.query
    if request.args.get("department_id"):
        from uuid import UUID

        query = query.filter(Visit.department_id == UUID(request.args["department_id"]))
    if request.args.get("doctor_id"):
        from uuid import UUID

        query = query.filter(Visit.doctor_id == UUID(request.args["doctor_id"]))
    if request.args.get("completed") in {"true", "false"}:
        completed = request.args["completed"] == "true"
        query = (
            query.filter(Visit.completed_at.isnot(None))
            if completed
            else query.filter(Visit.completed_at.is_(None))
        )
    from app.common.time import hospital_day_bounds, query_date

    date_from = query_date("date_from")
    date_to = query_date("date_to")
    if date_from:
        query = query.filter(Visit.started_at >= hospital_day_bounds(date_from)[0])
    if date_to:
        query = query.filter(Visit.started_at < hospital_day_bounds(date_to)[1])
    if request.args.get("q"):
        like = f"%{request.args['q'].strip()}%"
        query = query.filter(
            or_(
                Visit.patient.has(
                    or_(
                        PatientProfile.first_name.ilike(like),
                        PatientProfile.last_name.ilike(like),
                        PatientProfile.patient_number.ilike(like),
                    )
                ),
            )
        )
    sort = request.args.get("sort") or "-started_at"
    descending = sort.startswith("-")
    field = sort.lstrip("-")
    columns = {
        "started_at": Visit.started_at,
        "created_at": Visit.created_at,
        "completed_at": Visit.completed_at,
    }
    column = columns.get(field, Visit.started_at)
    query = query.order_by(column.desc() if descending else column.asc())
    from app.billing.state import visit_billing_state

    def row(visit):
        # BIL-18: the visit's billing state decides force-complete vs reissue.
        return {**serialize_visit(visit), **visit_billing_state(visit).as_dict()}

    return ok(paginated(query, row))


@bp.get("/admin/ai-interactions")
@auth_required(Role.ADMIN)
def list_ai_interactions():
    from app.ai_assistance.models import AIInteraction
    from app.ai_assistance.service import serialize_interaction
    from app.common.enums import AIFeature, AIStatus

    query = AIInteraction.query
    if request.args.get("feature"):
        query = query.filter(AIInteraction.feature == AIFeature(request.args["feature"]))
    if request.args.get("status"):
        query = query.filter(AIInteraction.status == AIStatus(request.args["status"]))
    query = query.order_by(AIInteraction.created_at.desc())
    return ok(paginated(query, serialize_interaction))


@bp.get("/admin/hospital-profile")
@auth_required(Role.ADMIN)
def get_hospital_profile():
    from app.admin import hospital_settings

    return ok(hospital_settings.serialize())


@bp.patch("/admin/hospital-profile")
@auth_required(Role.ADMIN)
def update_hospital_profile():
    from app.admin import hospital_settings
    from app.common.decorators import current_user

    return ok(
        hospital_settings.serialize(
            hospital_settings.update(request.get_json(silent=True) or {}, current_user())
        )
    )


@bp.post("/admin/hospital-profile/logo")
@auth_required(Role.ADMIN)
def upload_hospital_logo():
    from app.admin import hospital_settings
    from app.common.decorators import current_user

    return ok(
        hospital_settings.serialize(
            hospital_settings.save_logo(request.files.get("file"), current_user())
        )
    )


@bp.get("/admin/dashboard/summary")
@auth_required(Role.ADMIN)
def dashboard_summary():
    from app.common.decorators import current_user

    return ok(service.dashboard_summary(viewer=current_user()))


@bp.get("/admin/dashboard/pending-approvals")
@auth_required(Role.ADMIN)
def pending_approvals():
    return ok(service.pending_approvals())


@bp.get("/admin/dashboard/invoice-totals")
@auth_required(Role.ADMIN)
def invoice_totals():
    return ok(service.invoice_totals())


@bp.post("/admin/visits/<uuid:visit_id>/force-complete")
@auth_required(Role.ADMIN)
def force_complete_visit(visit_id):
    """Complete a stuck visit with a mandatory reason; finalizes its invoice (BIL-17)."""
    from app.billing.service import serialize_invoice
    from app.clinical_records.service import (
        force_complete_visit as force_complete,
    )
    from app.clinical_records.service import get_visit_or_404, serialize_visit
    from app.common.decorators import current_user

    visit = get_visit_or_404(visit_id)
    payload = request.get_json(silent=True) or {}
    visit, invoice = force_complete(visit, current_user(), payload.get("reason"))
    data = serialize_visit(visit, include_clinical=False)
    data["invoice"] = serialize_invoice(invoice) if invoice is not None else None
    return ok(data)


@bp.post("/admin/visits/<uuid:visit_id>/reissue-invoice")
@auth_required(Role.ADMIN)
def reissue_invoice(visit_id):
    """Replace a completed visit's voided bill with a new invoice (BIL-18)."""
    from app.billing.service import reissue_visit_invoice, serialize_invoice
    from app.clinical_records.service import get_visit_or_404
    from app.common.decorators import current_user
    from app.common.responses import created

    visit = get_visit_or_404(visit_id)
    payload = request.get_json(silent=True) or {}
    invoice = reissue_visit_invoice(visit, current_user(), payload.get("reason"))
    return created(serialize_invoice(invoice))


@bp.get("/admin/reports/invoice-violations")
@auth_required(Role.ADMIN)
def invoice_violations():
    """Read-only: existing invoices that break the payment/finalization rules."""
    from app.billing.lifecycle import invoice_rule_violations

    items = invoice_rule_violations()
    return ok({"items": items, "total": len(items)})
