import hashlib
import hmac
import json
import re
import uuid
from datetime import datetime, time, timedelta, timezone
from uuid import UUID

from flask import current_app
from sqlalchemy import or_

from app.common.audit import record_audit
from app.common.base import as_utc, utcnow
from app.common.enums import (
    NotificationAttemptStatus,
    NotificationChannel,
    NotificationStatus,
    Role,
    UserStatus,
)
from app.common.errors import bad_request, conflict, forbidden, not_found
from app.common.security import verify_password
from app.common.time import hospital_tz
from app.extensions import db
from app.integrations.messaging import get_messaging_gateway, send_channel_message
from app.notifications.catalog import (
    DEFAULT_CHANNELS,
    DEFAULT_RULES,
    DEFAULT_RULES_BY_EVENT,
    DEFAULT_SETTINGS,
    DEFAULT_TEMPLATES,
)
from app.notifications.models import (
    ChannelConfig,
    Notification,
    NotificationAttempt,
    NotificationDelivery,
    NotificationRule,
    NotificationTemplate,
    SystemSetting,
)


def ensure_default_templates():
    ensure_notification_defaults()


def ensure_notification_defaults():
    for key, name, body in DEFAULT_TEMPLATES:
        for channel in NotificationChannel:
            if channel == NotificationChannel.SMS or channel in {
                NotificationChannel.WHATSAPP,
                NotificationChannel.EMAIL,
                NotificationChannel.IN_APP,
                NotificationChannel.SMS,
            }:
                exists = NotificationTemplate.query.filter_by(key=key, channel=channel).first()
                if exists is None:
                    db.session.add(
                        NotificationTemplate(
                            key=key,
                            channel=channel,
                            name=name,
                            subject=name,
                            body=body,
                        )
                    )
    for item in DEFAULT_RULES:
        exists = NotificationRule.query.filter_by(event_type=item["event_type"]).first()
        if exists is None:
            db.session.add(NotificationRule(**item))
    for item in DEFAULT_CHANNELS:
        exists = ChannelConfig.query.filter_by(channel=item["channel"]).first()
        if exists is None:
            db.session.add(ChannelConfig(**item))
    for key, value in DEFAULT_SETTINGS.items():
        exists = SystemSetting.query.filter_by(key=key).first()
        if exists is None:
            db.session.add(SystemSetting(key=key, value=value))
    db.session.commit()


def get_setting(key, default=None):
    row = SystemSetting.query.filter_by(key=key).first()
    if row is None:
        return DEFAULT_SETTINGS.get(key, default)
    return row.value


def set_setting(key, value, actor=None):
    row = SystemSetting.query.filter_by(key=key).first()
    if row is None:
        row = SystemSetting(key=key, value=value, updated_by_id=getattr(actor, "id", None))
        db.session.add(row)
    else:
        row.value = value
        row.updated_by_id = getattr(actor, "id", None)
    db.session.commit()
    return row


def serialize_notification(item):
    return {
        "id": str(item.id),
        "channel": item.channel.value,
        "event_type": item.event_type,
        "title": item.title,
        "body": item.body,
        "entity_type": item.entity_type,
        "entity_id": str(item.entity_id) if item.entity_id else None,
        "severity": item.severity,
        "read_at": item.read_at.isoformat() if item.read_at else None,
        "resolved_at": item.resolved_at.isoformat() if item.resolved_at else None,
        "is_read": item.read_at is not None,
        "template_key": item.template_key,
        "status": item.status.value,
        "attempts": item.attempts,
        "scheduled_at": item.scheduled_at.isoformat() if item.scheduled_at else None,
        "sent_at": item.sent_at.isoformat() if item.sent_at else None,
        "last_error": item.last_error,
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "attempts_log": [
            {
                "attempt_number": attempt.attempt_number,
                "status": attempt.status.value,
                "error_class": attempt.error_class,
                "attempted_at": attempt.attempted_at.isoformat(),
            }
            for attempt in item.attempts_log
        ],
    }


def serialize_template(item):
    return {
        "id": str(item.id),
        "key": item.key,
        "channel": item.channel.value,
        "name": item.name,
        "subject": item.subject,
        "body": item.body,
        "whatsapp_template_name": item.whatsapp_template_name,
        "version": item.version,
        "is_active": item.is_active,
    }


def _create(patient, channel, template_key, payload, scheduled_at=None):
    address = (
        patient.phone
        if channel
        in {
            NotificationChannel.WHATSAPP,
            NotificationChannel.SMS,
        }
        else patient.email
    )
    return Notification(
        patient_id=patient.id,
        recipient_user_id=patient.user_id,
        channel=channel,
        template_key=template_key,
        recipient_address=address,
        payload=payload,
        scheduled_at=scheduled_at or utcnow(),
    )


def _uuid(value):
    if value is None or isinstance(value, UUID):
        return value
    return UUID(str(value))


def queue_event_notifications(event):
    """Legacy outbox bridge.

    New notification delivery is handled by the central event service and its
    NotificationDelivery queue. Keeping this function from creating a second
    copy of every message prevents the old outbox worker from duplicating the
    modern pipeline during rolling upgrades.
    """
    return []


def _render(template, payload):
    return render_text(template.body, payload)


def render_text(body, payload):
    values = payload or {}

    def replace(match):
        return str(values.get(match.group(1), ""))

    return re.sub(r"\{([a-zA-Z0-9_]+)\}", replace, body or "")


def serialize_delivery(item):
    return {
        "id": str(item.id),
        "notification_id": str(item.notification_id) if item.notification_id else None,
        "patient_id": str(item.patient_id) if item.patient_id else None,
        "channel": item.channel.value,
        "template_key": item.template_key,
        "status": item.status.value,
        "attempts": item.attempts,
        "provider_reference": item.provider_reference,
        "last_error": item.last_error,
        "scheduled_at": item.scheduled_at.isoformat() if item.scheduled_at else None,
        "next_attempt_at": item.next_attempt_at.isoformat() if item.next_attempt_at else None,
        "sent_at": item.sent_at.isoformat() if item.sent_at else None,
        "delivered_at": item.delivered_at.isoformat() if item.delivered_at else None,
        "created_at": item.created_at.isoformat() if item.created_at else None,
    }


def serialize_channel_config(item):
    secrets = _channel_secrets(item)
    settings = {
        key: value
        for key, value in (item.settings or {}).items()
        if key.lower() not in SECRET_SETTING_KEYS
    }
    return {
        "channel": item.channel,
        "provider": item.provider,
        "settings": settings,
        "enabled": item.enabled,
        "configured": bool(secrets) or item.provider == "console",
        "configured_secrets": sorted(secrets.keys()),
        "last_success_at": item.last_success_at.isoformat() if item.last_success_at else None,
        "last_error": item.last_error,
    }


def _channel_secrets(config):
    if config is None or not config.secrets:
        return {}
    try:
        value = json.loads(config.secrets)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def get_channel_config(channel):
    value = channel.value if hasattr(channel, "value") else str(channel)
    return ChannelConfig.query.filter_by(channel=value).first()


def serialize_rule(item):
    return {
        "id": str(item.id),
        "event_type": item.event_type,
        "name": item.name,
        "description": item.description,
        "recipient_roles": item.recipient_roles or [],
        "channels": item.channels or [],
        "template_key": item.template_key,
        "enabled": item.enabled,
        "severity": item.severity,
        "threshold_minutes": item.threshold_minutes,
        "escalation_minutes": item.escalation_minutes,
        "aging_days": item.aging_days,
        "reminder_offsets": item.reminder_offsets,
        "quiet_hours_exempt": item.quiet_hours_exempt,
    }


def _json_safe(value):
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "value") and value.__class__.__module__ == "enum":
        return value.value
    return value


def _entity_parts(entity, context):
    if isinstance(entity, dict):
        entity_type = entity.get("entity_type") or entity.get("type")
        entity_id = entity.get("entity_id") or entity.get("id")
    else:
        entity_type = entity.__class__.__name__ if entity is not None else None
        entity_id = getattr(entity, "id", None) if entity is not None else None
    entity_type = context.get("entity_type") or entity_type or "system"
    entity_id = context.get("entity_id") or entity_id
    return entity_type, _uuid(entity_id)


def _recipient_users(rule, context):
    from app.auth.models import User

    ids = [item for item in context.get("recipient_user_ids", []) if item]
    if ids:
        return User.query.filter(User.id.in_([_uuid(item) for item in ids])).all()
    roles = context.get("recipient_roles") or (rule.recipient_roles if rule else [])
    role_values = []
    for role in roles or []:
        try:
            role_values.append(Role(role))
        except ValueError:
            continue
    if not role_values:
        return []
    return User.query.filter(User.role.in_(role_values), User.status == UserStatus.ACTIVE).all()


def _patient_for(patient_id):
    if not patient_id:
        return None
    from app.patients.models import PatientProfile

    return PatientProfile.query.get(_uuid(patient_id))


def _quiet_hours(rule):
    if rule and rule.quiet_hours_exempt:
        return None
    start_raw = str(get_setting("quiet_hours_start", "21:00"))
    end_raw = str(get_setting("quiet_hours_end", "07:00"))
    try:
        start = time.fromisoformat(start_raw)
        end = time.fromisoformat(end_raw)
    except ValueError:
        return None
    return start, end


def _scheduled_for_quiet_hours(rule):
    now_local = utcnow().astimezone(hospital_tz())
    window = _quiet_hours(rule)
    if window is None:
        return utcnow()
    start, end = window
    current = now_local.time().replace(tzinfo=None)
    target_date = now_local.date()
    if start <= end:
        if not start <= current < end:
            return utcnow()
    else:
        if current >= start:
            target_date = target_date + timedelta(days=1)
        elif current >= end:
            return utcnow()
    return datetime.combine(target_date, end, tzinfo=hospital_tz()).astimezone(timezone.utc)


def _external_channels(rule, context=None):
    channels = [
        NotificationChannel.WHATSAPP,
        NotificationChannel.SMS,
        NotificationChannel.EMAIL,
    ]
    override = (context or {}).get("channels_override")
    if override is not None:
        wanted = {str(value).lower() for value in override}
        candidates = [channel for channel in channels if channel.value.lower() in wanted]
    else:
        candidates = [channel for channel in channels if channel.value in (rule.channels or [])]
    return [
        channel
        for channel in candidates
        if get_channel_config(channel) and get_channel_config(channel).enabled
    ]


def _address_for(patient, channel):
    if channel in {NotificationChannel.WHATSAPP, NotificationChannel.SMS}:
        return patient.phone
    return patient.email


def _consent_for(patient_id, channel):
    from app.patients.models import ConsentRecord

    record = ConsentRecord.latest_for(patient_id, channel)
    return bool(record and record.granted)


def _queue_patient_deliveries(event_type, rule, patient, context, notification):
    if patient is None or not _external_channels(rule, context):
        return []
    available = []
    for channel in _external_channels(rule, context):
        address = _address_for(patient, channel)
        if address and _consent_for(patient.id, channel):
            available.append((channel, address))
    if not available:
        return []
    base = (
        context.get("dedupe_key")
        or f"{event_type}:{context.get('entity_type')}:{context.get('entity_id')}:{patient.id}"
    )
    primary, address = available[0]
    fallback = [channel.value for channel, _ in available[1:]]
    key = f"{base}:delivery:{primary.value}"
    if NotificationDelivery.query.filter_by(dedupe_key=key).first() is not None:
        return []
    scheduled_at = _scheduled_for_quiet_hours(rule)
    delivery = NotificationDelivery(
        notification_id=notification.id if notification is not None else None,
        patient_id=patient.id,
        channel=primary,
        template_key=rule.template_key or event_type,
        recipient_address=address,
        payload=context,
        status=NotificationStatus.QUEUED,
        scheduled_at=scheduled_at,
        dedupe_key=key,
        fallback_channels=fallback,
    )
    db.session.add(delivery)
    return [delivery]


def _staff_address(user, channel):
    if channel in {NotificationChannel.WHATSAPP, NotificationChannel.SMS}:
        return user.phone
    return user.email


def _queue_staff_deliveries(event_type, rule, users, context):
    """WhatsApp, SMS or email to staff recipients (opted in by the event's
    ``staff_external`` context and the rule's channels, which the admin sets).
    The payload is the event context: callers keep clinical detail out of it."""
    channels = _external_channels(rule, context)
    if not channels:
        return []
    created = []
    scheduled_at = _scheduled_for_quiet_hours(rule)
    base = context.get("dedupe_key") or (
        f"{event_type}:{context.get('entity_type')}:{context.get('entity_id')}"
    )
    for user in users:
        if user.role == Role.PATIENT:
            continue
        available = [(c, _staff_address(user, c)) for c in channels if _staff_address(user, c)]
        if not available:
            continue
        primary, address = available[0]
        key = f"{base}:{user.id}:staff:{primary.value}"
        if NotificationDelivery.query.filter_by(dedupe_key=key).first() is not None:
            continue
        delivery = NotificationDelivery(
            patient_id=None,
            channel=primary,
            template_key=rule.template_key or event_type,
            recipient_address=address,
            payload={**context, "staff_user_id": str(user.id)},
            status=NotificationStatus.QUEUED,
            scheduled_at=scheduled_at,
            dedupe_key=key,
            fallback_channels=[channel.value for channel, _ in available[1:]],
        )
        db.session.add(delivery)
        created.append(delivery)
    return created


def notify(event_type, entity=None, context=None, *, commit=True):
    """Create in-app notifications and queue external deliveries for an event.

    Emitters call this after their business transaction has committed. The
    routing rule and template content are data-driven; no recipient list is
    hardcoded at the call site.
    """
    context = dict(context or {})
    rule = NotificationRule.query.filter_by(event_type=event_type).first()
    if rule is None:
        fallback = DEFAULT_RULES_BY_EVENT.get(event_type)
        if fallback is None:
            return []
        # Unsaved, so column defaults do not apply: a default rule is enabled
        # unless it says otherwise (rules added after the defaults were seeded).
        rule = NotificationRule(
            event_type=event_type,
            **{"enabled": True, **{k: v for k, v in fallback.items() if k != "event_type"}},
        )
    if not rule.enabled:
        return []
    entity_type, entity_id = _entity_parts(entity, context)
    context.setdefault("entity_type", entity_type)
    context.setdefault("entity_id", str(entity_id) if entity_id else None)
    patient_id = context.get("patient_id") or getattr(entity, "patient_id", None)
    patient = _patient_for(patient_id)
    if patient is not None:
        context.setdefault("patient_id", str(patient.id))
        context.setdefault("patient_name", f"{patient.first_name} {patient.last_name}".strip())
        context.setdefault("patient_number", patient.patient_number)
    context = _json_safe(context)
    template = NotificationTemplate.query.filter_by(
        key=rule.template_key, channel=NotificationChannel.IN_APP, is_active=True
    ).first()
    if template is not None:
        title_text, body_text = template.subject or template.name, template.body
    else:
        # A template added after the defaults were seeded: use its default text.
        default = next((t for t in DEFAULT_TEMPLATES if t[0] == rule.template_key), None)
        title_text, body_text = (default[1], default[2]) if default else (rule.name, rule.name)
    title = render_text(title_text, context)
    body = render_text(body_text, context)
    users = _recipient_users(rule, context)
    # The patient is a recipient only when the rule or the event says so; a
    # staff event about a patient (for example a lab result) never messages them.
    patient_is_recipient = patient is not None and (
        Role.PATIENT.value in (rule.recipient_roles or []) or bool(context.get("patient_notify"))
    )
    if patient_is_recipient:
        if patient.user_id is not None:
            users.append(patient.user_id)
    from app.auth.models import User

    recipient_users = []
    seen = set()
    for value in users:
        user = value if hasattr(value, "id") else User.query.get(_uuid(value))
        if user is None or user.id in seen:
            continue
        seen.add(user.id)
        recipient_users.append(user)
    created = []
    patient_notification = None
    for user in recipient_users:
        base_key = context.get("dedupe_key") or (
            f"{event_type}:{entity_type}:{entity_id}:{context.get('threshold', '')}"
        )
        key = f"{base_key}:{user.id}"
        if Notification.query.filter_by(dedupe_key=key).first() is not None:
            continue
        item = Notification(
            recipient_user_id=user.id,
            event_type=event_type,
            title=title,
            body=body,
            entity_type=entity_type,
            entity_id=entity_id,
            severity=context.get("severity") or rule.severity,
            channel=NotificationChannel.IN_APP,
            template_key=rule.template_key or event_type,
            payload=context,
            status=NotificationStatus.SENT,
            sent_at=utcnow(),
            dedupe_key=key,
        )
        db.session.add(item)
        created.append(item)
        if patient is not None and user.id == patient.user_id:
            patient_notification = item
    if patient_is_recipient:
        created.extend(
            _queue_patient_deliveries(event_type, rule, patient, context, patient_notification)
        )
    if context.get("staff_external"):
        created.extend(_queue_staff_deliveries(event_type, rule, recipient_users, context))
    if created and commit:
        db.session.commit()
    return created


def mark_read(notification_id, user):
    item = Notification.query.filter_by(id=notification_id, recipient_user_id=user.id).first()
    if item is None:
        raise not_found("Notification not found")
    item.read_at = item.read_at or utcnow()
    db.session.commit()
    return item


def mark_all_read(user):
    count = Notification.query.filter_by(recipient_user_id=user.id, read_at=None).update(
        {"read_at": utcnow()}
    )
    db.session.commit()
    return count


def unread_count(user):
    return Notification.query.filter_by(recipient_user_id=user.id, read_at=None).count()


def resolve_notifications(entity_type, entity_id, event_prefix=None):
    query = Notification.query.filter_by(entity_type=entity_type, entity_id=_uuid(entity_id))
    if event_prefix:
        query = query.filter(Notification.event_type.like(f"{event_prefix}%"))
    count = query.filter(Notification.resolved_at.is_(None)).update(
        {"resolved_at": utcnow()}, synchronize_session=False
    )
    return count


ENV_SECRET_KEYS = ("SMTP_PASSWORD", "SMTP_USERNAME", "TWILIO_AUTH_TOKEN", "TWILIO_ACCOUNT_SID")


def redacted_error(error, config=None):
    """Provider error text with every known credential removed (stored and shown)."""
    from flask import current_app

    text = str(error)
    values = list(_channel_secrets(config).values())
    values += [current_app.config.get(key) for key in ENV_SECRET_KEYS]
    for value in values:
        if value and len(str(value)) >= 3:
            text = text.replace(str(value), "[redacted]")
    return text[:500]


def _set_channel_failure(config, error):
    config.last_error = redacted_error(error, config)
    db.session.add(config)


def _stale_appointment_reminder(delivery):
    if not (delivery.template_key or "").startswith("appointment_reminder"):
        return False
    payload = delivery.payload or {}
    if payload.get("entity_type") != "appointment" or not payload.get("entity_id"):
        return False
    from app.common.enums import AppointmentStatus
    from app.scheduling.models import Appointment

    appointment = db.session.get(Appointment, _uuid(payload["entity_id"]))
    return appointment is not None and appointment.status != AppointmentStatus.SCHEDULED


def dispatch_delivery(delivery_id):
    delivery = NotificationDelivery.query.get(delivery_id)
    if delivery is None:
        raise not_found("Notification delivery not found")
    if delivery.status not in {NotificationStatus.QUEUED, NotificationStatus.FAILED}:
        return delivery
    now = utcnow()
    if delivery.next_attempt_at and as_utc(delivery.next_attempt_at) > now:
        return delivery
    if delivery.scheduled_at and as_utc(delivery.scheduled_at) > now:
        return delivery
    if _stale_appointment_reminder(delivery):
        # A reminder deferred (e.g. by quiet hours) past a no-show or cancellation.
        delivery.status = NotificationStatus.CANCELLED
        delivery.last_error = "Appointment is no longer scheduled"
        db.session.commit()
        return delivery
    config = get_channel_config(delivery.channel)
    if config is None or not config.enabled:
        _complete_delivery_failure(delivery, config, "Channel is not configured or enabled")
        return delivery
    template = NotificationTemplate.query.filter_by(
        key=delivery.template_key, channel=delivery.channel, is_active=True
    ).first()
    default = next((t for t in DEFAULT_TEMPLATES if t[0] == delivery.template_key), None)
    if template is None and default is None:
        _complete_delivery_failure(delivery, config, "No active template")
        return delivery
    if template is None:
        # A template added after the defaults were seeded: use its default text.
        template = NotificationTemplate(
            key=default[0],
            channel=delivery.channel,
            name=default[1],
            subject=default[1],
            body=default[2],
        )
    body = render_text(template.body, delivery.payload)
    subject = render_text(template.subject or template.name, delivery.payload)
    delivery.attempts = (delivery.attempts or 0) + 1
    delivery.status = NotificationStatus.SENDING
    db.session.commit()
    try:
        result = send_channel_message(
            delivery.channel.value,
            {"provider": config.provider, **(config.settings or {})},
            _channel_secrets(config),
            delivery.recipient_address,
            template.whatsapp_template_name or template.key,
            delivery.payload,
            subject,
            body,
        )
        delivery.status = NotificationStatus.SENT
        delivery.sent_at = utcnow()
        delivery.provider_reference = result.get("provider_reference")
        delivery.last_error = None
        config.last_success_at = utcnow()
        config.last_error = None
        db.session.commit()
        return delivery
    except Exception as error:
        _complete_delivery_failure(delivery, config, f"{error.__class__.__name__}: {error}")
        return delivery


def _queue_fallback_delivery(delivery):
    """Move to the next consented channel with an address for that channel."""
    from app.patients.models import PatientProfile

    patient = (
        db.session.get(PatientProfile, delivery.patient_id)
        if delivery.patient_id is not None
        else None
    )
    fallback = list(delivery.fallback_channels or [])
    rule = NotificationRule.query.filter_by(template_key=delivery.template_key).first()
    while fallback:
        value = fallback.pop(0)
        try:
            channel = NotificationChannel(value)
        except ValueError:
            continue
        config = get_channel_config(channel)
        if config is None or not config.enabled:
            continue
        address = _address_for(patient, channel) if patient is not None else None
        if patient is None and (delivery.payload or {}).get("staff_user_id"):
            from app.auth.models import User

            staff = db.session.get(User, _uuid(delivery.payload["staff_user_id"]))
            address = _staff_address(staff, channel) if staff is not None else None
        if not address:
            continue
        if patient is not None and not _consent_for(patient.id, channel):
            continue
        key = f"{delivery.dedupe_key}:fallback:{channel.value}"
        if NotificationDelivery.query.filter_by(dedupe_key=key).first() is not None:
            return
        db.session.add(
            NotificationDelivery(
                notification_id=delivery.notification_id,
                patient_id=delivery.patient_id,
                channel=channel,
                template_key=delivery.template_key,
                recipient_address=address,
                payload=delivery.payload,
                status=NotificationStatus.QUEUED,
                scheduled_at=_scheduled_for_quiet_hours(rule),
                dedupe_key=key,
                fallback_channels=fallback,
            )
        )
        return


def _complete_delivery_failure(delivery, config, error):
    delivery.last_error = redacted_error(error, config)
    if config is not None:
        _set_channel_failure(config, error)
    max_attempts = max(int(get_setting("retry_max_attempts", 3) or 0), 1)
    backoff = max(int(get_setting("retry_backoff_seconds", 60) or 0), 0)
    if delivery.attempts < max_attempts:
        delivery.status = NotificationStatus.QUEUED
        delivery.next_attempt_at = utcnow() + timedelta(
            seconds=backoff * (2 ** max(delivery.attempts - 1, 0))
        )
    else:
        delivery.status = NotificationStatus.FAILED
        _queue_fallback_delivery(delivery)
        notify(
            "integration.failure",
            context={
                "provider": delivery.channel.value,
                "error": str(error)[:160],
                "dedupe_key": f"integration.failure:{delivery.id}",
                "severity": "ERROR",
            },
        )
    db.session.commit()


def dispatch_due_deliveries(limit=50):
    items = (
        NotificationDelivery.query.filter(
            NotificationDelivery.status == NotificationStatus.QUEUED,
            or_(
                NotificationDelivery.next_attempt_at.is_(None),
                NotificationDelivery.next_attempt_at <= utcnow(),
            ),
            NotificationDelivery.scheduled_at <= utcnow(),
        )
        .order_by(NotificationDelivery.scheduled_at)
        .limit(limit)
        .all()
    )
    for item in items:
        dispatch_delivery(item.id)
    return len(items)


def update_delivery_status(provider_reference, status, error=None):
    delivery = NotificationDelivery.query.filter_by(provider_reference=provider_reference).first()
    if delivery is None:
        raise not_found("Delivery not found")
    normalized = status.upper()
    if normalized in {"DELIVERED", "SENT"}:
        delivery.status = (
            NotificationStatus.DELIVERED if normalized == "DELIVERED" else NotificationStatus.SENT
        )
        delivery.delivered_at = utcnow() if normalized == "DELIVERED" else delivery.delivered_at
        delivery.last_error = None
    elif normalized in {"FAILED", "UNDELIVERED", "BOUNCED"}:
        delivery.status = NotificationStatus.FAILED
        delivery.last_error = (error or normalized)[:500]
    db.session.commit()
    return delivery


def record_opt_out(phone, channel):
    from app.patients.models import ConsentRecord, PatientProfile

    patient = PatientProfile.query.filter_by(phone=phone).first()
    if patient is None:
        raise not_found("Patient not found")
    consent = ConsentRecord(
        patient_id=patient.id,
        channel=channel,
        granted=False,
        purpose="TRANSACTIONAL",
        capture_source="WEBHOOK",
    )
    db.session.add(consent)
    record_audit("notification.opt_out", "patient", patient.id, after={"channel": channel.value})
    db.session.commit()
    return consent


def verify_webhook_signature(raw_body, signature):
    secret = current_app.config.get("NOTIFICATION_WEBHOOK_SECRET", "")
    if not secret:
        return True
    expected = hmac.new(secret.encode(), raw_body or b"", hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or "")


def append_audit_for_channel(actor, channel, event, before=None, after=None):
    record_audit(
        event,
        "channel_config",
        None,
        actor=actor,
        before=before,
        after=after,
    )


def _consent_granted(notification):
    from app.patients.models import ConsentRecord

    if notification.patient_id is None:
        return True
    record = ConsentRecord.latest_for(notification.patient_id, notification.channel)
    return bool(record and record.granted)


def dispatch(notification_id):
    notification = Notification.query.get(notification_id)
    if notification is None:
        raise not_found("Notification not found")
    if notification.status not in {
        NotificationStatus.QUEUED,
        NotificationStatus.FAILED,
    }:
        return notification
    if not _consent_granted(notification):
        notification.status = NotificationStatus.CANCELLED
        notification.consent_granted = False
        db.session.commit()
        return notification

    notification.consent_granted = True
    template = NotificationTemplate.query.filter_by(
        key=notification.template_key,
        channel=notification.channel,
        is_active=True,
    ).first()
    if template is None:
        notification.status = NotificationStatus.FAILED
        notification.last_error = "No active template"
        db.session.commit()
        return notification

    body = _render(template, notification.payload)
    gateway = get_messaging_gateway()
    attempt_number = (notification.attempts or 0) + 1
    notification.attempts = attempt_number
    notification.status = NotificationStatus.SENDING
    db.session.commit()

    try:
        if notification.channel == NotificationChannel.IN_APP:
            result = {"provider_reference": None, "status": "SENT"}
        elif notification.channel == NotificationChannel.WHATSAPP:
            result = gateway.send_whatsapp(
                notification.recipient_address,
                template.whatsapp_template_name or template.key,
                notification.payload,
            )
        else:
            result = gateway.send_email(
                notification.recipient_address,
                template.subject or template.name,
                body,
            )
        notification.status = NotificationStatus.SENT
        notification.sent_at = utcnow()
        notification.provider_reference = result.get("provider_reference")
        notification.last_error = None
        attempt_status = NotificationAttemptStatus.SUCCESS
    except Exception as exc:  # provider errors are recorded, not swallowed
        notification.status = NotificationStatus.FAILED
        notification.last_error = f"{exc.__class__.__name__}: {str(exc)[:300]}"
        attempt_status = NotificationAttemptStatus.FAILED
        result = {"provider_reference": None}

    db.session.add(
        NotificationAttempt(
            notification_id=notification.id,
            attempt_number=attempt_number,
            status=attempt_status,
            provider_reference=result.get("provider_reference"),
            error_class=notification.last_error.split(":")[0] if notification.last_error else None,
            error_message=notification.last_error,
        )
    )
    db.session.commit()

    if (
        notification.status == NotificationStatus.FAILED
        and notification.channel == NotificationChannel.WHATSAPP
    ):
        email_notification = _create(
            _patient(notification.patient_id),
            NotificationChannel.EMAIL,
            notification.template_key,
            notification.payload,
        )
        db.session.add(email_notification)
        db.session.commit()
    return notification


def _patient(patient_id):
    from app.patients.models import PatientProfile

    patient = PatientProfile.query.get(patient_id)
    if patient is None:
        raise not_found("Patient not found")
    return patient


def dispatch_due(limit=50):
    items = (
        Notification.query.filter(
            Notification.status == NotificationStatus.QUEUED,
            Notification.scheduled_at <= utcnow(),
        )
        .order_by(Notification.scheduled_at)
        .limit(limit)
        .all()
    )
    for item in items:
        dispatch(item.id)
    return len(items)


_TEST_SEND_WINDOW = {}
_TEST_SEND_LIMIT = 5
_TEST_SEND_SECONDS = 60


SECRET_SETTING_KEYS = {
    "password",
    "account_sid",
    "auth_token",
    "api_key",
    "api_secret",
    "access_token",
    "webhook_secret",
}


def update_channel_config(config, data, actor):
    before = serialize_channel_config(config)
    incoming = dict(data.get("secrets") or {})
    settings = dict(data["settings"]) if "settings" in data else None
    if settings is not None:
        for key in list(settings):
            if key.lower() in SECRET_SETTING_KEYS:
                incoming[key] = settings.pop(key)
    if incoming:
        password = data.get("password") or ""
        if not password or not verify_password(actor.password_hash, password):
            raise forbidden("Enter your password to change channel secrets")
    if "provider" in data:
        config.provider = data["provider"]
    if settings is not None:
        config.settings = settings
    if "enabled" in data:
        config.enabled = bool(data["enabled"])
    if incoming:
        merged = {**_channel_secrets(config), **{k: str(v) for k, v in incoming.items()}}
        config.secrets = json.dumps(merged)
    record_audit(
        "notification_channel.update",
        "channel_config",
        config.id,
        actor=actor,
        before=before,
        after={
            "channel": config.channel,
            "provider": config.provider,
            "enabled": config.enabled,
            "secret_fields": sorted(incoming.keys()),
        },
    )
    db.session.commit()
    return config


def test_channel_config(config):
    if config is None:
        raise not_found("Channel configuration not found")
    if not config.enabled:
        raise bad_request("Enable the channel before testing it")
    if config.provider == "console":
        return {"ok": True, "message": "Console provider is ready (development only)"}
    if not config.settings:
        raise bad_request("Channel settings are incomplete")
    if config.provider in {"smtp", "twilio"} and not _channel_secrets(config):
        raise bad_request("Channel credentials are not configured")
    return {"ok": True, "message": f"{config.provider} configuration is present"}


def _rate_limit_test_send(actor):
    import time

    now = time.time()
    key = str(actor.id)
    values = [value for value in _TEST_SEND_WINDOW.get(key, []) if now - value < _TEST_SEND_SECONDS]
    if len(values) >= _TEST_SEND_LIMIT:
        raise conflict("Too many test messages; wait a minute and try again")
    values.append(now)
    _TEST_SEND_WINDOW[key] = values


def send_test_message(config, recipient, actor):
    if config is None:
        raise not_found("Channel configuration not found")
    if not config.enabled:
        raise bad_request("Enable the channel before sending a test message")
    _rate_limit_test_send(actor)
    delivery = NotificationDelivery(
        channel=NotificationChannel(config.channel),
        template_key="test_message",
        recipient_address=recipient,
        payload={"patient_name": "Test recipient"},
        status=NotificationStatus.QUEUED,
        scheduled_at=utcnow(),
        dedupe_key=f"test-message:{uuid.uuid4().hex}",
        fallback_channels=[],
    )
    db.session.add(delivery)
    db.session.commit()
    record_audit(
        "notification_channel.test_message",
        "channel_config",
        config.id,
        actor=actor,
        after={"channel": config.channel},
    )
    return dispatch_delivery(delivery.id)


def retry_delivery(delivery, actor):
    delivery.status = NotificationStatus.QUEUED
    delivery.next_attempt_at = None
    delivery.last_error = None
    record_audit(
        "notification_delivery.retry",
        "notification_delivery",
        delivery.id,
        actor=actor,
        after={"channel": delivery.channel.value},
    )
    db.session.commit()
    return dispatch_delivery(delivery.id)


def update_rule(rule, data, actor):
    before = serialize_rule(rule)
    fields = (
        "recipient_roles",
        "channels",
        "enabled",
        "template_key",
        "severity",
        "threshold_minutes",
        "escalation_minutes",
        "aging_days",
        "reminder_offsets",
        "quiet_hours_exempt",
    )
    for field in fields:
        if field in data:
            setattr(rule, field, data[field])
    record_audit(
        "notification_rule.update",
        "notification_rule",
        rule.id,
        actor=actor,
        before=before,
        after=serialize_rule(rule),
    )
    db.session.commit()
    return rule


def update_notification_settings(values, actor):
    allowed = set(DEFAULT_SETTINGS)
    unknown = sorted(set(values) - allowed)
    if unknown:
        raise bad_request("Unknown notification setting", {"keys": unknown})
    before = {key: get_setting(key) for key in values}
    for key, value in values.items():
        row = SystemSetting.query.filter_by(key=key).first()
        if row is None:
            db.session.add(SystemSetting(key=key, value=value, updated_by_id=actor.id))
        else:
            row.value = value
            row.updated_by_id = actor.id
    _sync_settings_to_rules(values)
    record_audit(
        "notification_settings.update",
        "system_setting",
        None,
        actor=actor,
        before=before,
        after=values,
    )
    db.session.commit()
    return {key: get_setting(key) for key in DEFAULT_SETTINGS}


def _sync_settings_to_rules(values):
    """Keep the delivery settings and their routing-rule thresholds aligned."""
    synced = {
        "queue_warning_minutes": ("queue.wait_warning", "threshold_minutes"),
        "queue_escalation_minutes": ("queue.wait_escalation", "escalation_minutes"),
        "claim_aging_days": ("claim.aging", "aging_days"),
    }
    for key, (event_type, field) in synced.items():
        if key in values:
            rule = NotificationRule.query.filter_by(event_type=event_type).first()
            if rule is not None:
                setattr(rule, field, values[key])
    if "reminder_offsets" in values:
        for rule in NotificationRule.query.filter(
            NotificationRule.event_type.like("patient.appointment_reminder%")
        ).all():
            rule.reminder_offsets = values["reminder_offsets"]


def update_template(template, data, actor):
    before = serialize_template(template)
    for field in ("name", "subject", "body", "whatsapp_template_name", "is_active"):
        if field in data:
            setattr(template, field, data[field])
    if any(field in data for field in ("name", "subject", "body")):
        template.version = (template.version or 1) + 1
    record_audit(
        "notification_template.update",
        "notification_template",
        template.id,
        actor=actor,
        before=before,
        after=serialize_template(template),
    )
    db.session.commit()
    return template
