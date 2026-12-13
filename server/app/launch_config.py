import json
import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from pydantic import HttpUrl
from sqlalchemy.engine import make_url

from app.core.config import SERVER_DIR, Settings
from app.core.crypto import MasterKeyError, generate_master_key, master_keyring
from app.launch_backup import sqlite_path
from app.launch_files import open_for_repair, open_private, restrict, write_private
from app.launch_messages import LaunchError, say

DEFAULT_PORT = 47600
DEFAULT_HOST = "127.0.0.1"


@dataclass
class LaunchConfig:
    directory: Path
    settings: Settings
    database: Path | None
    host: str
    port: int
    public_url_override: bool
    origins_override: bool
    proxy: bool

    def load_keys(self, *, create: bool = True) -> None:
        _resolve_keys(self.settings, self.directory, self.database, create=create)

    def set_port(self, port: int) -> None:
        self.port = port
        if not self.public_url_override:
            self.settings.public_url = HttpUrl(f"http://{DEFAULT_HOST}:{port}")
            origin = self.settings.public_origin
            assert origin is not None
            if not self.origins_override:
                self.settings.allowed_origins = (origin,)

    def export(self, setup_token: str | None = None) -> None:
        settings = self.settings
        assert settings.public_origin and settings.web_dir
        os.environ.update(
            INKSTAGE_DATA_DIR=str(settings.data_dir),
            INKSTAGE_DATABASE_URL=str(settings.database_url),
            INKSTAGE_PUBLIC_URL=settings.public_origin,
            INKSTAGE_ALLOWED_ORIGINS=json.dumps(settings.allowed_origins),
            INKSTAGE_COOKIE_SECURE=str(settings.cookie_secure).lower(),
            INKSTAGE_WEB_DIR=str(settings.web_dir),
            INKSTAGE_DOCS_ENABLED="false",
        )
        if settings.master_keys is not None:
            os.environ["INKSTAGE_MASTER_KEYS"] = settings.master_keys
        if settings.outbound_proxy is not None:
            os.environ["INKSTAGE_OUTBOUND_PROXY"] = str(settings.outbound_proxy)
        else:
            os.environ.pop("INKSTAGE_OUTBOUND_PROXY", None)
        if setup_token:
            os.environ["INKSTAGE_SETUP_TOKEN"] = setup_token
        else:
            os.environ.pop("INKSTAGE_SETUP_TOKEN", None)


def _layout() -> tuple[Path, Path, Path]:
    source = (SERVER_DIR.parent / "web/package.json").is_file()
    if home := os.environ.get("INKSTAGE_HOME"):
        root = Path(home).resolve()
    elif source:
        root = (SERVER_DIR / "../data").resolve()
    elif os.name == "nt":
        root = Path(os.environ["LOCALAPPDATA"]) / "Inkstage"
    else:
        root = (
            Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
            / "Inkstage"
        )
    web = SERVER_DIR.parent / "web/dist" if source else SERVER_DIR / "web"
    return root / "config", root if source else root / "data", web


def _validated_key(stream: BinaryIO) -> str:
    data = stream.read(8193)
    if len(data) > 8192:
        raise ValueError
    keys = data.decode("ascii").strip()
    master_keyring(keys)
    return keys


def _read_keys(path: Path) -> str:
    try:
        with open_private(path) as stream:
            return _validated_key(stream)
    except PermissionError:
        with open_for_repair(path) as stream:
            keys = _validated_key(stream)
            restrict(stream)
        say("key_repaired", path=path)
        return keys


def _resolve_keys(
    settings: Settings, directory: Path, database: Path | None, *, create: bool
) -> None:
    if settings.master_keys is not None:
        try:
            master_keyring(settings.master_keys)
        except MasterKeyError:
            raise LaunchError("bad_key_env") from None
        return
    path = directory / "master.key"
    try:
        try:
            keys = _read_keys(path)
        except FileNotFoundError:
            if not create:
                raise LaunchError("key_missing", path=path) from None
            keys = generate_master_key()
            try:
                write_private(path, (keys + "\n").encode("ascii"))
            except FileExistsError:
                keys = _read_keys(path)
            else:
                say(
                    "lost_key"
                    if database is not None and database.exists()
                    else "new_key"
                )
        master_keyring(keys)
        settings.master_keys = keys
    except (OSError, ValueError):
        raise LaunchError("bad_key_file", path=path) from None


def configure(*, load_keys: bool = True, prepare_data: bool = True) -> LaunchConfig:
    directory, data, web = _layout()
    local_file = directory / "launch.toml"
    try:
        with local_file.open("rb") as stream:
            local = tomllib.load(stream)
    except FileNotFoundError:
        local = {}
    except (ValueError, OSError):
        raise LaunchError("config", path=local_file) from None
    try:
        settings = Settings()
        explicit = settings.model_fields_set.copy()
        port = int(os.environ.get("INKSTAGE_PORT", local.get("port", DEFAULT_PORT)))
        if not 1 <= port <= 65535:
            raise ValueError
        host = os.environ.get("INKSTAGE_HOST", local.get("host", DEFAULT_HOST))
        if not isinstance(host, str) or not host:
            raise ValueError
        proxy = local.get("proxy", False)
        if type(proxy) is not bool:
            raise ValueError
        if "outbound_proxy" not in explicit and "outbound_proxy" in local:
            address = local["outbound_proxy"]
            if not isinstance(address, str):
                raise ValueError
            settings.outbound_proxy = Settings.model_validate(
                {"outbound_proxy": address or None}
            ).outbound_proxy
        for field in ("models_file", "pricing_file", "presets_file"):
            candidate = directory / (field.removesuffix("_file") + ".yaml")
            if field not in explicit and candidate.is_file():
                setattr(settings, field, candidate)
        if "data_dir" not in explicit:
            settings.data_dir = (
                directory.parent / local.get("data_dir", data)
            ).resolve()
        if "database_url" not in explicit or settings.database_url is None:
            settings.database_url = (
                f"sqlite+aiosqlite:///{(settings.data_dir / 'inkstage.db').as_posix()}"
            )
        if os.environ.get("INKSTAGE_WEB_DIR") == "":
            raise LaunchError("web")
        if settings.web_dir is None:
            settings.web_dir = web.resolve()
        public_override = "public_url" in explicit or "public_url" in local
        if settings.public_url is None:
            url = local.get("public_url", f"http://{DEFAULT_HOST}:{port}")
            settings.public_url = Settings.model_validate(
                {"public_url": url}
            ).public_url
            if not settings.public_url:
                raise ValueError
            assert settings.public_origin is not None
            if "allowed_origins" not in explicit:
                settings.allowed_origins = (settings.public_origin,)
            if "cookie_secure" not in explicit:
                settings.cookie_secure = settings.public_url.scheme == "https"
        settings.docs_enabled = False
        # The launcher alone generates the per-start token.
        settings.setup_token = None
        database = sqlite_path(settings)
        if database is not None:
            url = make_url(settings.database_url).set(database=database.as_posix())
            settings.database_url = url.render_as_string(hide_password=False)
            if make_url(settings.database_url) != url:
                raise ValueError
    except (TypeError, ValueError):
        raise LaunchError("config", path=local_file) from None
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if prepare_data:
            settings.prepare_data_dir()
    except OSError:
        raise LaunchError("data", path=settings.data_dir) from None
    config = LaunchConfig(
        directory,
        settings,
        database,
        host,
        port,
        public_override,
        "allowed_origins" in explicit,
        proxy,
    )
    if load_keys:
        config.load_keys()
    return config


def save_port(config: LaunchConfig, port: int) -> None:
    _save_local_setting(config.directory / "launch.toml", "port", port)


def save_outbound_proxy(address: str) -> str | None:
    address = address.replace("：", ":").replace("／", "/").strip()
    if address.lower().startswith("socks"):
        raise LaunchError("proxy_socks")
    if address and "://" not in address:
        address = "http://" + address
    try:
        proxy = Settings.model_validate(
            {"outbound_proxy": address or None}
        ).outbound_proxy
    except ValueError:
        raise LaunchError("proxy_invalid") from None
    directory, _, _ = _layout()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    _save_local_setting(
        directory / "launch.toml", "outbound_proxy", str(proxy) if proxy else ""
    )
    if proxy is None:
        return None
    return f"{proxy.scheme}://{proxy.host}:{proxy.port}"


def _save_local_setting(path: Path, name: str, value: str | int) -> None:
    try:
        content = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        content = ""
    # Local settings are top-level. Keep the user's other keys and comments intact.
    assignment = f"{name} = {json.dumps(value, ensure_ascii=False)}"
    content, replaced = re.subn(
        rf"(?m)^[ \t]*{name}[ \t]*=.*$", lambda _: assignment, content, count=1
    )
    if not replaced:
        content = assignment + "\n" + content
    try:
        if tomllib.loads(content).get(name) != value:
            raise ValueError
    except ValueError:
        raise LaunchError("config", path=path) from None
    write_private(path, content.encode("utf-8"), replace=True)
