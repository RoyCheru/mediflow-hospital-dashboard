"""0013_lab_results: round trip on top of the full schema (fresh SQLite file).

The second upgrade adds the item, test and parameter columns to tables that
already exist, which is the path every existing install takes.
"""

import sqlalchemy as sa

from app import create_app
from app.config import TestConfig

NEW_TABLES = {
    "lab_results",
    "lab_result_attachments",
    "lab_critical_communications",
    "lab_critical_alerts",
}
ITEM_COLUMNS = {"results_entered_at", "verified_by_id", "self_verified", "return_count"}


def _columns(inspector, table):
    return {column["name"] for column in inspector.get_columns(table)}


def test_0013_round_trip(tmp_path):
    path = tmp_path / "mediflow.db"

    class MigrationConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite+pysqlite:///{path}"

    runner = create_app(MigrationConfig).test_cli_runner()
    up = runner.invoke(args=["db", "upgrade"])
    assert up.exit_code == 0, up.output
    engine = sa.create_engine(f"sqlite+pysqlite:///{path}")
    inspector = sa.inspect(engine)
    assert NEW_TABLES <= set(inspector.get_table_names())
    assert ITEM_COLUMNS <= _columns(inspector, "lab_order_items")

    down = runner.invoke(args=["db", "downgrade", "0012_lab_orders"])
    assert down.exit_code == 0, down.output
    inspector = sa.inspect(engine)
    assert not NEW_TABLES & set(inspector.get_table_names())
    assert not ITEM_COLUMNS & _columns(inspector, "lab_order_items")
    assert "differential" not in _columns(inspector, "lab_tests")
    assert "alternate_units" not in _columns(inspector, "lab_parameters")
    # Phase 2 tables and their rows stay.
    assert {"lab_orders", "lab_order_items", "lab_specimens"} <= set(inspector.get_table_names())

    again = runner.invoke(args=["db", "upgrade", "0013_lab_results"])
    assert again.exit_code == 0, again.output
    inspector = sa.inspect(engine)
    assert NEW_TABLES <= set(inspector.get_table_names())
    assert ITEM_COLUMNS <= _columns(inspector, "lab_order_items")
    assert "alternate_units" in _columns(inspector, "lab_parameters")
