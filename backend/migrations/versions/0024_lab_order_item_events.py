"""Append-only lab order-item stage events and nullable expected ready time.

Revision ID: 0024_lab_order_item_events
Revises: 0023_widen_escalation_outcome
Create Date: 2026-12-22
"""

import sqlalchemy as sa
from alembic import op

from app.common.append_only import install_statements

revision = "0024_lab_order_item_events"
down_revision = "0023_widen_escalation_outcome"
branch_labels = None
depends_on = None

TABLE = "lab_order_item_events"
COLUMN_TABLE = "lab_order_items"
COLUMN = "expected_ready_at"


def _columns(bind, table):
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


def upgrade():
    bind = op.get_bind()
    from app.lab.event_models import LabOrderItemEvent

    if TABLE not in set(sa.inspect(bind).get_table_names()):
        LabOrderItemEvent.__table__.create(bind, checkfirst=True)
    for statement in install_statements(bind.dialect.name, TABLE):
        bind.execute(sa.text(statement))
    if COLUMN not in _columns(bind, COLUMN_TABLE):
        if bind.dialect.name == "postgresql":
            op.add_column(
                COLUMN_TABLE,
                sa.Column(COLUMN, sa.DateTime(timezone=True), nullable=True),
            )
        else:
            with op.batch_alter_table(COLUMN_TABLE) as batch:
                batch.add_column(sa.Column(COLUMN, sa.DateTime(timezone=True), nullable=True))


def downgrade():
    bind = op.get_bind()
    from app.lab.event_models import LabOrderItemEvent

    if COLUMN in _columns(bind, COLUMN_TABLE):
        if bind.dialect.name == "postgresql":
            op.drop_column(COLUMN_TABLE, COLUMN)
        else:
            with op.batch_alter_table(COLUMN_TABLE) as batch:
                batch.drop_column(COLUMN)
    if TABLE in set(sa.inspect(bind).get_table_names()):
        LabOrderItemEvent.__table__.drop(bind, checkfirst=True)
