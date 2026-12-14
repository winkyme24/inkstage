from collections.abc import Iterator
from contextlib import contextmanager

from alembic import op


@contextmanager
def batch_foreign_keys(
    error: str = "Invalid foreign key after rebuilding a table",
) -> Iterator[None]:
    connection = op.get_bind()
    if connection.dialect.name != "sqlite":
        yield
        return
    # SQLite drops the old parent table during a batch rebuild. Validate the
    # entire database after replacement, including children owned by extensions.
    connection.exec_driver_sql("PRAGMA defer_foreign_keys=ON")
    yield
    if connection.exec_driver_sql("PRAGMA foreign_key_check").first() is not None:
        raise RuntimeError(error)
    connection.exec_driver_sql("PRAGMA defer_foreign_keys=OFF")
