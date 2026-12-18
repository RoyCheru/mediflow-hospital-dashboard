"""0022 covering-doctor delegation, escalation and review fields: round trip."""

import sqlalchemy as sa

from app import create_app
from app.config import TestConfig

NEW_TABLES = {"doctor_delegations", "lab_critical_alert_escalations"}
ALERT_COLUMNS = {
    "acknowledged_on_behalf_of",
    "action_taken",
    "current_level",
    "current_recipient_id",
    "delivery_state",
    "last_notified_at",
    "previous_alert_id",
}
ORDER_COLUMNS = {
    "reviewed_at",
    "reviewed_by_id",
    "reviewed_on_behalf_of_id",
    "review_note",
}


def _columns(inspector, table):
    return {column["name"] for column in inspector.get_columns(table)}


def test_0022_covering_doctor_round_trip(tmp_path):
    path = tmp_path / "mediflow.db"

    class MigrationConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite+pysqlite:///{path}"

    runner = create_app(MigrationConfig).test_cli_runner()
    up = runner.invoke(args=["db", "upgrade"])
    assert up.exit_code == 0, up.output
    engine = sa.create_engine(f"sqlite+pysqlite:///{path}")
    inspector = sa.inspect(engine)
    assert NEW_TABLES <= set(inspector.get_table_names())
    assert ALERT_COLUMNS <= _columns(inspector, "lab_critical_alerts")
    assert ORDER_COLUMNS <= _columns(inspector, "lab_orders")
    assert "head_user_id" in _columns(inspector, "departments")
    with engine.connect() as connection:
        for event_type in (
            "lab.delegation_created",
            "lab.delegation_revoked",
            "lab.delegation_expired",
            "lab.critical_not_reached",
            "lab.critical_alert_closed",
        ):
            assert (
                connection.execute(
                    sa.text("SELECT count(*) FROM notification_rules WHERE event_type = :event"),
                    {"event": event_type},
                ).scalar()
                == 1
            )
        head = connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
    assert head == "0022_covering_doctor_escalation"

    down = runner.invoke(args=["db", "downgrade", "0021_lab_catalog_bulk"])
    assert down.exit_code == 0, down.output
    inspector = sa.inspect(engine)
    assert not NEW_TABLES & set(inspector.get_table_names())
    assert not ALERT_COLUMNS & _columns(inspector, "lab_critical_alerts")
    assert not ORDER_COLUMNS & _columns(inspector, "lab_orders")
    assert "head_user_id" not in _columns(inspector, "departments")

    again = runner.invoke(args=["db", "upgrade"])
    assert again.exit_code == 0, again.output
    inspector = sa.inspect(engine)
    assert NEW_TABLES <= set(inspector.get_table_names())
    assert ALERT_COLUMNS <= _columns(inspector, "lab_critical_alerts")
    assert ORDER_COLUMNS <= _columns(inspector, "lab_orders")
