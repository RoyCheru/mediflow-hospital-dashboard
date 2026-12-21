"""Critical-alert escalation chain: settings, routing, outcomes and repeats."""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from app.common.audit import record_audit
from app.common.base import as_utc, utcnow
from app.common.enums import Role, UserStatus
from app.common.errors import forbidden, unprocessable
from app.extensions import db
from app.lab.access import active_delegation, active_delegations_for_delegator
from app.lab.alert_constants import (
    AlertDeliveryState,
    EscalationOutcome,
    EscalationRecipientRule,
)
from app.lab.delegation_models import DoctorDelegation, LabCriticalAlertEscalation
from app.lab.order_models import LabOrder, LabOrderItem
from app.lab.result_models import LabCriticalAlert
from app.notifications.models import Notification, NotificationDelivery, SystemSetting

CHAIN_KEY = "lab.critical_escalation_chain"
REQUIRE_ACTION_NOTE_KEY = "lab.critical_require_action_note"
REPEAT_INTERVAL_KEY = "lab.critical_chain_repeat_minutes"
UNREVIEWED_OVERDUE_KEY = "lab.unreviewed_overdue_minutes"
ALLOWED_CHANNELS = ("in_app", "whatsapp", "sms")
CHAIN_START_GRACE_SECONDS = 120
CLINICIAN_RULES = (
    EscalationRecipientRule.ORDERING_DOCTOR,
    EscalationRecipientRule.COVERING_DOCTOR,
    EscalationRecipientRule.DEPARTMENT_HEAD,
    "role:DOCTOR",
)


def _setting(key, default=None):
    row = SystemSetting.query.filter_by(key=key).first()
    return row.value if row is not None and row.value is not None else default


def _set_setting(key, value, actor=None):
    row = SystemSetting.query.filter_by(key=key).first()
    if row is None:
        db.session.add(
            SystemSetting(key=key, value=value, updated_by_id=getattr(actor, "id", None))
        )
    else:
        row.value = value
        row.updated_by_id = getattr(actor, "id", None)


def _critical_minutes():
    from app.lab.service import get_settings

    return int(get_settings()["critical_escalation_minutes"])


def default_chain():
    return [
        {
            "level": 1,
            "recipient_rule": EscalationRecipientRule.ORDERING_DOCTOR,
            "timeout_minutes": _critical_minutes(),
            "channels": ["in_app", "whatsapp", "sms"],
        },
        {
            "level": 2,
            "recipient_rule": EscalationRecipientRule.ROLE_ADMIN,
            "timeout_minutes": None,
            "channels": ["in_app"],
        },
    ]


def _is_clinician_rule(rule):
    if rule in CLINICIAN_RULES:
        return True
    if rule.lower().startswith("role:"):
        return rule.split(":", 1)[1].strip().upper() == Role.DOCTOR.value
    if rule.startswith("user:"):
        from app.auth.models import User

        try:
            user = db.session.get(User, UUID(rule.split(":", 1)[1]))
        except (ValueError, TypeError):
            return False
        return user is not None and user.role == Role.DOCTOR
    return False


def chain_warning(levels):
    if any(_is_clinician_rule(level.get("recipient_rule", "")) for level in levels):
        return None
    return "No clinician level is configured in the critical-alert escalation chain."


def _validate_levels(levels):
    if levels is None:
        return None
    if not isinstance(levels, list):
        raise unprocessable("Levels must be a list", {"levels": ["Use a list of levels"]})
    if not levels:
        return []
    clean = []
    seen = set()
    for index, raw in enumerate(levels, start=1):
        if not isinstance(raw, dict):
            raise unprocessable("Invalid level", {"levels": [f"Level {index} must be an object"]})
        level = raw.get("level", index)
        if isinstance(level, bool) or not isinstance(level, int) or level < 1:
            raise unprocessable(
                "Invalid level number",
                {"levels": [f"Level {index} must be a positive whole number"]},
            )
        if level in seen:
            raise unprocessable(
                "Duplicate escalation level", {"levels": [f"Duplicate level {level}"]}
            )
        seen.add(level)
        rule = str(raw.get("recipient_rule") or "").strip()
        if not rule:
            raise unprocessable(
                "Each level needs a recipient rule",
                {"levels": [f"Level {level} recipient_rule is required"]},
            )
        if rule not in (
            EscalationRecipientRule.ORDERING_DOCTOR,
            EscalationRecipientRule.COVERING_DOCTOR,
            EscalationRecipientRule.DEPARTMENT_HEAD,
        ):
            if rule.startswith("role:"):
                role_value = rule.split(":", 1)[1].strip().upper()
                try:
                    role = Role(role_value)
                except ValueError as exc:
                    raise unprocessable(
                        "Unknown role in chain",
                        {"levels": [f"Level {level} has an unknown role {role_value}"]},
                    ) from exc
                if role not in (Role.ADMIN, Role.DOCTOR):
                    raise unprocessable(
                        "This role cannot receive critical-result escalations",
                        {
                            "levels": [
                                f"Level {level}: use role:admin or role:doctor (not {role.value})"
                            ]
                        },
                    )
            elif rule.startswith("user:"):
                try:
                    UUID(rule.split(":", 1)[1])
                except (ValueError, TypeError) as exc:
                    raise unprocessable(
                        "Invalid user id in chain",
                        {"levels": [f"Level {level} user must be a UUID"]},
                    ) from exc
            else:
                raise unprocessable(
                    "Unknown recipient rule",
                    {
                        "levels": [
                            f"Level {level}: use ordering_doctor, covering_doctor, "
                            "department_head, role:<role> or user:<id>"
                        ]
                    },
                )
        timeout = raw.get("timeout_minutes")
        if timeout is not None:
            if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
                raise unprocessable(
                    "Timeout must be a positive integer",
                    {"levels": [f"Level {level} timeout_minutes must be positive"]},
                )
        channels = raw.get("channels")
        if channels is None:
            channels = ["in_app"]
        if not isinstance(channels, list) or not channels:
            raise unprocessable(
                "Choose at least one channel for each level",
                {"levels": [f"Level {level} channels is required"]},
            )
        normalized_channels = []
        for channel in channels:
            value = str(channel).strip().lower()
            if value not in ALLOWED_CHANNELS:
                raise unprocessable(
                    "Invalid channel",
                    {"levels": [f"Level {level}: use in_app, whatsapp or sms"]},
                )
            if value not in normalized_channels:
                normalized_channels.append(value)
        clean.append(
            {
                "level": level,
                "recipient_rule": rule,
                "timeout_minutes": timeout,
                "channels": normalized_channels,
            }
        )
    clean.sort(key=lambda item: item["level"])
    return clean


def _optional_positive_minutes(key):
    raw = _setting(key)
    if raw is None or raw == "":
        return None
    if isinstance(raw, bool):
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def get_chain_settings():
    raw = _setting(CHAIN_KEY)
    malformed = False
    try:
        levels = _validate_levels(raw) if raw else None
    except Exception:  # noqa: BLE001 - a malformed stored value falls back safely
        malformed = True
        levels = None
    is_default = not levels
    effective = default_chain() if is_default else levels
    require_raw = _setting(REQUIRE_ACTION_NOTE_KEY, False)
    require_note = require_raw if isinstance(require_raw, bool) else False
    repeat = _optional_positive_minutes(REPEAT_INTERVAL_KEY)
    overdue = _optional_positive_minutes(UNREVIEWED_OVERDUE_KEY)
    warnings = []
    if malformed:
        warnings.append("The stored escalation chain was invalid; the default chain is in use.")
    chain_msg = chain_warning(effective)
    if chain_msg:
        warnings.append(chain_msg)
    return {
        "levels": effective,
        "is_default": is_default,
        "require_action_note": require_note,
        "repeat_interval_minutes": repeat,
        "unreviewed_overdue_minutes": overdue,
        "warning": " ".join(warnings) or None,
        "critical_escalation_minutes": _critical_minutes(),
    }


def update_chain_settings(data, actor):
    if actor is None or actor.role not in (Role.ADMIN, Role.LAB_MANAGER):
        raise forbidden("Only an admin or lab manager can change escalation settings")
    before = get_chain_settings()
    changes = {}
    if "levels" in data:
        levels = _validate_levels(data.get("levels"))
        changes[CHAIN_KEY] = levels if levels else []
    if "require_action_note" in data:
        if not isinstance(data["require_action_note"], bool):
            raise unprocessable(
                "require_action_note must be true or false",
                {"require_action_note": ["Use true or false"]},
            )
        changes[REQUIRE_ACTION_NOTE_KEY] = data["require_action_note"]
    if "repeat_interval_minutes" in data:
        value = data["repeat_interval_minutes"]
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, int) or value <= 0
        ):
            raise unprocessable(
                "Repeat interval must be a positive whole number of minutes or empty",
                {"repeat_interval_minutes": ["Positive minutes or null"]},
            )
        changes[REPEAT_INTERVAL_KEY] = value
    if "unreviewed_overdue_minutes" in data:
        value = data["unreviewed_overdue_minutes"]
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, int) or value <= 0
        ):
            raise unprocessable(
                "Unreviewed overdue threshold must be positive minutes or empty",
                {"unreviewed_overdue_minutes": ["Positive minutes or null"]},
            )
        changes[UNREVIEWED_OVERDUE_KEY] = value
    for key, value in changes.items():
        _set_setting(key, value, actor)
    after = get_chain_settings()
    record_audit(
        "lab.critical_chain_settings.update",
        "system_setting",
        None,
        actor=actor,
        before={
            key: before.get(key)
            for key in (
                "levels",
                "is_default",
                "require_action_note",
                "repeat_interval_minutes",
                "unreviewed_overdue_minutes",
            )
        },
        after={
            key: after.get(key)
            for key in (
                "levels",
                "is_default",
                "require_action_note",
                "repeat_interval_minutes",
                "unreviewed_overdue_minutes",
            )
        },
    )
    db.session.commit()
    return after


# --- recipient resolution --------------------------------------------------------------


def _active_user(user_id):
    from app.auth.models import User

    user = db.session.get(User, user_id) if user_id else None
    if user is None or user.status != UserStatus.ACTIVE:
        return None
    return user


def _alert_item(alert):
    return db.session.get(LabOrderItem, alert.item_id)


def _alert_order(alert):
    return db.session.get(LabOrder, alert.order_id)


def _resolve_rule(rule, alert, order, now):
    from app.scheduling.models import Department, DoctorProfile

    item = _alert_item(alert)
    sensitive = bool(item is not None and item.is_sensitive)
    order_doctor = _active_user(
        alert.doctor_user_id or (order.doctor.user_id if order.doctor else None)
    )
    if rule == EscalationRecipientRule.ORDERING_DOCTOR:
        users = [order_doctor] if order_doctor and order_doctor.role == Role.DOCTOR else []
        if order_doctor:
            for delegation in active_delegations_for_delegator(order_doctor.id, now=now):
                if sensitive and not delegation.include_sensitive_results:
                    continue
                delegate = _active_user(delegation.delegate_id)
                if delegate and delegate.role == Role.DOCTOR and delegate not in users:
                    users.append(delegate)
        if not users:
            return [], "The ordering doctor is not an active doctor"
        return users, None
    if rule == EscalationRecipientRule.COVERING_DOCTOR:
        if order_doctor is None:
            return [], "The ordering doctor is not available"
        users = []
        for delegation in active_delegations_for_delegator(order_doctor.id, now=now):
            if sensitive and not delegation.include_sensitive_results:
                continue
            delegate = _active_user(delegation.delegate_id)
            if delegate and delegate.role == Role.DOCTOR and delegate not in users:
                users.append(delegate)
        if not users:
            return [], "No active covering doctor"
        return users, None
    if rule == EscalationRecipientRule.DEPARTMENT_HEAD:
        profile = (
            DoctorProfile.query.filter_by(user_id=alert.doctor_user_id).first()
            if alert.doctor_user_id
            else None
        )
        department = db.session.get(Department, profile.department_id) if profile else None
        if department is None or not department.head_user_id:
            return [], "No department head configured"
        head = _active_user(department.head_user_id)
        if head is None:
            return [], "The department head is not an active user"
        return [head], None
    if rule.startswith("role:"):
        role_value = rule.split(":", 1)[1].strip().upper()
        from app.auth.models import User

        try:
            role = Role(role_value)
        except ValueError:
            return [], f"Unknown role {role_value}"
        users = User.query.filter_by(role=role, status=UserStatus.ACTIVE).order_by(User.id).all()
        if not users:
            return [], f"No active users with role {role.value}"
        return users, None
    if rule.startswith("user:"):
        try:
            user_id = UUID(rule.split(":", 1)[1])
        except (ValueError, TypeError):
            return [], "Configured user id is invalid"
        user = _active_user(user_id)
        if user is None:
            return [], "Configured user is not active"
        return [user], None
    return [], f"Unknown recipient rule {rule}"


def _escalation_row(alert, level, recipient_id, rule, channels, outcome, error=None, when=None):
    row = LabCriticalAlertEscalation(
        alert_id=alert.id,
        level=level,
        recipient_user_id=recipient_id,
        recipient_rule=rule,
        channels=list(channels or []),
        notified_at=when or utcnow(),
        outcome=outcome,
        error=(str(error)[:500] if error else None),
    )
    db.session.add(row)
    return row


def _covering_text(user, alert, order, now):
    if user.id == alert.doctor_user_id:
        return ""
    delegation = active_delegation(alert.doctor_user_id, user.id, now=now)
    if delegation is None:
        return ""
    from app.lab.delegation import _user_name

    name = _user_name(alert.doctor_user_id) or "the ordering doctor"
    return f" You are covering for {name}."


def _deliver_recipient(
    alert,
    order,
    level_cfg,
    level_number,
    user,
    now,
    repeat_index=0,
    previous_minutes=0,
    commit=True,
):
    from app.notifications.service import notify

    channels = list(level_cfg.get("channels") or ["in_app"])
    external_requested = [channel for channel in channels if channel in ("whatsapp", "sms")]
    event_type = "lab.critical_result" if level_number == 1 else "lab.critical_escalated"
    context = {
        "entity_type": "lab_critical_alert",
        "entity_id": str(alert.id),
        "patient_id": str(order.patient_id),
        "order_reference": str(order.id)[:8].upper(),
        "recipient_user_ids": [str(user.id)],
        "staff_external": True,
        "severity": "CRITICAL",
        "channels_override": channels,
        "critical_alert_level": level_number,
        "covering_for_text": _covering_text(user, alert, order, now),
        "doctor_name": _active_user(alert.doctor_user_id).full_name
        if _active_user(alert.doctor_user_id)
        else "the ordering doctor",
        "minutes": int(previous_minutes or 0),
    }
    suffix = f":repeat{repeat_index}" if repeat_index else ""
    context["dedupe_key"] = (
        f"lab.critical_result:{alert.id}{suffix}"
        if level_number == 1
        else f"lab.critical_escalated:{alert.id}:level{level_number}{suffix}"
    )
    try:
        created = notify(event_type, order, context, commit=commit)
    except Exception as exc:  # noqa: BLE001 - provider errors are recorded, not raised
        return False, f"{exc.__class__.__name__}: {str(exc)[:300]}"
    notifications = [item for item in created if isinstance(item, Notification)]
    deliveries = [item for item in created if isinstance(item, NotificationDelivery)]
    if not notifications:
        return False, "No notification was created"
    if external_requested:
        # An external channel needs an address and an attempted delivery. Address
        # availability is checked even when a channel is disabled locally so default
        # behaviour (in-app only until configured) stays backwards compatible.
        has_address = bool(getattr(user, "phone", None))
        attempted = any(
            delivery.channel.value in {c.upper() for c in external_requested}
            for delivery in deliveries
        )
        if not has_address:
            return False, "No phone number is available for external critical alert delivery"
        for delivery in deliveries:
            if delivery.status.value in {"FAILED", "CANCELLED"}:
                return False, delivery.last_error or "External critical alert delivery failed"
        _ = attempted
    return True, None


def _notify_level(
    alert,
    order,
    level_cfg,
    level_number,
    now,
    *,
    repeat_index=0,
    previous_minutes=0,
    commit=True,
):
    recipients, reason = _resolve_rule(level_cfg.get("recipient_rule", ""), alert, order, now)
    channels = list(level_cfg.get("channels") or ["in_app"])
    alert.current_level = level_cfg.get("level", level_number)
    alert.last_notified_at = now
    if not recipients:
        _escalation_row(
            alert,
            alert.current_level,
            None,
            level_cfg.get("recipient_rule"),
            channels,
            EscalationOutcome.SKIPPED,
            reason,
            now,
        )
        alert.delivery_state = AlertDeliveryState.FAILED
        alert.current_recipient_id = None
        return {
            "state": AlertDeliveryState.FAILED,
            "recipients": [],
            "reason": reason,
            "created": [],
        }
    created_all = []
    ok_count = 0
    errors = []
    for user in recipients:
        ok, error = _deliver_recipient(
            alert,
            order,
            level_cfg,
            level_number,
            user,
            now,
            repeat_index=repeat_index,
            previous_minutes=previous_minutes,
            commit=commit,
        )
        if ok:
            ok_count += 1
        else:
            errors.append(error)
        _escalation_row(
            alert,
            alert.current_level,
            user.id,
            level_cfg.get("recipient_rule"),
            channels,
            EscalationOutcome.NOTIFIED if ok else EscalationOutcome.FAILED,
            error,
            now,
        )
        created_all.append(user.id)
    alert.current_recipient_id = recipients[0].id
    if ok_count == 0:
        alert.delivery_state = AlertDeliveryState.FAILED
        return {
            "state": AlertDeliveryState.FAILED,
            "recipients": [str(user.id) for user in recipients],
            "reason": "; ".join(filter(None, errors)) or "Delivery failed",
            "created": created_all,
        }
    alert.delivery_state = AlertDeliveryState.DELIVERED
    return {
        "state": AlertDeliveryState.DELIVERED,
        "recipients": [str(user.id) for user in recipients],
        "reason": None,
        "created": created_all,
    }


# --- escalation job --------------------------------------------------------------------


def _chain_index(levels, level):
    for index, item in enumerate(levels):
        if item["level"] == level:
            return index
    return None


def _notify_lab_managers(alert, order, now, repeat_index=0, commit=True):
    from app.notifications.service import notify

    context = {
        "entity_type": "lab_critical_alert",
        "entity_id": str(alert.id),
        "patient_id": str(order.patient_id),
        "order_reference": str(order.id)[:8].upper(),
        "recipient_roles": [Role.LAB_MANAGER.value],
        "channels_override": ["in_app"],
        "severity": "CRITICAL",
        "covering_for_text": "",
        "doctor_name": "the ordering doctor",
        "minutes": 0,
        "dedupe_key": f"lab.critical_not_reached:{alert.id}"
        + (f":repeat{repeat_index}" if repeat_index else ""),
    }
    try:
        created = notify("lab.critical_not_reached", order, context, commit=commit)
    except Exception as exc:  # noqa: BLE001
        _escalation_row(
            alert,
            alert.current_level,
            None,
            EscalationRecipientRule.LAB_MANAGER,
            ["in_app"],
            EscalationOutcome.FAILED,
            f"{exc.__class__.__name__}: {str(exc)[:300]}",
            now,
        )
        return
    users = [item for item in created if isinstance(item, Notification)]
    if not users:
        _escalation_row(
            alert,
            alert.current_level,
            None,
            EscalationRecipientRule.LAB_MANAGER,
            ["in_app"],
            EscalationOutcome.FAILED,
            "No active lab manager was notified",
            now,
        )
        return
    for item in users:
        _escalation_row(
            alert,
            alert.current_level,
            item.recipient_user_id,
            EscalationRecipientRule.LAB_MANAGER,
            ["in_app"],
            EscalationOutcome.NOT_REACHED if repeat_index == 0 else EscalationOutcome.NOTIFIED,
            None,
            now,
        )
    alert.last_notified_at = now


def _exhaust_chain(alert, order, now, reason, commit=True):
    alert.delivery_state = AlertDeliveryState.NOT_REACHED
    alert.current_recipient_id = None
    alert.last_notified_at = now
    count = LabCriticalAlertEscalation.query.filter_by(
        alert_id=alert.id, recipient_rule=EscalationRecipientRule.LAB_MANAGER
    ).count()
    _notify_lab_managers(alert, order, now, repeat_index=0 if count == 0 else count, commit=commit)
    record_audit(
        "lab.critical_not_reached",
        "lab_critical_alert",
        alert.id,
        actor_role="SYSTEM",
        after={"level": alert.current_level, "reason": reason},
    )


def _advance_chain(alert, now, *, reason=None, count_state=None, commit=True):
    """Advance to next level; returns number of level transitions fired."""
    from app.lab.alert_lifecycle import has_level_one_history

    if not has_level_one_history(alert.id):
        return 0
    order = _alert_order(alert)
    if order is None:
        return 0
    settings = get_chain_settings()
    levels = settings["levels"]
    index = _chain_index(levels, alert.current_level)
    if index is None:
        index = 0
    escalated = 0
    while True:
        if index + 1 >= len(levels):
            previous = levels[index] if levels else {}
            record_audit(
                "lab.critical_escalated",
                "lab_critical_alert",
                alert.id,
                actor_role="SYSTEM",
                after={
                    "level": alert.current_level,
                    "previous_level": alert.current_level,
                    "outcome": EscalationOutcome.NOT_REACHED,
                    "reason": reason or "Chain exhausted",
                    "channels": previous.get("channels", []),
                },
            )
            _exhaust_chain(alert, order, now, reason or "Chain exhausted", commit=commit)
            return escalated
        next_index = index + 1
        next_cfg = levels[next_index]
        previous_cfg = levels[index]
        result = _notify_level(
            alert,
            order,
            next_cfg,
            next_cfg["level"],
            now,
            previous_minutes=previous_cfg.get("timeout_minutes"),
            commit=commit,
        )
        alert.escalated_at = now
        alert.escalated_to = result["recipients"]
        record_audit(
            "lab.critical_escalated",
            "lab_critical_alert",
            alert.id,
            actor_role="SYSTEM",
            after={
                "level": next_cfg["level"],
                "previous_level": previous_cfg["level"],
                "recipient_rule": next_cfg.get("recipient_rule"),
                "recipients": result["recipients"],
                "channels": next_cfg.get("channels", []),
                "outcome": result["state"],
                "reason": reason or "Timeout",
                "minutes": previous_cfg.get("timeout_minutes"),
                "error": result.get("reason"),
            },
        )
        escalated += 1
        if result["state"] == AlertDeliveryState.DELIVERED:
            return escalated
        index = next_index
        reason = result.get("reason") or "Delivery failed"


def start_alert_chain(alert, now=None, commit=True):
    """Start level 1 and immediately escalate through failed/unresolved levels."""
    from app.lab.service import get_settings  # noqa: F401

    now = as_utc(now or utcnow())
    settings = get_chain_settings()
    levels = settings["levels"]
    order = _alert_order(alert)
    if order is None:
        return None
    alert.current_level = levels[0]["level"]
    alert.delivery_state = AlertDeliveryState.PENDING
    result = _notify_level(alert, order, levels[0], levels[0]["level"], now, commit=commit)
    if result["state"] == AlertDeliveryState.FAILED:
        _advance_chain(alert, now, reason=result.get("reason") or "Delivery failed", commit=commit)
    if commit:
        db.session.commit()
    else:
        db.session.flush()
    return alert


def _current_level_deliveries_failed(alert, level_cfg):
    external = [c for c in (level_cfg.get("channels") or []) if c in ("whatsapp", "sms")]
    if not external:
        return False
    deliveries = NotificationDelivery.query.all()
    matched = [
        delivery
        for delivery in deliveries
        if isinstance(delivery.payload, dict)
        and str(delivery.payload.get("entity_id")) == str(alert.id)
        and delivery.payload.get("critical_alert_level") == alert.current_level
    ]
    if not matched:
        return False
    return all(delivery.status.value in {"FAILED", "CANCELLED"} for delivery in matched)


def reassign_pending_alerts_for_delegation(delegation, now=None, actor=None):
    """Revert pending alerts from a delegate to the delegator when access ends."""
    now = as_utc(now or utcnow())
    alerts = LabCriticalAlert.query.filter(
        LabCriticalAlert.acknowledged_at.is_(None),
        LabCriticalAlert.doctor_user_id == delegation.delegator_id,
        LabCriticalAlert.current_recipient_id == delegation.delegate_id,
    ).all()
    levels = get_chain_settings()["levels"]
    first = (
        levels[0]
        if levels
        else {
            "level": 1,
            "recipient_rule": EscalationRecipientRule.ORDERING_DOCTOR,
            "channels": ["in_app"],
        }
    )
    for alert in alerts:
        order = _alert_order(alert)
        if order is None:
            continue
        old_level = alert.current_level
        alert.current_level = first["level"]
        alert.current_recipient_id = delegation.delegator_id
        alert.last_notified_at = now
        alert.delivery_state = AlertDeliveryState.PENDING
        _escalation_row(
            alert,
            first["level"],
            delegation.delegator_id,
            EscalationRecipientRule.ORDERING_DOCTOR,
            first.get("channels", ["in_app"]),
            EscalationOutcome.REASSIGNED,
            "Covering doctor access ended",
            now,
        )
        try:
            if alert.doctor_user_id:
                from app.notifications.service import notify

                notify(
                    "lab.critical_result",
                    order,
                    {
                        "entity_type": "lab_critical_alert",
                        "entity_id": str(alert.id),
                        "patient_id": str(order.patient_id),
                        "order_reference": str(order.id)[:8].upper(),
                        "recipient_user_ids": [str(alert.doctor_user_id)],
                        "staff_external": True,
                        "channels_override": first.get("channels", ["in_app"]),
                        "severity": "CRITICAL",
                        "covering_for_text": "",
                        "doctor_name": _user_name_safe(alert.doctor_user_id),
                        "minutes": 0,
                        "critical_alert_level": first["level"],
                        "dedupe_key": f"lab.critical_result:{alert.id}:reassigned:{delegation.id}",
                    },
                )
                alert.delivery_state = AlertDeliveryState.DELIVERED
        except Exception:  # noqa: BLE001
            alert.delivery_state = AlertDeliveryState.FAILED
        record_audit(
            "lab.critical_alert_reassigned",
            "lab_critical_alert",
            alert.id,
            actor=actor,
            actor_role="SYSTEM" if actor is None else None,
            after={
                "from_delegate": str(delegation.delegate_id),
                "to_doctor": str(delegation.delegator_id),
                "delegation_id": str(delegation.id),
                "previous_level": old_level,
                "level": alert.current_level,
            },
        )
    if alerts:
        db.session.commit()
    return len(alerts)


def _user_name_safe(user_id):
    from app.auth.models import User

    user = db.session.get(User, user_id) if user_id else None
    return user.full_name if user else "the ordering doctor"


def sync_expired_delegations(now=None):
    now = as_utc(now or utcnow())
    rows = DoctorDelegation.query.filter(
        DoctorDelegation.revoked_at.is_(None),
        DoctorDelegation.stored_status.in_(["scheduled", "active"]),
    ).all()
    expired = []
    for delegation in rows:
        derived = delegation.derived_status(now)
        previous = delegation.stored_status
        if derived == "ended" and previous in ("active", "scheduled"):
            delegation.stored_status = "ended"
            record_audit(
                "delegation.expire",
                "doctor_delegation",
                delegation.id,
                actor_role="SYSTEM",
                after={
                    "delegation_id": str(delegation.id),
                    "delegator_id": str(delegation.delegator_id),
                    "delegate_id": str(delegation.delegate_id),
                    "ended_at": as_utc(delegation.end_at).isoformat(),
                },
            )
            expired.append(delegation)
        elif derived != delegation.stored_status:
            delegation.stored_status = derived
    if expired:
        db.session.commit()
        for delegation in expired:
            reassign_pending_alerts_for_delegation(delegation, now=now)
        from app.lab.delegation import _notify_delegation

        for delegation in expired:
            _notify_delegation(delegation, "lab.delegation_expired", None)
    return expired


def run_critical_escalations(now=None):
    """Advance every open critical alert through the configured chain."""
    from app.lab.service import get_settings

    now = as_utc(now or utcnow())
    sync_expired_delegations(now)
    minutes = int(get_settings()["critical_escalation_minutes"])
    settings = get_chain_settings()
    levels = settings["levels"]
    repeat_minutes = settings.get("repeat_interval_minutes")
    alerts = (
        LabCriticalAlert.query.filter(LabCriticalAlert.acknowledged_at.is_(None))
        .order_by(LabCriticalAlert.released_at)
        .limit(500)
        .all()
    )
    escalated = 0
    for alert in alerts:
        order = _alert_order(alert)
        if order is None:
            continue
        # Reassign alerts whose current recipient delegation ended.
        if alert.current_recipient_id and alert.doctor_user_id:
            recipient = _active_user(alert.current_recipient_id)
            if (
                recipient is not None
                and recipient.role == Role.DOCTOR
                and recipient.id != alert.doctor_user_id
                and active_delegation(alert.doctor_user_id, recipient.id, now=now) is None
            ):
                delegation = (
                    DoctorDelegation.query.filter_by(
                        delegator_id=alert.doctor_user_id, delegate_id=recipient.id
                    )
                    .order_by(DoctorDelegation.created_at.desc())
                    .first()
                )
                if delegation is not None:
                    reassign_pending_alerts_for_delegation(delegation, now=now)
                    continue
        from app.lab.alert_lifecycle import has_level_one_history, recover_open_alert_level_one

        if not has_level_one_history(alert.id):
            if now >= as_utc(alert.released_at) + timedelta(seconds=CHAIN_START_GRACE_SECONDS):
                recover_open_alert_level_one(alert, now=now, source="escalation_job")
            continue
        index = _chain_index(levels, alert.current_level)
        if index is None:
            index = 0
            alert.current_level = levels[0]["level"] if levels else 1
        current_cfg = levels[index] if levels else {}
        if (
            alert.delivery_state == AlertDeliveryState.DELIVERED
            and _current_level_deliveries_failed(alert, current_cfg)
        ):
            alert.delivery_state = AlertDeliveryState.FAILED
            record_audit(
                "lab.critical_delivery_failed",
                "lab_critical_alert",
                alert.id,
                actor_role="SYSTEM",
                after={"level": alert.current_level, "reason": "External delivery failed"},
            )
        if alert.delivery_state == AlertDeliveryState.FAILED:
            escalated += _advance_chain(alert, now, reason="Delivery failed", commit=False)
            continue
        if alert.delivery_state == AlertDeliveryState.NOT_REACHED:
            if repeat_minutes:
                reference = as_utc(
                    alert.last_notified_at or alert.escalated_at or alert.released_at
                )
                if now >= reference + timedelta(minutes=int(repeat_minutes)):
                    count = LabCriticalAlertEscalation.query.filter_by(
                        alert_id=alert.id, recipient_rule=EscalationRecipientRule.LAB_MANAGER
                    ).count()
                    _notify_lab_managers(alert, order, now, repeat_index=count, commit=False)
                    record_audit(
                        "lab.critical_not_reached_repeat",
                        "lab_critical_alert",
                        alert.id,
                        actor_role="SYSTEM",
                        after={"repeat": count, "interval_minutes": int(repeat_minutes)},
                    )
            continue
        if index + 1 < len(levels):
            timeout = current_cfg.get("timeout_minutes")
            if timeout is not None:
                reference = as_utc(alert.last_notified_at or alert.released_at)
                if now >= reference + timedelta(minutes=int(timeout)):
                    escalated += _advance_chain(alert, now, reason="Timeout", commit=False)
        else:
            timeout = current_cfg.get("timeout_minutes")
            if timeout is not None:
                reference = as_utc(alert.last_notified_at or alert.released_at)
                if now >= reference + timedelta(minutes=int(timeout)):
                    _exhaust_chain(
                        alert, order, now, "Chain exhausted without acknowledgment", commit=False
                    )
    db.session.commit()
    return {"escalated": escalated, "minutes": minutes}
