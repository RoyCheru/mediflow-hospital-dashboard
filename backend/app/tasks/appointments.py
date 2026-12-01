from app.tasks.celery_app import celery


@celery.task(name="app.tasks.appointments.mark_no_shows")
def mark_no_shows():
    """APT-12: every minute, move past-due scheduled appointments to no-show."""
    from app.scheduling.no_show import mark_due_no_shows

    return {"marked": [str(item) for item in mark_due_no_shows()]}
