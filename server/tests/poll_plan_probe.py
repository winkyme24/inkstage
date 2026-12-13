"""One-off plan probe for the run poll, loaded as a pytest plugin."""

import json
from time import perf_counter

from sqlalchemy import event
from sqlalchemy.engine import Engine


def probe(connection, _cursor, statement, parameters, _context, _many):
    if (
        "row_number() OVER" not in statement
        or "model_calls.action_id IN" not in statement
        or connection.info.get("poll_plan_measured")
    ):
        return
    cursor = connection.connection.dbapi_connection.cursor()

    def query(sql, args=()):
        cursor.execute(sql, args)
        return cursor.fetchall()

    def measure():
        start = perf_counter()
        for _ in range(10):
            query(statement, parameters)
        return round((perf_counter() - start) * 100, 3)

    try:
        if not query("SELECT 1 FROM model_calls LIMIT 1"):
            return
        connection.info["poll_plan_measured"] = True
        if connection.dialect.name == "sqlite":
            print(
                "POLL SQLite plan", query("EXPLAIN QUERY PLAN " + statement, parameters)
            )
            print("POLL SQLite ms per SELECT", measure())
            return

        print("POLL PostgreSQL JIT available", query("SELECT pg_jit_available()"))
        for setting in (
            "jit",
            "jit_above_cost",
            "log_min_duration_statement",
            "auto_explain.log_min_duration",
            "auto_explain.log_analyze",
            "auto_explain.log_timing",
            "auto_explain.log_parameter_max_length",
        ):
            print("POLL PostgreSQL setting", setting, query("SHOW " + setting))
        print(
            "POLL statistics rows",
            query("""
            SELECT count(*) FROM pg_stats
            WHERE schemaname = current_schema()
            AND tablename IN ('model_calls', 'usage_events')
        """),
        )
        for jit in ("on", "off", "forced"):
            cursor.execute(f"SET LOCAL jit = {'off' if jit == 'off' else 'on'}")
            if jit == "forced":
                cursor.execute("SET LOCAL jit_above_cost = 0")
            [(plan,)] = query(
                "EXPLAIN (ANALYZE, BUFFERS, SETTINGS, FORMAT JSON) " + statement,
                parameters,
            )
            print("POLL PostgreSQL", jit, json.dumps(plan))
            print("POLL PostgreSQL", jit, "ms per SELECT", measure())
        cursor.execute("SET LOCAL jit TO DEFAULT")
        cursor.execute("SET LOCAL jit_above_cost TO DEFAULT")
    finally:
        cursor.close()


def pytest_configure():
    event.listen(Engine, "after_cursor_execute", probe)
