"""Lab phase 3: results, attachments, critical-value records, verification fields.

LAB-10 to LAB-14:
* lab_results (one per order item and parameter, with its release snapshot),
  lab_result_attachments, lab_critical_communications, lab_critical_alerts.
* lab_order_items: entry, submission, return, verification and release fields.
* lab_tests.differential and lab_parameters.alternate_units (catalog content,
  versioned through approval like every other catalog field).

New tables come from the model definitions (as 0010 to 0012 do). Idempotent
and reversible; no existing row changes. The downgrade drops the new tables
and their rows and the new columns.

Revision ID: 0013_lab_results
Revises: 0012_lab_orders
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision = "0013_lab_results"
down_revision = "0012_lab_orders"
branch_labels = None
depends_on = None

USER_FKS = ("submitted_by_id", "returned_by_id", "verified_by_id")
ITEM_COLUMNS = (
    ("technician_comment", sa.Text, {}),
    ("interpretation_system", sa.Text, {}),
    ("interpretation_text", sa.Text, {}),
    ("results_entered_at", lambda: sa.DateTime(timezone=True), {}),
    ("submitted_by_id", sa.Uuid, {}),
    ("return_count", sa.Integer, {"nullable": False, "server_default": "0"}),
    ("return_reason", sa.Text, {}),
    ("returned_at", lambda: sa.DateTime(timezone=True), {}),
    ("returned_by_id", sa.Uuid, {}),
    ("verified_at", lambda: sa.DateTime(timezone=True), {}),
    ("verified_by_id", sa.Uuid, {}),
    ("self_verified", sa.Boolean, {"nullable": False, "server_default": sa.false()}),
    ("released_at", lambda: sa.DateTime(timezone=True), {}),
)


def _columns(bind, table):
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


def _tables():
    from app.lab.result_models import (
        LabCriticalAlert,
        LabCriticalCommunication,
        LabResult,
        LabResultAttachment,
    )

    return [
        LabResult.__table__,
        LabResultAttachment.__table__,
        LabCriticalCommunication.__table__,
        LabCriticalAlert.__table__,
    ]


def upgrade():
    bind = op.get_bind()
    existing = _columns(bind, "lab_order_items")
    missing = [entry for entry in ITEM_COLUMNS if entry[0] not in existing]
    if missing:
        with op.batch_alter_table("lab_order_items") as batch:
            for name, type_, options in missing:
                batch.add_column(sa.Column(name, type_(), **{"nullable": True, **options}))
                if name in USER_FKS:
                    batch.create_foreign_key(
                        f"fk_lab_order_items_{name}", "users", [name], ["id"], ondelete="RESTRICT"
                    )
    if "differential" not in _columns(bind, "lab_tests"):
        with op.batch_alter_table("lab_tests") as batch:
            batch.add_column(sa.Column("differential", sa.JSON(), nullable=True))
    if "alternate_units" not in _columns(bind, "lab_parameters"):
        with op.batch_alter_table("lab_parameters") as batch:
            batch.add_column(
                sa.Column("alternate_units", sa.JSON(), nullable=False, server_default="[]")
            )
    for table in _tables():
        table.create(bind, checkfirst=True)


def downgrade():
    bind = op.get_bind()
    for table in reversed(_tables()):
        table.drop(bind, checkfirst=True)
    if "alternate_units" in _columns(bind, "lab_parameters"):
        with op.batch_alter_table("lab_parameters") as batch:
            batch.drop_column("alternate_units")
    if "differential" in _columns(bind, "lab_tests"):
        with op.batch_alter_table("lab_tests") as batch:
            batch.drop_column("differential")
    existing = _columns(bind, "lab_order_items")
    present = [entry[0] for entry in ITEM_COLUMNS if entry[0] in existing]
    if present:
        fks = {fk["name"] for fk in sa.inspect(bind).get_foreign_keys("lab_order_items")}
        with op.batch_alter_table("lab_order_items") as batch:
            for name in present:
                if f"fk_lab_order_items_{name}" in fks:
                    batch.drop_constraint(f"fk_lab_order_items_{name}", type_="foreignkey")
                batch.drop_column(name)
