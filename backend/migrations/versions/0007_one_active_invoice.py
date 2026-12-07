"""One active invoice per visit, and reissue links (BIL-18).

Adds ``invoices.replaces_invoice_id`` (the voided invoice an admin reissue
replaces, unique: a voided invoice is replaced at most once) and two partial
unique indexes: at most one non-voided invoice per visit and per appointment.

Existing rows are never rewritten. If any visit or appointment already has more
than one active invoice the upgrade stops, names the rows and points to the
read-only report (`flask invoice-violations`).

Revision ID: 0007_one_active_invoice
Revises: 0006_invoice_number_checks
"""

import sqlalchemy as sa
from alembic import op

revision = "0007_one_active_invoice"
down_revision = "0006_invoice_number_checks"
branch_labels = None
depends_on = None

INDEXES = {
    "uq_invoices_active_visit": ("visit_id", "status <> 'VOIDED' AND visit_id IS NOT NULL"),
    "uq_invoices_active_appointment": (
        "appointment_id",
        "status <> 'VOIDED' AND appointment_id IS NOT NULL",
    ),
}


def _duplicates(bind):
    found = []
    for column in ("visit_id", "appointment_id"):
        rows = bind.execute(
            sa.text(
                f"SELECT {column}, count(*) FROM invoices "
                f"WHERE status <> 'VOIDED' AND {column} IS NOT NULL "
                f"GROUP BY {column} HAVING count(*) > 1"
            )
        ).all()
        found += [f"{column}={row[0]} ({row[1]} active invoices)" for row in rows]
    return found


def _state(bind):
    inspector = sa.inspect(bind)
    return (
        {item["name"] for item in inspector.get_columns("invoices")},
        {item["name"] for item in inspector.get_indexes("invoices")},
        {item["name"] for item in inspector.get_unique_constraints("invoices")},
        {item["name"] for item in inspector.get_foreign_keys("invoices")},
    )


def upgrade():
    bind = op.get_bind()
    duplicates = _duplicates(bind)
    if duplicates:
        raise RuntimeError(
            "Cannot enforce one active invoice per visit: "
            + "; ".join(duplicates)
            + ". Run `flask invoice-violations` (or GET /admin/reports/invoice-violations), "
            "resolve the rows through void approval, then upgrade again. Nothing was changed."
        )
    # Idempotent: 0001 builds a fresh database from the current models, which
    # already carry these objects.
    columns, indexes, uniques, fks = _state(bind)
    if "replaces_invoice_id" not in columns:
        with op.batch_alter_table("invoices") as batch:
            batch.add_column(sa.Column("replaces_invoice_id", sa.Uuid(), nullable=True))
    columns, indexes, uniques, fks = _state(bind)
    with op.batch_alter_table("invoices") as batch:
        if "fk_invoices_replaces_invoice_id" not in fks:
            batch.create_foreign_key(
                "fk_invoices_replaces_invoice_id", "invoices", ["replaces_invoice_id"], ["id"]
            )
        if "uq_invoices_replaces_invoice_id" not in uniques | indexes:
            batch.create_unique_constraint(
                "uq_invoices_replaces_invoice_id", ["replaces_invoice_id"]
            )
    for name, (column, where) in INDEXES.items():
        if name not in indexes:
            op.create_index(
                name,
                "invoices",
                [column],
                unique=True,
                sqlite_where=sa.text(where),
                postgresql_where=sa.text(where),
            )


def downgrade():
    columns, indexes, uniques, fks = _state(op.get_bind())
    for name in INDEXES:
        if name in indexes:
            op.drop_index(name, table_name="invoices")
    if "replaces_invoice_id" in columns:
        with op.batch_alter_table("invoices") as batch:
            if "uq_invoices_replaces_invoice_id" in uniques:
                batch.drop_constraint("uq_invoices_replaces_invoice_id", type_="unique")
            if "fk_invoices_replaces_invoice_id" in fks:
                batch.drop_constraint("fk_invoices_replaces_invoice_id", type_="foreignkey")
            batch.drop_column("replaces_invoice_id")
