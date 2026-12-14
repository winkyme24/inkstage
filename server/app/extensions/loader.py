import logging
import re
from collections.abc import AsyncIterator, Iterator, Mapping
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, replace
from functools import partial
from importlib.metadata import entry_points
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI

# FastAPI's private inclusion API can change. On upgrade, recheck effective
# paths, inherited dependencies, and frontend/mount handling in the loader tests.
from fastapi.routing import APIRoute, _IncludedRouter, iter_route_contexts
from pydantic import TypeAdapter
from sqlalchemy import Table
from starlette.convertors import (
    FloatConvertor,
    IntegerConvertor,
    PathConvertor,
    StringConvertor,
    UUIDConvertor,
)

from app.ai.payer import Payer
from app.core.audit import ExtensionAudit
from app.core.auth import get_current_user
from app.core.i18n import load_messages
from app.core.identity import Identity
from app.db import models  # noqa: F401 -- capture core metadata before discovery
from app.db.base import Base
from app.extensions.contract import EXTENSION_API, Core, Extension
from app.extensions.features import FeatureState, Locked

logger = logging.getLogger(__name__)
_NAME = re.compile(r"[a-z][a-z0-9_]*")
_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9.!+_-]*")
_BUILTIN_CONVERTORS = {
    cls: cls.regex
    for cls in (
        FloatConvertor,
        IntegerConvertor,
        PathConvertor,
        StringConvertor,
        UUIDConvertor,
    )
}
_STATES = TypeAdapter(dict[str, FeatureState])
_CORE_TABLES = frozenset(Base.metadata.tables.values())
_METHODS = (
    "routers",
    "features",
    "feature_states",
    "messages",
    "audit_actions",
    "migrations",
    "identity",
    "payers",
    "startup",
    "interrupt_project",
)


@dataclass(frozen=True)
class LoadedExtension:
    extension: Extension
    name: str
    version: str
    feature_names: frozenset[str]
    stores_project_data: bool
    migrations: Path | None
    routers: tuple[APIRouter, ...]
    messages: Mapping[str, Mapping[str, str]]
    identity: Identity | None
    identity_routers: tuple[APIRouter, ...]
    payers: tuple[Payer, ...] = ()
    audit_actions: frozenset[str] = frozenset()

    async def states(self, user: UUID) -> dict[str, FeatureState]:
        try:
            states = await self.extension.feature_states(user)
            if states.keys() != self.feature_names:
                raise ValueError("Feature states must match the declared feature names")
            # Validate the actual wire values, including nested JSON, inside this
            # extension's failure boundary.
            validated = _STATES.validate_json(
                _STATES.dump_json(dict(states), warnings="error")
            )
        except Exception as exc:
            logger.error(
                "Extension %s feature_states failed (class=%s)",
                self.name,
                type(exc).__name__,
            )
            validated = {
                feature: Locked(reason="unavailable") for feature in self.feature_names
            }
        return {f"{self.name}.{feature}": state for feature, state in validated.items()}


class ExtensionLoadError(RuntimeError):
    """A startup failure with a message safe for the server's lifespan log."""


class _InvalidExtension(Exception):
    """A validation failure with a loader-defined message."""


@contextmanager
def _checking(stage: str, name: str | None = None) -> Iterator[None]:
    try:
        yield
    except Exception as exc:
        detail = str(exc) if type(exc) is _InvalidExtension else type(exc).__name__
        subject = f"Extension {name}" if name else "Extension"
        message = f"{subject} {stage} failed: {detail}"
        logger.error("%s", message)
        raise ExtensionLoadError(message) from None


def _check_tables(tables: set[Table], prefixes: tuple[str, ...]) -> None:
    for table in tables:
        if table.schema is not None or not any(
            table.name.startswith(prefix) and len(table.name) > len(prefix)
            for prefix in prefixes
        ):
            raise _InvalidExtension(
                "tables must use their extension's x_{name}_ prefix"
            )
        for key in table.foreign_key_constraints:
            if key.referred_table in _CORE_TABLES and (
                key.ondelete is not None or key.onupdate is not None
            ):
                raise _InvalidExtension(
                    "foreign keys to core tables must omit ON DELETE and ON UPDATE"
                )


def _tables() -> set[Table]:
    return set(Base.metadata.tables.values()) - _CORE_TABLES


def _prefix(name: str) -> str:
    return f"x_{name}_"


def _audit_actions(name: str, actions: frozenset[str]) -> frozenset[str]:
    prefix = f"x.{name}."
    if not isinstance(actions, frozenset) or any(
        not isinstance(action, str)
        or len(action) > 64
        or not action.startswith(prefix)
        or re.fullmatch(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*", action[len(prefix) :])
        is None
        for action in actions
    ):
        raise _InvalidExtension(
            "audit actions must use their extension's x.{name}. prefix"
        )
    return actions


def _extend_messages(
    name: str,
    messages: dict[str, dict[str, str]],
    additions: Mapping[str, Mapping[str, str]],
) -> None:
    if (
        additions.keys() != messages.keys()
        or additions["en"].keys() != additions["zh-CN"].keys()
    ):
        raise _InvalidExtension("messages must have the same keys in en and zh-CN")
    prefix = f"x.{name}."
    for locale, entries in additions.items():
        for code, template in entries.items():
            if (
                not isinstance(code, str)
                or not code.startswith(prefix)
                or code == prefix
            ):
                raise _InvalidExtension("message codes must use the extension's prefix")
            if not isinstance(template, str) or code in messages[locale]:
                raise _InvalidExtension("messages must be strings with unique codes")
            messages[locale][code] = template


def _include_routes(
    app: FastAPI, routers: tuple[APIRouter, ...], *, prefix: str = ""
) -> list[_IncludedRouter]:
    dependencies = [Depends(get_current_user)] if prefix else []
    registered = []
    for router in routers:
        # Extension initialization belongs to startup(core). Including a router
        # during lifespan must not change the lifespan of a later server start.
        lifespan = app.router.lifespan_context
        startup_count = len(app.router.on_startup)
        shutdown_count = len(app.router.on_shutdown)
        start = len(app.routes)
        try:
            app.include_router(router, prefix=prefix, dependencies=dependencies)
        finally:
            app.router.lifespan_context = lifespan
            del app.router.on_startup[startup_count:]
            del app.router.on_shutdown[shutdown_count:]
        for branch in app.routes[start:]:
            if not isinstance(branch, _IncludedRouter):
                raise _InvalidExtension("only FastAPI HTTP routes are supported")
            registered.append(branch)
    return registered


def _check_routes(
    registered: list[_IncludedRouter],
    prefixes: tuple[str, ...],
    exact_paths: tuple[str, ...] = (),
) -> None:
    # FastAPI serves frontend groups separately from ordinary route contexts.
    for registered_branch in registered:
        # A direct change to a router's routes can leave FastAPI's cached
        # contexts stale. Inspect the router as it would be mounted afresh.
        branch = _IncludedRouter(
            registered_branch.original_router, registered_branch.include_context
        )
        if branch.effective_low_priority_routes():
            raise _InvalidExtension("only FastAPI HTTP routes are supported")
        for route in iter_route_contexts([branch]):
            if type(route.original_route) is not APIRoute:
                raise _InvalidExtension("only FastAPI HTTP routes are supported")
            path = route.path
            if (
                path is None
                or (not path.startswith(prefixes) and path not in exact_paths)
                or any(segment in {".", ".."} for segment in path.split("/"))
                or re.search(r"[\\%?#\x00-\x20\x7f]", path)
                or any(
                    _BUILTIN_CONVERTORS.get(type(convertor)) != convertor.regex
                    for convertor in route.param_convertors.values()
                )
            ):
                raise _InvalidExtension("route must stay beneath its API prefix")


def _register_routes(app: FastAPI, item: LoadedExtension) -> list[_IncludedRouter]:
    prefix = f"/api/x/{item.name}"
    registered = _include_routes(app, item.routers, prefix=prefix)
    _check_routes(registered, (f"{prefix}/",))
    return registered


_check_identity_routes = partial(
    _check_routes,
    prefixes=("/api/auth/", "/api/local/"),
    exact_paths=("/api/setup", "/api/me"),
)


def _identity_provider(loaded: tuple[LoadedExtension, ...]) -> LoadedExtension | None:
    providers = [item for item in loaded if item.identity is not None]
    if len(providers) > 1:
        raise _InvalidExtension("at most one extension may supply an identity")
    return next(iter(providers), None)


def discover_extensions() -> tuple[LoadedExtension, ...]:
    loaded: dict[str, LoadedExtension] = {}
    with _checking("discovery"):
        entries = entry_points(group="inkstage.extensions")
    if not entries:
        with _checking("validation"):
            _check_tables(_tables(), ())
        return ()
    app = FastAPI()
    messages = load_messages()
    for entry in entries:
        existing = _tables()
        with _checking("entry-point loading"):
            exported = entry.load()
            extension: Extension = exported() if callable(exported) else exported
            name = getattr(extension, "name", None)
            if not isinstance(name, str) or not _NAME.fullmatch(name):
                raise _InvalidExtension("name must match [a-z][a-z0-9_]*")
        with _checking("validation", name):
            if name in loaded:
                raise _InvalidExtension("duplicate extension name")
            prefix = _prefix(name)
            if any(
                prefix.startswith(_prefix(other)) or _prefix(other).startswith(prefix)
                for other in loaded
            ):
                raise _InvalidExtension("extension table prefixes overlap")
            api = getattr(extension, "api", None)
            if type(api) is not int or api != EXTENSION_API:
                raise _InvalidExtension(
                    f"incompatible API version (expected {EXTENSION_API})"
                )
            version = getattr(extension, "version", None)
            if not isinstance(version, str) or not _VERSION.fullmatch(version):
                raise _InvalidExtension("version must be a version identifier")
            stores = getattr(extension, "stores_project_data", None)
            if type(stores) is not bool:
                raise _InvalidExtension("stores_project_data must be a boolean")
            for method in _METHODS:
                if not callable(getattr(extension, method, None)):
                    raise _InvalidExtension(f"{method} must be callable")
            migrations = extension.migrations()
            if migrations is not None:
                if (
                    not isinstance(migrations, Path)
                    or not (migrations / "versions").is_dir()
                ):
                    raise _InvalidExtension(
                        "migrations must point to an Alembic directory with versions"
                    )
                if len(f"alembic_version_x_{name}") > 63:
                    raise _InvalidExtension(
                        "name is too long for the migration version table"
                    )
                migrations = migrations.resolve()
            features = extension.features()
            if not isinstance(features, frozenset) or any(
                not isinstance(feature, str) or not _NAME.fullmatch(feature)
                for feature in features
            ):
                raise _InvalidExtension("feature names must match [a-z][a-z0-9_]*")
            identity = extension.identity()
            payers = tuple(extension.payers())
            payer_ids: set[str] = set()
            for payer in payers:
                prefix_id = f"x.{name}."
                payer_id = getattr(payer, "id", None)
                if (
                    not isinstance(payer_id, str)
                    or not payer_id.startswith(prefix_id)
                    or not _NAME.fullmatch(payer_id.removeprefix(prefix_id))
                    or payer_id in payer_ids
                ):
                    raise _InvalidExtension("invalid or duplicate payer id")
                if not isinstance(payer.unit, str) or not _NAME.fullmatch(payer.unit):
                    raise _InvalidExtension("invalid payer unit")
                if (
                    type(payer.reserves) is not bool
                    or type(payer.replaces_own_keys) is not bool
                ):
                    raise _InvalidExtension("payer flags must be boolean")
                for method in (
                    "available",
                    "slots",
                    "credential",
                    "quote",
                    "open",
                    "settled",
                    "close",
                    "amounts",
                ):
                    if not callable(getattr(payer, method, None)):
                        raise _InvalidExtension(f"payer {method} must be callable")
                payer_ids.add(payer_id)
            identity_routers: tuple[APIRouter, ...] = ()
            if identity is not None:
                for method in ("current_user", "check_request", "routers"):
                    if not callable(getattr(identity, method, None)):
                        raise _InvalidExtension(f"identity.{method} must be callable")
                identity_routers = tuple(identity.routers())
                _check_identity_routes(_include_routes(app, identity_routers))
            item = LoadedExtension(
                extension,
                name,
                version,
                features,
                stores,
                migrations,
                tuple(extension.routers()),
                extension.messages(),
                identity,
                identity_routers,
                payers,
                _audit_actions(name, extension.audit_actions()),
            )
            _extend_messages(name, messages, item.messages)
            _register_routes(app, item)
            _check_tables(_tables() - existing, (prefix,))
            loaded[name] = item
    with _checking("validation"):
        _check_tables(_tables(), tuple(_prefix(name) for name in loaded))
        extensions = tuple(loaded.values())
        _identity_provider(extensions)
    return extensions


@asynccontextmanager
async def load_extensions(
    app: FastAPI,
    core: Core,
    loaded: tuple[LoadedExtension, ...],
    default_identity: slice,
) -> AsyncIterator[None]:
    base_messages: dict[str, dict[str, str]] = app.state.messages
    original_routes = app.routes.copy()
    original_identity = app.state.identity
    try:
        if loaded:
            with _checking("validation"):
                provider = _identity_provider(loaded)
            identity_routes: list[_IncludedRouter] = []
            if provider is not None:
                with _checking("validation", provider.name):
                    del app.routes[default_identity]
                    identity_routes = _include_routes(app, provider.identity_routers)
                    _check_identity_routes(identity_routes)
                    app.state.identity = provider.identity
            messages = {
                locale: entries.copy() for locale, entries in base_messages.items()
            }
            registered = {}
            for item in loaded:
                with _checking("validation", item.name):
                    _extend_messages(item.name, messages, item.messages)
                    registered[item.name] = _register_routes(app, item)
            app.state.messages = messages
            for item in loaded:
                with _checking("startup", item.name):
                    existing = _tables()
                    actions = _audit_actions(item.name, item.audit_actions)
                    await item.extension.startup(
                        replace(core, audit=ExtensionAudit(actions))
                    )
                    _check_tables(_tables() - existing, (_prefix(item.name),))
                    _check_tables(
                        _tables(), tuple(_prefix(other.name) for other in loaded)
                    )
                    for name, branches in registered.items():
                        _check_routes(branches, (f"/api/x/{name}/",))
                    _check_identity_routes(identity_routes)
            for item in loaded:
                logger.info("Loaded extension %s version %s", item.name, item.version)
            app.state.extensions = loaded
            app.openapi_schema = None
        yield
    finally:
        app.state.messages = base_messages
        app.state.extensions = ()
        app.state.identity = original_identity
        if loaded:
            app.routes[:] = original_routes
            app.openapi_schema = None
