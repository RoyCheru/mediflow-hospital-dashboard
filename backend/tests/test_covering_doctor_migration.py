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
    outcome_column = next(
        c for c in inspector.get_columns("lab_critical_alert_escalations") if c["name"] == "outcome"
    )
    assert outcome_column["type"].length == 64
    with engine.connect() as connection:
        triggers = {
            row[0]
            for row in connection.execute(
                sa.text(
                    "SELECT name FROM sqlite_master WHERE type='trigger' "
                    "AND tbl_name='lab_critical_alert_escalations'"
                )
            )
        }
        assert {
            "trg_lab_critical_alert_escalations_no_update",
            "trg_lab_critical_alert_escalations_no_delete",
        } <= triggers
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
    assert head == "0023_widen_escalation_outcome"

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


def test_0023_downgrade_refuses_to_truncate_long_outcomes(tmp_path):
    from uuid import uuid4

    from app.common.base import utcnow

    path = tmp_path / "mediflow-outcome.db"

    class MigrationConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite+pysqlite:///{path}"

    runner = create_app(MigrationConfig).test_cli_runner()
    up = runner.invoke(args=["db", "upgrade"])
    assert up.exit_code == 0, up.output
    engine = sa.create_engine(f"sqlite+pysqlite:///{path}")
    table = sa.Table("lab_critical_alert_escalations", sa.MetaData(), autoload_with=engine)
    now = utcnow()
    with engine.begin() as connection:
        connection.execute(
            table.insert().values(
                id=uuid4().hex,
                alert_id=uuid4().hex,
                level=1,
                recipient_rule="system",
                channels=[],
                notified_at=now,
                outcome="x" * 40,
                error=None,
                created_at=now,
                updated_at=now,
            )
        )
    down = runner.invoke(args=["db", "downgrade", "0022_covering_doctor_escalation"])
    assert down.exit_code == 1
    inspector = sa.inspect(engine)
    outcome_column = next(
        c for c in inspector.get_columns("lab_critical_alert_escalations") if c["name"] == "outcome"
    )
    assert outcome_column["type"].length == 64
    with engine.connect() as connection:
        head = connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
        assert head == "0023_widen_escalation_outcome"
        assert (
            connection.execute(
                sa.text(
                    "SELECT count(*) FROM lab_critical_alert_escalations WHERE length(outcome) = 40"
                )
            ).scalar()
            == 1
        )
