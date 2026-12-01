"""Automatic no-show, audited overrides and append-only audit tables (APT-12, APT-13, AUD-4).

* appointment_status_history: one append-only row per status change.
* appointments.no_show_overridden_at / no_show_overridden_by_id.
* Database triggers that refuse UPDATE, DELETE (and TRUNCATE on Postgres) on
  audit_logs and appointment_status_history.
* The in-app "appointment.no_show" rule and template for receptionists and admin.

Settings (no_show_auto_enabled, no_show_grace_minutes) live in system_settings and
fall back to code defaults, so no rows are needed.

Idempotent: 0001 builds a fresh database from the current models, which already
carry these objects. No existing row is changed.

Downgrade drops the history table (its rows are lost) and the two columns, and
removes the triggers; audit rows are kept.

Revision ID: 0009_appointment_no_show
Revises: 0008_notification_center
Create Date: 2026-11-30
"""

import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

from app.common.append_only import (
    APPEND_ONLY_FUNCTION,
    install_statements,
    remove_statements,
)

revision = "0009_appointment_no_show"
down_revision = "0008_notification_center"
branch_labels = None
depends_on = None

APPEND_ONLY_TABLES = ("audit_logs", "appointment_status_history")
RULE = {
    "event_type": "appointment.no_show",
    "name": "Appointment marked no-show automatically",
    "recipient_roles": ["RECEPTIONIST", "ADMIN"],
    "channels": ["IN_APP"],
    "template_key": "appointment_no_show",
    "severity": "INFO",
    "quiet_hours_exempt": True,
}
TEMPLATE = (
    "appointment_no_show",
    "Appointment marked no-show",
    "{patient_name} did not arrive for the {slot_time} appointment with {doctor_name}; "
    "marked no-show after {grace_minutes} minutes.",
)


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _columns(bind, table):
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


def _create_history(bind):
    if "appointment_status_history" in _tables(bind):
        return
    op.create_table(
        "appointment_status_history",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "appointment_id",
            sa.Uuid(),
            sa.ForeignKey("appointments.id", name="fk_appointment_status_history_appointment_id"),
            nullable=False,
        ),
        sa.Column("from_status", sa.String(length=32), nullable=True),
        sa.Column("to_status", sa.String(length=32), nullable=False),
        sa.Column(
            "actor_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", name="fk_appointment_status_history_actor_user_id"),
            nullable=True,
        ),
        sa.Column("actor_type", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "actor_type IN ('system', 'user')",
            name="ck_appointment_status_history_actor_type",
        ),
        sa.CheckConstraint(
            "actor_type <> 'user' OR actor_user_id IS NOT NULL",
            name="ck_appointment_status_history_user_actor",
        ),
    )
    op.create_index(
        "ix_appointment_status_history_appointment",
        "appointment_status_history",
        ["appointment_id", "created_at"],
    )


def _add_override_columns(bind):
    columns = _columns(bind, "appointments")
    if "no_show_overridden_at" not in columns:
        with op.batch_alter_table("appointments") as batch:
            batch.add_column(
                sa.Column("no_show_overridden_at", sa.DateTime(timezone=True), nullable=True)
            )
    if "no_show_overridden_by_id" not in columns:
        with op.batch_alter_table("appointments") as batch:
            batch.add_column(sa.Column("no_show_overridden_by_id", sa.Uuid(), nullable=True))
            batch.create_foreign_key(
                "fk_appointments_no_show_overridden_by_id",
                "users",
                ["no_show_overridden_by_id"],
                ["id"],
            )


def _install_triggers(bind):
    for table in APPEND_ONLY_TABLES:
        for statement in install_statements(bind.dialect.name, table):
            op.execute(statement)


def _seed_notification(bind):
    if not {"notification_rules", "notification_templates"} <= _tables(bind):
        return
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
        sa.column("quiet_hours_exempt", sa.Boolean),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    exists = bind.execute(
        sa.select(rules.c.id).where(rules.c.event_type == RULE["event_type"])
    ).first()
    if exists is None:
        bind.execute(
            rules.insert().values(
                id=uuid.uuid4(),
                description=None,
                enabled=True,
                created_at=now,
                updated_at=now,
                **RULE,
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
        sa.column("version", sa.Integer),
        sa.column("is_active", sa.Boolean),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    key, name, body = TEMPLATE
    for channel in ("WHATSAPP", "EMAIL", "SMS", "IN_APP"):
        found = bind.execute(
            sa.select(templates.c.id).where(
                sa.and_(templates.c.key == key, templates.c.channel == channel)
            )
        ).first()
        if found is None:
            bind.execute(
                templates.insert().values(
                    id=uuid.uuid4(),
                    key=key,
                    channel=channel,
                    name=name,
                    subject=name,
                    body=body,
                    version=1,
                    is_active=True,
                    created_at=now,
                    updated_at=now,
                )
            )


def upgrade():
    bind = op.get_bind()
    _create_history(bind)
    _add_override_columns(bind)
    _install_triggers(bind)
    _seed_notification(bind)


def downgrade():
    bind = op.get_bind()
    for table in APPEND_ONLY_TABLES:
        if table in _tables(bind):
            for statement in remove_statements(bind.dialect.name, table):
                op.execute(statement)
    if bind.dialect.name == "postgresql":
        op.execute(f"DROP FUNCTION IF EXISTS {APPEND_ONLY_FUNCTION}()")
    if "appointment_status_history" in _tables(bind):
        op.drop_index(
            "ix_appointment_status_history_appointment",
            table_name="appointment_status_history",
        )
        op.drop_table("appointment_status_history")
    columns = _columns(bind, "appointments")
    with op.batch_alter_table("appointments") as batch:
        if "no_show_overridden_by_id" in columns:
            batch.drop_constraint("fk_appointments_no_show_overridden_by_id", type_="foreignkey")
            batch.drop_column("no_show_overridden_by_id")
        if "no_show_overridden_at" in columns:
            batch.drop_column("no_show_overridden_at")
    # The notification rule and template rows are left in place (data, not schema).
