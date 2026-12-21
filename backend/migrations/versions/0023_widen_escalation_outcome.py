"""Widen critical-alert escalation outcome for amendment closure codes.

Revision ID: 0023_widen_escalation_outcome
Revises: 0022_covering_doctor_escalation
Create Date: 2026-12-21
"""

import sqlalchemy as sa
from alembic import op

from app.common.append_only import install_statements

revision = "0023_widen_escalation_outcome"
down_revision = "0022_covering_doctor_escalation"
branch_labels = None
depends_on = None

TABLE = "lab_critical_alert_escalations"
OLD_LENGTH = 32
NEW_LENGTH = 64


def _outcome_length(bind):
    columns = sa.inspect(bind).get_columns(TABLE)
    column = next(item for item in columns if item["name"] == "outcome")
    return getattr(column["type"], "length", None)


def _too_long_count(bind):
    length_fn = "char_length" if bind.dialect.name == "postgresql" else "length"
    return bind.execute(
        sa.text(f"SELECT COUNT(*) FROM {TABLE} WHERE {length_fn}(outcome) > :limit"),
        {"limit": OLD_LENGTH},
    ).scalar()


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # Increasing VARCHAR length is a metadata-only change in PostgreSQL;
        # it does not rewrite the table. Confirm the lock in migration tests.
        op.alter_column(
            TABLE,
            "outcome",
            existing_type=sa.String(length=OLD_LENGTH),
            type_=sa.String(length=NEW_LENGTH),
            existing_nullable=False,
        )
    else:
        with op.batch_alter_table(TABLE) as batch:
            batch.alter_column(
                "outcome",
                existing_type=sa.String(length=OLD_LENGTH),
                type_=sa.String(length=NEW_LENGTH),
                existing_nullable=False,
            )
        for statement in install_statements("sqlite", TABLE):
            bind.execute(sa.text(statement))


def downgrade():
    bind = op.get_bind()
    if _outcome_length(bind) == OLD_LENGTH:
        return
    oversized = _too_long_count(bind)
    if oversized:
        raise RuntimeError(
            "Cannot downgrade 0023_widen_escalation_outcome: "
            f"{oversized} escalation outcome row(s) are longer than {OLD_LENGTH} "
            "characters; preserving data instead of truncating."
        )
    if bind.dialect.name == "postgresql":
        op.alter_column(
            TABLE,
            "outcome",
            existing_type=sa.String(length=NEW_LENGTH),
            type_=sa.String(length=OLD_LENGTH),
            existing_nullable=False,
        )
    else:
        with op.batch_alter_table(TABLE) as batch:
            batch.alter_column(
                "outcome",
                existing_type=sa.String(length=NEW_LENGTH),
                type_=sa.String(length=OLD_LENGTH),
                existing_nullable=False,
            )
        for statement in install_statements("sqlite", TABLE):
            bind.execute(sa.text(statement))
