"""0015_lab_panel_price and 0016_lab_pregnancy_status: round trip (fresh SQLite file).

On a fresh database the earlier migrations create the tables from the models, so
the new columns already exist and the upgrade only checks for them; an existing
database (at 0014 with the columns missing) gets them added.
"""

import sqlalchemy as sa

from app import create_app
from app.config import TestConfig


def _columns(engine, table):
    return {column["name"] for column in sa.inspect(engine).get_columns(table)}


def _checks(engine, table):
    return {check["name"] for check in sa.inspect(engine).get_check_constraints(table)}


def _assert_new_columns(engine, present):
    assert ("service_id" in _columns(engine, "lab_panels")) is present
    for table, check in (
        ("lab_orders", "ck_lab_orders_pregnancy"),
        ("lab_order_items", "ck_lab_items_pregnancy"),
    ):
        assert ("pregnancy_status" in _columns(engine, table)) is present
        assert (check in _checks(engine, table)) is present


def test_round_2_migrations_round_trip(tmp_path):
    path = tmp_path / "mediflow.db"

    class MigrationConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite+pysqlite:///{path}"

    runner = create_app(MigrationConfig).test_cli_runner()
    engine = sa.create_engine(f"sqlite+pysqlite:///{path}")
    up = runner.invoke(args=["db", "upgrade"])
    assert up.exit_code == 0, up.output
    _assert_new_columns(engine, True)

    # An existing install: back to 0014 (columns removed), then forward again.
    down = runner.invoke(args=["db", "downgrade", "0014_lab_managed_units"])
    assert down.exit_code == 0, down.output
    _assert_new_columns(engine, False)
    again = runner.invoke(args=["db", "upgrade"])
    assert again.exit_code == 0, again.output
    _assert_new_columns(engine, True)
    with engine.connect() as connection:
        head = connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
    assert head == "0022_covering_doctor_escalation"
