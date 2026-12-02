"""0012_lab_orders: round trip on top of the full schema (fresh SQLite file)."""

import sqlalchemy as sa

from app import create_app
from app.config import TestConfig


def test_0012_round_trip(tmp_path):
    path = tmp_path / "mediflow.db"

    class MigrationConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite+pysqlite:///{path}"

    runner = create_app(MigrationConfig).test_cli_runner()
    up = runner.invoke(args=["db", "upgrade"])
    assert up.exit_code == 0, up.output
    engine = sa.create_engine(f"sqlite+pysqlite:///{path}")
    inspector = sa.inspect(engine)
    assert {"lab_orders", "lab_order_items", "lab_specimens"} <= set(inspector.get_table_names())
    assert "lab_order_id" in {c["name"] for c in inspector.get_columns("invoices")}

    down = runner.invoke(args=["db", "downgrade", "0011_lab_catalog"])
    assert down.exit_code == 0, down.output
    inspector = sa.inspect(engine)
    assert "lab_orders" not in inspector.get_table_names()
    assert "lab_order_id" not in {c["name"] for c in inspector.get_columns("invoices")}
    assert "is_credit_patient" not in {c["name"] for c in inspector.get_columns("patient_profiles")}

    again = runner.invoke(args=["db", "upgrade"])
    assert again.exit_code == 0, again.output
