from celery import Celery

from app import create_app

flask_app = create_app()
celery = Celery(
    "mediflow",
    broker=flask_app.config["CELERY_BROKER_URL"],
    backend=flask_app.config["CELERY_RESULT_BACKEND"],
    # Task modules the worker must import; without this it registers no tasks
    # and rejects every scheduled job as unregistered.
    include=[
        "app.tasks.notifications",
        "app.tasks.outbox",
        "app.tasks.claims",
        "app.tasks.documents",
        "app.tasks.appointments",
        "app.tasks.pharmacy",
        "app.tasks.lab",
    ],
)
celery.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    beat_schedule={
        "dispatch-due-notifications": {
            "task": "app.tasks.notifications.dispatch_due",
            "schedule": float(flask_app.config["NOTIFICATION_QUEUE_POLL_SECONDS"]),
        },
        "process-outbox": {
            "task": "app.tasks.outbox.process",
            "schedule": 60.0,
        },
        "claim-aging-check": {
            "task": "app.tasks.claims.check_aging",
            "schedule": 86400.0,
        },
        # Idempotent and keyed to the hospital day; hourly so the day change in
        # the hospital time zone is picked up within the hour.
        "pharmacy-expiry-check": {
            "task": "app.tasks.pharmacy.expiry_check",
            "schedule": 3600.0,
        },
        "pharmacy-reconciliation": {
            "task": "app.tasks.pharmacy.reconcile",
            "schedule": 86400.0,
        },
        # Escalation timing is a lab setting (default 30 minutes); checked each minute.
        "lab-critical-escalation": {
            "task": "app.tasks.lab.critical_escalation",
            "schedule": 60.0,
        },
        "appointment-no-show": {
            "task": "app.tasks.appointments.mark_no_shows",
            "schedule": 60.0,
        },
        "queue-wait-scan": {
            "task": "app.tasks.notifications.queue_wait_scan",
            "schedule": 60.0,
        },
        "appointment-reminders": {
            "task": "app.tasks.notifications.appointment_reminders",
            "schedule": 300.0,
        },
        "notification-retention": {
            "task": "app.tasks.notifications.archive_old",
            "schedule": 86400.0,
        },
        "cash-reconciliation-check": {
            "task": "app.tasks.notifications.cash_reconciliation_check",
            "schedule": 86400.0,
        },
    },
)


class FlaskContextTask(celery.Task):
    def __call__(self, *args, **kwargs):
        with flask_app.app_context():
            return super().__call__(*args, **kwargs)


celery.Task = FlaskContextTask
