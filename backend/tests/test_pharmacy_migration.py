"""0010_pharmacy: round trip on a minimal 0009 database; existing rows kept."""

import sqlite3
from pathlib import Path

import sqlalchemy as sa

from app import create_app
from app.config import TestConfig

SERVICE = "s" * 32


def _create_0009_database(path: Path, extra=""):
    connection = sqlite3.connect(path)
    connection.executescript(
        f"""
        CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY);
        INSERT INTO alembic_version VALUES ('0009_appointment_no_show');
        CREATE TABLE users (id CHAR(32) NOT NULL PRIMARY KEY);
        CREATE TABLE service_prices (
            id CHAR(32) NOT NULL PRIMARY KEY,
            service_id CHAR(32) NOT NULL,
            amount_minor BIGINT NOT NULL,
            effective_from DATETIME NOT NULL,
            effective_to DATETIME
        );
        INSERT INTO service_prices VALUES ('{"1" * 32}', '{SERVICE}', 500000,
            '2026-01-01 00:00:00', NULL);
        CREATE TABLE prescription_items (
            id CHAR(32) NOT NULL PRIMARY KEY,
            drug_name VARCHAR(200) NOT NULL,
            quantity INTEGER
        );
        INSERT INTO prescription_items VALUES ('{"2" * 32}', 'Bruffen', 2);
        {extra}
        """
    )
    connection.commit()
    connection.close()


def _runner(path: Path):
    class MigrationConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite+pysqlite:///{path}"

    return create_app(MigrationConfig).test_cli_runner()


def _inspect(path: Path):
    return sa.inspect(sa.create_engine(f"sqlite+pysqlite:///{path}"))


def test_0010_round_trip(tmp_path):
    path = tmp_path / "mediflow.db"
    _create_0009_database(path)
    runner = _runner(path)

    upgrade = runner.invoke(args=["db", "upgrade", "0010_pharmacy"])
    assert upgrade.exit_code == 0, upgrade.output
    inspector = _inspect(path)
    assert {"drugs", "drug_prices", "stock_batches", "stock_movements"} <= set(
        inspector.get_table_names()
    )
    assert "drug_id" in {item["name"] for item in inspector.get_columns("prescription_items")}
    assert "reason" in {item["name"] for item in inspector.get_columns("service_prices")}

    connection = sqlite3.connect(path)
    # Legacy rows untouched: the free-text item has no catalog drug.
    assert connection.execute("SELECT drug_name, drug_id FROM prescription_items").fetchall() == [
        ("Bruffen", None)
    ]
    # A second current price for the same service is refused.
    try:
        connection.execute(
            f"INSERT INTO service_prices (id, service_id, amount_minor, effective_from) "
            f"VALUES ('{'3' * 32}', '{SERVICE}', 1, '2026-02-01 00:00:00')"
        )
        refused = False
    except sqlite3.IntegrityError:
        refused = True
    connection.close()
    assert refused

    # Pinned to 0010: this minimal database lacks tables later migrations alter.
    again = runner.invoke(args=["db", "upgrade", "0010_pharmacy"])
    assert again.exit_code == 0, again.output

    downgrade = runner.invoke(args=["db", "downgrade", "0009_appointment_no_show"])
    assert downgrade.exit_code == 0, downgrade.output
    inspector = _inspect(path)
    assert "drugs" not in inspector.get_table_names()
    assert "drug_id" not in {item["name"] for item in inspector.get_columns("prescription_items")}

    reupgrade = runner.invoke(args=["db", "upgrade", "0010_pharmacy"])
    assert reupgrade.exit_code == 0, reupgrade.output


def test_0010_refuses_duplicate_current_service_prices(tmp_path):
    path = tmp_path / "mediflow.db"
    _create_0009_database(
        path,
        extra=f"INSERT INTO service_prices VALUES ('{'4' * 32}', '{SERVICE}', 1, "
        "'2026-03-01 00:00:00', NULL);",
    )
    result = _runner(path).invoke(args=["db", "upgrade", "0010_pharmacy"])
    assert result.exit_code != 0
    assert "drugs" not in _inspect(path).get_table_names()
