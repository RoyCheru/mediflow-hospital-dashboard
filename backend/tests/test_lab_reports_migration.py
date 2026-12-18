"""0017 reports/sharing/amendments and 0018 notification backfill: round trip."""

import sqlalchemy as sa

from app import create_app
from app.config import TestConfig

NEW_TABLES = {"lab_reports", "lab_report_shares", "lab_result_amendments"}
RESULT_COLUMNS = {"version_number", "amendment_id"}


def _columns(inspector, table):
    return {column["name"] for column in inspector.get_columns(table)}


def _uniques(inspector, table):
    return {item["name"] for item in inspector.get_unique_constraints(table)}


def test_0017_and_0018_round_trip(tmp_path):
    path = tmp_path / "mediflow.db"

    class MigrationConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite+pysqlite:///{path}"

    runner = create_app(MigrationConfig).test_cli_runner()
    up = runner.invoke(args=["db", "upgrade"])
    assert up.exit_code == 0, up.output
    engine = sa.create_engine(f"sqlite+pysqlite:///{path}")
    inspector = sa.inspect(engine)
    assert NEW_TABLES <= set(inspector.get_table_names())
    assert RESULT_COLUMNS <= _columns(inspector, "lab_results")
    assert "uq_lab_results_item_parameter_version" in _uniques(inspector, "lab_results")
    assert "uq_lab_critical_alerts_item_amendment" in _uniques(inspector, "lab_critical_alerts")
    with engine.connect() as connection:
        rule = connection.execute(
            sa.text(
                "SELECT count(*) FROM notification_rules WHERE event_type = 'lab.report_shared'"
            )
        ).scalar()
        template = connection.execute(
            sa.text("SELECT count(*) FROM notification_templates WHERE key = 'lab_report_shared'")
        ).scalar()
        head = connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
    assert rule == 1 and template == 4
    assert head == "0022_covering_doctor_escalation"

    down = runner.invoke(args=["db", "downgrade", "0016_lab_pregnancy_status"])
    assert down.exit_code == 0, down.output
    inspector = sa.inspect(engine)
    assert not NEW_TABLES & set(inspector.get_table_names())
    assert not RESULT_COLUMNS & _columns(inspector, "lab_results")
    assert "uq_lab_results_item_parameter" in _uniques(inspector, "lab_results")
    assert "uq_lab_critical_alerts_item" in _uniques(inspector, "lab_critical_alerts")
    # Phase 3 data structures survive.
    assert "lab_results" in inspector.get_table_names()

    again = runner.invoke(args=["db", "upgrade"])
    assert again.exit_code == 0, again.output
    inspector = sa.inspect(engine)
    assert NEW_TABLES <= set(inspector.get_table_names())
    assert RESULT_COLUMNS <= _columns(inspector, "lab_results")
