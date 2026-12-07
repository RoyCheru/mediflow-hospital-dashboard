"""Lab: pregnancy status on lab orders and order items (UAT round 2).

``lab_orders.pregnancy_status`` and ``lab_order_items.pregnancy_status``: yes,
no, unknown (set by the ordering doctor for female patients aged 12 to 55) or
not_applicable. It selects pregnancy-specific ranges and the ``pregnant``
formula variable. NULL on existing rows: such an item is treated as "unknown"
for a female patient in the age band, and as not applicable otherwise.

Idempotent (on a fresh database the columns already come from the models) and
reversible; no existing row changes.

Revision ID: 0016_lab_pregnancy_status
Revises: 0015_lab_panel_price
Create Date: 2026-12-07
"""

import sqlalchemy as sa
from alembic import op

revision = "0016_lab_pregnancy_status"
down_revision = "0015_lab_panel_price"
branch_labels = None
depends_on = None

CHECK = "pregnancy_status IS NULL OR pregnancy_status IN ('yes', 'no', 'unknown', 'not_applicable')"
TABLES = (("lab_orders", "ck_lab_orders_pregnancy"), ("lab_order_items", "ck_lab_items_pregnancy"))


def _columns(bind, table):
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


def upgrade():
    bind = op.get_bind()
    for table, check in TABLES:
        if "pregnancy_status" not in _columns(bind, table):
            with op.batch_alter_table(table) as batch:
                batch.add_column(sa.Column("pregnancy_status", sa.String(16), nullable=True))
                batch.create_check_constraint(check, CHECK)


def downgrade():
    bind = op.get_bind()
    for table, check in TABLES:
        if "pregnancy_status" in _columns(bind, table):
            names = {c["name"] for c in sa.inspect(bind).get_check_constraints(table)}
            with op.batch_alter_table(table) as batch:
                if check in names:
                    batch.drop_constraint(check, type_="check")
                batch.drop_column("pregnancy_status")
