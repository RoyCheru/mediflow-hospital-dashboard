from app.tasks.celery_app import celery


@celery.task(name="app.tasks.pharmacy.expiry_check")
def expiry_check():
    """PHM-6: mark expired batches and alert on the expiry windows (hospital day)."""
    from app.pharmacy.service import run_expiry_check

    return run_expiry_check()


@celery.task(name="app.tasks.pharmacy.reconcile")
def reconcile():
    """PHM-8: report cached stock that differs from the ledger; never corrects it."""
    from app.pharmacy.service import run_reconciliation

    return run_reconciliation()
