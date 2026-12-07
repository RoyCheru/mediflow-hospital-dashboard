"""0014_lab_managed_units: data round trip on a fresh SQLite file.

Upgrade adds the standard units once (idempotent), keeps a unit that was
already there, and the downgrade removes only the units it added.
"""

import uuid
from datetime import UTC, datetime

import sqlalchemy as sa

from app import create_app
from app.config import TestConfig

ADDED = {"µmol/L", "×10⁹/L", "mL/min/1.73m²", "IU/L", "mEq/L"}


def _units(engine):
    with engine.connect() as connection:
        return [row[0] for row in connection.execute(sa.text("SELECT code FROM lab_units"))]


def test_0014_round_trip(tmp_path):
    path = tmp_path / "mediflow.db"

    class MigrationConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite+pysqlite:///{path}"

    runner = create_app(MigrationConfig).test_cli_runner()
    engine = sa.create_engine(f"sqlite+pysqlite:///{path}")
    assert runner.invoke(args=["db", "upgrade", "0013_lab_results"]).exit_code == 0
    # An install that already has one of the units (from the lab seed).
    now = datetime.now(UTC)
    with engine.begin() as connection:
        connection.execute(
            sa.text(
                "INSERT INTO lab_units (id, code, ucum, is_active, created_at, updated_at) "
                "VALUES (:id, 'IU/L', '[IU]/L', 1, :now, :now)"
            ),
            {"id": uuid.uuid4().hex, "now": now},
        )

    up = runner.invoke(args=["db", "upgrade"])
    assert up.exit_code == 0, up.output
    codes = _units(engine)
    assert ADDED <= set(codes)
    assert len(codes) == len(set(codes))  # nothing duplicated

    down = runner.invoke(args=["db", "downgrade", "0013_lab_results"])
    assert down.exit_code == 0, down.output
    codes = set(_units(engine))
    assert "µmol/L" not in codes and "mEq/L" not in codes
    assert "IU/L" in codes  # present before the upgrade: kept

    again = runner.invoke(args=["db", "upgrade"])
    assert again.exit_code == 0, again.output
    assert ADDED <= set(_units(engine))
