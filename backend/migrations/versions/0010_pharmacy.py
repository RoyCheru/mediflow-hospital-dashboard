"""Pharmacy inventory, drug prices, dispensing audit and storage settings.

PHM-1..8, ADM-6, ADM-7:
* drugs, drug_prices (one current row per drug; append-only except closing
  effective_to once), stock_batches (quantity_on_hand >= 0), stock_movements,
  dispensing_records and pharmacy_dispensing_audit_log (append-only),
  pharmacy_alerts, storage_configs (encrypted secrets).
* prescription_items gain a catalog reference (drug_id) and snapshot columns;
  invoice_lines gain drug_id and prescription_item_id for drug lines.
* service_prices gain reason and changed_by_id, and at most one current row
  per service (refuses to run if the data already breaks that).

New tables are created from the model definitions (as 0001 does), with their
triggers. Idempotent and reversible; no existing row is changed. Downgrade
drops the new tables, so their rows (stock, dispensing history) are lost.

Revision ID: 0010_pharmacy
Revises: 0009_appointment_no_show
Create Date: 2026-12-01
"""

import sqlalchemy as sa
from alembic import op

from app.common.append_only import install_statements, remove_statements

revision = "0010_pharmacy"
down_revision = "0009_appointment_no_show"
branch_labels = None
depends_on = None

APPEND_ONLY = ("stock_movements", "dispensing_records", "pharmacy_dispensing_audit_log")


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _columns(bind, table):
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


def _indexes(bind, table):
    return {index["name"] for index in sa.inspect(bind).get_indexes(table)}


def _new_tables():
    from app.integrations.models import StorageConfig
    from app.pharmacy.models import (
        DispensingRecord,
        Drug,
        DrugPrice,
        PharmacyAlert,
        PharmacyDispensingAuditLog,
        StockBatch,
        StockMovement,
    )

    return [
        Drug.__table__,
        DrugPrice.__table__,
        StockBatch.__table__,
        StockMovement.__table__,
        DispensingRecord.__table__,
        PharmacyDispensingAuditLog.__table__,
        PharmacyAlert.__table__,
        StorageConfig.__table__,
    ]


def upgrade():
    bind = op.get_bind()
    duplicates = bind.execute(
        sa.text(
            "SELECT service_id, count(*) FROM service_prices WHERE effective_to IS NULL "
            "GROUP BY service_id HAVING count(*) > 1"
        )
    ).all()
    if duplicates:
        raise RuntimeError(
            "Cannot enforce one current price per service; these services have several: "
            + ", ".join(str(row[0]) for row in duplicates)
            + ". Close the extra rows (set effective_to) and upgrade again. Nothing was changed."
        )

    for table in _new_tables():
        # checkfirst keeps it idempotent; after_create listeners add the triggers.
        table.create(bind, checkfirst=True)

    columns = _columns(bind, "prescription_items")
    with op.batch_alter_table("prescription_items") as batch:
        if "drug_id" not in columns:
            batch.add_column(sa.Column("drug_id", sa.Uuid(), nullable=True))
            batch.create_foreign_key(
                "fk_prescription_items_drug_id",
                "drugs",
                ["drug_id"],
                ["id"],
                ondelete="RESTRICT",
            )
        if "drug_strength" not in columns:
            batch.add_column(sa.Column("drug_strength", sa.String(length=60), nullable=True))
        if "drug_form" not in columns:
            batch.add_column(sa.Column("drug_form", sa.String(length=60), nullable=True))
        if "unit_price_minor" not in columns:
            batch.add_column(sa.Column("unit_price_minor", sa.BigInteger(), nullable=True))
    if "ix_prescription_items_drug_id" not in _indexes(bind, "prescription_items"):
        op.create_index("ix_prescription_items_drug_id", "prescription_items", ["drug_id"])

    columns = _columns(bind, "invoice_lines") if "invoice_lines" in _tables(bind) else None
    if columns is not None:
        with op.batch_alter_table("invoice_lines") as batch:
            if "drug_id" not in columns:
                batch.add_column(sa.Column("drug_id", sa.Uuid(), nullable=True))
                batch.create_foreign_key(
                    "fk_invoice_lines_drug_id", "drugs", ["drug_id"], ["id"], ondelete="RESTRICT"
                )
            if "prescription_item_id" not in columns:
                batch.add_column(sa.Column("prescription_item_id", sa.Uuid(), nullable=True))
                batch.create_foreign_key(
                    "fk_invoice_lines_prescription_item_id",
                    "prescription_items",
                    ["prescription_item_id"],
                    ["id"],
                    ondelete="RESTRICT",
                )

    columns = _columns(bind, "service_prices")
    with op.batch_alter_table("service_prices") as batch:
        if "reason" not in columns:
            batch.add_column(sa.Column("reason", sa.Text(), nullable=True))
        if "changed_by_id" not in columns:
            batch.add_column(sa.Column("changed_by_id", sa.Uuid(), nullable=True))
            batch.create_foreign_key(
                "fk_service_prices_changed_by_id", "users", ["changed_by_id"], ["id"]
            )
    if "uq_service_prices_current" not in _indexes(bind, "service_prices"):
        op.create_index(
            "uq_service_prices_current",
            "service_prices",
            ["service_id"],
            unique=True,
            postgresql_where=sa.text("effective_to IS NULL"),
            sqlite_where=sa.text("effective_to IS NULL"),
        )

    # Tables that already existed (re-run) still get their triggers.
    from app.pharmacy.models import drug_price_guard_statements

    for table in APPEND_ONLY:
        for statement in install_statements(bind.dialect.name, table):
            op.execute(statement)
    for statement in drug_price_guard_statements(bind.dialect.name):
        op.execute(statement)


def downgrade():
    bind = op.get_bind()
    from app.pharmacy.models import DRUG_PRICE_FUNCTION

    tables = _tables(bind)
    if "uq_service_prices_current" in _indexes(bind, "service_prices"):
        op.drop_index("uq_service_prices_current", table_name="service_prices")
    columns = _columns(bind, "service_prices")
    with op.batch_alter_table("service_prices") as batch:
        if "changed_by_id" in columns:
            batch.drop_constraint("fk_service_prices_changed_by_id", type_="foreignkey")
            batch.drop_column("changed_by_id")
        if "reason" in columns:
            batch.drop_column("reason")

    if "invoice_lines" in tables:
        columns = _columns(bind, "invoice_lines")
        with op.batch_alter_table("invoice_lines") as batch:
            if "prescription_item_id" in columns:
                batch.drop_constraint("fk_invoice_lines_prescription_item_id", type_="foreignkey")
                batch.drop_column("prescription_item_id")
            if "drug_id" in columns:
                batch.drop_constraint("fk_invoice_lines_drug_id", type_="foreignkey")
                batch.drop_column("drug_id")

    if "ix_prescription_items_drug_id" in _indexes(bind, "prescription_items"):
        op.drop_index("ix_prescription_items_drug_id", table_name="prescription_items")
    columns = _columns(bind, "prescription_items")
    with op.batch_alter_table("prescription_items") as batch:
        if "drug_id" in columns:
            batch.drop_constraint("fk_prescription_items_drug_id", type_="foreignkey")
            batch.drop_column("drug_id")
        for column in ("drug_strength", "drug_form", "unit_price_minor"):
            if column in columns:
                batch.drop_column(column)

    for table in reversed(_new_tables()):
        if table.name in tables:
            for statement in remove_statements(bind.dialect.name, table.name):
                op.execute(statement)
            table.drop(bind, checkfirst=True)
    if bind.dialect.name == "postgresql":
        # The shared append-only function stays: audit_logs (0009) still uses it.
        op.execute(f"DROP FUNCTION IF EXISTS {DRUG_PRICE_FUNCTION}()")
