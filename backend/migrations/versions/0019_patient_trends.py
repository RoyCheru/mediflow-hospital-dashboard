"""Patient health trends: conditions, observations, monitoring panels, targets and events.

TRD-1..TRD-11. Panels ship as drafts only; no targets, intervals, thresholds or
better directions are invented here. Source notes record the cited guidance and
state that the local protocol is still to be completed by the hospital.

Revision ID: 0019_patient_trends
Revises: 0018_lab_report_notifications
Create Date: 2026-12-11
"""

import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "0019_patient_trends"
down_revision = "0018_lab_report_notifications"
branch_labels = None
depends_on = None


def _tables():
    from app.trends.models import (
        ClinicalEvent,
        MonitoringPanel,
        MonitoringPanelItem,
        Observation,
        PatientCondition,
        PatientTarget,
        PregnancyRecord,
    )

    return [
        PatientCondition.__table__,
        Observation.__table__,
        MonitoringPanel.__table__,
        MonitoringPanelItem.__table__,
        PatientTarget.__table__,
        ClinicalEvent.__table__,
        PregnancyRecord.__table__,
    ]


def _seed_panels(bind):
    panels = [
        {
            "code": "DIABETES",
            "name": "Diabetes monitoring",
            "condition_code": "E11",
            "condition_name": "Type 2 diabetes",
            "source_note": (
                "ADA Standards of Care in Diabetes 2026: glycemic assessment at least twice "
                "a year, and about every 3 months when goals are not met or treatment has "
                "changed; kidney function at least annually. Local protocol to be added by "
                "the hospital and approved by its clinical reviewer."
            ),
            "items": [
                ("hba1c_pct", "HbA1c"),
                ("glucose", "Fasting glucose"),
                ("creat", "Creatinine"),
                ("egfr", "eGFR"),
                ("uacr", "Urine albumin-to-creatinine ratio"),
                ("tc", "Total cholesterol"),
                ("hdl", "HDL cholesterol"),
                ("ldl", "LDL cholesterol"),
                ("tg", "Triglycerides"),
                ("BP_SYS", "Systolic blood pressure"),
                ("BP_DIA", "Diastolic blood pressure"),
                ("WEIGHT", "Weight"),
                ("BMI", "BMI"),
                ("FOOT_EXAM", "Foot exam date"),
                ("EYE_EXAM", "Eye exam date"),
            ],
        },
        {
            "code": "HYPERTENSION",
            "name": "Hypertension monitoring",
            "condition_code": "I10",
            "condition_name": "Essential hypertension",
            "source_note": (
                "To be completed by the clinical reviewer from the local hypertension "
                "guideline. No target, interval or threshold is configured in this draft."
            ),
            "items": [
                ("BP_SYS", "Systolic blood pressure"),
                ("BP_DIA", "Diastolic blood pressure"),
                ("creat", "Creatinine"),
                ("egfr", "eGFR"),
                ("urine_protein", "Urine protein"),
                ("hba1c_pct", "HbA1c"),
                ("WEIGHT", "Weight"),
            ],
        },
        {
            "code": "ANTENATAL",
            "name": "Antenatal care monitoring",
            "condition_code": "ANTENATAL",
            "condition_name": "Antenatal care",
            "source_note": (
                "WHO recommendations on antenatal care for a positive pregnancy experience, "
                "2016; local schedule to be added by the hospital and approved by its clinical "
                "reviewer. No interval or weekly rule is configured in this draft."
            ),
            "items": [
                ("BP_SYS", "Systolic blood pressure"),
                ("BP_DIA", "Diastolic blood pressure"),
                ("WEIGHT", "Weight"),
                ("BMI", "BMI"),
                ("hb", "Haemoglobin"),
                ("urine_protein", "Urine protein"),
                ("fundal_height", "Fundal height"),
            ],
        },
    ]
    panel_table = sa.table(
        "monitoring_panels",
        sa.column("id", sa.Uuid(as_uuid=True)),
        sa.column("code", sa.String),
        sa.column("name", sa.String),
        sa.column("condition_code", sa.String),
        sa.column("condition_name", sa.String),
        sa.column("version", sa.Integer),
        sa.column("supersedes_id", sa.Uuid(as_uuid=True)),
        sa.column("source_note", sa.Text),
        sa.column("status", sa.String),
        sa.column("approved_by_id", sa.Uuid(as_uuid=True)),
        sa.column("approved_at", sa.DateTime(timezone=True)),
        sa.column("approved_note", sa.Text),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    item_table = sa.table(
        "monitoring_panel_items",
        sa.column("id", sa.Uuid(as_uuid=True)),
        sa.column("panel_id", sa.Uuid(as_uuid=True)),
        sa.column("measurement_code", sa.String),
        sa.column("display_name", sa.String),
        sa.column("unit", sa.String),
        sa.column("display_order", sa.Integer),
        sa.column("better_direction", sa.String),
        sa.column("target_low", sa.Float),
        sa.column("target_high", sa.Float),
        sa.column("interval_at_target_days", sa.Integer),
        sa.column("interval_not_at_target_days", sa.Integer),
        sa.column("meaningful_change_threshold", sa.Float),
        sa.column("threshold_unit", sa.String),
        sa.column("applies_from_gestational_week", sa.Integer),
        sa.column("source_note", sa.Text),
        sa.column("is_active", sa.Boolean),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    now = datetime.now(timezone.utc)
    for panel in panels:
        exists = bind.execute(
            sa.select(panel_table.c.id).where(panel_table.c.code == panel["code"])
        ).first()
        if exists is not None:
            continue
        panel_id = uuid.uuid4()
        bind.execute(
            panel_table.insert().values(
                id=panel_id,
                code=panel["code"],
                name=panel["name"],
                condition_code=panel["condition_code"],
                condition_name=panel["condition_name"],
                version=1,
                supersedes_id=None,
                source_note=panel["source_note"],
                status="draft",
                approved_by_id=None,
                approved_at=None,
                approved_note=None,
                created_at=now,
                updated_at=now,
            )
        )
        for index, (code, display) in enumerate(panel["items"], start=1):
            bind.execute(
                item_table.insert().values(
                    id=uuid.uuid4(),
                    panel_id=panel_id,
                    measurement_code=code,
                    display_name=display,
                    unit=None,
                    display_order=index * 10,
                    better_direction="none",
                    target_low=None,
                    target_high=None,
                    interval_at_target_days=None,
                    interval_not_at_target_days=None,
                    meaningful_change_threshold=None,
                    threshold_unit=None,
                    applies_from_gestational_week=None,
                    source_note=panel["source_note"],
                    is_active=True,
                    created_at=now,
                    updated_at=now,
                )
            )


def upgrade():
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    for table in _tables():
        if table.name not in existing:
            table.create(bind, checkfirst=True)
    _seed_panels(bind)


def downgrade():
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    for table in reversed(_tables()):
        if table.name in existing:
            table.drop(bind, checkfirst=True)
