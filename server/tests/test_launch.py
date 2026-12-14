import asyncio
import errno
import json
import os
import secrets
import site
import socket
import sqlite3
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable, Iterator
from contextlib import closing, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from alembic.runtime.migration import MigrationContext
from sqlalchemy.engine import Connection

from app import launch, launch_backup, launch_server
from app.api import meta
from app.core.config import Settings
from app.core.crypto import generate_master_key, master_keyring
from app.db.migrations import runner as migrations
from app.db.migrations.runner import command, migration_plan
from app.db.session import make_engine
from app.launch_config import LaunchConfig, configure
from app.launch_files import open_guard, open_private, try_lock, write_private
from app.launch_messages import MESSAGES, EntryNames, LaunchError
from app.launch_restore import _verify_restore
from app.launch_server import Instance
from tests.extension_sample import SampleExtension
from tests.test_extension_loader import install


async def test_disconnect_log_keeps_transport_details_off_the_console(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    loop = asyncio.get_running_loop()
    previous = loop.get_exception_handler()
    with launch_server._log_disconnects(tmp_path):
        loop.call_exception_handler(
            {"exception": ConnectionResetError("fixture details")}
        )
    assert loop.get_exception_handler() is previous
    assert capsys.readouterr().err == ""
    assert (tmp_path / "launcher.log").read_text("utf-8") == (
        "Browser connection closed (ConnectionResetError)\n"
    )


@pytest.fixture
def home(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    replace_extension_entry_points: pytest.MonkeyPatch,
) -> Iterator[Path]:
    original = {
        key: value for key, value in os.environ.items() if key.startswith("INKSTAGE_")
    }
    for key in original:
        monkeypatch.delenv(key)
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setattr("app.launch_messages._language", lambda: "en")
    home = tmp_path / "墨台 test home"
    web = tmp_path / "网页 web"
    web.mkdir()
    (web / "index.html").write_text("<main>Sample app</main>", encoding="utf-8")
    monkeypatch.setenv("INKSTAGE_HOME", str(home))
    monkeypatch.setenv("INKSTAGE_WEB_DIR", str(web))
    monkeypatch.setenv("INKSTAGE_ARGON2_TIME_COST", "1")
    monkeypatch.setenv("INKSTAGE_ARGON2_MEMORY_COST", "8")
    monkeypatch.setenv("INKSTAGE_ARGON2_PARALLELISM", "1")
    try:
        yield home
    finally:
        # Commands export settings in-process here, including keys absent on entry.
        monkeypatch.undo()
        for key in list(os.environ):
            if key.startswith("INKSTAGE_") and key not in original:
                del os.environ[key]
        os.environ.update(original)


def test_source_and_package_layout(
    home: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from app import launch_config

    source = configure()
    assert source.settings.data_dir == home
    monkeypatch.setattr(launch_config, "SERVER_DIR", tmp_path / "program")
    monkeypatch.delenv("INKSTAGE_HOME")
    monkeypatch.setenv("LOCALAPPDATA", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", str(home))
    package = configure()
    assert package.directory == home / "Inkstage" / "config"
    assert package.settings.data_dir == home / "Inkstage" / "data"


@pytest.mark.parametrize(
    ("error", "key"),
    [(ConnectionRefusedError, "startup"), (ValueError, "migration_configuration")],
)
def test_launcher_distinguishes_postgres_connection_and_migration_errors(
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: type[Exception],
    key: str,
) -> None:
    monkeypatch.setenv("INKSTAGE_DATABASE_URL", "postgresql+asyncpg://localhost/sample")
    # Simulate a failure reading the version table without opening a network connection.
    monkeypatch.setattr(
        migrations, "make_engine", lambda _: make_engine("sqlite+aiosqlite://")
    )

    def fail(self: MigrationContext) -> tuple[str, ...]:
        assert isinstance(self.connection, Connection)
        raise error("invented connection details")

    monkeypatch.setattr(MigrationContext, "get_current_heads", fail)
    with pytest.raises(LaunchError) as failure:
        launch_backup.prepare_database(configure().settings, None)
    assert failure.value.key == key
    assert "invented connection details" not in str(failure.value.values)


def test_master_key_cases(
    home: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = configure()
    path = config.directory / "master.key"
    original = config.settings.master_keys
    assert original
    master_keyring(original)
    assert configure().settings.master_keys == original
    assert original not in capsys.readouterr().out
    assert config.database
    database = _database(config)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("CREATE TABLE sample_work (value TEXT)")
        connection.execute("INSERT INTO sample_work VALUES ('invented')")
    path.unlink()
    other = configure().settings.master_keys
    assert other and other != original
    output = capsys.readouterr().out
    assert other not in output and MESSAGES["en"]["lost_key"] in output

    write_private(path, b"invalid", replace=True)
    with pytest.raises(LaunchError, match="bad_key_file"):
        configure()
    with open_private(path) as stream:
        assert stream.read() == b"invalid"
    saved_key = path.rename(path.with_suffix(".saved"))
    replacement = configure().settings.master_keys
    assert replacement and replacement not in {original, other}
    assert saved_key.read_bytes() == b"invalid"
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT value FROM sample_work").fetchall() == [
            ("invented",)
        ]

    supplied = generate_master_key()
    monkeypatch.setenv("INKSTAGE_MASTER_KEYS", supplied)
    assert configure().settings.master_keys == supplied
    monkeypatch.setenv("INKSTAGE_MASTER_KEYS", "invalid")
    with pytest.raises(LaunchError, match="bad_key_env"):
        configure()


def test_refuse_key_with_unverified_access(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = configure()
    key = config.directory / "master.key"
    monkeypatch.setattr(
        "app.launch_files._check_access",
        lambda _: pytest.fail("The launcher resolved a different key file"),
    )

    # A regular file with a data-reading failure must never be replaced.
    def unreadable(_path: Path) -> Any:
        raise PermissionError

    monkeypatch.setattr("app.launch_config.open_private", unreadable)
    monkeypatch.setattr("app.launch_config.open_for_repair", unreadable)
    before = key.stat()
    with pytest.raises(LaunchError, match="bad_key_file"):
        configure()
    after = key.stat()
    assert (before.st_ino, before.st_size) == (after.st_ino, after.st_size)


def test_reject_key_with_default_permissions(home: Path) -> None:
    config = configure()
    path = config.directory / "master.key"
    path.unlink()
    path.write_text("invalid", encoding="ascii")
    if os.name != "nt":
        path.chmod(0o644)
    with pytest.raises(PermissionError), open_private(path):
        pytest.fail("An unprotected file was opened")


def test_configuration_and_missing_web(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("INKSTAGE_PUBLIC_URL", "https://localhost:8443")
    monkeypatch.setenv("INKSTAGE_DATA_DIR", str(home / "别的资料"))
    config = configure()
    assert config.settings.allowed_origins == ("https://localhost:8443",)
    assert config.settings.cookie_secure
    config.export()
    assert os.environ["INKSTAGE_PUBLIC_URL"] == "https://localhost:8443"
    assert os.environ["INKSTAGE_WEB_DIR"]
    assert not Settings().docs_enabled
    assert Settings().database_url == config.settings.database_url
    monkeypatch.setenv("INKSTAGE_WEB_DIR", str(home / "missing"))
    assert launch.main(["start", "--no-browser"]) == 1
    assert MESSAGES["en"]["web"] in capsys.readouterr().out
    assert config.database and not config.database.exists()


def test_non_loopback_bind_requires_explicit_public_url(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("INKSTAGE_HOST", "0.0.0.0")
    assert launch.main(["start", "--no-browser"]) == 1
    assert MESSAGES["en"]["network_public_url"] in capsys.readouterr().out


def test_set_outbound_proxy(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    config = configure(load_keys=False)
    path = config.directory / "launch.toml"
    path.write_text("port = 47602\n# local settings\n", encoding="utf-8")
    display = "http://127.0.0.1:7890"
    for entry in ("127.0.0.1:7890", " http：／／127.0.0.1：7890 "):
        monkeypatch.setattr(
            launch.getpass, "getpass", lambda _prompt, value=entry: value
        )
        assert launch.main(["set-proxy"]) == 0
        assert tomllib.loads(path.read_text("utf-8"))["outbound_proxy"] == display + "/"
        assert MESSAGES["en"]["proxy_saved"].format(address=display) in (
            capsys.readouterr().out
        )
    previous = path.read_bytes()
    for entry, error in (
        ("SoCkS5://127.0.0.1:7891", "proxy_socks"),
        ("127.0.0.1:7890/path", "proxy_invalid"),
    ):
        monkeypatch.setattr(
            launch.getpass, "getpass", lambda _prompt, value=entry: value
        )
        assert launch.main(["set-proxy"]) == 1
        assert MESSAGES["en"][error] in capsys.readouterr().out
        assert path.read_bytes() == previous
    address = "http://sample:invented@127.0.0.1:7890"
    monkeypatch.setattr(launch.getpass, "getpass", lambda _prompt: address)
    assert launch.main(["set-proxy"]) == 0
    content = path.read_text(encoding="utf-8")
    assert "# local settings" in content
    assert tomllib.loads(content)["outbound_proxy"] == address + "/"
    config = configure(load_keys=False)
    assert config.port == 47602
    assert "invented" not in repr(config)
    output = capsys.readouterr().out
    assert MESSAGES["en"]["proxy_saved"].format(address=display) in output
    assert "sample" not in output
    assert "invented" not in output
    config.export()
    assert os.environ["INKSTAGE_OUTBOUND_PROXY"] == address + "/"
    monkeypatch.setenv("INKSTAGE_OUTBOUND_PROXY", "https://proxy.example.test:8000")
    assert str(configure(load_keys=False).settings.outbound_proxy) == (
        "https://proxy.example.test:8000/"
    )
    monkeypatch.delenv("INKSTAGE_OUTBOUND_PROXY")
    monkeypatch.setattr(launch.getpass, "getpass", lambda _prompt: "")
    assert launch.main(["set-proxy"]) == 0
    assert MESSAGES["en"]["proxy_off"] in capsys.readouterr().out
    assert configure(load_keys=False).settings.outbound_proxy is None


def test_port_question(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with launch_server._bind("127.0.0.1", 0) as taken:
        taken.listen()
        port = taken.getsockname()[1]
        config = configure()
        config.port = port
        local = config.directory / "launch.toml"
        local.write_text(f"port = {port}\nproxy = true\n", encoding="utf-8")
        monkeypatch.setattr("builtins.input", lambda _: "no")
        assert launch_server._listener(config) is None
        assert configure().port == port
        monkeypatch.setattr("builtins.input", lambda _: "yes")
        listener = launch_server._listener(config)
        assert listener is not None
        with listener:
            alternate = listener.getsockname()[1]
            assert alternate > port
            assert config.settings.public_origin == f"http://127.0.0.1:{alternate}"
            assert config.settings.allowed_origins == (config.settings.public_origin,)
        assert tomllib.loads(local.read_text("utf-8"))["proxy"] is True
        assert configure().port == alternate


def _database(config: LaunchConfig) -> Path:
    assert config.database is not None
    launch_backup.prepare_database(config.settings, config.database)
    return config.database


def test_daily_and_manual_backup_of_live_wal(
    home: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = configure()
    database = _database(config)
    with closing(sqlite3.connect(database)) as source:
        source.execute("PRAGMA journal_mode=WAL")
        source.execute("CREATE TABLE sample (value TEXT)")
        source.execute("INSERT INTO sample VALUES ('invented')")
        source.commit()
        copies = config.settings.data_dir / "backups"
        launch_backup.prepare_database(config.settings, database)
        launch_backup.prepare_database(config.settings, database)
        (fresh,) = copies.glob("*.db")
        timestamp = (datetime.now(UTC) - timedelta(days=2)).strftime(
            launch_backup._DATE
        )
        old = fresh.with_name(
            fresh.name.replace(fresh.name.split("-")[2], timestamp, 1)
        )
        fresh.rename(old)
        launch_backup.prepare_database(config.settings, database)
        assert len(list(copies.glob("*.db"))) == 2
        manual = tmp_path / "备份 copies"
        assert launch.main(["backup", "--to", str(manual)]) == 0
        with closing(sqlite3.connect(next(manual.glob("*.db")))) as copy:
            assert copy.execute("SELECT value FROM sample").fetchone() == ("invented",)
        assert not list(manual.glob("*.key"))
        assert launch.main(["backup", "--to", str(manual), "--include-key"]) == 0
        with open_private(next(manual.glob("*.key"))) as stream:
            master_keyring(stream.read().decode("ascii").strip())


def test_newer_database_is_untouched(home: Path) -> None:
    config = configure()
    database = _database(config)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("UPDATE alembic_version SET version_num = 'future'")
    before = database.read_bytes()
    with pytest.raises(LaunchError, match="newer"):
        launch_backup.prepare_database(config.settings, database)
    assert database.read_bytes() == before
    assert not (config.settings.data_dir / "backups").exists()


def test_failed_pre_migration_copy_and_crash(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = configure()
    database = config.database
    assert database is not None
    migration = migration_plan(config.settings, ())[0]
    command.upgrade(migration.config, "0011")
    before = database.read_bytes()
    folder = config.settings.data_dir / "backups"
    good = launch_backup.write_backup(database, folder)
    original = good.read_bytes()

    def disk_full(_fd: int) -> None:
        raise OSError(errno.ENOSPC, "disk full")

    def migration_not_run(*_args: Any) -> None:
        pytest.fail("Migration ran after write failure")

    with monkeypatch.context() as patch:
        patch.setattr("app.launch_backup.os.fsync", disk_full)
        patch.setattr("app.db.migrations.runner.command.upgrade", migration_not_run)
        with pytest.raises(LaunchError, match="backup_failed"):
            launch_backup.prepare_database(config.settings, database)
    assert set(folder.iterdir()) == {good}
    assert good.read_bytes() == original
    assert database.read_bytes() == before

    class Crash(BaseException):
        pass

    def crash(*_args: Any) -> None:
        raise Crash

    with monkeypatch.context() as patch:
        patch.setattr("app.db.migrations.runner.command.upgrade", crash)
        with pytest.raises(Crash):
            launch_backup.prepare_database(config.settings, database)
    assert len(list(folder.glob("*.db"))) == 2
    assert database.read_bytes() == before

    def fail_migration(*_args: Any) -> None:
        raise RuntimeError("dummy migration failure")

    with monkeypatch.context() as patch:
        patch.setattr("app.db.migrations.runner.command.upgrade", fail_migration)
        with pytest.raises(LaunchError, match="migration_copy") as failed:
            launch_backup.prepare_database(config.settings, database)
        copy = failed.value.values["path"]
        assert isinstance(copy, Path) and copy.is_file() and copy != good
        assert database.read_bytes() == before and good.read_bytes() == original

    launch_backup.prepare_database(config.settings, database)
    assert database.read_bytes() != before and good.read_bytes() == original


@pytest.mark.parametrize("core_pending", [False, True])
def test_extension_upgrade_backup_and_restore(
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    core_pending: bool,
    replace_extension_entry_points: pytest.MonkeyPatch,
) -> None:
    config = configure()
    database = config.database
    assert database is not None
    core = migration_plan(config.settings, ())[0]
    command.upgrade(core.config, "0022" if core_pending else "head")

    sample = SampleExtension()
    directory = Path(__file__).with_name("extension_data_migrations")
    monkeypatch.setattr(sample, "migrations", lambda: directory)
    install(replace_extension_entry_points, sample)
    upgrade = command.upgrade

    def fail_extension(config: Any, revision: str) -> None:
        if config.attributes.get("extension_name") == "sample":
            with closing(sqlite3.connect(database)) as connection:
                versions = connection.execute("SELECT version_num FROM alembic_version")
                assert {row[0] for row in versions} == core.heads
            raise RuntimeError("Invented migration failure")
        upgrade(config, revision)

    with monkeypatch.context() as patch:
        patch.setattr(command, "upgrade", fail_extension)
        with pytest.raises(LaunchError, match="extension_migration_copy") as failed:
            launch_backup.prepare_database(config.settings, database)
    backup = failed.value.values["path"]
    assert failed.value.values["name"] == "sample"
    assert backup.is_file()
    with closing(sqlite3.connect(backup)) as connection:
        assert launch_backup._revisions(connection) == (
            ("0022",) if core_pending else tuple(core.heads)
        )
        assert "alembic_version_x_sample" not in launch_backup._tables(connection)
    _verify_restore(config, backup, backup)

    launch_backup.prepare_database(config.settings, database)
    with closing(sqlite3.connect(database)) as connection, connection:
        assert connection.execute(
            "SELECT version_num FROM alembic_version_x_sample"
        ).fetchone() == ("0001",)
        connection.execute("UPDATE alembic_version_x_sample SET version_num = 'future'")
    with pytest.raises(LaunchError, match="extension_newer"):
        launch_backup.prepare_database(config.settings, database)
    restore_copy = config.settings.data_dir / "restore-test.db"
    launch_backup.snapshot_database(database, restore_copy)
    with pytest.raises(LaunchError, match="extension_newer"):
        _verify_restore(config, restore_copy, restore_copy)
    install(replace_extension_entry_points)
    _verify_restore(config, restore_copy, restore_copy)


def test_prune_retains_seven_valid_copies(home: Path) -> None:
    config = configure()
    database = _database(config)
    folder = config.settings.data_dir / "backups"
    good = [launch_backup.write_backup(database, folder) for _ in range(8)]
    latest = (datetime.now(UTC) + timedelta(days=1)).strftime(launch_backup._DATE)
    bad = folder / f"inkstage-auto-{latest}-base-{'1' * 32}.db"
    bad.write_bytes(b"invalid")
    unrelated = folder / "other.db"
    unrelated.touch()
    launch_backup.prune(folder)
    assert not good[0].exists()
    assert all(path.exists() for path in good[1:])
    assert bad.exists() and unrelated.exists()


def test_prune_keeps_upgrades_separate(home: Path) -> None:
    config = configure()
    database = _database(config)
    folder = home / "backups"
    daily = [launch_backup.write_backup(database, folder) for _ in range(8)]
    upgrades = [
        launch_backup.write_backup(database, folder, kind="upgrade") for _ in range(4)
    ]
    manual = launch_backup.write_backup(database, folder, kind="manual")
    launch_backup.prune(folder)
    assert {entry.path for entry in launch_backup.copies(folder)} == {
        *daily[1:],
        *upgrades[1:],
        manual,
    }


@pytest.mark.parametrize("pin", [False, True])
def test_last_backup_with_work_survives_empty_upgrades(
    tmp_path: Path, pin: bool
) -> None:
    database = tmp_path / "inkstage.db"
    folder = tmp_path / "backups"
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("CREATE TABLE alembic_version (version_num TEXT)")
        connection.execute("INSERT INTO alembic_version VALUES ('0015')")
        connection.execute("CREATE TABLE projects (deleted_at TEXT)")
        connection.execute("INSERT INTO projects VALUES ('2020-01-01')")
    if pin:
        launch_backup.write_backup(database, folder)
    work = launch_backup.write_backup(database, folder, kind="upgrade")
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("DELETE FROM projects")
    launch_backup.write_backup(database, folder)
    if pin:
        launch_backup._pin_backup(folder)
        assert not work.exists()
        work = work.with_name(work.name.replace("-upgrade-", "-kept-", 1))
    upgrades = [
        launch_backup.write_backup(database, folder, kind="upgrade") for _ in range(3)
    ]
    launch_backup.prune(folder)
    assert work.is_file() and launch_backup._verify(work).has_work
    assert all(path.exists() for path in upgrades)


def test_launcher_filenames_are_supplied_by_the_caller(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.launch_messages._language", lambda: "en")
    assert launch.main(["--help"], entries=EntryNames(backup="Sample backup.cmd")) == 0
    assert "Sample backup.cmd --to" in capsys.readouterr().out
    assert launch.main(["--help"]) == 0
    source = capsys.readouterr().out
    assert "python -m app.launch backup --to" in source and ".cmd" not in source


def test_packaged_version_falls_back_to_distribution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(meta, "SERVER_DIR", tmp_path)
    monkeypatch.setattr(meta, "version", {"inkstage-server": "1.2.3"}.__getitem__)
    assert meta.project_version() == "1.2.3"


def test_foreign_pid_and_unrelated_http_server(home: Path) -> None:
    config = configure()
    lock = config.directory / "launch.lock"
    foreign = 4 if os.name == "nt" else 1
    instance = Instance(
        foreign,
        "127.0.0.1",
        47600,
        "http://127.0.0.1:47600",
        secrets.token_urlsafe(32),
        secrets.token_urlsafe(32),
    )
    launch_server._record(lock, instance)
    with open_guard(config.directory / "launch.guard") as guard:
        # An OS PID, alive or dead, has no bearing on lock ownership.
        assert try_lock(guard)
        with open_guard(config.directory / "launch.guard") as second:
            assert not try_lock(second)
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            headers={launch_server._PROOF: request.headers[launch_server._CHALLENGE]},
            json={"token": None, "version": "sample"},
        )
    )
    with httpx.Client(transport=transport) as client:
        assert not launch_server._reopen(lock, False, client)


_START = r"""
import hashlib
import os
import signal
import sys
import threading
import webbrowser

from app.core.config import Settings
from app import launch_messages, launch_server
from app.extensions import loader
from app.launch import main
from app.launch_server import _Server

Settings.model_config["env_file"] = None
loader.entry_points = lambda **_: ()
launch_messages._language = lambda: "en"
original = _Server.startup
original_record = launch_server._record
serving = False

async def startup(self, sockets=None):
    global serving
    serving = True

    def stop():
        if sys.stdin.readline() == "stop\n":
            signal.raise_signal(signal.SIGINT)

    threading.Thread(target=stop, daemon=True).start()
    await original(self, sockets)

def browser(url):
    assert "INKSTAGE_MASTER_KEYS" not in os.environ
    assert "INKSTAGE_SETUP_TOKEN" not in os.environ
    prefix, _, fragment = url.partition("#")
    print("BROWSER", prefix, hashlib.sha256(fragment.encode()).hexdigest(), flush=True)
    if serving:
        # A browser handler that never returns must not hold up shutdown.
        threading.Event().wait()
    return True

def record(path, instance):
    try:
        original_record(path, instance)
    except PermissionError:
        path.with_name("record-blocked").touch()
        raise

_Server.startup = startup
launch_server._record = record
webbrowser.open = browser
sys.exit(main(["start"]))
"""


def _wait[T](
    description: str, check: Callable[[], T | None], *processes: subprocess.Popen[str]
) -> T:
    # Windows can take substantially longer to import and migrate under load.
    # Healthy children finish each wait as soon as the requested state is visible.
    timeout = 240 if sys.platform == "win32" else 70
    limit = time.monotonic() + timeout
    while time.monotonic() < limit:
        exits = [process.poll() for process in processes]
        if all(code is not None for code in exits):
            pytest.fail(f"Launcher exited before {description}. Exit codes: {exits}")
        value = check()
        if value is not None:
            return value
        time.sleep(0.1)
    pytest.fail(f"Launcher did not reach {description} within {timeout} seconds")


def _ready_instance(
    lock: Path, public: str, *processes: subprocess.Popen[str]
) -> Instance:
    pids = {process.pid for process in processes}
    with httpx.Client(
        base_url=public, headers={"Origin": public}, trust_env=False, timeout=2
    ) as client:

        def check() -> Instance | None:
            state = launch_server._read_instance(lock)
            if state is not None and state.pid in pids:
                with suppress(httpx.HTTPError):
                    if client.get("/api/health").status_code == 200:
                        return state
            return None

        return _wait("HTTP readiness and instance publication", check, *processes)


def test_simultaneous_starts_setup_and_restart(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = configure(load_keys=False)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    public = f"http://127.0.0.1:{port}"
    monkeypatch.setenv("INKSTAGE_PORT", str(port))
    monkeypatch.setenv("INKSTAGE_PUBLIC_URL", f"http://localhost:{port}")
    monkeypatch.setenv("INKSTAGE_ALLOWED_ORIGINS", json.dumps([public]))
    monkeypatch.setenv("INKSTAGE_COOKIE_SECURE", "true")
    lock = config.directory / "launch.lock"
    environment = {**os.environ, "PYTHONUTF8": "1"}
    executable = sys.executable
    if sys.platform == "win32":
        # Skip the venv redirector so the Popen PID is the one holding the lock.
        executable = sys._base_executable
        environment["PYTHONPATH"] = os.pathsep.join(site.getsitepackages())
    create = [executable, "-u", "-c", _START]
    processes: dict[subprocess.Popen[str], Path] = {}

    def spawn() -> subprocess.Popen[str]:
        log = home / f"launcher-{len(processes)}.log"
        with log.open("w", encoding="utf-8") as output:
            process = subprocess.Popen(
                create,
                stdin=subprocess.PIPE,
                stdout=output,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                env=environment,
            )
        processes[process] = log
        return process

    def stop(process: subprocess.Popen[str]) -> str:
        process.communicate("stop\n", timeout=30)
        assert process.returncode == 0
        assert not lock.exists()
        return processes[process].read_text("utf-8")

    try:
        lock.write_text('{"pid": 4}', encoding="ascii")
        first, second = spawn(), spawn()

        instance = _ready_instance(lock, public, first, second)
        primary, duplicate = (
            (first, second) if instance.pid == first.pid else (second, first)
        )
        duplicate.communicate(timeout=90)
        duplicate_output = processes[duplicate].read_text("utf-8")
        if duplicate.returncode == 1:
            # A slow first start can exceed the second window's built-in wait.
            # After readiness, retrying must reopen the same setup session.
            assert MESSAGES["en"]["starting"] in duplicate_output
            duplicate = spawn()
            duplicate.communicate(timeout=90)
            duplicate_output = processes[duplicate].read_text("utf-8")
        assert duplicate.returncode == 0
        assert "BROWSER http://localhost:" in duplicate_output
        assert "setup_token" not in json.loads(lock.read_bytes())

        with httpx.Client(
            base_url=public, headers={"Origin": public}, trust_env=False
        ) as client:
            assert client.get("/api/meta").json()["network_password"] is False
            canonical = {"Host": f"localhost:{port}"}
            assert client.get("/docs", headers=canonical).status_code == 404
            assert client.get("/redoc", headers=canonical).status_code == 404
            assert client.get("/openapi.json", headers=canonical).status_code == 200
            alias = client.get("/")
            assert alias.status_code == 307
            assert alias.headers["location"] == f"http://localhost:{port}/"

        def handoff(state: Instance, client: httpx.Client) -> str:
            reply = launch_server.request_handoff(state, client)
            assert reply is not None and reply[0] is not None
            return reply[0]

        with httpx.Client(
            base_url=public, headers={"Origin": public}, trust_env=False
        ) as client:
            token = handoff(instance, client)
            started = client.post("/api/local/session", json={"token": token})
            assert started.status_code == 200
            client.headers["X-Inkstage-Session-Key"] = started.json()["session_key"]
            user = client.get(
                "/api/current-user",
                headers={"Cookie": started.headers["set-cookie"].split(";")[0]},
            ).json()["id"]
            cookie_name = next(iter(client.cookies))
            output = stop(primary)
            assert "BROWSER http://localhost:" in output
            assert MESSAGES["en"]["origins"] in output
            assert MESSAGES["en"]["cookies"] in output
            assert token not in output + duplicate_output

            restarted = spawn()
            restarted_instance = _ready_instance(lock, public, restarted)
            assert handoff(restarted_instance, client) != token
            # The configured Secure cookie is not sent on loopback HTTP by HTTPX.
            assert client.get("/api/current-user").status_code == 401
            stop(restarted)

        reset_value = secrets.token_urlsafe(16)
        monkeypatch.setattr("app.launch.getpass.getpass", lambda _: reset_value)
        assert launch.main(["reset-password"]) == 0
        migrated = spawn()
        ready = _ready_instance(lock, public, migrated)
        with httpx.Client(
            base_url=public, headers={"Origin": public}, trust_env=False
        ) as client:
            token = handoff(ready, client)
            result = client.post("/api/local/session", json={"token": token})
            assert result.status_code == 200 and result.json()["challenge"]
            opened = client.post(
                "/api/local/session/password",
                json={"challenge": result.json()["challenge"], "password": reset_value},
            )
            assert opened.status_code == 200
            assert next(iter(client.cookies)) == cookie_name
            profile = client.get(
                "/api/current-user",
                headers={
                    "X-Inkstage-Session-Key": opened.json()["session_key"],
                    "Cookie": f"{cookie_name}={client.cookies[cookie_name]}",
                },
            )
            assert profile.json()["id"] == user
        stop(migrated)
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
            with suppress(subprocess.TimeoutExpired):
                process.communicate(timeout=5)
