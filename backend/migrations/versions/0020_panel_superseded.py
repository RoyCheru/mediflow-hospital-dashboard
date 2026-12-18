"""Panel version supersession: retiring the previous approved panel version.

Approving a new version of a monitoring panel now retires the previous approved
version as ``superseded`` so only one version per panel code is live for trends
and monitoring-due.

Revision ID: 0020_panel_superseded
Revises: 0019_patient_trends
Create Date: 2026-12-16
"""

import sqlalchemy as sa
from alembic import op

revision = "0020_panel_superseded"
down_revision = "0019_patient_trends"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    panels = sa.table(
        "monitoring_panels",
        sa.column("id", sa.Uuid(as_uuid=True)),
        sa.column("code", sa.String),
        sa.column("version", sa.Integer),
        sa.column("status", sa.String),
    )
    rows = bind.execute(
        sa.select(panels.c.id, panels.c.code, panels.c.version).where(panels.c.status == "approved")
    ).all()
    by_code = {}
    for row in rows:
        by_code.setdefault(row.code, []).append(row)
    for versions in by_code.values():
        versions.sort(key=lambda row: row.version or 0, reverse=True)
        for old in versions[1:]:
            bind.execute(panels.update().where(panels.c.id == old.id).values(status="superseded"))

    with op.batch_alter_table("monitoring_panels") as batch:
        batch.drop_constraint("ck_panel_status", type_="check")
        batch.create_check_constraint(
            "ck_panel_status", "status IN ('draft', 'approved', 'superseded')"
        )


def downgrade():
    bind = op.get_bind()
    panels = sa.table(
        "monitoring_panels",
        sa.column("id", sa.Uuid(as_uuid=True)),
        sa.column("status", sa.String),
    )
    bind.execute(panels.update().where(panels.c.status == "superseded").values(status="approved"))
    with op.batch_alter_table("monitoring_panels") as batch:
        batch.drop_constraint("ck_panel_status", type_="check")
        batch.create_check_constraint("ck_panel_status", "status IN ('draft', 'approved')")
