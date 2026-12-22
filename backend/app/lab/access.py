"""Single lab-order access function, including covering-doctor delegations."""

from datetime import datetime

from app.common.base import as_utc, utcnow
from app.common.enums import Role
from app.extensions import db
from app.lab.delegation_models import DoctorDelegation


def doctor_profile_for(user):
    from app.scheduling.models import DoctorProfile

    if user is None or user.role != Role.DOCTOR:
        return None
    return DoctorProfile.query.filter_by(user_id=user.id).first()


def order_doctor_user_id(order):
    doctor = getattr(order, "doctor", None)
    return getattr(doctor, "user_id", None) if doctor is not None else None


def active_delegation(delegator_id, delegate_id, now=None, *, include_sensitive=None):
    """Direct active delegation for one delegate; chains are never followed."""
    if delegator_id is None or delegate_id is None:
        return None
    if str(delegator_id) == str(delegate_id):
        return None
    moment = as_utc(now or utcnow())
    query = DoctorDelegation.query.filter(
        DoctorDelegation.delegator_id == delegator_id,
        DoctorDelegation.delegate_id == delegate_id,
        DoctorDelegation.lab_results_and_alerts.is_(True),
        DoctorDelegation.revoked_at.is_(None),
        DoctorDelegation.start_at <= moment,
        DoctorDelegation.end_at > moment,
    )
    if include_sensitive is True:
        query = query.filter(DoctorDelegation.include_sensitive_results.is_(True))
    return query.order_by(DoctorDelegation.created_at.desc()).first()


def active_delegations_for_delegate(delegate_id, now=None, *, include_sensitive=None):
    moment = as_utc(now or utcnow())
    query = DoctorDelegation.query.filter(
        DoctorDelegation.delegate_id == delegate_id,
        DoctorDelegation.lab_results_and_alerts.is_(True),
        DoctorDelegation.revoked_at.is_(None),
        DoctorDelegation.start_at <= moment,
        DoctorDelegation.end_at > moment,
    )
    if include_sensitive is True:
        query = query.filter(DoctorDelegation.include_sensitive_results.is_(True))
    return query.order_by(DoctorDelegation.start_at).all()


def active_delegations_for_delegator(delegator_id, now=None):
    moment = as_utc(now or utcnow())
    return (
        DoctorDelegation.query.filter(
            DoctorDelegation.delegator_id == delegator_id,
            DoctorDelegation.revoked_at.is_(None),
            DoctorDelegation.start_at <= moment,
            DoctorDelegation.end_at > moment,
        )
        .order_by(DoctorDelegation.start_at)
        .all()
    )


def active_delegation_index(delegate_id, now=None):
    """Preload active delegations for one delegate for list/queue queries.

    Keys are the delegator user id. ``any`` is the same match as
    ``active_delegation``; ``sensitive`` additionally requires the sensitive
    opt-in. Returning a preloaded index avoids one/two queries per order in
    list views while ``can_act_for_order`` remains the single policy function.
    """
    index = {"any": {}, "sensitive": {}}
    if delegate_id is None:
        return index
    moment = as_utc(now or utcnow())
    rows = (
        DoctorDelegation.query.filter(
            DoctorDelegation.delegate_id == delegate_id,
            DoctorDelegation.lab_results_and_alerts.is_(True),
            DoctorDelegation.revoked_at.is_(None),
            DoctorDelegation.start_at <= moment,
            DoctorDelegation.end_at > moment,
        )
        .order_by(DoctorDelegation.created_at.desc())
        .all()
    )
    for row in rows:
        if str(row.delegator_id) == str(row.delegate_id):
            continue
        index["any"].setdefault(row.delegator_id, row)
        if row.include_sensitive_results:
            index["sensitive"].setdefault(row.delegator_id, row)
    return index


DELEGATE_ACTIONS = frozenset(
    {
        "view",
        "review",
        "acknowledge",
        "share",
        "unshare",
        "resend",
        "print",
        "export",
        "add_note",
    }
)
SENSITIVE_SCOPED_ACTIONS = frozenset(
    {"review", "acknowledge", "share", "unshare", "resend", "print", "export", "add_note"}
)
LAB_SENSITIVE_ACTIONS = frozenset({"view", "print", "export"})


def order_has_sensitive_items(order):
    """True when any order item is flagged sensitive (clinical scope required)."""
    return any(
        bool(getattr(item, "is_sensitive", False)) for item in (getattr(order, "items", None) or [])
    )


def can_act_for_order(user, order, action="view", now=None, *, delegations=None):
    """THE single place delegation is evaluated for lab orders/results.

    ``action`` is ``view`` (orders/results/reports/alerts), ``sensitive`` for
    restricted results, ``acknowledge``/``review``/``share``/``unshare`` for
    clinician actions, or ``manage`` for order edits. ``delegations`` is an
    optional preloaded ``active_delegation_index`` for list/queue queries.
    """
    if user is None or order is None:
        return False
    if (
        getattr(user, "status", None) is not None
        and str(getattr(user.status, "value", user.status)).upper() != "ACTIVE"
    ):
        return False
    order_doctor_id = order_doctor_user_id(order)
    if action == "sensitive":
        if user.role in (Role.LAB_TECHNICIAN, Role.SENIOR_LAB_TECHNOLOGIST, Role.LAB_MANAGER):
            return True
        if user.role == Role.DOCTOR:
            if order_doctor_id == user.id:
                return True
            if delegations is not None:
                return delegations["sensitive"].get(order_doctor_id) is not None
            return (
                active_delegation(
                    order_doctor_id,
                    user.id,
                    now=now,
                    include_sensitive=True,
                )
                is not None
            )
        return False
    if action in SENSITIVE_SCOPED_ACTIONS and order_has_sensitive_items(order):
        if user.role == Role.DOCTOR:
            if order_doctor_id == user.id:
                return True
            if action not in DELEGATE_ACTIONS:
                return False
            if delegations is not None:
                return delegations["sensitive"].get(order_doctor_id) is not None
            return (
                active_delegation(order_doctor_id, user.id, now=now, include_sensitive=True)
                is not None
            )
        if user.role in (Role.LAB_TECHNICIAN, Role.SENIOR_LAB_TECHNOLOGIST, Role.LAB_MANAGER):
            return action in LAB_SENSITIVE_ACTIONS
        return False
    if action == "view":
        if user.role == Role.ADMIN:
            return True
        if user.role in (Role.LAB_TECHNICIAN, Role.SENIOR_LAB_TECHNOLOGIST, Role.LAB_MANAGER):
            return True
        if user.role == Role.DOCTOR:
            if order_doctor_id == user.id:
                return True
            if delegations is not None:
                return delegations["any"].get(order_doctor_id) is not None
            return active_delegation(order_doctor_id, user.id, now=now) is not None
        return False
    if user.role == Role.ADMIN:
        return True
    if user.role in (Role.LAB_TECHNICIAN, Role.SENIOR_LAB_TECHNOLOGIST, Role.LAB_MANAGER):
        return True
    if user.role == Role.DOCTOR:
        if order_doctor_id == user.id:
            return True
        if action in DELEGATE_ACTIONS:
            if delegations is not None:
                return delegations["any"].get(order_doctor_id) is not None
            return active_delegation(order_doctor_id, user.id, now=now) is not None
    return False


def delegation_acting_for(user, order, action="view", now=None, *, delegations=None):
    """The delegation authorising ``user`` for ``order``, or None for direct/own."""
    if user is None or order is None or user.role != Role.DOCTOR:
        return None
    order_doctor_id = order_doctor_user_id(order)
    if order_doctor_id == user.id:
        return None
    sensitive_required = action == "sensitive" or (
        action in SENSITIVE_SCOPED_ACTIONS and order_has_sensitive_items(order)
    )
    if delegations is not None:
        key = "sensitive" if sensitive_required else "any"
        return delegations[key].get(order_doctor_id)
    return active_delegation(
        order_doctor_id,
        user.id,
        now=now,
        include_sensitive=True if sensitive_required else None,
    )


def delegation_audit_context(user, order, action="view", now=None):
    delegation = delegation_acting_for(user, order, action, now=now)
    if delegation is None:
        return {}
    return {
        "on_behalf_of": str(delegation.delegator_id),
        "delegation_id": str(delegation.id),
    }


def delegation_label_for(delegation):
    from app.auth.models import User

    delegator = db.session.get(User, delegation.delegator_id)
    return delegator.full_name if delegator else None


def is_active_delegation(delegation, now=None):
    return delegation is not None and delegation.derived_status(now) == "active"


def iso(value):
    return as_utc(value).isoformat() if isinstance(value, datetime) else value


def active_delegates_for_order(order, action="view", now=None):
    """Active delegate users for an order, respecting sensitive scope."""
    order_doctor_id = order_doctor_user_id(order)
    if order_doctor_id is None:
        return []
    from app.auth.models import User
    from app.common.enums import UserStatus

    delegates = []
    from app.lab.delegation_models import DoctorDelegation

    moment = as_utc(now or utcnow())
    rows = DoctorDelegation.query.filter(
        DoctorDelegation.delegator_id == order_doctor_id,
        DoctorDelegation.lab_results_and_alerts.is_(True),
        DoctorDelegation.revoked_at.is_(None),
        DoctorDelegation.start_at <= moment,
        DoctorDelegation.end_at > moment,
    ).all()
    for delegation in rows:
        if action == "sensitive" and not delegation.include_sensitive_results:
            continue
        user = db.session.get(User, delegation.delegate_id)
        if user is not None and user.role == Role.DOCTOR and user.status == UserStatus.ACTIVE:
            delegates.append(user)
    return delegates


def audit_sensitive_delegated_view(
    user, order, *, entity_type="lab_order", entity_id=None, commit=False, delegations=None
):
    """Record a delegated sensitive-result view when the delegation includes it."""
    delegation = delegation_acting_for(user, order, "sensitive", delegations=delegations)
    if delegation is None:
        return None
    from app.common.audit import record_audit

    record_audit(
        "lab.sensitive_result_view",
        entity_type,
        entity_id or getattr(order, "id", None),
        actor=user,
        after={
            "on_behalf_of": str(delegation.delegator_id),
            "delegation_id": str(delegation.id),
        },
    )
    if commit:
        db.session.commit()
    return delegation
