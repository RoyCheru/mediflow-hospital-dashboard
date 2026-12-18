"""Covering-doctor delegation, escalation settings and unreviewed result routes."""

from flask import request

from app.common.decorators import auth_required, current_user
from app.common.enums import Role
from app.common.errors import forbidden
from app.common.responses import created, ok
from app.lab import delegation, escalation, results
from app.lab.routes import _body, bp


def _delegations_list():
    filters = {
        "delegator_id": request.args.get("delegator_id"),
        "delegate_id": request.args.get("delegate_id"),
    }
    return ok({"items": delegation.list_delegations(current_user(), filters)})


@bp.get("/lab/delegations")
@auth_required(Role.DOCTOR, Role.ADMIN)
def list_delegations():
    return _delegations_list()


@bp.get("/doctor/delegations")
@auth_required(Role.DOCTOR, Role.ADMIN)
def doctor_list_delegations():
    return _delegations_list()


@bp.post("/lab/delegations")
@auth_required(Role.DOCTOR, Role.ADMIN)
def create_delegation():
    item = delegation.create_delegation(_body(), current_user())
    return created(delegation.serialize_delegation(item))


@bp.post("/doctor/delegations")
@auth_required(Role.DOCTOR, Role.ADMIN)
def doctor_create_delegation():
    item = delegation.create_delegation(_body(), current_user())
    return created(delegation.serialize_delegation(item))


def _revoke(delegation_id):
    item = delegation.revoke_delegation(delegation_id, _body(), current_user())
    return ok(delegation.serialize_delegation(item))


@bp.post("/lab/delegations/<uuid:delegation_id>/revoke")
@auth_required(Role.DOCTOR, Role.ADMIN)
def revoke_delegation(delegation_id):
    return _revoke(delegation_id)


@bp.post("/doctor/delegations/<uuid:delegation_id>/revoke")
@auth_required(Role.DOCTOR, Role.ADMIN)
def doctor_revoke_delegation(delegation_id):
    return _revoke(delegation_id)


@bp.get("/lab/delegation-candidates")
@bp.get("/doctor/delegation-candidates")
@auth_required(Role.DOCTOR, Role.ADMIN)
def delegation_candidates():
    from app.auth.models import User
    from app.common.enums import UserStatus
    from app.extensions import db
    from app.scheduling.models import Department, DoctorProfile

    rows = (
        db.session.query(User, DoctorProfile, Department)
        .join(DoctorProfile, DoctorProfile.user_id == User.id)
        .outerjoin(Department, Department.id == DoctorProfile.department_id)
        .filter(User.role == Role.DOCTOR, User.status == UserStatus.ACTIVE)
        .order_by(User.first_name, User.last_name)
        .all()
    )
    return ok(
        {
            "items": [
                {
                    "user_id": str(user.id),
                    "doctor_id": str(profile.id),
                    "name": user.full_name,
                    "department_id": str(profile.department_id) if profile.department_id else None,
                    "department": department.name if department else None,
                    "specialty": profile.specialty,
                }
                for user, profile, department in rows
            ]
        }
    )


@bp.get("/lab/delegations/covering")
@auth_required(Role.DOCTOR)
def covering_delegations():
    return ok({"items": delegation.covering_for(current_user().id)})


@bp.get("/doctor/covering")
@auth_required(Role.DOCTOR)
def doctor_covering():
    return ok({"items": delegation.covering_for(current_user().id)})


# --- escalation settings ---------------------------------------------------------------


@bp.get("/lab/escalation-settings")
@auth_required(Role.ADMIN, Role.LAB_MANAGER)
def get_escalation_settings():
    return ok(escalation.get_chain_settings())


@bp.patch("/lab/escalation-settings")
@auth_required(Role.ADMIN, Role.LAB_MANAGER)
def update_escalation_settings():
    return ok(escalation.update_chain_settings(_body(), current_user()))


@bp.get("/admin/lab-escalation-settings")
@auth_required(Role.ADMIN, Role.LAB_MANAGER)
def admin_get_escalation_settings():
    return ok(escalation.get_chain_settings())


@bp.patch("/admin/lab-escalation-settings")
@auth_required(Role.ADMIN, Role.LAB_MANAGER)
def admin_update_escalation_settings():
    return ok(escalation.update_chain_settings(_body(), current_user()))


# --- critical alert review queue views --------------------------------------------------


def _is_any_department_head(user):
    from app.scheduling.models import Department

    return user is not None and Department.query.filter_by(head_user_id=user.id).first() is not None


@bp.get("/lab/critical-alerts/admin-closures")
@auth_required(Role.ADMIN, Role.LAB_MANAGER, Role.DOCTOR)
def critical_admin_closures():
    user = current_user()
    if user.role == Role.DOCTOR and not _is_any_department_head(user):
        raise forbidden("Only the lab manager or a clinical lead can review admin closures")
    return ok(
        {
            "items": results.list_alerts(
                user, include_acknowledged=True, filter_name="admin_closures"
            )
        }
    )


# --- unreviewed ordinary results ---------------------------------------------------------


@bp.get("/lab/results/awaiting-review")
@auth_required(Role.DOCTOR)
def awaiting_review():
    return ok(results.unreviewed_results(current_user()))


@bp.get("/lab/results/overdue-review")
@auth_required(Role.ADMIN, Role.LAB_MANAGER)
def overdue_review():
    return ok(results.overdue_unreviewed_results(current_user()))


def _review(order_id):
    order = results.review_order(order_id, _body(), current_user())
    from app.lab.orders import serialize_order

    return ok(serialize_order(order, current_user()))


@bp.post("/lab/orders/<uuid:order_id>/review")
@auth_required(Role.DOCTOR)
def review_order(order_id):
    return _review(order_id)


@bp.post("/lab/results/<uuid:order_id>/review")
@auth_required(Role.DOCTOR)
def review_result(order_id):
    return _review(order_id)
