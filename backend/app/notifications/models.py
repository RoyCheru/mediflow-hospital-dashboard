from uuid import uuid4

from app.common.base import BaseModel, CreatedAtMixin, TimestampMixin, utcnow
from app.common.crypto import EncryptedText, SecretText
from app.common.enums import (
    NotificationAttemptStatus,
    NotificationChannel,
    NotificationStatus,
)
from app.extensions import db


class NotificationTemplate(BaseModel, TimestampMixin):
    __tablename__ = "notification_templates"
    __table_args__ = (db.UniqueConstraint("key", "channel", name="uq_template_key_channel"),)

    key = db.Column(db.String(80), nullable=False, index=True)
    channel = db.Column(db.Enum(NotificationChannel, native_enum=False, length=16), nullable=False)
    name = db.Column(db.String(160), nullable=False)
    subject = db.Column(db.String(200), nullable=True)
    body = db.Column(db.Text, nullable=False)
    whatsapp_template_name = db.Column(db.String(120), nullable=True)
    version = db.Column(db.Integer, nullable=False, default=1)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)


class Notification(BaseModel, TimestampMixin):
    __tablename__ = "notifications"
    __table_args__ = (
        db.Index("ix_notifications_status_scheduled", "status", "scheduled_at"),
        db.Index("ix_notifications_patient", "patient_id", "created_at"),
        db.Index("ix_notifications_recipient_read", "recipient_user_id", "read_at"),
        db.Index("ix_notifications_event_date", "event_type", "created_at"),
    )

    recipient_user_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id"), nullable=True, index=True
    )
    event_type = db.Column(db.String(80), nullable=True, index=True)
    title = db.Column(db.String(200), nullable=True)
    body = db.Column(db.Text, nullable=True)
    entity_type = db.Column(db.String(80), nullable=True)
    entity_id = db.Column(db.Uuid(as_uuid=True), nullable=True, index=True)
    severity = db.Column(db.String(16), nullable=False, default="INFO")
    read_at = db.Column(db.DateTime(timezone=True), nullable=True)
    resolved_at = db.Column(db.DateTime(timezone=True), nullable=True)
    dedupe_key = db.Column(db.String(240), nullable=True, unique=True, index=True)
    patient_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("patient_profiles.id"),
        nullable=True,
        index=True,
    )
    channel = db.Column(db.Enum(NotificationChannel, native_enum=False, length=16), nullable=False)
    template_key = db.Column(db.String(80), nullable=False)
    recipient_address = db.Column(EncryptedText, nullable=True)
    status = db.Column(
        db.Enum(NotificationStatus, native_enum=False, length=24),
        nullable=False,
        default=NotificationStatus.QUEUED,
        index=True,
    )
    payload = db.Column(db.JSON, nullable=False, default=dict)
    consent_granted = db.Column(db.Boolean, nullable=True)
    provider_reference = db.Column(db.String(160), nullable=True)
    attempts = db.Column(db.Integer, nullable=False, default=0)
    scheduled_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    sent_at = db.Column(db.DateTime(timezone=True), nullable=True)
    last_error = db.Column(db.Text, nullable=True)

    attempts_log = db.relationship(
        "NotificationAttempt",
        back_populates="notification",
        order_by="NotificationAttempt.attempted_at",
        lazy="selectin",
    )

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)


class NotificationAttempt(BaseModel, CreatedAtMixin):
    __tablename__ = "notification_attempts"

    notification_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("notifications.id"),
        nullable=False,
        index=True,
    )
    attempt_number = db.Column(db.Integer, nullable=False)
    status = db.Column(
        db.Enum(NotificationAttemptStatus, native_enum=False, length=16),
        nullable=False,
    )
    provider_reference = db.Column(db.String(160), nullable=True)
    error_class = db.Column(db.String(80), nullable=True)
    error_message = db.Column(db.Text, nullable=True)
    attempted_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    notification = db.relationship("Notification", back_populates="attempts_log")

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)


class NotificationDelivery(BaseModel, TimestampMixin):
    __tablename__ = "notification_deliveries"
    __table_args__ = (
        db.Index("ix_notification_deliveries_status_next", "status", "next_attempt_at"),
        db.Index("ix_notification_deliveries_patient", "patient_id", "created_at"),
        db.UniqueConstraint("dedupe_key", name="uq_notification_delivery_dedupe"),
    )

    notification_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("notifications.id"), nullable=True, index=True
    )
    patient_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("patient_profiles.id"), nullable=True, index=True
    )
    channel = db.Column(db.Enum(NotificationChannel, native_enum=False, length=16), nullable=False)
    template_key = db.Column(db.String(80), nullable=False)
    recipient_address = db.Column(EncryptedText, nullable=True)
    payload = db.Column(db.JSON, nullable=False, default=dict)
    status = db.Column(
        db.Enum(NotificationStatus, native_enum=False, length=24),
        nullable=False,
        default=NotificationStatus.QUEUED,
        index=True,
    )
    attempts = db.Column(db.Integer, nullable=False, default=0)
    provider_reference = db.Column(db.String(160), nullable=True)
    last_error = db.Column(db.Text, nullable=True)
    scheduled_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    next_attempt_at = db.Column(db.DateTime(timezone=True), nullable=True)
    sent_at = db.Column(db.DateTime(timezone=True), nullable=True)
    delivered_at = db.Column(db.DateTime(timezone=True), nullable=True)
    dedupe_key = db.Column(db.String(240), nullable=False)
    fallback_channels = db.Column(db.JSON, nullable=False, default=list)
    notification = db.relationship("Notification", lazy="joined")

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)


class NotificationRule(BaseModel, TimestampMixin):
    __tablename__ = "notification_rules"

    event_type = db.Column(db.String(80), nullable=False, unique=True, index=True)
    name = db.Column(db.String(160), nullable=False)
    description = db.Column(db.Text, nullable=True)
    recipient_roles = db.Column(db.JSON, nullable=False, default=list)
    channels = db.Column(db.JSON, nullable=False, default=list)
    template_key = db.Column(db.String(80), nullable=True)
    enabled = db.Column(db.Boolean, nullable=False, default=True)
    severity = db.Column(db.String(16), nullable=False, default="INFO")
    threshold_minutes = db.Column(db.Integer, nullable=True)
    escalation_minutes = db.Column(db.Integer, nullable=True)
    aging_days = db.Column(db.JSON, nullable=True)
    reminder_offsets = db.Column(db.JSON, nullable=True)
    quiet_hours_exempt = db.Column(db.Boolean, nullable=False, default=False)

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)


class ChannelConfig(BaseModel, TimestampMixin):
    __tablename__ = "channel_configs"

    channel = db.Column(db.String(16), nullable=False, unique=True, index=True)
    provider = db.Column(db.String(40), nullable=False)
    settings = db.Column(db.JSON, nullable=False, default=dict)
    # Never stored in plaintext: SecretText refuses to write without a key.
    secrets = db.Column(SecretText, nullable=True)
    enabled = db.Column(db.Boolean, nullable=False, default=False)
    last_success_at = db.Column(db.DateTime(timezone=True), nullable=True)
    last_error = db.Column(db.Text, nullable=True)

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)


class SystemSetting(BaseModel, TimestampMixin):
    __tablename__ = "system_settings"

    key = db.Column(db.String(80), nullable=False, unique=True, index=True)
    value = db.Column(db.JSON, nullable=False, default=dict)
    updated_by_id = db.Column(db.Uuid(as_uuid=True), db.ForeignKey("users.id"), nullable=True)

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)
