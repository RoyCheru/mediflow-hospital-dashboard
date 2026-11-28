from datetime import timedelta

from app.common.base import as_utc, utcnow
from app.common.enums import ClaimStatus
from app.tasks.celery_app import celery


@celery.task(name="app.tasks.claims.check_aging")
def check_aging():
    from app.claims.models import Claim
    from app.notifications import service
    from app.notifications.emitters import notify
    from app.notifications.models import NotificationRule

    rule = NotificationRule.query.filter_by(event_type="claim.aging").first()
    thresholds = (
        rule.aging_days
        if rule and rule.aging_days
        else (service.get_setting("claim_aging_days", [14, 30, 60]) or [14, 30, 60])
    )
    oldest = min(thresholds) if thresholds else 14
    cutoff = utcnow() - timedelta(days=oldest)
    claims = Claim.query.filter(
        Claim.status.in_([ClaimStatus.SUBMITTED, ClaimStatus.UNDER_REVIEW]),
        Claim.submitted_at <= cutoff,
    ).all()
    created = 0
    for claim in claims:
        age = (utcnow() - as_utc(claim.submitted_at)).days
        band = next((value for value in sorted(thresholds, reverse=True) if age >= value), oldest)
        created += len(
            notify(
                "claim.aging",
                claim,
                {
                    "entity_type": "claim",
                    "entity_id": str(claim.id),
                    "claim_id": str(claim.id),
                    "invoice_id": str(claim.invoice_id),
                    "age_days": age,
                    "severity": "WARNING",
                    "dedupe_key": f"claim.aging:{claim.id}:{band}",
                },
            )
        )
    return {"claims": len(claims), "notifications": created}
