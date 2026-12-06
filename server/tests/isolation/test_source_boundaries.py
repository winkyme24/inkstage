from pathlib import Path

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
