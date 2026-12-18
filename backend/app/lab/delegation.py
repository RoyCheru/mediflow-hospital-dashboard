"""Covering-doctor delegation CRUD, authorization, audit and notifications."""

from datetime import datetime

from app.common.audit import record_audit
from app.common.base import as_utc, utcnow
from app.common.enums import Role, UserStatus
from app.common.errors import conflict, forbidden, not_found, unprocessable
from app.extensions import db
from app.lab.access import can_act_for_order
from app.lab.delegation_models import DoctorDelegation

MIN_REASON = 5


def _uuid(value, field="id"):
    from uuid import UUID

    try:
        return UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise unprocessable("Invalid identifier", {field: ["Not a valid id"]}) from exc


def _datetime(value, field):
    if value in (None, ""):
        raise unprocessable("Missing date", {field: ["Required"]})
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise unprocessable("Invalid date", {field: ["Use an ISO date and time"]}) from exc
    return as_utc(parsed)


def _user_name(user_id):
    from app.auth.models import User

    user = db.session.get(User, user_id) if user_id else None
    return user.full_name if user else None


def _iso(value):
    return as_utc(value).isoformat() if value else None


def serialize_delegation(delegation, now=None):
    status = delegation.derived_status(now)
    return {
        "id": str(delegation.id),
        "delegator_id": str(delegation.delegator_id),
        "delegator_name": _user_name(delegation.delegator_id),
        "delegate_id": str(delegation.delegate_id),
        "delegate_name": _user_name(delegation.delegate_id),
        "start_at": _iso(delegation.start_at),
        "end_at": _iso(delegation.end_at),
        "reason": delegation.reason,
        "lab_results_and_alerts": delegation.lab_results_and_alerts,
        "include_sensitive_results": delegation.include_sensitive_results,
        "created_by_id": str(delegation.created_by_id),
        "created_by": _user_name(delegation.created_by_id),
        "created_at": _iso(delegation.created_at),
        "status": status,
        "active": status == "active",
        "revoked_by_id": str(delegation.revoked_by_id) if delegation.revoked_by_id else None,
        "revoked_by": _user_name(delegation.revoked_by_id),
        "revoked_at": _iso(delegation.revoked_at),
        "revoke_reason": delegation.revoke_reason,
    }


def _require_doctor(user, message="Choose an active doctor"):
    from app.scheduling.models import DoctorProfile

    if user is None or user.role != Role.DOCTOR or user.status != UserStatus.ACTIVE:
        raise unprocessable(message, {"user": ["Not an active doctor"]})
    profile = DoctorProfile.query.filter_by(user_id=user.id).first()
    if profile is None:
        raise unprocessable(message, {"user": ["Doctor profile not found"]})
    return profile


def _is_department_head(actor, delegator_id):
    if actor is None or actor.role != Role.DOCTOR:
        return False
    from app.scheduling.models import Department, DoctorProfile

    delegator_profile = DoctorProfile.query.filter_by(user_id=delegator_id).first()
    if delegator_profile is None:
        return False
    department = db.session.get(Department, delegator_profile.department_id)
    return bool(department is not None and department.head_user_id == actor.id)


def _can_manage(actor, delegation):
    if actor is None or actor.status != UserStatus.ACTIVE:
        return False
    if actor.role == Role.ADMIN:
        return True
    if actor.id == delegation.delegator_id:
        return True
    return _is_department_head(actor, delegation.delegator_id)


def _notify_delegation(delegation, event_type, actor):
    from app.notifications.service import notify

    context = {
        "entity_type": "doctor_delegation",
        "entity_id": str(delegation.id),
        "delegator_name": _user_name(delegation.delegator_id) or "Doctor",
        "delegate_name": _user_name(delegation.delegate_id) or "Doctor",
        "actor_name": actor.full_name if actor else "System",
        "start_at": _iso(delegation.start_at),
        "end_at": _iso(delegation.end_at),
        "recipient_user_ids": sorted({str(delegation.delegator_id), str(delegation.delegate_id)}),
        "staff_external": True,
        "severity": "INFO",
        "dedupe_key": f"{event_type}:{delegation.id}:{delegation.stored_status}",
    }
    try:
        notify(event_type, delegation, context)
    except Exception:  # noqa: BLE001 - notifications must not undo a delegation change
        db.session.rollback()


def list_delegations(actor, filters=None):
    """Delegations visible to the actor: own given/covering, or admin/head scope."""
    if actor is None or actor.role not in (Role.DOCTOR, Role.ADMIN):
        raise forbidden()
    filters = filters or {}
    query = DoctorDelegation.query
    if actor.role == Role.DOCTOR:
        from app.scheduling.models import Department, DoctorProfile

        profile = DoctorProfile.query.filter_by(user_id=actor.id).first()
        headed_ids = []
        if profile is not None:
            headed = Department.query.filter_by(head_user_id=actor.id).all()
            dept_ids = [dept.id for dept in headed]
            if dept_ids:
                headed_ids = [
                    row.user_id
                    for row in DoctorProfile.query.filter(
                        DoctorProfile.department_id.in_(dept_ids)
                    ).all()
                ]
        clauses = [
            DoctorDelegation.delegator_id == actor.id,
            DoctorDelegation.delegate_id == actor.id,
        ]
        if headed_ids:
            clauses.append(DoctorDelegation.delegator_id.in_(headed_ids))
        from sqlalchemy import or_

        query = query.filter(or_(*clauses))
    if filters.get("delegator_id"):
        query = query.filter(
            DoctorDelegation.delegator_id == _uuid(filters["delegator_id"], "delegator_id")
        )
    if filters.get("delegate_id"):
        query = query.filter(
            DoctorDelegation.delegate_id == _uuid(filters["delegate_id"], "delegate_id")
        )
    delegations = query.order_by(DoctorDelegation.start_at.desc()).all()
    now = utcnow()
    for delegation in delegations:
        delegation.sync_status(now)
    return [serialize_delegation(item, now) for item in delegations]


def covering_for(delegate_id, now=None):
    from app.lab.access import active_delegations_for_delegate

    return [
        serialize_delegation(item, now)
        for item in active_delegations_for_delegate(delegate_id, now=now)
    ]


def create_delegation(data, actor):
    if actor is None or actor.status != UserStatus.ACTIVE:
        raise forbidden()
    from app.auth.models import User

    delegator_value = data.get("delegator_id")
    if delegator_value:
        delegator = db.session.get(User, _uuid(delegator_value, "delegator_id"))
    else:
        delegator = actor if actor.role == Role.DOCTOR else None
    if delegator is None:
        raise unprocessable("Choose the doctor to cover")
    _require_doctor(delegator, "The delegator must be an active doctor")
    delegate = db.session.get(User, _uuid(data.get("delegate_id"), "delegate_id"))
    _require_doctor(delegate, "The delegate must be an active doctor")
    if delegator.id == delegate.id:
        raise unprocessable(
            "A doctor cannot delegate to themselves", {"delegate_id": ["Choose another doctor"]}
        )
    if actor.id != delegator.id:
        if actor.role != Role.ADMIN and not _is_department_head(actor, delegator.id):
            raise forbidden(
                "Only the doctor, an admin or the department head can create this delegation"
            )
        if actor.id == delegate.id:
            raise forbidden("A delegate cannot create their own delegation")
    start_at = _datetime(data.get("start_at"), "start_at")
    end_at = _datetime(data.get("end_at"), "end_at")
    if end_at <= start_at:
        raise unprocessable(
            "The end must be after the start", {"end_at": ["Must be after start_at"]}
        )
    reason = (data.get("reason") or "").strip()
    if len(reason) < MIN_REASON:
        raise unprocessable(
            "Give a reason for the delegation",
            {"reason": [f"At least {MIN_REASON} characters"]},
        )
    lab_scope = data.get("lab_results_and_alerts", True)
    if not isinstance(lab_scope, bool):
        raise unprocessable("Invalid scope", {"lab_results_and_alerts": ["Use true or false"]})
    include_sensitive = data.get("include_sensitive_results", False)
    if not isinstance(include_sensitive, bool):
        raise unprocessable(
            "Invalid sensitive scope",
            {"include_sensitive_results": ["Use true or false"]},
        )
    if lab_scope:
        overlap = DoctorDelegation.query.filter(
            DoctorDelegation.delegator_id == delegator.id,
            DoctorDelegation.lab_results_and_alerts.is_(True),
            DoctorDelegation.revoked_at.is_(None),
            DoctorDelegation.start_at < end_at,
            DoctorDelegation.end_at > start_at,
        ).first()
        if overlap is not None:
            raise conflict(
                "This doctor already has an overlapping delegation for this scope",
                {"code": "DELEGATION_OVERLAP"},
            )
    now = utcnow()
    delegation = DoctorDelegation(
        delegator_id=delegator.id,
        delegate_id=delegate.id,
        start_at=start_at,
        end_at=end_at,
        reason=reason[:1000],
        lab_results_and_alerts=lab_scope,
        include_sensitive_results=include_sensitive,
        created_by_id=actor.id,
    )
    delegation.stored_status = delegation.derived_status(now)
    db.session.add(delegation)
    db.session.flush()
    record_audit(
        "delegation.create",
        "doctor_delegation",
        delegation.id,
        actor=actor,
        after=serialize_delegation(delegation, now),
    )
    db.session.commit()
    _notify_delegation(delegation, "lab.delegation_created", actor)
    return delegation


def revoke_delegation(delegation_id, data, actor):
    delegation = db.session.get(DoctorDelegation, _uuid(delegation_id, "delegation_id"))
    if delegation is None:
        raise not_found("Delegation not found")
    if actor.id == delegation.delegate_id and actor.role != Role.ADMIN:
        raise forbidden("A delegate cannot revoke a delegation")
    if not _can_manage(actor, delegation):
        raise forbidden(
            "Only the delegator, an admin or the department head can revoke this delegation"
        )
    if delegation.revoked_at is not None:
        raise conflict("This delegation is already revoked", {"code": "DELEGATION_ALREADY_REVOKED"})
    reason = (data.get("reason") or "").strip()
    if len(reason) < MIN_REASON:
        raise unprocessable(
            "Give a reason for revoking the delegation",
            {"reason": [f"At least {MIN_REASON} characters"]},
        )
    now = utcnow()
    before = serialize_delegation(delegation, now)
    delegation.revoked_at = now
    delegation.revoked_by_id = actor.id
    delegation.revoke_reason = reason[:1000]
    delegation.stored_status = "revoked"
    db.session.flush()
    record_audit(
        "delegation.revoke",
        "doctor_delegation",
        delegation.id,
        actor=actor,
        before=before,
        after=serialize_delegation(delegation, now),
    )
    db.session.commit()
    from app.lab.escalation import reassign_pending_alerts_for_delegation

    reassign_pending_alerts_for_delegation(delegation, now=now, actor=actor)
    _notify_delegation(delegation, "lab.delegation_revoked", actor)
    return delegation


def delegation_for_order_access(user, order, action="view", now=None):
    """Return the active delegation authorising ``user`` for ``order`` (or None)."""
    if not can_act_for_order(user, order, action, now=now):
        return None
    if user.role != Role.DOCTOR:
        return None
    from app.lab.access import delegation_acting_for

    return delegation_acting_for(user, order, action, now=now)
