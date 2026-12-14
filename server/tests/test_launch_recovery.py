import os
import secrets
import shutil
import site
import socket
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event, Thread

import httpx
import pytest

from app import launch_backup
from app.launch_config import configure
from app.launch_files import open_private
from app.launch_server import _read_instance
from tests.test_launch import _START, _database, _ready_instance
from tests.test_launch import home as home

_MAIN = """
import sys
from app import launch_messages
from app.core.config import Settings
from app.launch import main
Settings.model_config["env_file"] = None
launch_messages._language = lambda: "en"
raise SystemExit(main(sys.argv[1:]))
"""


def _command(script: str, *args: str) -> tuple[list[str], dict[str, str]]:
    environment = {**os.environ, "PYTHONUTF8": "1"}
    executable = sys.executable
    if sys.platform == "win32":
        executable = sys._base_executable
        environment["PYTHONPATH"] = os.pathsep.join(site.getsitepackages())
    return [executable, "-u", "-c", script, *args], environment


def _run(
    *args: str, script: str = _MAIN, answer: str = ""
) -> subprocess.CompletedProcess[str]:
    command, environment = _command(script, *args)
    return subprocess.run(
        command,
        env=environment,
        input=answer,
        capture_output=True,
        encoding="utf-8",
        timeout=90,
    )


@pytest.fixture
def public(monkeypatch: pytest.MonkeyPatch) -> str:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    monkeypatch.setenv("INKSTAGE_PORT", str(port))
    return f"http://127.0.0.1:{port}"


@contextmanager
def _running(home: Path, public: str, *args: str, answer: str = "") -> Iterator[None]:
    script = _START.replace('main(["start"])', f"main({['start', *args]!r})")
    if answer:
        script = "import sys\nsys.stdin.isatty = lambda: True\n" + script
    command, environment = _command(script)
    with (home / "startup.log").open("w+", encoding="utf-8") as log:
        process = subprocess.Popen(
            command,
            env=environment,
            stdin=subprocess.PIPE,
            stdout=log,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
        )
        try:
            if answer:
                assert process.stdin is not None
                process.stdin.write(answer)
                process.stdin.flush()
            _ready_instance(home / "config" / "launch.lock", public, process)
            yield
            process.communicate("stop\n", timeout=30)
            assert process.returncode == 0
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)


def _invent_work(database: Path) -> None:
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("CREATE TABLE invented (value BLOB)")
        connection.execute("INSERT INTO invented VALUES (randomblob(4000000))")


@pytest.mark.parametrize("empty_file", [False, True])
def test_real_start_protects_backups_and_requires_empty_choice(
    home: Path, public: str, empty_file: bool
) -> None:
    config = configure()
    database = _database(config)
    _invent_work(database)
    folder = home / "backups"
    good = launch_backup.write_backup(database, folder)
    contents = good.read_bytes()
    database.unlink()
    if empty_file:
        database.touch()

    stopped = _run("start", "--no-browser")
    assert stopped.returncode == 1
    assert ("is empty" if empty_file else "is missing") in stopped.stdout
    assert "Backup date" in stopped.stdout and good.name in stopped.stdout
    assert "python -m app.launch start" in stopped.stdout
    assert ".cmd" not in stopped.stdout
    assert database.exists() == empty_file
    if empty_file:
        assert not database.stat().st_size

    args = ("--no-browser",) if empty_file else ("--empty", "--no-browser")
    with _running(home, public, *args, answer="EMPTY\n" if empty_file else ""):
        (pinned,) = folder.glob("inkstage-kept-*.db")
        assert pinned.read_bytes() == contents
    # A non-pinned, fuller copy must survive many new small snapshots too.
    fuller = folder / pinned.name.replace("-kept-", "-auto-", 1)
    shutil.copyfile(pinned, fuller)
    for _ in range(8):
        launch_backup.write_backup(database, folder)
    with _running(home, public, "--no-browser"):
        assert pinned.read_bytes() == fuller.read_bytes() == contents


@pytest.mark.parametrize("interruption", ["file-key", "environment-key", "schema"])
def test_real_start_retries_an_interrupted_first_start(
    home: Path, public: str, monkeypatch: pytest.MonkeyPatch, interruption: str
) -> None:
    config = configure()
    key = config.directory / "master.key"
    database = config.database
    assert database is not None
    if interruption == "environment-key":
        monkeypatch.setenv("INKSTAGE_MASTER_KEYS", key.read_text("ascii").strip())
        key.unlink()
    elif interruption == "schema":
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute("CREATE TABLE alembic_version (version_num TEXT)")
            connection.execute("CREATE TABLE users (id TEXT)")
            connection.execute("CREATE TABLE projects (id TEXT)")

    with _running(home, public, "--no-browser"):
        with httpx.Client(
            base_url=public, headers={"Origin": public}, trust_env=False
        ) as client:
            assert client.get("/api/meta").json()["setup_required"] is True
        assert not (home / "config" / "setup-completed").exists()
        if interruption == "schema":
            assert list(home.glob("restore-safety-*/restore-safety-*/inkstage.db"))


def test_completed_setup_guards_missing_database_even_without_a_copy(
    home: Path, public: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home.mkdir()
    data = tmp_path / "original data"
    monkeypatch.setenv("INKSTAGE_DATA_DIR", str(data))
    marker = home / "config" / "setup-completed"
    lock = home / "config" / "launch.lock"
    with _running(home, public, "--no-browser"):
        instance = _read_instance(lock)
        assert instance is not None and instance.setup_token
        signup = {
            "token": "invalid",
            "email": "admin@example.test",
            "password": secrets.token_urlsafe(16),
            "display_name": "Sample",
            "locale": "en",
        }
        with httpx.Client(
            base_url=public, headers={"Origin": public}, trust_env=False
        ) as client:
            assert client.post("/api/setup", json=signup).status_code == 403
            assert not marker.exists()
            signup["token"] = instance.setup_token
            assert client.post("/api/setup", json=signup).status_code == 201
        assert marker.is_file()
    assert not (data / "backups").exists()
    moved = data.rename(tmp_path / "moved data")
    stopped = _run("start", "--no-browser")
    assert stopped.returncode == 1
    assert (
        str(data / "inkstage.db") in stopped.stdout and "is missing" in stopped.stdout
    )
    assert "look in another folder" in stopped.stdout and "type EMPTY" in stopped.stdout
    assert not data.exists() and marker.is_file()

    interactive = "import sys\nsys.stdin.isatty = lambda: True\n" + _MAIN
    absent = tmp_path / "missing backup folder"
    wrong_folder = _run("restore", script=interactive, answer=f"{absent}\n")
    assert wrong_folder.returncode == 1
    assert f"The folder {absent} was not found." in wrong_folder.stdout
    restored = _run("restore", script=interactive, answer=f"{moved}\ny\n")
    assert restored.returncode == 0 and "replacement is in place" in restored.stdout
    assert "Restoring a copy also restores its passwords" in restored.stdout
    assert "The passwords from the copy are active" in restored.stdout
    assert "python -m app.launch reset-password" in restored.stdout
    marker.unlink()  # A prior launcher did not write a setup record.
    with _running(home, public, "--no-browser"):
        assert marker.is_file()
        with httpx.Client(
            base_url=public, headers={"Origin": public}, trust_env=False
        ) as client:
            assert client.get("/api/meta").json()["setup_required"] is False

    data.rename(tmp_path / "moved again")
    with _running(home, public, "--no-browser", answer="EMPTY\n"):
        with httpx.Client(
            base_url=public, headers={"Origin": public}, trust_env=False
        ) as client:
            assert client.get("/api/meta").json()["setup_required"] is True
        assert marker.is_file()
        assert "The replacement is in place" not in (home / "startup.log").read_text(
            "utf-8"
        )


def test_real_start_keeps_unversioned_data_with_a_row(home: Path, public: str) -> None:
    config = configure()
    database = config.database
    assert database is not None
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("CREATE TABLE alembic_version (version_num TEXT)")
        connection.execute("CREATE TABLE users (id TEXT)")
        connection.execute("INSERT INTO users VALUES ('sample')")
    before = database.read_bytes()
    result = _run("start", "--no-browser")
    assert result.returncode == 1 and "does not recognize" in result.stdout
    assert database.read_bytes() == before


def test_real_restore_archives_wal_and_resumes_after_interruption(
    home: Path, public: str
) -> None:
    config = configure()
    database = _database(config)
    _invent_work(database)
    folder = home / "backups"
    copy = launch_backup.write_backup(database, folder)
    with _running(home, public, "--no-browser"):
        assert "Close Inkstage" in _run("restore", "--from", str(copy)).stdout

    crash_writer = """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute("PRAGMA journal_mode=WAL")
db.execute("INSERT INTO invented VALUES ('later')")
db.commit()
os._exit(23)
"""
    assert _run(str(database), script=crash_writer).returncode == 23
    wal = database.with_name(database.name + "-wal")
    shm = database.with_name(database.name + "-shm")
    assert wal.is_file() and shm.is_file()

    crash_restore = (
        """
import os
from pathlib import Path
original = Path.rename
def rename(self, target):
    result = original(self, target)
    if target.parent.name.startswith("restore-safety-") and self.name == "inkstage.db":
        os._exit(24)
    return result
Path.rename = rename
"""
        + _MAIN
    )
    interrupted = _run("restore", script=crash_restore, answer="1\n")
    assert interrupted.returncode == 24
    assert "0 projects" in interrupted.stdout and "bytes" in interrupted.stdout
    assert not database.exists() and wal.is_file()
    recovered = _run("restore")
    assert recovered.returncode == 0
    assert "previous files" in recovered.stdout
    assert not wal.exists() and not shm.exists()
    safety = next(home.glob("restore-safety-*/restore-safety-*/inkstage.db"))
    assert safety.with_name("inkstage.db-wal").is_file()
    assert safety.with_name("inkstage.db-shm").is_file()
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT count(*) FROM invented").fetchone() == (1,)
    safety_wal = safety.with_name("inkstage.db-wal")
    original_wal = safety_wal.read_bytes()
    restored_safety = _run("restore", answer="2\n")
    assert restored_safety.returncode == 0
    assert "2. The state before the restore" in restored_safety.stdout
    assert safety_wal.read_bytes() == original_wal
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT count(*) FROM invented").fetchone() == (2,)
    for backup in folder.glob("*.db"):
        backup.unlink()
    database.rename(home / "displaced.db")
    refused = _run("start", "--no-browser")
    assert refused.returncode == 1
    assert "also lists earlier safety folders" in refused.stdout
    assert not database.exists()


def test_real_restore_recovers_a_rollback_journal_in_scratch(home: Path) -> None:
    config = configure()
    database = _database(config)
    _invent_work(database)
    source = launch_backup.write_backup(database, home / "copies", kind="manual")
    crash_writer = """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute("PRAGMA journal_mode=DELETE")
db.execute("PRAGMA cache_size=1")
db.execute("UPDATE invented SET value=randomblob(4100000)")
os._exit(25)
"""
    assert _run(str(source), script=crash_writer).returncode == 25
    journal = source.with_name(source.name + "-journal")
    before = (source.read_bytes(), journal.read_bytes())
    restored = _run("restore", "--from", str(source))
    assert restored.returncode == 0, restored.stdout
    assert (source.read_bytes(), journal.read_bytes()) == before
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT length(value) FROM invented").fetchone() == (
            4_000_000,
        )


def test_real_start_distinguishes_locked_newer_and_damaged(
    home: Path, public: str
) -> None:
    config = configure()
    database = _database(config)
    copy = launch_backup.write_backup(database, home / "backups")
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        locked = _run("start", "--no-browser")
        assert locked.returncode == 1 and "Another program is using" in locked.stdout
        assert "Restore" not in locked.stdout and "newer" not in locked.stdout

    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("UPDATE alembic_version SET version_num = 'future'")
    newer = _run("start", "--no-browser")
    assert newer.returncode == 1 and "needs a newer version" in newer.stdout
    assert "Restore" not in newer.stdout

    database.write_bytes(b"broken SQLite file")
    damaged = _run("start", "--no-browser")
    assert damaged.returncode == 1 and "is damaged" in damaged.stdout
    assert (
        "python -m app.launch restore" in damaged.stdout and copy.name in damaged.stdout
    )
    assert database.read_bytes() == b"broken SQLite file"


def test_real_start_repairs_a_copied_key_and_guard(
    home: Path, public: str, tmp_path: Path
) -> None:
    config = configure()
    _database(config)
    folder = tmp_path / "separate copies"
    saved = _run("backup", "--to", str(folder), "--include-key")
    assert saved.returncode == 0
    (saved_key,) = folder.glob("*.key")
    key = config.directory / "master.key"
    key.unlink()
    shutil.copyfile(saved_key, key)
    guard = config.directory / "launch.guard"
    guard.touch()
    if os.name != "nt":
        key.chmod(0o644)
        guard.chmod(0o644)

    with _running(home, public, "--no-browser"):
        with open_private(key) as actual, open_private(saved_key) as expected:
            assert actual.read() == expected.read()
        with open_private(guard):
            pass
    key.write_bytes(b"invalid")
    assert _run("backup", "--to", str(folder)).returncode == 0
    start = _run("start", "--no-browser")
    assert start.returncode == 1
    assert "move the file to a safe place" in start.stdout
    assert "Your manuscripts will stay in place" in start.stdout
    assert "enter your model keys again" in start.stdout
    unusable_key = key.rename(key.with_suffix(".saved"))
    with _running(home, public, "--no-browser"):
        assert unusable_key.read_bytes() == b"invalid"
        with open_private(key) as replacement, open_private(saved_key) as previous:
            assert replacement.read() != previous.read()


def test_real_busy_backup_ignores_key_and_copies_a_stable_snapshot(
    home: Path, tmp_path: Path
) -> None:
    config = configure()
    database = _database(config)
    with closing(sqlite3.connect(database)) as source:
        source.execute("PRAGMA journal_mode=WAL")
        source.execute("CREATE TABLE busy_copy (payload BLOB)")
        source.executemany(
            "INSERT INTO busy_copy VALUES (randomblob(1000000))", [()] * 32
        )
        source.commit()
    (config.directory / "master.key").write_bytes(b"invalid")
    stopped = Event()

    def write() -> None:
        with closing(sqlite3.connect(database, timeout=4)) as connection:
            while not stopped.wait(0.005):
                with connection:
                    connection.execute(
                        "UPDATE busy_copy SET payload = randomblob(128) WHERE rowid = 1"
                    )

    writer = Thread(target=write)
    writer.start()
    folder = tmp_path / "busy copies"
    try:
        assert _run("backup", "--to", str(folder)).returncode == 0
    finally:
        stopped.set()
        writer.join()
    (copy,) = folder.glob("*.db")
    with closing(sqlite3.connect(copy)) as data:
        assert data.execute("SELECT count(*) FROM busy_copy").fetchone() == (32,)
        assert data.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_integrity_check_rejects_an_unreadable_btree_with_a_readable_schema(
    home: Path,
) -> None:
    config = configure()
    database = _database(config)
    _invent_work(database)
    copy = launch_backup.write_backup(database, home / "backups")
    with closing(sqlite3.connect(copy)) as connection:
        page_size = connection.execute("PRAGMA page_size").fetchone()[0]
        root = connection.execute(
            "SELECT rootpage FROM sqlite_master WHERE name = 'invented'"
        ).fetchone()[0]
    with copy.open("r+b") as stream:
        stream.seek((root - 1) * page_size)
        stream.write(b"\x00")
    with closing(sqlite3.connect(copy)) as connection:
        assert connection.execute(
            "SELECT count(*) FROM alembic_version"
        ).fetchone() == (1,)
    with pytest.raises(sqlite3.DatabaseError):
        launch_backup._verify(copy)
    result = _run("restore", "--from", str(copy))
    assert result.returncode == 1 and "failed verification" in result.stdout
    assert database.is_file()


def test_future_snapshot_does_not_suppress_daily_backup(home: Path) -> None:
    config = configure()
    database = _database(config)
    folder = home / "backups"
    original = launch_backup.write_backup(database, folder)
    future = (datetime.now(UTC) + timedelta(days=20)).strftime(launch_backup._DATE)
    original.rename(
        original.with_name(
            original.name.replace(
                original.name.split("-")[2],
                future,
                1,
            )
        )
    )
    launch_backup.prepare_database(config.settings, database)
    assert len(list(folder.glob("*.db"))) == 2
