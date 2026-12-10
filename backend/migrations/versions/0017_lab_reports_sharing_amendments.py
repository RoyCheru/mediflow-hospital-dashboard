"""Lab phase 4: official reports, sharing and result amendments.

LAB-15 .. LAB-17:
* lab_reports (immutable PDF metadata and storage key) and lab_report_shares.
* lab_result_amendments and versioned lab_results.
* amendment links on critical communications and alerts.

New tables come from the model definitions. The result unique key changes from
(item, parameter) to (item, parameter, version), so an amendment keeps every
earlier released version. Existing rows become version 1.

Revision ID: 0017_lab_reports_sharing_amendments
Revises: 0016_lab_pregnancy_status
Create Date: 2026-12-10
"""

import sqlalchemy as sa
from alembic import op

revision = "0017_lab_reports_sharing_amendments"
down_revision = "0016_lab_pregnancy_status"
branch_labels = None
depends_on = None


def _tables(bind):
    return {name for name in sa.inspect(bind).get_table_names()}


def _columns(bind, table):
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


def _unique_constraints(bind, table):
    return {item["name"] for item in sa.inspect(bind).get_unique_constraints(table)}


def _indexes(bind, table):
    return {item["name"] for item in sa.inspect(bind).get_indexes(table)}


def _report_tables():
    from app.lab.report_models import LabReport, LabReportShare, LabResultAmendment

    return [LabResultAmendment.__table__, LabReport.__table__, LabReportShare.__table__]


def upgrade():
    bind = op.get_bind()
    existing = _tables(bind)

    # Tables are created from the models, exactly as phases 1 to 3 do.
    for table in _report_tables():
        if table.name not in existing:
            table.create(bind, checkfirst=True)

    # lab_results: versioned rows.
    columns = _columns(bind, "lab_results")
    with op.batch_alter_table("lab_results") as batch:
        if "version_number" not in columns:
            batch.add_column(
                sa.Column("version_number", sa.Integer(), nullable=False, server_default="1")
            )
        if "amendment_id" not in columns:
            batch.add_column(sa.Column("amendment_id", sa.Uuid(), nullable=True))
            batch.create_foreign_key(
                "fk_lab_results_amendment_id",
                "lab_result_amendments",
                ["amendment_id"],
                ["id"],
                ondelete="RESTRICT",
            )
    uniques = _unique_constraints(bind, "lab_results")
    with op.batch_alter_table("lab_results") as batch:
        if "uq_lab_results_item_parameter" in uniques:
            batch.drop_constraint("uq_lab_results_item_parameter", type_="unique")
        if "uq_lab_results_item_parameter_version" not in uniques:
            batch.create_unique_constraint(
                "uq_lab_results_item_parameter_version",
                ["item_id", "parameter_code", "version_number"],
            )

    # Critical records: an amendment can have its own communication and alert.
    for table, column, target in (
        (
            "lab_critical_communications",
            "amendment_id",
            "fk_lab_critical_communications_amendment_id",
        ),
        ("lab_critical_alerts", "amendment_id", "fk_lab_critical_alerts_amendment_id"),
    ):
        columns = _columns(bind, table)
        if column not in columns:
            with op.batch_alter_table(table) as batch:
                batch.add_column(sa.Column(column, sa.Uuid(), nullable=True))
                batch.create_foreign_key(
                    target,
                    "lab_result_amendments",
                    [column],
                    ["id"],
                    ondelete="RESTRICT",
                )
    uniques = _unique_constraints(bind, "lab_critical_alerts")
    with op.batch_alter_table("lab_critical_alerts") as batch:
        if "uq_lab_critical_alerts_item" in uniques:
            batch.drop_constraint("uq_lab_critical_alerts_item", type_="unique")
        if "uq_lab_critical_alerts_item_amendment" not in uniques:
            batch.create_unique_constraint(
                "uq_lab_critical_alerts_item_amendment", ["item_id", "amendment_id"]
            )


def downgrade():
    bind = op.get_bind()
    uniques = _unique_constraints(bind, "lab_critical_alerts")
    with op.batch_alter_table("lab_critical_alerts") as batch:
        if "uq_lab_critical_alerts_item_amendment" in uniques:
            batch.drop_constraint("uq_lab_critical_alerts_item_amendment", type_="unique")
        if "uq_lab_critical_alerts_item" not in uniques:
            # Downgrade only works when no amendment alert would collide.
            batch.create_unique_constraint("uq_lab_critical_alerts_item", ["item_id"])
    if "amendment_id" in _columns(bind, "lab_critical_alerts"):
        if "ix_lab_critical_alerts_amendment_id" in _indexes(bind, "lab_critical_alerts"):
            op.drop_index("ix_lab_critical_alerts_amendment_id", table_name="lab_critical_alerts")
        with op.batch_alter_table("lab_critical_alerts") as batch:
            batch.drop_column("amendment_id")

    if "amendment_id" in _columns(bind, "lab_critical_communications"):
        if "ix_lab_critical_communications_amendment_id" in _indexes(
            bind, "lab_critical_communications"
        ):
            op.drop_index(
                "ix_lab_critical_communications_amendment_id",
                table_name="lab_critical_communications",
            )
        with op.batch_alter_table("lab_critical_communications") as batch:
            batch.drop_column("amendment_id")

    uniques = _unique_constraints(bind, "lab_results")
    with op.batch_alter_table("lab_results") as batch:
        if "uq_lab_results_item_parameter_version" in uniques:
            batch.drop_constraint("uq_lab_results_item_parameter_version", type_="unique")
        if "uq_lab_results_item_parameter" not in uniques:
            batch.create_unique_constraint(
                "uq_lab_results_item_parameter", ["item_id", "parameter_code"]
            )
    result_columns = _columns(bind, "lab_results")
    if "ix_lab_results_amendment_id" in _indexes(bind, "lab_results"):
        op.drop_index("ix_lab_results_amendment_id", table_name="lab_results")
    with op.batch_alter_table("lab_results") as batch:
        if "amendment_id" in result_columns:
            batch.drop_column("amendment_id")
        if "version_number" in result_columns:
            batch.drop_column("version_number")

    for table in reversed(_report_tables()):
        if table.name in _tables(bind):
            table.drop(bind, checkfirst=True)
