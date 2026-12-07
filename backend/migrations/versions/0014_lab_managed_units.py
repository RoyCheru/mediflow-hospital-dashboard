"""Lab: standard units for the managed unit list (UAT finding SETUP-1.3).

Parameter units are now restricted to the active rows of ``lab_units`` (the
lab manager or admin adds new ones). This adds the common units the catalog
editor needs that a database seeded before this change does not have: the
SI spellings with µ, ×10⁹ and superscripts, and a few routine units. The
ASCII spellings already in use (umol/L, 10^9/L, mL/min/1.73m2) stay.

Data only, idempotent (a unit already present is left as it is). Rows it
adds carry the description below, so the downgrade removes only units this
migration added and that no parameter, formula or alternative unit uses.

Revision ID: 0014_lab_managed_units
Revises: 0013_lab_results
Create Date: 2026-12-05
"""

import json
import uuid
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0014_lab_managed_units"
down_revision = "0013_lab_results"
branch_labels = None
depends_on = None

UNITS = (
    ("µmol/L", "umol/L"),
    ("×10⁹/L", "10*9/L"),
    ("×10¹²/L", "10*12/L"),
    ("mL/min/1.73m²", "mL/min/{1.73_m2}"),
    ("mL/min", "mL/min"),
    ("IU/L", "[IU]/L"),
    ("ng/mL", "ng/mL"),
    ("ng/L", "ng/L"),
    ("µg/L", "ug/L"),
    ("nmol/L", "nmol/L"),
    ("mEq/L", "meq/L"),
    ("mOsm/kg", "mosm/kg"),
)

units = sa.table(
    "lab_units",
    sa.column("id", sa.Uuid),
    sa.column("code", sa.String),
    sa.column("ucum", sa.String),
    sa.column("description", sa.String),
    sa.column("is_active", sa.Boolean),
    sa.column("created_at", sa.DateTime(timezone=True)),
    sa.column("updated_at", sa.DateTime(timezone=True)),
)


MARK = "Standard unit (migration 0014)"


def upgrade():
    bind = op.get_bind()
    if "lab_units" not in sa.inspect(bind).get_table_names():
        return
    present = {row[0] for row in bind.execute(sa.select(units.c.code))}
    now = datetime.now(UTC)
    rows = [
        {
            "id": uuid.uuid4(),
            "code": code,
            "ucum": ucum,
            "description": MARK,
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        }
        for code, ucum in UNITS
        if code not in present
    ]
    if rows:
        op.bulk_insert(units, rows)


def _used_units(bind):
    used = set()
    for row in bind.execute(sa.text("SELECT unit, alternate_units FROM lab_parameters")):
        if row[0]:
            used.add(row[0])
        alternates = row[1]
        if isinstance(alternates, str):
            alternates = json.loads(alternates)
        for entry in alternates or []:
            if isinstance(entry, dict) and entry.get("unit"):
                used.add(entry["unit"])
    for row in bind.execute(sa.text("SELECT output_unit FROM lab_formulas")):
        if row[0]:
            used.add(row[0])
    return used


def downgrade():
    bind = op.get_bind()
    if "lab_units" not in sa.inspect(bind).get_table_names():
        return
    used = _used_units(bind)
    removable = [code for code, _ in UNITS if code not in used]
    if removable:
        bind.execute(units.delete().where(units.c.code.in_(removable), units.c.description == MARK))
