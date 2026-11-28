from datetime import date, datetime, time, timezone

from flask import Blueprint, request

from app.common.decorators import auth_required, current_user
from app.common.enums import NotificationChannel, NotificationStatus, Role
from app.common.errors import bad_request, not_found, unauthorized
from app.common.pagination import paginated
from app.common.responses import ok
from app.extensions import db
from app.notifications import service
from app.notifications.models import (
    ChannelConfig,
    Notification,
    NotificationDelivery,
    NotificationRule,
    NotificationTemplate,
)
from app.notifications.schemas import (
    ChannelUpdateSchema,
    RuleUpdateSchema,
    SettingsUpdateSchema,
    TemplateUpdateSchema,
    TestMessageSchema,
)

bp = Blueprint("notifications", __name__)


def _date(name):
    value = request.args.get(name)
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise bad_request(f"Invalid {name}") from exc


def _datetime(name):
    value = request.args.get(name)
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise bad_request(f"Invalid {name}") from exc


@bp.get("/notifications")
@auth_required()
def my_notifications():
    query = Notification.query.filter_by(
        recipient_user_id=current_user().id, channel=NotificationChannel.IN_APP
    )
    if request.args.get("unread") in {"true", "false"}:
        unread = request.args["unread"] == "true"
        query = query.filter(
            Notification.read_at.is_(None) if unread else Notification.read_at.isnot(None)
        )
    if request.args.get("type"):
        query = query.filter(Notification.event_type == request.args["type"])
    since = _datetime("since")
    if since:
        query = query.filter(Notification.created_at > since)
    start = _date("date_from")
    end = _date("date_to")
    if start:
        query = query.filter(
            Notification.created_at >= datetime.combine(start, time.min, tzinfo=timezone.utc)
        )
    if end:
        query = query.filter(
            Notification.created_at <= datetime.combine(end, time.max, tzinfo=timezone.utc)
        )
    query = query.order_by(Notification.created_at.desc())
    return ok(paginated(query, service.serialize_notification))


@bp.get("/notifications/unread-count")
@auth_required()
def unread_count():
    return ok({"count": service.unread_count(current_user())})


@bp.post("/notifications/<uuid:notification_id>/read")
@auth_required()
def read_notification(notification_id):
    item = service.mark_read(notification_id, current_user())
    return ok(service.serialize_notification(item))


@bp.post("/notifications/read-all")
@auth_required()
def read_all():
    return ok({"updated": service.mark_all_read(current_user())})


@bp.get("/notifications/delivery-status")
@auth_required(Role.ADMIN)
def delivery_status():
    query = NotificationDelivery.query
    if request.args.get("status"):
        try:
            query = query.filter(
                NotificationDelivery.status == NotificationStatus(request.args["status"])
            )
        except ValueError as exc:
            raise bad_request("Invalid status") from exc
    if request.args.get("channel"):
        try:
            query = query.filter(
                NotificationDelivery.channel == NotificationChannel(request.args["channel"])
            )
        except ValueError as exc:
            raise bad_request("Invalid channel") from exc
    query = query.order_by(NotificationDelivery.created_at.desc())
    return ok(paginated(query, service.serialize_delivery))


@bp.get("/admin/notification-deliveries")
@auth_required(Role.ADMIN)
def list_deliveries():
    query = NotificationDelivery.query
    if request.args.get("status"):
        try:
            query = query.filter(
                NotificationDelivery.status == NotificationStatus(request.args["status"])
            )
        except ValueError as exc:
            raise bad_request("Invalid status") from exc
    if request.args.get("channel"):
        try:
            query = query.filter(
                NotificationDelivery.channel == NotificationChannel(request.args["channel"])
            )
        except ValueError as exc:
            raise bad_request("Invalid channel") from exc
    if request.args.get("event_type"):
        query = query.join(Notification).filter(
            Notification.event_type == request.args["event_type"]
        )
    query = query.order_by(NotificationDelivery.created_at.desc())
    return ok(paginated(query, service.serialize_delivery))


@bp.post("/admin/notification-deliveries/<uuid:delivery_id>/retry")
@auth_required(Role.ADMIN)
def retry_delivery(delivery_id):
    item = NotificationDelivery.query.get(delivery_id)
    if item is None:
        raise not_found("Delivery not found")
    item = service.retry_delivery(item, current_user())
    return ok(service.serialize_delivery(item))


@bp.post("/admin/notifications/<uuid:notification_id>/retry")
@auth_required(Role.ADMIN)
def retry(notification_id):
    item = Notification.query.get(notification_id)
    if item is None:
        raise not_found("Notification not found")
    item.status = NotificationStatus.QUEUED
    item.last_error = None
    db.session.commit()
    item = service.dispatch(item.id)
    return ok(service.serialize_notification(item))


@bp.get("/admin/notification-templates")
@auth_required(Role.ADMIN)
def list_templates():
    query = NotificationTemplate.query.order_by(
        NotificationTemplate.key, NotificationTemplate.channel
    )
    return ok({"items": [service.serialize_template(item) for item in query.all()]})


@bp.patch("/admin/notification-templates/<uuid:template_id>")
@auth_required(Role.ADMIN)
def update_template(template_id):
    template = NotificationTemplate.query.get(template_id)
    if template is None:
        raise not_found("Notification template not found")
    data = TemplateUpdateSchema().load(request.get_json(silent=True) or {})
    template = service.update_template(template, data, current_user())
    return ok(service.serialize_template(template))


@bp.get("/admin/notification-channels")
@auth_required(Role.ADMIN)
def list_channels():
    query = ChannelConfig.query.order_by(ChannelConfig.channel)
    return ok({"items": [service.serialize_channel_config(item) for item in query.all()]})


@bp.patch("/admin/notification-channels/<string:channel>")
@auth_required(Role.ADMIN)
def update_channel(channel):
    config = service.get_channel_config(channel.upper())
    if config is None:
        raise not_found("Channel configuration not found")
    data = ChannelUpdateSchema().load(request.get_json(silent=True) or {})
    config = service.update_channel_config(config, data, current_user())
    return ok(service.serialize_channel_config(config))


@bp.post("/admin/notification-channels/<string:channel>/test")
@auth_required(Role.ADMIN)
def test_channel(channel):
    config = service.get_channel_config(channel.upper())
    return ok(service.test_channel_config(config))


@bp.post("/admin/notification-channels/<string:channel>/test-message")
@auth_required(Role.ADMIN)
def test_message(channel):
    config = service.get_channel_config(channel.upper())
    if config is None:
        raise not_found("Channel configuration not found")
    data = TestMessageSchema().load(request.get_json(silent=True) or {})
    delivery = service.send_test_message(config, data["recipient"], current_user())
    return ok(service.serialize_delivery(delivery))


@bp.get("/admin/notification-rules")
@auth_required(Role.ADMIN)
def list_rules():
    query = NotificationRule.query.order_by(NotificationRule.event_type)
    return ok({"items": [service.serialize_rule(item) for item in query.all()]})


@bp.patch("/admin/notification-rules/<string:event_type>")
@auth_required(Role.ADMIN)
def update_rule(event_type):
    rule = NotificationRule.query.filter_by(event_type=event_type).first()
    if rule is None:
        raise not_found("Notification rule not found")
    data = RuleUpdateSchema().load(request.get_json(silent=True) or {})
    rule = service.update_rule(rule, data, current_user())
    return ok(service.serialize_rule(rule))


@bp.get("/admin/notification-settings")
@auth_required(Role.ADMIN)
def get_notification_settings():
    from app.notifications.catalog import DEFAULT_SETTINGS

    return ok({key: service.get_setting(key) for key in DEFAULT_SETTINGS})


@bp.patch("/admin/notification-settings")
@auth_required(Role.ADMIN)
def update_notification_settings():
    data = SettingsUpdateSchema().load(request.get_json(silent=True) or {})
    values = service.update_notification_settings(data["settings"], current_user())
    return ok(values)


@bp.post("/webhooks/notifications/status")
def delivery_webhook():
    raw = request.get_data()
    signature = request.headers.get("X-Notification-Signature")
    if not service.verify_webhook_signature(raw, signature):
        raise unauthorized("Invalid webhook signature")
    payload = request.get_json(silent=True) or {}
    reference = payload.get("provider_reference") or payload.get("message_id")
    if not reference:
        raise bad_request("provider_reference is required")
    delivery = service.update_delivery_status(
        reference,
        payload.get("status", "FAILED"),
        payload.get("error"),
    )
    return ok(service.serialize_delivery(delivery))


@bp.post("/webhooks/notifications/opt-out")
def opt_out_webhook():
    raw = request.get_data()
    signature = request.headers.get("X-Notification-Signature")
    if not service.verify_webhook_signature(raw, signature):
        raise unauthorized("Invalid webhook signature")
    payload = request.get_json(silent=True) or {}
    phone = payload.get("phone") or payload.get("from")
    keyword = str(payload.get("keyword") or payload.get("text") or "").strip().upper()
    if not phone or keyword not in {"STOP", "UNSUBSCRIBE", "OPT OUT", "OPTOUT"}:
        raise bad_request("A STOP keyword and phone number are required")
    try:
        channel = NotificationChannel(payload.get("channel", "SMS"))
    except ValueError as exc:
        raise bad_request("Invalid channel") from exc
    consent = service.record_opt_out(phone, channel)
    return ok({"opted_out": True, "channel": channel.value, "patient_id": str(consent.patient_id)})
