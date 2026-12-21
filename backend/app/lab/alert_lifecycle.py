"""Single alert creation/chain-start path and recovery helpers (D-02)."""

from __future__ import annotations

from app.common.audit import record_audit
from app.common.base import as_utc, utcnow
from app.extensions import db
from app.lab.alert_constants import (
    AlertDeliveryState,
    CriticalAlertSource,
)


def has_level_one_history(alert_id):
    """True when the alert has at least one level-1 escalation history row."""
    from app.lab.delegation_models import LabCriticalAlertEscalation

    return (
        db.session.query(LabCriticalAlertEscalation.id)
        .filter_by(alert_id=alert_id, level=1)
        .first()
        is not None
    )


def open_critical_alert(
    order_item,
    source=CriticalAlertSource.RELEASE,
    linked_alert=None,
    *,
    amendment=None,
    actor=None,
    when=None,
    commit=False,
):
    """Create a critical alert and start its escalation chain in one place.

    The alert row, audit entry, level-1 notification(s), delivery rows and the
    first escalation rows are written in the caller's transaction. Callers
    (release verification and amendment verification) commit once so an alert
    cannot exist without its chain start, or vice versa.
    """
    from app.lab.escalation import start_alert_chain
    from app.lab.result_models import LabCriticalAlert

    if source not in CriticalAlertSource.ALL:
        raise ValueError(f"Unknown critical alert source: {source}")
    moment = as_utc(when or utcnow())
    order = order_item.order
    doctor_user_id = order.doctor.user_id if order.doctor is not None else None
    alert = LabCriticalAlert(
        item_id=order_item.id,
        order_id=order_item.order_id,
        patient_id=order.patient_id,
        doctor_user_id=doctor_user_id,
        released_at=moment,
        amendment_id=amendment.id if amendment is not None else None,
        previous_alert_id=linked_alert.id if linked_alert is not None else None,
        current_level=1,
        delivery_state=AlertDeliveryState.PENDING,
    )
    db.session.add(alert)
    db.session.flush()
    record_audit(
        "lab.critical_alert_raised",
        "lab_critical_alert",
        alert.id,
        actor=actor,
        after={
            "item_id": str(order_item.id),
            "released_at": moment.isoformat(),
            "previous_alert_id": str(linked_alert.id) if linked_alert is not None else None,
            "source": source,
        },
    )
    start_alert_chain(alert, now=moment, commit=False)
    if commit:
        db.session.commit()
    else:
        db.session.flush()
    return alert


def recover_open_alert_level_one(alert, now=None, *, source="escalation_job"):
    """Start missing level-1 history for an open legacy pending alert once.

    Returns True when level 1 was started, False when level-1 history already
    exists. The caller owns the transaction/commit.
    """
    from app.lab.escalation import start_alert_chain

    if has_level_one_history(alert.id):
        return False
    moment = as_utc(now or utcnow())
    start_alert_chain(alert, now=moment, commit=False)
    db.session.flush()
    record_audit(
        "lab.critical_alert_chain_recovered",
        "lab_critical_alert",
        alert.id,
        actor_role="SYSTEM",
        after={
            "level": 1,
            "delivery_state": alert.delivery_state,
            "amendment_id": str(alert.amendment_id) if alert.amendment_id else None,
            "source": source,
        },
    )
    db.session.flush()
    return True


def alert_chain_recovery_candidates():
    """Open amended alerts with no escalation history yet (backfill candidates)."""
    from app.lab.delegation_models import LabCriticalAlertEscalation
    from app.lab.result_models import LabCriticalAlert

    alerts = (
        LabCriticalAlert.query.filter(
            LabCriticalAlert.amendment_id.isnot(None),
            LabCriticalAlert.acknowledged_at.is_(None),
        )
        .order_by(LabCriticalAlert.created_at, LabCriticalAlert.id)
        .all()
    )
    candidates = []
    skipped = 0
    for alert in alerts:
        has_history = (
            db.session.query(LabCriticalAlertEscalation.id).filter_by(alert_id=alert.id).first()
            is not None
        )
        if has_history:
            skipped += 1
        else:
            candidates.append(alert)
    return candidates, skipped
