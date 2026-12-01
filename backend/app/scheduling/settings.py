"""Appointment rules (admin Settings → Appointment rules), kept in system_settings."""

from app.common.audit import record_audit
from app.common.errors import unprocessable
from app.extensions import db

DEFAULTS = {
    "no_show_auto_enabled": True,
    "no_show_grace_minutes": 30,
}
GRACE_MIN = 5
GRACE_MAX = 240


def get_appointment_settings():
    from app.notifications.models import SystemSetting

    rows = {
        row.key: row.value
        for row in SystemSetting.query.filter(SystemSetting.key.in_(list(DEFAULTS))).all()
    }
    return {key: rows.get(key, default) for key, default in DEFAULTS.items()}


def _validate(values):
    if not isinstance(values, dict) or not values:
        raise unprocessable("Send at least one setting", {"settings": ["Nothing to update"]})
    errors = {}
    unknown = sorted(set(values) - set(DEFAULTS))
    for key in unknown:
        errors[key] = ["Unknown setting"]
    if "no_show_auto_enabled" in values and not isinstance(values["no_show_auto_enabled"], bool):
        errors["no_show_auto_enabled"] = ["Use true or false"]
    if "no_show_grace_minutes" in values:
        grace = values["no_show_grace_minutes"]
        # bool is an int in Python; refuse it explicitly.
        if isinstance(grace, bool) or not isinstance(grace, int):
            errors["no_show_grace_minutes"] = ["Use a whole number of minutes"]
        elif not GRACE_MIN <= grace <= GRACE_MAX:
            errors["no_show_grace_minutes"] = [
                f"Use a value from {GRACE_MIN} to {GRACE_MAX} minutes"
            ]
    if errors:
        raise unprocessable("Invalid appointment settings", errors)


def update_appointment_settings(values, actor):
    """Validate, store and audit (old and new values). The no-show job reads the
    settings on every run, so a change applies on the next run."""
    from app.notifications.models import SystemSetting

    _validate(values)
    current = get_appointment_settings()
    changed = {key: value for key, value in values.items() if current[key] != value}
    if changed:
        for key, value in changed.items():
            row = SystemSetting.query.filter_by(key=key).first()
            if row is None:
                db.session.add(SystemSetting(key=key, value=value, updated_by_id=actor.id))
            else:
                row.value = value
                row.updated_by_id = actor.id
        record_audit(
            "appointment_settings.update",
            "system_setting",
            None,
            actor=actor,
            before={key: current[key] for key in changed},
            after=changed,
        )
        db.session.commit()
    return get_appointment_settings()
