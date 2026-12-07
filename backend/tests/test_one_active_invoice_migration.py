"""0007_one_active_invoice: round trip, enforcement, and refusal on bad data."""

import sqlite3
from pathlib import Path

import sqlalchemy as sa

from app import create_app
from app.config import TestConfig

VISIT = "a" * 32
APPOINTMENT = "b" * 32


def _create_0006_database(path: Path, extra_rows=""):
    connection = sqlite3.connect(path)
    connection.executescript(
        f"""
        CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY);
        INSERT INTO alembic_version VALUES ('0006_invoice_number_checks');
        CREATE TABLE invoices (
            id CHAR(32) NOT NULL PRIMARY KEY,
            invoice_number VARCHAR(40),
            status VARCHAR(24) NOT NULL,
            visit_id CHAR(32),
            appointment_id CHAR(32)
        );
        INSERT INTO invoices VALUES ('{"1" * 32}', 'INV-1', 'VOIDED', '{VISIT}', '{APPOINTMENT}');
        INSERT INTO invoices VALUES ('{"2" * 32}', 'INV-2', 'ISSUED', '{VISIT}', '{APPOINTMENT}');
        {extra_rows}
        """
    )
    connection.commit()
    connection.close()


def _runner(path: Path):
    class MigrationConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite+pysqlite:///{path}"

    return create_app(MigrationConfig).test_cli_runner()


def _indexes(path: Path):
    engine = sa.create_engine(f"sqlite+pysqlite:///{path}")
    return {item["name"] for item in sa.inspect(engine).get_indexes("invoices")}


def _columns(path: Path):
    engine = sa.create_engine(f"sqlite+pysqlite:///{path}")
    return {item["name"] for item in sa.inspect(engine).get_columns("invoices")}


def _insert(path: Path, values: str):
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            "INSERT INTO invoices (id, invoice_number, status, visit_id, appointment_id) "
            f"VALUES ({values})"
        )
        connection.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        connection.close()


def test_0007_round_trip_and_enforcement(tmp_path):
    path = tmp_path / "mediflow.db"
    _create_0006_database(path)
    runner = _runner(path)

    upgrade = runner.invoke(args=["db", "upgrade", "0007_one_active_invoice"])
    assert upgrade.exit_code == 0, upgrade.output
    assert {"uq_invoices_active_visit", "uq_invoices_active_appointment"} <= _indexes(path)
    assert "replaces_invoice_id" in _columns(path)
    # A second active invoice for the visit (or its appointment) is refused...
    assert not _insert(path, f"'{'3' * 32}', 'INV-3', 'ISSUED', '{VISIT}', NULL")
    assert not _insert(path, f"'{'4' * 32}', NULL, 'DRAFT', NULL, '{APPOINTMENT}'")
    # ...a voided one is not.
    assert _insert(path, f"'{'5' * 32}', 'INV-5', 'VOIDED', '{VISIT}', '{APPOINTMENT}'")

    downgrade = runner.invoke(args=["db", "downgrade", "0006_invoice_number_checks"])
    assert downgrade.exit_code == 0, downgrade.output
    assert not {"uq_invoices_active_visit", "uq_invoices_active_appointment"} & _indexes(path)
    assert "replaces_invoice_id" not in _columns(path)
    connection = sqlite3.connect(path)
    assert connection.execute("SELECT count(*) FROM invoices").fetchone()[0] == 3  # rows kept
    connection.close()

    again = runner.invoke(args=["db", "upgrade", "0007_one_active_invoice"])
    assert again.exit_code == 0, again.output


def test_0007_refuses_to_upgrade_over_two_active_invoices(tmp_path):
    path = tmp_path / "mediflow.db"
    _create_0006_database(
        path,
        extra_rows=(
            f"INSERT INTO invoices VALUES ('{'9' * 32}', 'INV-9', 'PAID', '{VISIT}', NULL);"
        ),
    )
    result = _runner(path).invoke(args=["db", "upgrade", "0007_one_active_invoice"])
    assert result.exit_code != 0  # refused; the error names the visit and the report
    connection = sqlite3.connect(path)
    assert connection.execute("SELECT version_num FROM alembic_version").fetchone()[0] == (
        "0006_invoice_number_checks"
    )
    assert connection.execute("SELECT count(*) FROM invoices").fetchone()[0] == 3  # untouched
    connection.close()
    assert "replaces_invoice_id" not in _columns(path)
