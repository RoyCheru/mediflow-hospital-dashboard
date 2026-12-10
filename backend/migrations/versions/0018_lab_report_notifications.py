"""Seed notification rules/templates added after migration 0008.

Adds the lab phase 3 notifications and the phase 4 report-ready/amended rules on
existing databases. New databases already received them from 0008 (which imports
the current catalog); this data migration makes older databases consistent.
Idempotent: existing rules/templates are never changed.
"""

import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

from app.notifications.catalog import DEFAULT_RULES, DEFAULT_TEMPLATES

revision = "0018_lab_report_notifications"
down_revision = "0017_lab_reports_sharing_amendments"
branch_labels = None
depends_on = None


def _columns(bind, table):
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


def upgrade():
    bind = op.get_bind()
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

    for item in DEFAULT_RULES:
        exists = bind.execute(
            sa.select(rules.c.event_type).where(rules.c.event_type == item["event_type"])
        ).first()
        if exists is not None:
            continue
        values = dict(item)
        values.setdefault("description", None)
        values.setdefault("enabled", True)
        values.setdefault("severity", "INFO")
        values.setdefault("threshold_minutes", None)
        values.setdefault("escalation_minutes", None)
        values.setdefault("aging_days", None)
        values.setdefault("reminder_offsets", None)
        values.setdefault("quiet_hours_exempt", False)
        values.update({"id": uuid.uuid4(), "created_at": now, "updated_at": now})
        bind.execute(rules.insert().values(**values))

    for key, name, body in DEFAULT_TEMPLATES:
        for channel in ("WHATSAPP", "EMAIL", "SMS", "IN_APP"):
            exists = bind.execute(
                sa.select(templates.c.id).where(
                    sa.and_(templates.c.key == key, templates.c.channel == channel)
                )
            ).first()
            if exists is not None:
                continue
            bind.execute(
                templates.insert().values(
                    id=uuid.uuid4(),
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


def downgrade():
    # Data backfill only; do not delete rules/templates that an admin may have edited.
    pass
