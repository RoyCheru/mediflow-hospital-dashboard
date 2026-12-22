"""0024 lab order-item events migration round trip."""

import sqlalchemy as sa

from app import create_app
from app.config import TestConfig

TABLE = "lab_order_item_events"
EXPECTED_COLUMNS = {
    "id",
    "item_id",
    "stage",
    "occurred_at",
    "actor_user_id",
    "source",
    "specimen_id",
    "result_id",
    "alert_id",
    "reason_code",
    "idempotency_key",
}


def test_0024_lab_order_item_events_round_trip(tmp_path):
    path = tmp_path / "lab-events.db"

    class MigrationConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite+pysqlite:///{path}"

    runner = create_app(MigrationConfig).test_cli_runner()
    up = runner.invoke(args=["db", "upgrade"])
    assert up.exit_code == 0, up.output
    engine = sa.create_engine(f"sqlite+pysqlite:///{path}")
    inspector = sa.inspect(engine)
    assert TABLE in set(inspector.get_table_names())
    assert EXPECTED_COLUMNS <= {col["name"] for col in inspector.get_columns(TABLE)}
    indexes = {index["name"] for index in inspector.get_indexes(TABLE)}
    assert {
        "ix_lab_item_events_item_time",
        "ix_lab_item_events_stage_time",
    } <= indexes
    assert "expected_ready_at" in {col["name"] for col in inspector.get_columns("lab_order_items")}
    with engine.connect() as connection:
        triggers = {
            row[0]
            for row in connection.execute(
                sa.text("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name=:table"),
                {"table": TABLE},
            )
        }
        assert {
            "trg_lab_order_item_events_no_update",
            "trg_lab_order_item_events_no_delete",
        } <= triggers
        assert (
            connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
            == "0024_lab_order_item_events"
        )
    down = runner.invoke(args=["db", "downgrade", "0023_widen_escalation_outcome"])
    assert down.exit_code == 0, down.output
    inspector = sa.inspect(engine)
    assert TABLE not in set(inspector.get_table_names())
    assert "expected_ready_at" not in {
        col["name"] for col in inspector.get_columns("lab_order_items")
    }
    with engine.connect() as connection:
        assert (
            connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
            == "0023_widen_escalation_outcome"
        )
    again = runner.invoke(args=["db", "upgrade"])
    assert again.exit_code == 0, again.output
    inspector = sa.inspect(engine)
    assert TABLE in set(inspector.get_table_names())
    assert "expected_ready_at" in {col["name"] for col in inspector.get_columns("lab_order_items")}
