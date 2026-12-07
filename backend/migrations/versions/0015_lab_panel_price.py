"""Lab: a panel has its own price (UAT round 2, POT-1).

A test or panel is orderable only when it is approved, active and linked to a
priced service. Tests already have ``lab_tests.service_id``; this adds
``lab_panels.service_id``, so a panel is billed as one line at its own price.

Idempotent (on a fresh database the column already comes from the model) and
reversible; no existing row changes.

Revision ID: 0015_lab_panel_price
Revises: 0014_lab_managed_units
Create Date: 2026-12-07
"""

import sqlalchemy as sa
from alembic import op

revision = "0015_lab_panel_price"
down_revision = "0014_lab_managed_units"
branch_labels = None
depends_on = None

FK = "fk_lab_panels_service_id"


def _columns(bind, table):
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


def upgrade():
    bind = op.get_bind()
    if "service_id" not in _columns(bind, "lab_panels"):
        with op.batch_alter_table("lab_panels") as batch:
            batch.add_column(sa.Column("service_id", sa.Uuid(), nullable=True))
            batch.create_foreign_key(FK, "services", ["service_id"], ["id"], ondelete="RESTRICT")


def downgrade():
    bind = op.get_bind()
    if "service_id" in _columns(bind, "lab_panels"):
        fks = {fk["name"] for fk in sa.inspect(bind).get_foreign_keys("lab_panels")}
        with op.batch_alter_table("lab_panels") as batch:
            if FK in fks:
                batch.drop_constraint(FK, type_="foreignkey")
            batch.drop_column("service_id")
