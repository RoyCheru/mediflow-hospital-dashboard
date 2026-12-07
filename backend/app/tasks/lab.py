from app.tasks.celery_app import celery


@celery.task(name="app.tasks.lab.critical_escalation")
def critical_escalation():
    """LAB-13: escalate critical results not acknowledged within the lab's timeout."""
    from app.lab.results import run_critical_escalations

    return run_critical_escalations()
