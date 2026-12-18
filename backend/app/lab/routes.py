"""Lab catalog API (phase 1). Roles come from app/lab/permissions.py."""

from flask import Blueprint, request

from app.common.decorators import auth_required, current_user
from app.common.errors import bad_request
from app.common.responses import created, ok
from app.lab import permissions as P
from app.lab import service

bp = Blueprint("lab", __name__)


def _body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _page(items):
    try:
        page = max(int(request.args.get("page", 1)), 1)
        size = max(1, min(int(request.args.get("page_size", 50)), 200))
    except ValueError as exc:
        raise bad_request("Invalid page") from exc
    total = len(items)
    return {
        "items": items[(page - 1) * size : page * size],
        "meta": {
            "page": page,
            "page_size": size,
            "total": total,
            "pages": (total + size - 1) // size,
        },
    }


# --- read ----------------------------------------------------------------------------


@bp.get("/lab/reference-data")
@auth_required(*P.CATALOG_VIEW)
def reference_data():
    return ok(service.reference_data())


@bp.post("/lab/units")
@auth_required(*P.UNIT_MANAGE)
def create_unit():
    return created(service.create_unit(_body(), current_user()))


@bp.get("/lab/catalog")
@auth_required(*P.CATALOG_VIEW)
def catalog():
    keys = ("q", "kind", "department_id", "specimen_type_id", "status", "sensitive")
    filters = {key: request.args.get(key) for key in keys}
    filters["loinc_status"] = request.args.get("loinc_status")
    filters["has_approved_version"] = request.args.get("has_approved_version")
    return ok(_page(service.catalog_query(filters)))


@bp.get("/lab/tests/<uuid:test_id>")
@auth_required(*P.CATALOG_VIEW)
def get_test(test_id):
    test = service._item("test", test_id)
    data = service.serialize_test(test, full=True)
    data["validation"] = service.validation_report(test)
    # LAB-6 billing link (outside the versioned snapshot: price is not catalog content).
    data["billing_service"] = _billing_service(test)
    return ok(data)


def _billing_service(test):
    from app.extensions import db
    from app.scheduling.models import Service
    from app.scheduling.service import serialize_service

    linked = db.session.get(Service, test.service_id) if test.service_id else None
    return serialize_service(linked) if linked else None


@bp.get("/lab/panels/<uuid:panel_id>")
@auth_required(*P.CATALOG_VIEW)
def get_panel(panel_id):
    panel = service._item("panel", panel_id)
    data = service.serialize_panel(panel, full=True)
    data["validation"] = service.validation_report(panel)
    data["billing_service"] = _billing_service(panel)
    return ok(data)


@bp.get("/lab/<any(test, panel):kind>s/<uuid:item_id>/versions")
@auth_required(*P.CATALOG_VIEW)
def versions(kind, item_id):
    return ok(service.version_history(kind, item_id))


@bp.get("/lab/<any(test, panel):kind>s/<uuid:item_id>/versions/<int:number>")
@auth_required(*P.CATALOG_VIEW)
def version(kind, item_id, number):
    found = service.get_version(kind, item_id, number)
    if found is None:
        from app.common.errors import not_found

        raise not_found("Version not found")
    return ok(found)


@bp.get("/lab/<any(test, panel):kind>s/<uuid:item_id>/diff")
@auth_required(*P.CATALOG_VIEW)
def version_diff(kind, item_id):
    try:
        old = int(request.args["from"])
        new = int(request.args["to"]) if request.args.get("to") else None
    except (KeyError, ValueError) as exc:
        raise bad_request("Give ?from=<version>[&to=<version>]") from exc
    return ok(service.version_diff(kind, item_id, old, new))


@bp.post("/lab/tests/<uuid:test_id>/preview")
@auth_required(*P.CATALOG_VIEW)
def preview(test_id):
    return ok(service.preview_item(service._item("test", test_id), _body()))


@bp.get("/lab/approvals")
@auth_required(*P.CATALOG_VIEW)
def approvals():
    return ok({"items": service.approvals_queue()})


@bp.get("/lab/formulas/<uuid:formula_id>/run-tests")
@auth_required(*P.CATALOG_VIEW)
def run_formula_tests(formula_id):
    return ok(service.run_formula_tests(formula_id))


@bp.get("/lab/loinc/search")
@auth_required(*P.LOINC_VIEW)
def loinc_search():
    return ok(
        {
            "items": [
                service.serialize_loinc(term)
                for term in service.search_loinc(request.args.get("q", ""))
            ]
        }
    )


@bp.get("/lab/loinc/status")
@auth_required(*P.LOINC_VIEW)
def loinc_status():
    return ok(service.loinc_status())


@bp.get("/lab/settings")
@auth_required(*P.SETTINGS_VIEW)
def get_settings():
    return ok(service.get_settings())


@bp.get("/lab/coag-calibrations")
@auth_required(*P.SETTINGS_VIEW)
def calibrations():
    from app.lab.models import LabCoagCalibration

    items = LabCoagCalibration.query.order_by(LabCoagCalibration.created_at.desc()).all()
    return ok({"items": [service.serialize_calibration(item) for item in items]})


@bp.get("/lab/search")
@auth_required(*P.DOCTOR_SEARCH)
def doctor_search():
    return ok(
        {
            "items": service.doctor_search(
                request.args.get("q"),
                request.args.get("department_id"),
                request.args.get("specimen_type_id"),
            )
        }
    )


# --- edit (lab manager) ---------------------------------------------------------------


@bp.post("/lab/tests")
@auth_required(*P.CATALOG_EDIT)
def create_test():
    return created(service.serialize_test(service.create_test(_body(), current_user()), full=True))


@bp.patch("/lab/tests/<uuid:test_id>")
@auth_required(*P.CATALOG_EDIT)
def update_test(test_id):
    test = service.update_test(service._item("test", test_id), _body(), current_user())
    return ok(service.serialize_test(test, full=True))


@bp.post("/lab/tests/<uuid:test_id>/duplicate")
@auth_required(*P.CATALOG_EDIT)
def duplicate_test(test_id):
    copy = service.duplicate_test(service._item("test", test_id), _body(), current_user())
    return created(service.serialize_test(copy, full=True))


@bp.post("/lab/<any(test, panel):kind>s/<uuid:item_id>/<any(activate, deactivate):action>")
@auth_required(*P.CATALOG_EDIT)
def set_active(kind, item_id, action):
    item = service.set_active(kind, item_id, action == "activate", current_user())
    serialize = service.serialize_test if kind == "test" else service.serialize_panel
    return ok(serialize(item))


@bp.post("/lab/tests/<uuid:test_id>/parameters")
@auth_required(*P.CATALOG_EDIT)
def add_parameter(test_id):
    parameter = service.add_parameter(service._item("test", test_id), _body(), current_user())
    return created(service.serialize_parameter(parameter))


@bp.patch("/lab/parameters/<uuid:parameter_id>")
@auth_required(*P.CATALOG_EDIT)
def update_parameter(parameter_id):
    return ok(
        service.serialize_parameter(service.update_parameter(parameter_id, _body(), current_user()))
    )


@bp.post("/lab/tests/<uuid:test_id>/parameters/order")
@auth_required(*P.CATALOG_EDIT)
def reorder_parameters(test_id):
    test = service.reorder_parameters(
        service._item("test", test_id), _body().get("parameter_ids"), current_user()
    )
    return ok(service.serialize_test(test, full=True))


@bp.post("/lab/parameters/<uuid:parameter_id>/ranges")
@auth_required(*P.CATALOG_EDIT)
def add_range(parameter_id):
    range_ = service.add_range(parameter_id, _body(), current_user())
    return created(service.serialize_range(range_))


@bp.patch("/lab/ranges/<uuid:range_id>")
@auth_required(*P.CATALOG_EDIT)
def update_range(range_id):
    return ok(service.serialize_range(service.update_range(range_id, _body(), current_user())))


@bp.put("/lab/parameters/<uuid:parameter_id>/formula")
@auth_required(*P.CATALOG_EDIT)
def save_formula(parameter_id):
    formula = service.save_formula(parameter_id, _body(), current_user())
    return ok(service.serialize_formula(formula))


@bp.post("/lab/formulas/<uuid:formula_id>/test-cases")
@auth_required(*P.CATALOG_EDIT)
def add_test_case(formula_id):
    service.add_test_case(formula_id, _body(), current_user())
    return created(service.run_formula_tests(formula_id))


@bp.post("/lab/rules")
@auth_required(*P.CATALOG_EDIT)
def add_rule():
    return created(service.serialize_rule(service.add_rule(_body(), current_user())))


@bp.patch("/lab/rules/<uuid:rule_id>")
@auth_required(*P.CATALOG_EDIT)
def update_rule(rule_id):
    return ok(service.serialize_rule(service.update_rule(rule_id, _body(), current_user())))


@bp.post("/lab/panels")
@auth_required(*P.CATALOG_EDIT)
def create_panel():
    return created(
        service.serialize_panel(service.create_panel(_body(), current_user()), full=True)
    )


@bp.patch("/lab/panels/<uuid:panel_id>")
@auth_required(*P.CATALOG_EDIT)
def update_panel(panel_id):
    panel = service.update_panel(service._item("panel", panel_id), _body(), current_user())
    return ok(service.serialize_panel(panel, full=True))


@bp.put("/lab/<any(test, panel, parameter):kind>s/<uuid:item_id>/loinc")
@auth_required(*P.CATALOG_EDIT)
def set_loinc(kind, item_id):
    item = service.set_loinc(kind, item_id, _body().get("loinc_num"), current_user())
    return ok({"loinc_code": item.loinc_code, "loinc_status": item.loinc_status})


@bp.post("/lab/<any(test, panel):kind>s/<uuid:item_id>/submit")
@auth_required(*P.CATALOG_EDIT)
def submit(kind, item_id):
    item = service.submit(kind, item_id, current_user())
    return ok({"workflow_status": item.workflow_status})


@bp.post("/lab/<any(test, panel):kind>s/<uuid:item_id>/approve")
@auth_required(*P.CATALOG_APPROVE)
def approve(kind, item_id):
    version = service.approve(kind, item_id, current_user(), _body().get("note"))
    return created(service.serialize_version(version))


@bp.post("/lab/<any(test, panel):kind>s/<uuid:item_id>/discard")
@auth_required(*P.CATALOG_APPROVE)
def discard(kind, item_id):
    item = service.discard(kind, item_id, current_user())
    return ok({"workflow_status": item.workflow_status})


@bp.post("/lab/approvals/bulk")
@auth_required(*P.CATALOG_APPROVE)
def bulk_approve():
    body = _body()
    return ok(service.bulk_approve(body.get("department_id"), current_user(), body.get("codes")))


# --- bulk catalog import/export and price linking -------------------------------------


def _uploaded_files():
    files = []
    for key in ("file", "files"):
        for item in request.files.getlist(key):
            if item and item.filename:
                files.append((item.filename, item.content_type or "", item.read()))
    return files


def _valid_only():
    value = (request.form.get("valid_only") or request.args.get("valid_only") or "").lower()
    return value in ("1", "true", "yes", "on")


def _attachment(content, content_type, filename):
    from flask import Response

    return Response(
        content,
        mimetype=content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@bp.get("/lab/catalog/template")
@auth_required(*P.CATALOG_EDIT)
def catalog_template():
    from app.lab import bulk

    fmt = request.args.get("format", "xlsx")
    data, content_type, filename = bulk.catalog_template("csv" if fmt == "csv" else "xlsx")
    return _attachment(data, content_type, filename)


@bp.post("/lab/catalog/import/preview")
@auth_required(*P.CATALOG_EDIT)
def catalog_import_preview():
    from app.lab import bulk

    return ok(bulk.preview_catalog_import(_uploaded_files()))


@bp.post("/lab/catalog/import/confirm")
@auth_required(*P.CATALOG_EDIT)
def catalog_import_confirm():
    from app.lab import bulk

    return ok(
        bulk.confirm_catalog_import(_uploaded_files(), current_user(), valid_only=_valid_only())
    )


@bp.get("/lab/catalog/export")
@auth_required(*P.CATALOG_EXPORT)
def catalog_export():
    from app.lab import bulk

    scope = request.args.get("scope") or request.args.get("which") or "approved"
    fmt = request.args.get("format", "xlsx")
    data, content_type, filename = bulk.export_catalog(
        scope, current_user(), "csv" if fmt == "csv" else "xlsx"
    )
    return _attachment(data, content_type, filename)


@bp.post("/lab/catalog/bulk-approve")
@auth_required(*P.CATALOG_APPROVE)
def bulk_review_approve():
    body = _body()
    return ok(service.bulk_approve_items(body.get("items"), current_user()))


@bp.get("/lab/catalog/prices/template")
@auth_required(*P.PRICE_IMPORT)
def price_template():
    from app.lab import bulk

    fmt = request.args.get("format", "xlsx")
    data, content_type, filename = bulk.price_template("csv" if fmt == "csv" else "xlsx")
    return _attachment(data, content_type, filename)


@bp.post("/lab/catalog/prices/import/preview")
@auth_required(*P.PRICE_IMPORT)
def price_import_preview():
    from app.lab import bulk

    return ok(bulk.preview_price_import(_uploaded_files()))


@bp.post("/lab/catalog/prices/import/confirm")
@auth_required(*P.PRICE_IMPORT)
def price_import_confirm():
    from app.lab import bulk

    return ok(
        bulk.confirm_price_import(_uploaded_files(), current_user(), valid_only=_valid_only())
    )


@bp.patch("/lab/settings")
@auth_required(*P.SETTINGS_PATCH)
def update_settings():
    return ok(service.update_settings(request.get_json(silent=True), current_user()))


@bp.post("/lab/coag-calibrations")
@auth_required(*P.SETTINGS_EDIT)
def add_calibration():
    return created(service.serialize_calibration(service.add_calibration(_body(), current_user())))


@bp.post("/lab/coag-calibrations/<uuid:calibration_id>/<any(activate, deactivate):action>")
@auth_required(*P.SETTINGS_EDIT)
def calibration_active(calibration_id, action):
    item = service.set_calibration_active(calibration_id, action == "activate", current_user())
    return ok(service.serialize_calibration(item))


# Register the phase 2 and phase 3 routes on bp.
from app.lab import covering_routes, order_routes, report_routes, result_routes  # noqa: E402,F401
