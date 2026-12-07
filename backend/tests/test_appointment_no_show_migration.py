"""0009_appointment_no_show: round trip on a minimal 0008 database, data kept."""

import sqlite3
from pathlib import Path

import sqlalchemy as sa

from app import create_app
from app.config import TestConfig

USER = "u" * 32
APPOINTMENT = "a" * 32
AUDIT = "1" * 32


def _create_0008_database(path: Path):
    connection = sqlite3.connect(path)
    connection.executescript(
        f"""
        CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY);
        INSERT INTO alembic_version VALUES ('0008_notification_center');
        CREATE TABLE users (id CHAR(32) NOT NULL PRIMARY KEY);
        INSERT INTO users VALUES ('{USER}');
        CREATE TABLE appointments (
            id CHAR(32) NOT NULL PRIMARY KEY,
            status VARCHAR(32) NOT NULL,
            scheduled_start DATETIME
        );
        INSERT INTO appointments VALUES ('{APPOINTMENT}', 'SCHEDULED', '2026-11-30 07:00:00');
        CREATE TABLE audit_logs (
            id CHAR(32) NOT NULL PRIMARY KEY,
            action VARCHAR(80) NOT NULL
        );
        INSERT INTO audit_logs VALUES ('{AUDIT}', 'appointment.status_change');
        """
    )
    connection.commit()
    connection.close()


def _runner(path: Path):
    class MigrationConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite+pysqlite:///{path}"

    return create_app(MigrationConfig).test_cli_runner()


def _execute(path: Path, statement: str):
    connection = sqlite3.connect(path)
    try:
        connection.execute(statement)
        connection.commit()
        return None
    except sqlite3.DatabaseError as error:
        return str(error)
    finally:
        connection.close()


def _inspect(path: Path):
    return sa.inspect(sa.create_engine(f"sqlite+pysqlite:///{path}"))


def test_0009_round_trip(tmp_path):
    path = tmp_path / "mediflow.db"
    _create_0008_database(path)
    runner = _runner(path)

    upgrade = runner.invoke(args=["db", "upgrade", "0009_appointment_no_show"])
    assert upgrade.exit_code == 0, upgrade.output
    inspector = _inspect(path)
    assert "appointment_status_history" in inspector.get_table_names()
    columns = {item["name"] for item in inspector.get_columns("appointments")}
    assert {"no_show_overridden_at", "no_show_overridden_by_id"} <= columns

    # Existing rows are untouched, and audit rows are now append-only.
    connection = sqlite3.connect(path)
    assert connection.execute("SELECT status FROM appointments").fetchall() == [("SCHEDULED",)]
    connection.close()
    refused = _execute(path, f"UPDATE audit_logs SET action = 'x' WHERE id = '{AUDIT}'")
    assert refused and "append-only" in refused
    refused = _execute(path, f"DELETE FROM audit_logs WHERE id = '{AUDIT}'")
    assert refused and "append-only" in refused
    assert _execute(path, f"INSERT INTO audit_logs VALUES ('{'2' * 32}', 'x')") is None

    # Running it again is harmless. Pinned to 0009: this minimal 0008 database
    # lacks tables that later migrations (0010 onward) alter.
    again = runner.invoke(args=["db", "upgrade", "0009_appointment_no_show"])
    assert again.exit_code == 0, again.output

    downgrade = runner.invoke(args=["db", "downgrade", "0008_notification_center"])
    assert downgrade.exit_code == 0, downgrade.output
    inspector = _inspect(path)
    assert "appointment_status_history" not in inspector.get_table_names()
    columns = {item["name"] for item in inspector.get_columns("appointments")}
    assert "no_show_overridden_at" not in columns
    # Triggers gone with the downgrade; the audit rows themselves are kept.
    connection = sqlite3.connect(path)
    assert connection.execute("SELECT count(*) FROM audit_logs").fetchone() == (2,)
    connection.close()
    assert _execute(path, f"UPDATE audit_logs SET action = 'y' WHERE id = '{'2' * 32}'") is None

    reupgrade = runner.invoke(args=["db", "upgrade", "0009_appointment_no_show"])
    assert reupgrade.exit_code == 0, reupgrade.output
