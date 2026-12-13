from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ownership import OwnedRepository, read_from_visible
from app.db.models import ModelCall, UsageEvent

APP_DIR = Path(__file__).resolve().parents[2] / "app"


def files_containing(directory: Path, marker: bytes) -> list[str]:
    return sorted(
        path.relative_to(APP_DIR).as_posix()
        for path in directory.rglob("*")
        if path.is_file()
        and "__pycache__" not in path.parts
        and marker in path.read_bytes()
    )


def test_owner_scope_marker_stays_in_ownership_module() -> None:
    offenders = set(files_containing(APP_DIR, b"owner_scope")) - {"core/ownership.py"}
    assert not offenders, f"owner_scope outside core/ownership.py: {sorted(offenders)}"


def test_api_does_not_use_unscoped_access() -> None:
    offenders = files_containing(APP_DIR / "api", b"unscoped(")
    assert not offenders, f"unscoped access under app/api/: {offenders}"


def test_app_does_not_use_legacy_bulk_session_methods() -> None:
    offenders = [
        (path, method.decode("ascii"))
        for method in (
            b"bulk_insert_mappings",
            b"bulk_update_mappings",
            b"bulk_save_objects",
        )
        for path in files_containing(APP_DIR, method)
    ]
    assert not offenders, f"Legacy bulk session methods bypass ownership: {offenders}"


def test_api_and_services_do_not_use_raw_connections() -> None:
    offenders = [
        (path, marker.decode("ascii"))
        for folder in ("api", "services")
        for marker in (b".connection(", b"exec_driver_sql")
        for path in files_containing(APP_DIR / folder, marker)
    ]
    assert not offenders, (
        f"Raw connection access under app/api/ or app/services/: {offenders}"
    )


async def test_composed_read_requires_scoped_owned_sources() -> None:
    async with AsyncSession() as session:
        repository = OwnedRepository(session, ModelCall, uuid4(), true())
        with pytest.raises(RuntimeError, match="requires scoped sources"):
            await read_from_visible(session, lambda source: select(source.c.id))
        with pytest.raises(RuntimeError, match="unscoped owned table"):
            await read_from_visible(
                session,
                lambda source: select(source.c.id, UsageEvent.cost_nusd),
                repository.visible_rows(),
            )
        with pytest.raises(RuntimeError, match="unscoped owned table"):
            await read_from_visible(
                session,
                lambda source: select(source.c.id),
                repository.visible_rows(UsageEvent.call_id == ModelCall.id),
            )
