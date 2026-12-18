"""0019_patient_trends: tables, indexes and three draft panels round trip."""

import sqlalchemy as sa

from app import create_app
from app.config import TestConfig

TABLES = {
    "patient_conditions",
    "observations",
    "monitoring_panels",
    "monitoring_panel_items",
    "patient_targets",
    "clinical_events",
    "pregnancy_records",
}


def _tables(engine):
    return set(sa.inspect(engine).get_table_names())


def test_0019_round_trip(tmp_path):
    path = tmp_path / "mediflow.db"

    class MigrationConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite+pysqlite:///{path}"

    runner = create_app(MigrationConfig).test_cli_runner()
    up = runner.invoke(args=["db", "upgrade"])
    assert up.exit_code == 0, up.output
    engine = sa.create_engine(f"sqlite+pysqlite:///{path}")
    assert TABLES <= _tables(engine)
    with engine.connect() as connection:
        panels = connection.execute(
            sa.text("SELECT code, status, source_note FROM monitoring_panels ORDER BY code")
        ).fetchall()
        items = connection.execute(sa.text("SELECT count(*) FROM monitoring_panel_items")).scalar()
        targets = connection.execute(
            sa.text(
                "SELECT count(*) FROM monitoring_panel_items "
                "WHERE target_low IS NOT NULL OR target_high IS NOT NULL"
            )
        ).scalar()
        head = connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
    assert [row[0] for row in panels] == ["ANTENATAL", "DIABETES", "HYPERTENSION"]
    assert all(row[1] == "draft" and row[2] for row in panels)
    assert items == 29
    assert targets == 0
    assert head == "0022_covering_doctor_escalation"

    down = runner.invoke(args=["db", "downgrade", "0018_lab_report_notifications"])
    assert down.exit_code == 0, down.output
    assert not TABLES & _tables(engine)
    again = runner.invoke(args=["db", "upgrade"])
    assert again.exit_code == 0, again.output
    assert TABLES <= _tables(engine)
