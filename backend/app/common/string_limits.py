"""Make VARCHAR length limits visible in SQLite tests and local runs.

PostgreSQL raises ``DataError`` when a value exceeds a ``VARCHAR(n)`` column,
while SQLite silently accepts it. Registering mapper hooks for every
``String(length)`` column keeps test/dev behaviour honest and prevents a repeat
of the D-01 class of bug. Error messages include only model/column/length, not
the value, so sensitive values cannot leak through exception logs.
"""

from sqlalchemy import String, event

from app.extensions import db

_INSTALLED = False


def _validate_string_lengths(mapper, connection, target):
    for prop in mapper.column_attrs:
        column = prop.columns[0]
        column_type = column.type
        if not isinstance(column_type, String) or not column_type.length:
            continue
        value = getattr(target, prop.key, None)
        if isinstance(value, str) and len(value) > column_type.length:
            raise ValueError(
                f"{mapper.class_.__name__}.{column.name} exceeds String({column_type.length})"
            )


def install_string_length_checks():
    global _INSTALLED
    if _INSTALLED:
        return
    for event_name in ("before_insert", "before_update"):
        event.listen(db.Model, event_name, _validate_string_lengths, propagate=True)
    _INSTALLED = True
