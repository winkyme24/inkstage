"""Shared SQL for append-only tables. Keep historical trigger names stable."""

import re

from alembic import op


def function_name(table: str) -> str:
    if not re.fullmatch(r"[a-z][a-z0-9_]*", table):
        raise ValueError("Append-only table name must be a SQL identifier")
    return (
        "inkstage_reject_audit_mutation"
        if table == "audit_log"
        else f"inkstage_reject_{table}_mutation"
    )


def _message(table: str) -> str:
    return (
        "Audit entries are append-only"
        if table == "audit_log"
        else f"{table} rows are append-only"
    )


def create_sqlite_no_replace_trigger(
    table: str, *, unique_key: tuple[str, ...] = ()
) -> None:
    function_name(table)
    message = _message(table)
    match = "id = NEW.id"
    if unique_key:
        if not all(re.fullmatch(r"[a-z][a-z0-9_]*", column) for column in unique_key):
            raise ValueError("Append-only key columns must be SQL identifiers")
        alternate = " AND ".join(f"{column} = NEW.{column}" for column in unique_key)
        match += f" OR ({alternate})"
    op.execute(f"""
        CREATE TRIGGER {table}_no_replace
        BEFORE INSERT ON {table}
        WHEN EXISTS (SELECT 1 FROM {table} WHERE {match})
        BEGIN SELECT RAISE(ABORT, '{message}'); END
    """)


def append_only(table: str, *, unique_key: tuple[str, ...] = ()) -> None:
    function = function_name(table)
    message = _message(table)
    if op.get_bind().dialect.name == "sqlite":
        for operation in ("UPDATE", "DELETE"):
            op.execute(f"""
                CREATE TRIGGER {table}_no_{operation.lower()}
                BEFORE {operation} ON {table}
                BEGIN SELECT RAISE(ABORT, '{message}'); END
            """)
        create_sqlite_no_replace_trigger(table, unique_key=unique_key)
    else:
        op.execute(f"""
            CREATE FUNCTION {function}() RETURNS trigger
            LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION '{message}'; END;
            $$
        """)
        op.execute(f"""
            CREATE TRIGGER {table}_append_only
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION {function}()
        """)
        op.execute(f"""
            CREATE TRIGGER {table}_no_truncate
            BEFORE TRUNCATE ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION {function}()
        """)


def drop_append_only(table: str) -> None:
    function = function_name(table)
    if op.get_bind().dialect.name == "sqlite":
        for suffix in ("no_update", "no_delete", "no_replace"):
            op.execute(f"DROP TRIGGER {table}_{suffix}")
    else:
        for suffix in ("append_only", "no_truncate"):
            op.execute(f"DROP TRIGGER {table}_{suffix} ON {table}")
        op.execute(f"DROP FUNCTION {function}()")
