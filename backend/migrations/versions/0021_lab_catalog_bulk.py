"""Lab catalog bulk import/export fields.

Adds catalog fields required by the import/export template:
* lab_tests / lab_panels display_order
* lab_panels specimen_type_id and differential total rule
* lab_parameters better_direction

Revision ID: 0021_lab_catalog_bulk
Revises: 0020_panel_superseded
Create Date: 2026-12-18
"""

import sqlalchemy as sa
from alembic import op

revision = "0021_lab_catalog_bulk"
down_revision = "0020_panel_superseded"
branch_labels = None
depends_on = None


def _columns(bind, table):
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


def upgrade():
    bind = op.get_bind()

    columns = _columns(bind, "lab_tests")
    with op.batch_alter_table("lab_tests") as batch:
        if "display_order" not in columns:
            batch.add_column(
                sa.Column("display_order", sa.Integer(), nullable=False, server_default="0")
            )

    columns = _columns(bind, "lab_panels")
    with op.batch_alter_table("lab_panels") as batch:
        if "display_order" not in columns:
            batch.add_column(
                sa.Column("display_order", sa.Integer(), nullable=False, server_default="0")
            )
        if "specimen_type_id" not in columns:
            batch.add_column(sa.Column("specimen_type_id", sa.Uuid(), nullable=True))
            batch.create_foreign_key(
                "fk_lab_panels_specimen_type_id",
                "lab_specimen_types",
                ["specimen_type_id"],
                ["id"],
                ondelete="RESTRICT",
            )
        if "differential" not in columns:
            batch.add_column(sa.Column("differential", sa.JSON(), nullable=True))

    columns = _columns(bind, "lab_parameters")
    with op.batch_alter_table("lab_parameters") as batch:
        if "better_direction" not in columns:
            batch.add_column(
                sa.Column(
                    "better_direction", sa.String(length=10), nullable=False, server_default="none"
                )
            )


def downgrade():
    bind = op.get_bind()

    columns = _columns(bind, "lab_parameters")
    with op.batch_alter_table("lab_parameters") as batch:
        if "better_direction" in columns:
            batch.drop_column("better_direction")

    columns = _columns(bind, "lab_panels")
    foreign_keys = {
        fk["name"] for fk in sa.inspect(bind).get_foreign_keys("lab_panels") if fk.get("name")
    }
    with op.batch_alter_table("lab_panels") as batch:
        if "differential" in columns:
            batch.drop_column("differential")
        if "specimen_type_id" in columns:
            if "fk_lab_panels_specimen_type_id" in foreign_keys:
                batch.drop_constraint("fk_lab_panels_specimen_type_id", type_="foreignkey")
            batch.drop_column("specimen_type_id")
        if "display_order" in columns:
            batch.drop_column("display_order")

    columns = _columns(bind, "lab_tests")
    with op.batch_alter_table("lab_tests") as batch:
        if "display_order" in columns:
            batch.drop_column("display_order")
