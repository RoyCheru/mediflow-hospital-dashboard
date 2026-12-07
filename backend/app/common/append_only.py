"""Append-only tables enforced by the database (AUD-4).

ORM listeners only stop ORM flushes; a raw ``UPDATE`` or ``DELETE`` would still
succeed. These triggers refuse UPDATE and DELETE on every row (and TRUNCATE on
Postgres) for any connection, including the application's own role.

The triggers are created with the table (``create_all``) and by migration
``0009_appointment_no_show`` for databases that already have the tables. The
statements are idempotent so both paths can run.

Known limit: on Postgres the application role owns these tables, and an owner
can still ``ALTER TABLE ... DISABLE TRIGGER``. Removing that needs a separate,
non-owner runtime role (see docs/changes/todays-schedule-no-show-notes.md).
"""

from sqlalchemy import DDL, event

APPEND_ONLY_FUNCTION = "mediflow_refuse_change"


def _postgres_statements(table):
    # No "%" anywhere: these strings go through DDL and DBAPI %-formatting.
    return [
        f"""
        CREATE OR REPLACE FUNCTION {APPEND_ONLY_FUNCTION}() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION USING
                MESSAGE = TG_TABLE_NAME || ' is append-only: ' || TG_OP || ' refused',
                ERRCODE = 'insufficient_privilege';
        END
        $$
        """,
        f"DROP TRIGGER IF EXISTS trg_{table}_append_only ON {table}",
        f"""
        CREATE TRIGGER trg_{table}_append_only
        BEFORE UPDATE OR DELETE ON {table}
        FOR EACH ROW EXECUTE FUNCTION {APPEND_ONLY_FUNCTION}()
        """,
        f"DROP TRIGGER IF EXISTS trg_{table}_no_truncate ON {table}",
        f"""
        CREATE TRIGGER trg_{table}_no_truncate
        BEFORE TRUNCATE ON {table}
        FOR EACH STATEMENT EXECUTE FUNCTION {APPEND_ONLY_FUNCTION}()
        """,
    ]


def _sqlite_statements(table):
    return [
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_{table}_no_update BEFORE UPDATE ON {table}
        BEGIN SELECT RAISE(ABORT, '{table} is append-only: UPDATE refused'); END
        """,
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_{table}_no_delete BEFORE DELETE ON {table}
        BEGIN SELECT RAISE(ABORT, '{table} is append-only: DELETE refused'); END
        """,
    ]


def install_statements(dialect_name, table):
    if dialect_name == "postgresql":
        return _postgres_statements(table)
    if dialect_name == "sqlite":
        return _sqlite_statements(table)
    return []


def remove_statements(dialect_name, table):
    if dialect_name == "postgresql":
        return [
            f"DROP TRIGGER IF EXISTS trg_{table}_append_only ON {table}",
            f"DROP TRIGGER IF EXISTS trg_{table}_no_truncate ON {table}",
        ]
    if dialect_name == "sqlite":
        return [
            f"DROP TRIGGER IF EXISTS trg_{table}_no_update",
            f"DROP TRIGGER IF EXISTS trg_{table}_no_delete",
        ]
    return []


def make_append_only(table):
    """Create the triggers whenever ``table`` is created (create_all, tests)."""
    for dialect in ("postgresql", "sqlite"):
        for statement in install_statements(dialect, table.name):
            event.listen(table, "after_create", DDL(statement).execute_if(dialect=dialect))
