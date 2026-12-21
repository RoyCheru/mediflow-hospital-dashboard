"""Read-only diagnostics/repair helpers for critical-alert workflows."""

from __future__ import annotations

from app.common.base import utcnow


def report_stuck_critical_amendments():
    """List submitted amendments whose item still has an open critical alert.

    Read-only: does not verify, release, cancel or mutate anything. The report
    intentionally includes only identifiers/state/timestamps, never result
    values, test names or analytes.
    """
    from app.extensions import db
    from app.lab.order_models import LabOrder, LabOrderItem
    from app.lab.report_models import AmendmentStatus, LabResultAmendment
    from app.lab.result_models import LabCriticalAlert

    amendments = (
        LabResultAmendment.query.join(LabOrderItem, LabResultAmendment.item_id == LabOrderItem.id)
        .filter(LabResultAmendment.status == AmendmentStatus.SUBMITTED)
        .order_by(LabResultAmendment.submitted_at, LabResultAmendment.id)
        .all()
    )
    rows = []
    for amendment in amendments:
        alerts = (
            LabCriticalAlert.query.filter(
                LabCriticalAlert.item_id == amendment.item_id,
                LabCriticalAlert.acknowledged_at.is_(None),
            )
            .order_by(LabCriticalAlert.created_at, LabCriticalAlert.id)
            .all()
        )
        if not alerts:
            continue
        order = db.session.get(LabOrder, amendment.item.order_id)
        rows.append(
            {
                "amendment_id": str(amendment.id),
                "order_id": str(order.id) if order is not None else None,
                "order_reference": str(order.id)[:8].upper() if order is not None else None,
                "item_id": str(amendment.item_id),
                "submitted_at": amendment.submitted_at.isoformat()
                if amendment.submitted_at
                else None,
                "alerts": [
                    {
                        "alert_id": str(alert.id),
                        "current_level": alert.current_level,
                        "delivery_state": alert.delivery_state,
                    }
                    for alert in alerts
                ],
            }
        )
    return {
        "generated_at": utcnow().isoformat(),
        "count": len(rows),
        "items": rows,
    }
