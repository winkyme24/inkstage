import asyncio
import ctypes
import errno
import hmac
import ipaddress
import json
import logging
import os
import secrets
import signal
import socket
import sys
import time
import webbrowser
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass, field, replace
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import Event, Thread
from typing import Any
from urllib.parse import quote

import httpx
import uvicorn
from pydantic import ValidationError
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import Message, Receive, Scope, Send

from app.api.meta import VERSION
from app.core.config import Settings
from app.db.session import make_engine, make_session_factory
from app.extensions.loader import LoadedExtension
from app.launch_backup import prepare_database, prune
from app.launch_config import LaunchConfig, save_port
from app.launch_files import open_guard, open_private, try_lock, write_private
from app.launch_messages import LaunchError, message, say
from app.launch_restore import deliberate_empty_start, finish_restore, has_safety_copy
from app.services.accounts import accounts_exist

_CHALLENGE = "X-Inkstage-Launcher-Challenge"
_PROOF = "X-Inkstage-Launcher-Proof"
_TIMEOUT = 45
_SETUP_MARKER = "setup-completed"


@dataclass(frozen=True)
class Instance:
    pid: int
    host: str
    port: int
    public_url: str
    proof_key: str = field(repr=False)
    setup_token: str | None = field(repr=False)
    build_id: str | None = None

    @property
    def probe_url(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"http://{host}:{self.port}"


def _record(path: Path, instance: Instance) -> None:
    write_private(path, json.dumps(asdict(instance)).encode("ascii"), replace=True)


def _record_setup(path: Path) -> None:
    if not path.exists():
        with suppress(FileExistsError):
            write_private(path, b"1\n")


def _read_instance(path: Path) -> Instance | None:
    try:
        with open_private(path) as stream:
            fields = json.loads(stream.read(8192))
        instance = Instance(**fields)
        ipaddress.ip_address(instance.host)
        url = Settings.model_validate({"public_url": instance.public_url}).public_origin
        if (
            type(instance.pid) is int
            and instance.pid > 0
            and type(instance.port) is int
            and 1 <= instance.port <= 65535
            and url == instance.public_url
            and len(instance.proof_key) == 43
            and (instance.setup_token is None or len(instance.setup_token) == 43)
        ):
            return instance
    except (OSError, TypeError, ValueError, ValidationError):
        pass
    return None


def _proof(key: str, challenge: str) -> str:
    return hmac.digest(key.encode(), challenge.encode(), "sha256").hex()


def _setup_required(response: httpx.Response, key: str, challenge: str) -> bool | None:
    if response.status_code != 200 or not hmac.compare_digest(
        response.headers.get(_PROOF, "").encode(), _proof(key, challenge).encode()
    ):
        return None
    try:
        setup = response.json()["setup_required"]
    except (ValueError, KeyError, TypeError):
        return None
    return setup if isinstance(setup, bool) else None


def _open_browser(instance: Instance, setup_required: bool, no_browser: bool) -> None:
    if no_browser:
        return
    url = instance.public_url
    if setup_required and instance.setup_token:
        url += f"/setup#token={quote(instance.setup_token, safe='')}"
    try:
        if webbrowser.open(url):
            return
    except (OSError, webbrowser.Error):
        pass
    say("browser")


def _clear_browser_secrets() -> None:
    os.environ.pop("INKSTAGE_MASTER_KEYS", None)
    os.environ.pop("INKSTAGE_SETUP_TOKEN", None)
    os.environ.pop("INKSTAGE_OUTBOUND_PROXY", None)


def _reopen(
    path: Path, no_browser: bool, client: httpx.Client, build_id: str | None = None
) -> bool:
    instance = _read_instance(path)
    if instance is None:
        return False
    challenge = secrets.token_urlsafe()
    try:
        response = client.get(
            f"{instance.probe_url}/api/meta", headers={_CHALLENGE: challenge}
        )
    except httpx.HTTPError:
        return False
    setup_required = _setup_required(response, instance.proof_key, challenge)
    if setup_required is None:
        return False
    if instance.build_id != build_id or response.json().get("version") != VERSION:
        raise LaunchError("running_other_version")
    say("running", url=instance.public_url)
    _clear_browser_secrets()
    _open_browser(instance, setup_required, no_browser)
    return True


def _bind(host: str, port: int, *, loopback_only: bool = False) -> socket.socket:
    family, kind, proto, _, address = socket.getaddrinfo(
        host, port, type=socket.SOCK_STREAM
    )[0]
    if loopback_only and not ipaddress.ip_address(address[0]).is_loopback:
        raise LaunchError("network_public_url")
    sock = socket.socket(family, kind, proto)
    try:
        if sys.platform == "win32":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(address)
        sock.listen()
        return sock
    except BaseException:
        sock.close()
        raise


def _listener(config: LaunchConfig) -> socket.socket | None:
    loopback_only = not config.public_url_override
    try:
        return _bind(config.host, config.port, loopback_only=loopback_only)
    except OSError as exc:
        # An exclusive Windows listener may report WSAEACCES for a busy port.
        if exc.errno not in {errno.EADDRINUSE, 10048, 10013} and getattr(
            exc, "winerror", 0
        ) not in {10048, 10013}:
            raise LaunchError("bind") from None
    public = config.settings.public_url
    if "INKSTAGE_PORT" in os.environ or (
        config.public_url_override
        and public is not None
        and public.host in {config.host, "localhost", "127.0.0.1", "[::1]"}
        and public.port == config.port
    ):
        raise LaunchError(
            "fixed_port", port=config.port, path=config.directory / "launch.toml"
        )
    for port in range(config.port + 1, min(config.port + 101, 65536)):
        try:
            candidate = _bind(config.host, port, loopback_only=loopback_only)
        except OSError:
            continue
        try:
            try:
                answer = input(message("port", old=config.port, new=port))
            except EOFError:
                answer = ""
            if answer.strip().casefold() not in {"y", "yes", "是"}:
                candidate.close()
                say("port_declined")
                return None
            save_port(config, port)
            config.set_port(port)
            return candidate
        except BaseException:
            candidate.close()
            raise
    raise LaunchError("bind")


async def _needs_setup(settings: Settings) -> bool:
    assert settings.database_url is not None
    engine = make_engine(settings.database_url)
    try:
        async with make_session_factory(engine)() as session:
            return not await accounts_exist(session)
    finally:
        await engine.dispose()


class _Server(uvicorn.Server):
    @contextmanager
    def capture_signals(self) -> Iterator[None]:
        # Keep ownership of shutdown until the lifespan and launcher cleanup return.
        signals: tuple[signal.Signals, ...] = (signal.SIGINT, signal.SIGTERM)
        if sys.platform == "win32":
            signals += (signal.SIGBREAK,)
        originals = {sig: signal.signal(sig, self.handle_exit) for sig in signals}
        try:
            yield
        finally:
            for sig, original in originals.items():
                signal.signal(sig, original)


@contextmanager
def _console_shutdown(server: _Server) -> Iterator[None]:
    if sys.platform != "win32":
        yield
        return
    stopped = Event()

    def close_window(event: int) -> int:
        if event not in {0, 1, 2, 5, 6}:
            return 0
        server.should_exit = True
        if event in {2, 5, 6}:  # Windows may terminate once this callback returns.
            stopped.wait(4)
        return 1

    register = ctypes.windll.kernel32.SetConsoleCtrlHandler
    # Windows can inherit a disabled Ctrl+C from the console process that starts us.
    register(None, False)
    callback = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)(close_window)
    installed = register(callback, True)
    try:
        yield
    finally:
        stopped.set()
        if installed:
            register(callback, False)


async def _serve(
    config: LaunchConfig,
    sock: socket.socket,
    path: Path,
    instance: Instance,
    no_browser: bool,
    extensions: tuple[LoadedExtension, ...],
) -> None:
    from app.main import create_app

    settings = config.settings.model_copy(
        update={"setup_token": os.environ.get("INKSTAGE_SETUP_TOKEN")}
    )
    _clear_browser_secrets()
    application = create_app(settings, extensions=extensions)

    async def handle(scope: Scope, receive: Receive, send: Send) -> None:
        if (
            config.database is not None
            and scope["type"] == "http"
            and scope["path"] == "/api/setup"
            and scope["method"] == "POST"
        ):

            async def complete(event: Message) -> None:
                if event["type"] == "http.response.start" and event["status"] == 201:
                    # Setup commits the account before it sends a success response.
                    marker = config.directory / _SETUP_MARKER
                    try:
                        await asyncio.to_thread(_record_setup, marker)
                    except OSError:
                        say("setup_record_failed", path=marker)
                await send(event)

            await application(scope, receive, complete)
            return
        if scope["type"] != "http" or scope["path"] != "/api/meta":
            await application(scope, receive, send)
            return
        challenge = Headers(scope=scope).get(_CHALLENGE, "")

        async def respond(event: Message) -> None:
            if event["type"] == "http.response.start" and (
                len(challenge) == 43 and challenge.isascii()
            ):
                MutableHeaders(scope=event)[_PROOF] = _proof(
                    instance.proof_key, challenge
                )
            await send(event)

        await application(scope, receive, respond)

    server = _Server(
        uvicorn.Config(
            handle,
            access_log=False,
            log_config=None,
            log_level="critical",
            proxy_headers=config.proxy,
            timeout_graceful_shutdown=2,
        )
    )
    with _console_shutdown(server), _log_disconnects(config.directory):
        await _run_server(server, settings, sock, path, instance, no_browser)


@contextmanager
def _log_disconnects(directory: Path) -> Iterator[None]:
    loop = asyncio.get_running_loop()
    previous = loop.get_exception_handler()
    logger = logging.Logger("inkstage.launcher.disconnect")
    output = _DisconnectLog(
        directory / "launcher.log",
        maxBytes=65536,
        backupCount=1,
        encoding="utf-8",
        delay=True,
    )
    logger.addHandler(output)

    def handle(loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
        if isinstance(context.get("exception"), ConnectionResetError):
            logger.warning("Browser connection closed (ConnectionResetError)")
        elif previous is None:
            loop.default_exception_handler(context)
        else:
            previous(loop, context)

    loop.set_exception_handler(handle)
    try:
        yield
    finally:
        loop.set_exception_handler(previous)
        output.close()


class _DisconnectLog(RotatingFileHandler):
    def handleError(self, record: logging.LogRecord) -> None:
        # A full disk cannot make a transport error spill to the console.
        pass


async def _run_server(
    server: _Server,
    settings: Settings,
    sock: socket.socket,
    path: Path,
    instance: Instance,
    no_browser: bool,
) -> None:
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        async with httpx.AsyncClient(timeout=1, trust_env=False) as client:
            deadline = time.monotonic() + _TIMEOUT
            while not task.done():
                if server.started:
                    try:
                        health = await client.get(f"{instance.probe_url}/api/health")
                        if health.status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                if server.should_exit:
                    return
                if time.monotonic() >= deadline:
                    raise LaunchError("startup", path=settings.data_dir)
                await asyncio.sleep(0.1)
            else:
                if server.should_exit and not server.started:
                    raise LaunchError("startup", path=settings.data_dir)
                await task
                return
            await asyncio.to_thread(
                prune,
                settings.data_dir / "backups",
                stopping=lambda: server.should_exit,
            )
            if server.should_exit:
                return
            await asyncio.to_thread(_record, path, instance)
            say("ready", url=instance.public_url, data=settings.data_dir)
            if not no_browser:
                Thread(
                    target=_open_browser,
                    args=(instance, instance.setup_token is not None, False),
                    daemon=True,
                ).start()
            while instance.setup_token and not task.done():
                await asyncio.sleep(0.25)
                try:
                    challenge = secrets.token_urlsafe()
                    meta = await client.get(
                        f"{instance.probe_url}/api/meta",
                        headers={_CHALLENGE: challenge},
                    )
                except httpx.HTTPError:
                    continue
                if _setup_required(meta, instance.proof_key, challenge) is False:
                    settings.setup_token = None
                    os.environ.pop("INKSTAGE_SETUP_TOKEN", None)
                    try:
                        await asyncio.to_thread(
                            _record, path, replace(instance, setup_token=None)
                        )
                    except PermissionError as exc:
                        # On Windows a reader can block replacement.
                        winerror = getattr(exc, "winerror", None)
                        if os.name != "nt" or winerror not in {5, 32}:
                            raise
                        continue
                    break
        await task
    finally:
        server.should_exit = True
        try:
            await task
        finally:
            await asyncio.to_thread(path.unlink, missing_ok=True)
            settings.setup_token = None
            os.environ.pop("INKSTAGE_SETUP_TOKEN", None)


def _confirm_empty() -> bool:
    if sys.stdin is None or not sys.stdin.isatty():
        return False
    try:
        return input(message("empty_prompt")).strip().casefold() == message(
            "empty_word"
        )
    except EOFError:
        return False


def start(
    config: LaunchConfig,
    no_browser: bool,
    *,
    empty: bool = False,
    build_id: str | None = None,
) -> int:
    path = config.directory / "launch.lock"
    guard_path = config.directory / "launch.guard"
    try:
        guard_file = open_guard(guard_path)
    except OSError:
        raise LaunchError("guard_access", path=guard_path) from None
    with guard_file as guard:
        deadline = time.monotonic() + _TIMEOUT
        with httpx.Client(timeout=0.5, trust_env=False) as client:
            while not try_lock(guard):
                if empty:
                    raise LaunchError("restore_running")
                if _reopen(path, no_browser, client, build_id):
                    return 0
                if time.monotonic() >= deadline:
                    raise LaunchError("starting")
                time.sleep(0.1)
        path.unlink(missing_ok=True)
        if config.database is not None:
            finish_restore(config.database)
        settings = config.settings
        marker = config.directory / _SETUP_MARKER
        assert settings.web_dir is not None
        try:
            with (settings.web_dir / "index.html").open("rb") as index:
                index.read(1)
        except OSError:
            raise LaunchError("web") from None
        listener = _listener(config)
        if listener is None:
            return 1
        with listener:
            host, port, *_ = listener.getsockname()
            ip = ipaddress.ip_address(host)
            if not ip.is_loopback:
                say("network")
            if ip.is_unspecified:
                host = "::1" if ip.version == 6 else "127.0.0.1"
            public = settings.public_origin
            assert settings.public_url and public
            if settings.allowed_origins != (public,):
                say("origins")
            if settings.cookie_secure != (settings.public_url.scheme == "https"):
                say("cookies")
            extensions = prepare_database(
                settings,
                config.database,
                initialize=config.load_keys,
                archive_empty=lambda: deliberate_empty_start(config),
                confirm_empty=_confirm_empty,
                has_safety_copy=lambda: has_safety_copy(config.database),
                setup_completed=config.database is not None and marker.exists(),
                start_empty=empty,
            )
            needs_setup = asyncio.run(_needs_setup(settings))
            if not needs_setup and config.database is not None:
                try:
                    _record_setup(marker)
                except OSError:
                    raise LaunchError("setup_record_failed", path=marker) from None
            token = secrets.token_urlsafe(32) if needs_setup else None
            config.export(token)
            instance = Instance(
                os.getpid(),
                host,
                port,
                public,
                secrets.token_urlsafe(),
                token,
                build_id,
            )
            with suppress(KeyboardInterrupt):
                asyncio.run(
                    _serve(config, listener, path, instance, no_browser, extensions)
                )
    return 0
