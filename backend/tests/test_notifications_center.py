import hashlib
import hmac
import json
from datetime import timedelta
from uuid import UUID

from app.common.base import utcnow
from app.common.enums import NotificationChannel, NotificationStatus, Role
from app.extensions import db
from app.notifications.models import Notification, NotificationDelivery
from app.notifications.service import (
    dispatch_delivery,
    get_channel_config,
    notify,
    set_setting,
)
from tests.helpers import auth, book_appointment, create_visit_flow


def _user_role(user_id):
    from app.auth.models import User

    return db.session.get(User, user_id).role


def test_check_in_notifies_the_assigned_doctor_only(client, tokens, ids):
    appointment = book_appointment(client, tokens, ids)
    response = client.post(
        f"/api/v1/appointments/{appointment['id']}/check-in",
        headers=auth(tokens["reception"]),
    )
    assert response.status_code == 200
    notifications = Notification.query.filter_by(event_type="queue.checked_in").all()
    assert len(notifications) == 1
    assert notifications[0].recipient_user_id == ids["doctor_user_id"]
    assert notifications[0].title
    assert notifications[0].body


def test_visit_completion_notifies_cashier_and_reception(client, tokens, ids):
    _, visit = create_visit_flow(client, tokens, ids)
    response = client.post(
        f"/api/v1/visits/{visit['id']}/complete",
        headers=auth(tokens["doctor"]),
    )
    assert response.status_code == 200
    notifications = Notification.query.filter_by(event_type="visit.completed").all()
    roles = {_user_role(item.recipient_user_id) for item in notifications}
    assert Role.CASHIER in roles
    assert Role.RECEPTIONIST in roles
    assert Role.DOCTOR not in roles


def test_queue_wait_scanner_fires_each_threshold_once_and_clears(client, tokens, ids):
    from app.scheduling.models import Appointment
    from app.tasks.notifications import queue_wait_scan

    appointment = book_appointment(client, tokens, ids)
    client.post(
        f"/api/v1/appointments/{appointment['id']}/check-in",
        headers=auth(tokens["reception"]),
    )
    row = db.session.get(Appointment, UUID(appointment["id"]))
    row.arrived_at = utcnow() - timedelta(minutes=25)
    row.checked_in_at = row.arrived_at
    db.session.commit()

    first = queue_wait_scan.run()
    assert first["created"] >= 1
    warnings = Notification.query.filter_by(event_type="queue.wait_warning").all()
    escalations = Notification.query.filter_by(event_type="queue.wait_escalation").all()
    assert {_user_role(item.recipient_user_id) for item in warnings} == {
        Role.DOCTOR,
        Role.RECEPTIONIST,
        Role.ADMIN,
    }
    assert {_user_role(item.recipient_user_id) for item in escalations} == {
        Role.RECEPTIONIST,
        Role.ADMIN,
    }
    warning_count = len(warnings)
    queue_wait_scan.run()
    assert Notification.query.filter_by(event_type="queue.wait_warning").count() == warning_count
    assert Notification.query.filter_by(event_type="queue.wait_escalation").count() == len(
        escalations
    )

    row.status = "IN_CONSULTATION"
    db.session.commit()
    queue_wait_scan.run()
    assert all(
        item.resolved_at is not None
        for item in Notification.query.filter(Notification.event_type.like("queue.wait%")).all()
    )


def test_notification_dedupe_key_prevents_replays(app, ids):
    with app.app_context():
        set_setting("retry_max_attempts", 2)
        first = notify(
            "security.event",
            context={"message": "Replay test", "dedupe_key": "replay-test"},
        )
        second = notify(
            "security.event",
            context={"message": "Replay test", "dedupe_key": "replay-test"},
        )
        assert len(first) == 1
        assert second == []


def test_external_delivery_success_and_opt_out(app, ids, monkeypatch):
    with app.app_context():
        patient = db.session.get(
            __import__("app.patients.models", fromlist=["PatientProfile"]).PatientProfile,
            ids["patient_id"],
        )
        from app.notifications import service as notification_service

        config = get_channel_config("WHATSAPP")
        config.enabled = True
        config.provider = "console"
        db.session.commit()
        monkeypatch.setattr(
            notification_service, "_scheduled_for_quiet_hours", lambda rule: utcnow()
        )
        notify(
            "payment.receipt",
            context={
                "patient_id": str(patient.id),
                "patient_notify": True,
                "amount": "100.00",
                "reference": "TEST-RECEIPT",
                "dedupe_key": "external-receipt",
            },
        )
        delivery = NotificationDelivery.query.filter_by(
            dedupe_key="external-receipt:delivery:WHATSAPP"
        ).first()
        assert delivery is not None
        monkeypatch.setattr(
            notification_service,
            "send_channel_message",
            lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("provider down")),
        )
        set_setting("retry_max_attempts", 1)
        delivery = dispatch_delivery(delivery.id)
        assert delivery.status == NotificationStatus.FAILED

        from app.patients.models import ConsentRecord

        db.session.add(
            ConsentRecord(
                patient_id=patient.id,
                channel=NotificationChannel.WHATSAPP,
                granted=False,
                capture_source="TEST",
            )
        )
        db.session.commit()
        count_before = NotificationDelivery.query.count()
        notify(
            "payment.receipt",
            context={
                "patient_id": str(patient.id),
                "patient_notify": True,
                "dedupe_key": "external-receipt-optout",
            },
        )
        assert NotificationDelivery.query.count() == count_before


def test_webhook_signature_and_status_update(client, app, ids):
    from app.notifications.models import NotificationDelivery

    with app.app_context():
        delivery = NotificationDelivery(
            channel=NotificationChannel.EMAIL,
            template_key="test_message",
            recipient_address="test@example.com",
            payload={},
            status=NotificationStatus.SENT,
            provider_reference="provider-1",
            dedupe_key="webhook-test",
            fallback_channels=[],
        )
        db.session.add(delivery)
        db.session.commit()
        delivery_id = str(delivery.id)
        secret = app.config["NOTIFICATION_WEBHOOK_SECRET"]
        body = json.dumps({"provider_reference": "provider-1", "status": "DELIVERED"})
        signature = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()

    invalid = client.post(
        "/api/v1/webhooks/notifications/status",
        data=body,
        content_type="application/json",
        headers={"X-Notification-Signature": "bad"},
    )
    assert invalid.status_code == 401
    valid = client.post(
        "/api/v1/webhooks/notifications/status",
        data=body,
        content_type="application/json",
        headers={"X-Notification-Signature": signature},
    )
    assert valid.status_code == 200
    with app.app_context():
        assert (
            db.session.get(NotificationDelivery, UUID(delivery_id)).status
            == NotificationStatus.DELIVERED
        )


def test_non_admin_cannot_read_notification_settings(client, tokens):
    for path in (
        "/api/v1/admin/notification-channels",
        "/api/v1/admin/notification-rules",
        "/api/v1/admin/notification-settings",
        "/api/v1/admin/notification-deliveries",
    ):
        response = client.get(path, headers=auth(tokens["doctor"]))
        assert response.status_code == 403, path


def test_channel_secrets_require_password_and_are_never_returned(client, tokens, app):
    from app.audit.models import AuditLog

    secret = "super-secret-smtp-password"
    denied = client.patch(
        "/api/v1/admin/notification-channels/EMAIL",
        json={"secrets": {"password": secret}, "password": "wrong"},
        headers=auth(tokens["admin"]),
    )
    assert denied.status_code == 403

    saved = client.patch(
        "/api/v1/admin/notification-channels/EMAIL",
        json={
            "provider": "smtp",
            "enabled": True,
            "settings": {"host": "smtp.example.test", "port": 587},
            "secrets": {"password": secret},
            "password": "Admin12345!",
        },
        headers=auth(tokens["admin"]),
    )
    assert saved.status_code == 200, saved.get_json()
    payload = saved.get_json()["data"]
    assert payload["configured"] is True
    assert "password" in payload["configured_secrets"]
    assert "password" not in payload["settings"]
    assert secret not in saved.get_data(as_text=True)

    smuggled = client.patch(
        "/api/v1/admin/notification-channels/EMAIL",
        json={"settings": {"password": "another-secret"}},
        headers=auth(tokens["admin"]),
    )
    assert smuggled.status_code == 403

    preserved = client.patch(
        "/api/v1/admin/notification-channels/EMAIL",
        json={"settings": {"host": "smtp.example.test", "port": 2525}},
        headers=auth(tokens["admin"]),
    )
    assert preserved.status_code == 200
    assert preserved.get_json()["data"]["configured_secrets"] == ["password"]
    assert "another-secret" not in preserved.get_data(as_text=True)
    with app.app_context():
        assert AuditLog.query.filter_by(action="notification_channel.update").count() == 2


def test_stop_webhook_records_opt_out(client, app):
    secret = app.config["NOTIFICATION_WEBHOOK_SECRET"]
    body = json.dumps({"phone": "0700000005", "keyword": "STOP", "channel": "SMS"})
    signature = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    response = client.post(
        "/api/v1/webhooks/notifications/opt-out",
        data=body,
        content_type="application/json",
        headers={"X-Notification-Signature": signature},
    )
    assert response.status_code == 200, response.get_json()
    from app.patients.models import ConsentRecord

    patient_id = UUID(response.get_json()["data"]["patient_id"])
    record = (
        ConsentRecord.query.filter_by(patient_id=patient_id)
        .order_by(ConsentRecord.created_at.desc())
        .first()
    )
    assert record.granted is False


def test_patient_messages_wait_for_quiet_hours_but_staff_alerts_do_not(app, ids, monkeypatch):
    from datetime import datetime, timezone

    from app.notifications import service as notification_service
    from app.notifications.models import NotificationRule

    with app.app_context():
        fixed = datetime(2026, 11, 28, 22, 0, tzinfo=timezone.utc)  # 01:00 in Nairobi
        monkeypatch.setattr(notification_service, "utcnow", lambda: fixed)
        set_setting("quiet_hours_start", "21:00")
        set_setting("quiet_hours_end", "07:00")
        patient_rule = NotificationRule.query.filter_by(event_type="payment.receipt").first()
        staff_rule = (
            NotificationRule.filter_by
            if False
            else NotificationRule.query.filter_by(event_type="mpesa.attention").first()
        )
        assert notification_service._scheduled_for_quiet_hours(patient_rule) == datetime(
            2026, 11, 29, 4, 0, tzinfo=timezone.utc
        )
        assert notification_service._scheduled_for_quiet_hours(staff_rule) == fixed


def test_demo_seed_does_not_insert_static_notification_rows():
    from pathlib import Path

    source = (Path(__file__).parents[1] / "app" / "demo_seed.py").read_text()
    assert "Notification(" not in source
    assert "NotificationStatus." not in source
    assert "NotificationChannel." not in source


def test_delivery_falls_back_to_the_next_consented_channel(app, ids, monkeypatch):
    from app.notifications import service as notification_service
    from app.patients.models import ConsentRecord, PatientProfile

    with app.app_context():
        patient = db.session.get(PatientProfile, ids["patient_id"])
        for channel in ("WHATSAPP", "SMS"):
            config = get_channel_config(channel)
            config.enabled = True
            config.provider = "console"
            db.session.add(
                ConsentRecord(
                    patient_id=patient.id,
                    channel=NotificationChannel(channel),
                    granted=True,
                    capture_source="TEST",
                )
            )
        db.session.commit()
        monkeypatch.setattr(
            notification_service, "_scheduled_for_quiet_hours", lambda rule: utcnow()
        )
        sent = []

        def send(channel, config, secrets, to, template_key, payload, subject, body):
            sent.append((channel, to))
            if channel == "WHATSAPP":
                raise RuntimeError("WhatsApp unavailable")
            return {"provider_reference": "sms-reference-1"}

        monkeypatch.setattr(notification_service, "send_channel_message", send)
        set_setting("retry_max_attempts", 1)
        notify(
            "payment.receipt",
            context={
                "patient_id": str(patient.id),
                "patient_notify": True,
                "amount": "100.00",
                "reference": "FALLBACK",
                "dedupe_key": "fallback-receipt",
            },
        )
        primary = NotificationDelivery.query.filter_by(
            dedupe_key="fallback-receipt:delivery:WHATSAPP"
        ).first()
        assert primary is not None
        primary = dispatch_delivery(primary.id)
        assert primary.status == NotificationStatus.FAILED

        fallback = NotificationDelivery.query.filter_by(
            dedupe_key="fallback-receipt:delivery:WHATSAPP:fallback:SMS"
        ).first()
        assert fallback is not None
        assert fallback.recipient_address == patient.phone
        fallback = dispatch_delivery(fallback.id)
        assert fallback.status == NotificationStatus.SENT
        assert fallback.provider_reference == "sms-reference-1"
        assert ("SMS", patient.phone) in sent


def test_users_can_only_read_their_own_notifications(client, tokens, ids):
    appointment = book_appointment(client, tokens, ids)
    client.post(
        f"/api/v1/appointments/{appointment['id']}/check-in",
        headers=auth(tokens["reception"]),
    )
    item = Notification.query.filter_by(event_type="queue.checked_in").one()
    doctor_list = client.get("/api/v1/notifications", headers=auth(tokens["doctor"]))
    reception_list = client.get("/api/v1/notifications", headers=auth(tokens["reception"]))
    assert item.id in {UUID(row["id"]) for row in doctor_list.get_json()["data"]["items"]}
    assert item.id not in {UUID(row["id"]) for row in reception_list.get_json()["data"]["items"]}
    denied = client.post(f"/api/v1/notifications/{item.id}/read", headers=auth(tokens["reception"]))
    assert denied.status_code == 404


def test_delivery_retries_with_backoff_then_succeeds(app, ids, monkeypatch):
    from app.notifications import service as notification_service
    from app.patients.models import PatientProfile

    with app.app_context():
        patient = db.session.get(PatientProfile, ids["patient_id"])
        config = get_channel_config("WHATSAPP")
        config.enabled = True
        config.provider = "console"
        db.session.commit()
        monkeypatch.setattr(
            notification_service, "_scheduled_for_quiet_hours", lambda rule: utcnow()
        )
        calls = {"count": 0}

        def flaky(*args, **kwargs):
            calls["count"] += 1
            if calls["count"] == 1:
                raise RuntimeError("temporary provider outage")
            return {"provider_reference": "retry-reference"}

        monkeypatch.setattr(notification_service, "send_channel_message", flaky)
        set_setting("retry_max_attempts", 2)
        set_setting("retry_backoff_seconds", 0)
        notify(
            "payment.receipt",
            context={
                "patient_id": str(patient.id),
                "patient_notify": True,
                "amount": "100.00",
                "reference": "RETRY",
                "dedupe_key": "retry-receipt",
            },
        )
        delivery = NotificationDelivery.query.filter_by(
            dedupe_key="retry-receipt:delivery:WHATSAPP"
        ).first()
        first = dispatch_delivery(delivery.id)
        assert first.status == NotificationStatus.QUEUED
        assert first.attempts == 1
        assert first.last_error
        second = dispatch_delivery(first.id)
        assert second.status == NotificationStatus.SENT
        assert second.attempts == 2
        assert second.provider_reference == "retry-reference"


def test_appointment_reminders_reach_the_patient_once(client, tokens, ids):
    from app.tasks.notifications import appointment_reminders

    start = utcnow() + timedelta(hours=24, minutes=2)
    book_appointment(client, tokens, ids, start=start.isoformat())
    set_setting("reminder_offsets", [24])
    first = appointment_reminders.run()
    assert first["created"] == 1
    reminder = Notification.query.filter_by(event_type="patient.appointment_reminder_24h").one()
    assert reminder.recipient_user_id == ids["patient_user_id"]
    assert reminder.title and reminder.body
    assert appointment_reminders.run()["created"] == 0
