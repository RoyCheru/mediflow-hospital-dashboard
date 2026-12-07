"""0011_lab_catalog: round trip on top of the full schema (SQLite file)."""

import sqlalchemy as sa

from app import create_app
from app.config import TestConfig


def test_0011_round_trip(tmp_path):
    path = tmp_path / "mediflow.db"

    class MigrationConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite+pysqlite:///{path}"

    runner = create_app(MigrationConfig).test_cli_runner()
    up = runner.invoke(args=["db", "upgrade"])
    assert up.exit_code == 0, up.output
    engine = sa.create_engine(f"sqlite+pysqlite:///{path}")
    tables = set(sa.inspect(engine).get_table_names())
    assert {"lab_tests", "lab_catalog_versions", "lab_loinc_terms"} <= tables

    down = runner.invoke(args=["db", "downgrade", "0010_pharmacy"])
    assert down.exit_code == 0, down.output
    assert "lab_tests" not in set(sa.inspect(engine).get_table_names())
    again = runner.invoke(args=["db", "upgrade"])
    assert again.exit_code == 0, again.output
    assert "lab_catalog_versions" in set(sa.inspect(engine).get_table_names())
