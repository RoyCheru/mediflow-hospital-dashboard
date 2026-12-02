"""Laboratory phase 1: catalog, versions, units, LOINC table (LAB-1..5).

Creates the lab tables from the model definitions (as 0001 and 0010 do), with
the append-only triggers on lab_catalog_versions. Lab roles need no schema
change (users.role is a non-native enum). Idempotent and reversible; the
downgrade drops the lab tables and their rows (catalog, versions, LOINC data).

Revision ID: 0011_lab_catalog
Revises: 0010_pharmacy
Create Date: 2026-12-02
"""

from alembic import op

from app.common.append_only import install_statements, remove_statements

revision = "0011_lab_catalog"
down_revision = "0010_pharmacy"
branch_labels = None
depends_on = None


def _tables():
    from app.lab import models

    return [
        models.LabDepartment.__table__,
        models.LabSpecimenType.__table__,
        models.LabUnit.__table__,
        models.LabUnitConversion.__table__,
        models.LabTest.__table__,
        models.LabPanel.__table__,
        models.LabPanelTest.__table__,
        models.LabParameter.__table__,
        models.LabReferenceRange.__table__,
        models.LabInterpretationRule.__table__,
        models.LabFormula.__table__,
        models.LabFormulaTestCase.__table__,
        models.LabCoagCalibration.__table__,
        models.LabCatalogVersion.__table__,
        models.LoincTerm.__table__,
    ]


def upgrade():
    bind = op.get_bind()
    for table in _tables():
        table.create(bind, checkfirst=True)
    for statement in install_statements(bind.dialect.name, "lab_catalog_versions"):
        op.execute(statement)


def downgrade():
    bind = op.get_bind()
    for statement in remove_statements(bind.dialect.name, "lab_catalog_versions"):
        op.execute(statement)
    for table in reversed(_tables()):
        table.drop(bind, checkfirst=True)
