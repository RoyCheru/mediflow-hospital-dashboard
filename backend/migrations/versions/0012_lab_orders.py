"""Lab phase 2: orders, items, specimens, lab order invoices, credit patients.

LAB-6 to LAB-9:
* lab_orders, lab_order_items (pinned to approved catalog versions),
  lab_specimens (accession IDs unique, assigned at collection).
* invoices.lab_order_id (a lab order's own invoice) with at most one active
  invoice per lab order.
* patient_profiles.is_credit_patient (exempt from paying before collection).

New tables come from the model definitions (as 0001, 0010 and 0011 do).
Idempotent and reversible; no existing row changes. The downgrade drops the
order tables and their rows and the two columns.

Revision ID: 0012_lab_orders
Revises: 0011_lab_catalog
Create Date: 2026-12-02
"""

import sqlalchemy as sa
from alembic import op

revision = "0012_lab_orders"
down_revision = "0011_lab_catalog"
branch_labels = None
depends_on = None


def _columns(bind, table):
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


def _indexes(bind, table):
    return {index["name"] for index in sa.inspect(bind).get_indexes(table)}


def _tables():
    from app.lab.order_models import LabOrder, LabOrderItem, Specimen

    return [LabOrder.__table__, Specimen.__table__, LabOrderItem.__table__]


def upgrade():
    bind = op.get_bind()
    for table in _tables():
        table.create(bind, checkfirst=True)
    if "lab_order_id" not in _columns(bind, "invoices"):
        with op.batch_alter_table("invoices") as batch:
            batch.add_column(sa.Column("lab_order_id", sa.Uuid(), nullable=True))
            batch.create_foreign_key(
                "fk_invoices_lab_order_id",
                "lab_orders",
                ["lab_order_id"],
                ["id"],
                ondelete="RESTRICT",
            )
    if "uq_invoices_active_lab_order" not in _indexes(bind, "invoices"):
        op.create_index(
            "uq_invoices_active_lab_order",
            "invoices",
            ["lab_order_id"],
            unique=True,
            sqlite_where=sa.text("status <> 'VOIDED' AND lab_order_id IS NOT NULL"),
            postgresql_where=sa.text("status <> 'VOIDED' AND lab_order_id IS NOT NULL"),
        )
    if "is_credit_patient" not in _columns(bind, "patient_profiles"):
        with op.batch_alter_table("patient_profiles") as batch:
            batch.add_column(
                sa.Column(
                    "is_credit_patient", sa.Boolean(), nullable=False, server_default=sa.false()
                )
            )


def downgrade():
    bind = op.get_bind()
    if "is_credit_patient" in _columns(bind, "patient_profiles"):
        with op.batch_alter_table("patient_profiles") as batch:
            batch.drop_column("is_credit_patient")
    if "uq_invoices_active_lab_order" in _indexes(bind, "invoices"):
        op.drop_index("uq_invoices_active_lab_order", table_name="invoices")
    if "lab_order_id" in _columns(bind, "invoices"):
        with op.batch_alter_table("invoices") as batch:
            batch.drop_constraint("fk_invoices_lab_order_id", type_="foreignkey")
            batch.drop_column("lab_order_id")
    for table in reversed(_tables()):
        table.drop(bind, checkfirst=True)
