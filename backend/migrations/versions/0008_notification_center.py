"""Real notification center, routing rules and channel settings.

Revision ID: 0008_notification_center
Revises: 0007_one_active_invoice
Create Date: 2026-11-28
"""

import sqlalchemy as sa
from alembic import op

from app.notifications.catalog import (
    DEFAULT_CHANNELS,
    DEFAULT_RULES,
    DEFAULT_SETTINGS,
    DEFAULT_TEMPLATES,
)

revision = "0008_notification_center"
down_revision = "0007_one_active_invoice"
branch_labels = None
depends_on = None


def _table_exists(bind, name):
    return name in sa.inspect(bind).get_table_names()


def _columns(bind, table):
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


def _indexes(bind, table):
    return {index["name"] for index in sa.inspect(bind).get_indexes(table)}


def _ensure_columns(bind):
    columns = _columns(bind, "notifications")
    additions = [
        sa.Column("event_type", sa.String(length=80), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("entity_type", sa.String(length=80), nullable=True),
        sa.Column("entity_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("severity", sa.String(length=16), nullable=False, server_default="INFO"),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dedupe_key", sa.String(length=240), nullable=True),
    ]
    with op.batch_alter_table("notifications") as batch:
        for column in additions:
            if column.name not in columns:
                batch.add_column(column)
    indexes = _indexes(bind, "notifications")
    if "ix_notifications_recipient_read" not in indexes:
        op.create_index(
            "ix_notifications_recipient_read",
            "notifications",
            ["recipient_user_id", "read_at"],
        )
    if "ix_notifications_event_date" not in indexes:
        op.create_index(
            "ix_notifications_event_date",
            "notifications",
            ["event_type", "created_at"],
        )
    if "ix_notifications_entity_id" not in indexes:
        op.create_index("ix_notifications_entity_id", "notifications", ["entity_id"])
    if "ix_notifications_dedupe_key" not in indexes:
        op.create_index(
            "ix_notifications_dedupe_key",
            "notifications",
            ["dedupe_key"],
            unique=True,
        )


def _create_tables(bind):
    if not _table_exists(bind, "notification_deliveries"):
        op.create_table(
            "notification_deliveries",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("notification_id", sa.Uuid(as_uuid=True), nullable=True),
            sa.Column("patient_id", sa.Uuid(as_uuid=True), nullable=True),
            sa.Column("channel", sa.String(length=16), nullable=False),
            sa.Column("template_key", sa.String(length=80), nullable=False),
            sa.Column("recipient_address", sa.Text(), nullable=True),
            sa.Column("payload", sa.JSON(), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="QUEUED"),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("provider_reference", sa.String(length=160), nullable=True),
            sa.Column("last_error", sa.Text(), nullable=True),
            sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("dedupe_key", sa.String(length=240), nullable=False, unique=True),
            sa.Column("fallback_channels", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["notification_id"], ["notifications.id"]),
            sa.ForeignKeyConstraint(["patient_id"], ["patient_profiles.id"]),
        )
        op.create_index(
            "ix_notification_deliveries_status_next",
            "notification_deliveries",
            ["status", "next_attempt_at"],
        )
        op.create_index(
            "ix_notification_deliveries_patient",
            "notification_deliveries",
            ["patient_id", "created_at"],
        )

    if not _table_exists(bind, "notification_rules"):
        op.create_table(
            "notification_rules",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("event_type", sa.String(length=80), nullable=False, unique=True),
            sa.Column("name", sa.String(length=160), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("recipient_roles", sa.JSON(), nullable=False),
            sa.Column("channels", sa.JSON(), nullable=False),
            sa.Column("template_key", sa.String(length=80), nullable=True),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("severity", sa.String(length=16), nullable=False, server_default="INFO"),
            sa.Column("threshold_minutes", sa.Integer(), nullable=True),
            sa.Column("escalation_minutes", sa.Integer(), nullable=True),
            sa.Column("aging_days", sa.JSON(), nullable=True),
            sa.Column("reminder_offsets", sa.JSON(), nullable=True),
            sa.Column(
                "quiet_hours_exempt", sa.Boolean(), nullable=False, server_default=sa.false()
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index(
            "ix_notification_rules_event_type", "notification_rules", ["event_type"], unique=True
        )

    if not _table_exists(bind, "channel_configs"):
        op.create_table(
            "channel_configs",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("channel", sa.String(length=16), nullable=False, unique=True),
            sa.Column("provider", sa.String(length=40), nullable=False),
            sa.Column("settings", sa.JSON(), nullable=False),
            sa.Column("secrets", sa.Text(), nullable=True),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_error", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_channel_configs_channel", "channel_configs", ["channel"], unique=True)

    if not _table_exists(bind, "system_settings"):
        op.create_table(
            "system_settings",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("key", sa.String(length=80), nullable=False, unique=True),
            sa.Column("value", sa.JSON(), nullable=False),
            sa.Column("updated_by_id", sa.Uuid(as_uuid=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"]),
        )
        op.create_index("ix_system_settings_key", "system_settings", ["key"], unique=True)


def _seed_defaults(bind):
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    rules = sa.table(
        "notification_rules",
        sa.column("id", sa.Uuid(as_uuid=True)),
        sa.column("event_type", sa.String),
        sa.column("name", sa.String),
        sa.column("description", sa.Text),
        sa.column("recipient_roles", sa.JSON),
        sa.column("channels", sa.JSON),
        sa.column("template_key", sa.String),
        sa.column("enabled", sa.Boolean),
        sa.column("severity", sa.String),
        sa.column("threshold_minutes", sa.Integer),
        sa.column("escalation_minutes", sa.Integer),
        sa.column("aging_days", sa.JSON),
        sa.column("reminder_offsets", sa.JSON),
        sa.column("quiet_hours_exempt", sa.Boolean),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    for item in DEFAULT_RULES:
        exists = bind.execute(
            sa.select(rules.c.event_type).where(rules.c.event_type == item["event_type"])
        ).first()
        if exists is None:
            values = dict(item)
            values.setdefault("description", None)
            values.setdefault("enabled", True)
            values.setdefault("severity", "INFO")
            values.setdefault("threshold_minutes", None)
            values.setdefault("escalation_minutes", None)
            values.setdefault("aging_days", None)
            values.setdefault("reminder_offsets", None)
            values.setdefault("quiet_hours_exempt", False)
            values.update({"id": __import__("uuid").uuid4(), "created_at": now, "updated_at": now})
            bind.execute(rules.insert().values(**values))

    channels = sa.table(
        "channel_configs",
        sa.column("id", sa.Uuid(as_uuid=True)),
        sa.column("channel", sa.String),
        sa.column("provider", sa.String),
        sa.column("settings", sa.JSON),
        sa.column("secrets", sa.Text),
        sa.column("enabled", sa.Boolean),
        sa.column("last_success_at", sa.DateTime(timezone=True)),
        sa.column("last_error", sa.Text),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    for item in DEFAULT_CHANNELS:
        exists = bind.execute(
            sa.select(channels.c.channel).where(channels.c.channel == item["channel"])
        ).first()
        if exists is None:
            bind.execute(
                channels.insert().values(
                    id=__import__("uuid").uuid4(),
                    channel=item["channel"],
                    provider=item["provider"],
                    settings=item.get("settings") or {},
                    secrets=None,
                    enabled=bool(item.get("enabled")),
                    last_success_at=None,
                    last_error=None,
                    created_at=now,
                    updated_at=now,
                )
            )

    settings = sa.table(
        "system_settings",
        sa.column("id", sa.Uuid(as_uuid=True)),
        sa.column("key", sa.String),
        sa.column("value", sa.JSON),
        sa.column("updated_by_id", sa.Uuid(as_uuid=True)),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    for key, value in DEFAULT_SETTINGS.items():
        exists = bind.execute(sa.select(settings.c.key).where(settings.c.key == key)).first()
        if exists is None:
            bind.execute(
                settings.insert().values(
                    id=__import__("uuid").uuid4(),
                    key=key,
                    value=value,
                    updated_by_id=None,
                    created_at=now,
                    updated_at=now,
                )
            )

    templates = sa.table(
        "notification_templates",
        sa.column("id", sa.Uuid(as_uuid=True)),
        sa.column("key", sa.String),
        sa.column("channel", sa.String),
        sa.column("name", sa.String),
        sa.column("subject", sa.String),
        sa.column("body", sa.Text),
        sa.column("whatsapp_template_name", sa.String),
        sa.column("version", sa.Integer),
        sa.column("is_active", sa.Boolean),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    for key, name, body in DEFAULT_TEMPLATES:
        for channel in ("WHATSAPP", "EMAIL", "SMS", "IN_APP"):
            exists = bind.execute(
                sa.select(templates.c.id).where(
                    sa.and_(templates.c.key == key, templates.c.channel == channel)
                )
            ).first()
            if exists is None:
                bind.execute(
                    templates.insert().values(
                        id=__import__("uuid").uuid4(),
                        key=key,
                        channel=channel,
                        name=name,
                        subject=name,
                        body=body,
                        whatsapp_template_name=None,
                        version=1,
                        is_active=True,
                        created_at=now,
                        updated_at=now,
                    )
                )


def upgrade():
    bind = op.get_bind()
    _create_tables(bind)
    _ensure_columns(bind)
    _seed_defaults(bind)


def downgrade():
    bind = op.get_bind()
    for table in (
        "system_settings",
        "channel_configs",
        "notification_rules",
        "notification_deliveries",
    ):
        if _table_exists(bind, table):
            op.drop_table(table)
    indexes = _indexes(bind, "notifications")
    for name in (
        "ix_notifications_dedupe_key",
        "ix_notifications_entity_id",
        "ix_notifications_event_date",
        "ix_notifications_recipient_read",
    ):
        if name in indexes:
            op.drop_index(name, table_name="notifications")
    columns = _columns(bind, "notifications")
    with op.batch_alter_table("notifications") as batch:
        for name in (
            "dedupe_key",
            "resolved_at",
            "read_at",
            "severity",
            "entity_id",
            "entity_type",
            "body",
            "title",
            "event_type",
        ):
            if name in columns:
                batch.drop_column(name)
