"""Patient health trends API (TRD-1..TRD-14)."""

from flask import Blueprint, request

from app.common.decorators import auth_required, current_user
from app.common.enums import Role
from app.common.responses import created, ok
from app.trends import service

bp = Blueprint("trends", __name__)


def _body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


# --- trends ------------------------------------------------------------------------------


@bp.get("/patients/<uuid:patient_id>/trends")
@auth_required(Role.DOCTOR, Role.ADMIN)
def patient_trends(patient_id):
    return ok(
        service.patient_trends(
            patient_id,
            current_user(),
            panel_codes=request.args.get("panels"),
            date_from=request.args.get("from"),
            date_to=request.args.get("to"),
            include_history=request.args.get("history") in {"1", "true"},
        )
    )


@bp.get("/doctor/monitoring-due")
@auth_required(Role.DOCTOR)
def monitoring_due():
    return ok({"items": service.monitoring_due(current_user())})


# --- conditions ---------------------------------------------------------------------------


@bp.get("/patients/<uuid:patient_id>/conditions")
@auth_required(Role.DOCTOR, Role.ADMIN)
def list_conditions(patient_id):
    return ok({"items": service.list_conditions(patient_id, current_user())})


@bp.post("/patients/<uuid:patient_id>/conditions")
@auth_required(Role.DOCTOR)
def create_condition(patient_id):
    return created(
        service.serialize_condition(service.create_condition(patient_id, _body(), current_user()))
    )


@bp.patch("/patients/conditions/<uuid:condition_id>")
@auth_required(Role.DOCTOR)
def update_condition(condition_id):
    return ok(
        service.serialize_condition(service.update_condition(condition_id, _body(), current_user()))
    )


# --- pregnancy ----------------------------------------------------------------------------


@bp.get("/patients/<uuid:patient_id>/pregnancies")
@auth_required(Role.DOCTOR, Role.ADMIN)
def list_pregnancies(patient_id):
    return ok({"items": service.list_pregnancies(patient_id, current_user())})


@bp.post("/patients/<uuid:patient_id>/pregnancies")
@auth_required(Role.DOCTOR)
def create_pregnancy(patient_id):
    return created(
        service.serialize_pregnancy(service.create_pregnancy(patient_id, _body(), current_user()))
    )


@bp.patch("/patients/pregnancies/<uuid:pregnancy_id>")
@auth_required(Role.DOCTOR)
def update_pregnancy(pregnancy_id):
    return ok(
        service.serialize_pregnancy(service.update_pregnancy(pregnancy_id, _body(), current_user()))
    )


# --- clinical events ----------------------------------------------------------------------


@bp.get("/patients/<uuid:patient_id>/clinical-events")
@auth_required(Role.DOCTOR, Role.ADMIN)
def list_events(patient_id):
    return ok(
        {
            "items": service.list_events(
                patient_id,
                current_user(),
                request.args.get("from"),
                request.args.get("to"),
            )
        }
    )


@bp.post("/patients/<uuid:patient_id>/clinical-events")
@auth_required(Role.DOCTOR)
def create_event(patient_id):
    return created(
        service.serialize_event(service.create_event(patient_id, _body(), current_user()))
    )


# --- observations and targets --------------------------------------------------------------


@bp.post("/patients/<uuid:patient_id>/observations")
@auth_required(Role.DOCTOR)
def create_observation(patient_id):
    item = service.create_external_observation(patient_id, _body(), current_user())
    return created(
        {
            "id": str(item.id),
            "measurement_code": item.measurement_code,
            "display_name": item.display_name,
            "observed_at": service._iso(item.observed_at),
            "unit": item.unit,
            "unit_differs": item.unit_differs,
        }
    )


@bp.post("/patients/<uuid:patient_id>/targets")
@auth_required(Role.DOCTOR)
def set_target(patient_id):
    target = service.set_target(patient_id, _body(), current_user())
    return created(
        {
            "id": str(target.id),
            "measurement_code": target.measurement_code,
            "target_low": target.target_low,
            "target_high": target.target_high,
            "reason": target.reason,
        }
    )


# --- admin panels and settings -------------------------------------------------------------


@bp.get("/admin/monitoring-panels")
@auth_required(Role.ADMIN)
def list_panels():
    status = request.args.get("status")
    panels = service.list_panels(request.args.get("condition_code"), status)
    return ok({"items": [service.serialize_panel(panel) for panel in panels]})


@bp.post("/admin/monitoring-panels")
@auth_required(Role.ADMIN)
def create_panel():
    return created(service.serialize_panel(service.create_panel(_body(), current_user())))


@bp.patch("/admin/monitoring-panels/<uuid:panel_id>")
@auth_required(Role.ADMIN)
def update_panel(panel_id):
    return ok(service.serialize_panel(service.update_panel(panel_id, _body(), current_user())))


@bp.post("/admin/monitoring-panels/<uuid:panel_id>/approve")
@auth_required(Role.ADMIN, Role.DOCTOR)
def approve_panel(panel_id):
    return ok(service.serialize_panel(service.approve_panel(panel_id, _body(), current_user())))


@bp.get("/admin/trend-settings")
@auth_required(Role.ADMIN)
def trend_settings():
    return ok(service.get_trend_settings())


@bp.patch("/admin/trend-settings")
@auth_required(Role.ADMIN)
def update_trend_settings():
    return ok(service.update_trend_settings(_body(), current_user()))
