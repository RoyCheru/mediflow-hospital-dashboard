"""Covering doctor delegation and critical-alert escalation chain.

Revision ID: 0022_covering_doctor_escalation
Revises: 0021_lab_catalog_bulk
Create Date: 2026-12-18
"""

import sqlalchemy as sa
from alembic import op

from app.common.append_only import install_statements

revision = "0022_covering_doctor_escalation"
down_revision = "0021_lab_catalog_bulk"
branch_labels = None
depends_on = None


def _columns(bind, table):
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def upgrade():
    bind = op.get_bind()

    if "head_user_id" not in _columns(bind, "departments"):
        with op.batch_alter_table("departments") as batch:
            batch.add_column(sa.Column("head_user_id", sa.Uuid(), nullable=True))
            batch.create_foreign_key(
                "fk_departments_head_user_id",
                "users",
                ["head_user_id"],
                ["id"],
                ondelete="SET NULL",
            )

    from app.lab.delegation_models import DoctorDelegation, LabCriticalAlertEscalation

    existing = _tables(bind)
    if "doctor_delegations" not in existing:
        DoctorDelegation.__table__.create(bind)
    if "lab_critical_alert_escalations" not in existing:
        LabCriticalAlertEscalation.__table__.create(bind)
    for statement in install_statements(bind.dialect.name, "lab_critical_alert_escalations"):
        bind.execute(sa.text(statement))

    alert_columns = _columns(bind, "lab_critical_alerts")
    with op.batch_alter_table("lab_critical_alerts") as batch:
        if "acknowledged_on_behalf_of" not in alert_columns:
            batch.add_column(sa.Column("acknowledged_on_behalf_of", sa.Uuid(), nullable=True))
            batch.create_foreign_key(
                "fk_lab_critical_alerts_ack_on_behalf_of",
                "users",
                ["acknowledged_on_behalf_of"],
                ["id"],
                ondelete="RESTRICT",
            )
        if "action_taken" not in alert_columns:
            batch.add_column(sa.Column("action_taken", sa.Text(), nullable=True))
        if "current_level" not in alert_columns:
            batch.add_column(
                sa.Column("current_level", sa.Integer(), nullable=False, server_default="1")
            )
        if "current_recipient_id" not in alert_columns:
            batch.add_column(sa.Column("current_recipient_id", sa.Uuid(), nullable=True))
            batch.create_foreign_key(
                "fk_lab_critical_alerts_current_recipient",
                "users",
                ["current_recipient_id"],
                ["id"],
                ondelete="RESTRICT",
            )
        if "delivery_state" not in alert_columns:
            batch.add_column(
                sa.Column(
                    "delivery_state", sa.String(16), nullable=False, server_default="delivered"
                )
            )
        if "last_notified_at" not in alert_columns:
            batch.add_column(
                sa.Column("last_notified_at", sa.DateTime(timezone=True), nullable=True)
            )
        if "previous_alert_id" not in alert_columns:
            batch.add_column(sa.Column("previous_alert_id", sa.Uuid(), nullable=True))
            batch.create_foreign_key(
                "fk_lab_critical_alerts_previous_alert",
                "lab_critical_alerts",
                ["previous_alert_id"],
                ["id"],
                ondelete="RESTRICT",
            )

    order_columns = _columns(bind, "lab_orders")
    with op.batch_alter_table("lab_orders") as batch:
        if "reviewed_at" not in order_columns:
            batch.add_column(sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
        if "reviewed_by_id" not in order_columns:
            batch.add_column(sa.Column("reviewed_by_id", sa.Uuid(), nullable=True))
            batch.create_foreign_key(
                "fk_lab_orders_reviewed_by",
                "users",
                ["reviewed_by_id"],
                ["id"],
                ondelete="RESTRICT",
            )
        if "reviewed_on_behalf_of_id" not in order_columns:
            batch.add_column(sa.Column("reviewed_on_behalf_of_id", sa.Uuid(), nullable=True))
            batch.create_foreign_key(
                "fk_lab_orders_reviewed_on_behalf_of",
                "users",
                ["reviewed_on_behalf_of_id"],
                ["id"],
                ondelete="RESTRICT",
            )
        if "review_note" not in order_columns:
            batch.add_column(sa.Column("review_note", sa.Text(), nullable=True))


def downgrade():
    bind = op.get_bind()
    order_columns = _columns(bind, "lab_orders")
    order_fks = {
        fk["name"] for fk in sa.inspect(bind).get_foreign_keys("lab_orders") if fk.get("name")
    }
    with op.batch_alter_table("lab_orders") as batch:
        if "review_note" in order_columns:
            batch.drop_column("review_note")
        if "reviewed_on_behalf_of_id" in order_columns:
            if "fk_lab_orders_reviewed_on_behalf_of" in order_fks:
                batch.drop_constraint("fk_lab_orders_reviewed_on_behalf_of", type_="foreignkey")
            batch.drop_column("reviewed_on_behalf_of_id")
        if "reviewed_by_id" in order_columns:
            if "fk_lab_orders_reviewed_by" in order_fks:
                batch.drop_constraint("fk_lab_orders_reviewed_by", type_="foreignkey")
            batch.drop_column("reviewed_by_id")
        if "reviewed_at" in order_columns:
            batch.drop_column("reviewed_at")

    alert_columns = _columns(bind, "lab_critical_alerts")
    foreign_keys = {
        fk["name"]
        for fk in sa.inspect(bind).get_foreign_keys("lab_critical_alerts")
        if fk.get("name")
    }
    with op.batch_alter_table("lab_critical_alerts") as batch:
        if "previous_alert_id" in alert_columns:
            if "fk_lab_critical_alerts_previous_alert" in foreign_keys:
                batch.drop_constraint("fk_lab_critical_alerts_previous_alert", type_="foreignkey")
            batch.drop_column("previous_alert_id")
        if "last_notified_at" in alert_columns:
            batch.drop_column("last_notified_at")
        if "delivery_state" in alert_columns:
            batch.drop_column("delivery_state")
        if "current_recipient_id" in alert_columns:
            if "fk_lab_critical_alerts_current_recipient" in foreign_keys:
                batch.drop_constraint(
                    "fk_lab_critical_alerts_current_recipient", type_="foreignkey"
                )
            batch.drop_column("current_recipient_id")
        if "current_level" in alert_columns:
            batch.drop_column("current_level")
        if "action_taken" in alert_columns:
            batch.drop_column("action_taken")
        if "acknowledged_on_behalf_of" in alert_columns:
            if "fk_lab_critical_alerts_ack_on_behalf_of" in foreign_keys:
                batch.drop_constraint("fk_lab_critical_alerts_ack_on_behalf_of", type_="foreignkey")
            batch.drop_column("acknowledged_on_behalf_of")

    from app.common.append_only import remove_statements

    for statement in remove_statements(bind.dialect.name, "lab_critical_alert_escalations"):
        bind.execute(sa.text(statement))
    existing = _tables(bind)
    for table in ("lab_critical_alert_escalations", "doctor_delegations"):
        if table in existing:
            op.drop_table(table)

    columns = _columns(bind, "departments")
    foreign_keys = {
        fk["name"] for fk in sa.inspect(bind).get_foreign_keys("departments") if fk.get("name")
    }
    with op.batch_alter_table("departments") as batch:
        if "head_user_id" in columns:
            if "fk_departments_head_user_id" in foreign_keys:
                batch.drop_constraint("fk_departments_head_user_id", type_="foreignkey")
            batch.drop_column("head_user_id")
