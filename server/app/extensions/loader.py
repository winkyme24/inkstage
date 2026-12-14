import logging
import re
from collections.abc import AsyncIterator, Iterator, Mapping
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from importlib.metadata import entry_points
from uuid import UUID

from fastapi import Depends, FastAPI
from fastapi.routing import APIRoute, iter_route_contexts
from pydantic import TypeAdapter
from sqlalchemy import Table
from starlette.convertors import (
    FloatConvertor,
    IntegerConvertor,
    PathConvertor,
    StringConvertor,
    UUIDConvertor,
)

from app.core.auth import get_current_user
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


@dataclass(frozen=True)
class LoadedExtension:
    extension: Extension
    name: str
    version: str
    feature_names: frozenset[str]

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


def _check_tables(core_tables: frozenset[Table]) -> None:
    if frozenset(Base.metadata.tables.values()) != core_tables:
        raise _InvalidExtension("extension tables require extension data support")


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


def _register_routes(app: FastAPI, item: LoadedExtension) -> None:
    prefix = f"/api/x/{item.name}"
    for router in item.extension.routers():
        # Extension initialization belongs to startup(core). Including a router
        # during lifespan must not change the lifespan of a later server start.
        lifespan = app.router.lifespan_context
        startup_count = len(app.router.on_startup)
        shutdown_count = len(app.router.on_shutdown)
        start = len(app.routes)
        try:
            app.include_router(
                router, prefix=prefix, dependencies=[Depends(get_current_user)]
            )
        finally:
            app.router.lifespan_context = lifespan
            del app.router.on_startup[startup_count:]
            del app.router.on_shutdown[shutdown_count:]
        registered = app.routes[start:]
        # FastAPI serves frontend groups separately from ordinary route contexts.
        for branch in registered:
            frontend_routes = getattr(branch, "effective_low_priority_routes", None)
            if frontend_routes is not None and frontend_routes():
                raise _InvalidExtension("only FastAPI HTTP routes are supported")
        for route in iter_route_contexts(registered):
            if type(route.original_route) is not APIRoute:
                raise _InvalidExtension("only FastAPI HTTP routes are supported")
            path = route.path
            if (
                path is None
                or not path.startswith(prefix + "/")
                or any(segment in {".", ".."} for segment in path.split("/"))
                or re.search(r"[\\%?#\x00-\x20\x7f]", path)
                or any(
                    _BUILTIN_CONVERTORS.get(type(convertor)) != convertor.regex
                    for convertor in route.param_convertors.values()
                )
            ):
                raise _InvalidExtension(
                    "route must stay beneath the extension's API prefix"
                )


@asynccontextmanager
async def load_extensions(
    app: FastAPI, core: Core, core_tables: frozenset[Table]
) -> AsyncIterator[None]:
    loaded: dict[str, LoadedExtension] = {}
    base_messages: dict[str, dict[str, str]] = app.state.messages
    messages = {locale: entries.copy() for locale, entries in base_messages.items()}
    original_route_count = len(app.routes)
    try:
        with _checking("discovery"):
            entries = entry_points(group="inkstage.extensions")
        for entry in entries:
            with _checking("entry-point loading"):
                exported = entry.load()
                extension: Extension = exported() if callable(exported) else exported
                name = extension.name
                if not isinstance(name, str) or not _NAME.fullmatch(name):
                    raise _InvalidExtension("name must match [a-z][a-z0-9_]*")
            with _checking("validation", name):
                if name in loaded:
                    raise _InvalidExtension("duplicate extension name")
                if type(extension.api) is not int or extension.api != EXTENSION_API:
                    raise _InvalidExtension(
                        f"incompatible API version (expected {EXTENSION_API})"
                    )
                version = extension.version
                if not isinstance(version, str) or not _VERSION.fullmatch(version):
                    raise _InvalidExtension("version must be a version identifier")
                _check_tables(core_tables)
                if (
                    extension.migrations() is not None
                    or extension.stores_project_data is not False
                ):
                    raise _InvalidExtension(
                        "extension data requires extension data support"
                    )
                features = extension.features()
                if not isinstance(features, frozenset) or any(
                    not isinstance(feature, str) or not _NAME.fullmatch(feature)
                    for feature in features
                ):
                    raise _InvalidExtension("feature names must match [a-z][a-z0-9_]*")
                item = LoadedExtension(extension, name, version, features)
                _extend_messages(name, messages, extension.messages())
                _register_routes(app, item)
                _check_tables(core_tables)
                loaded[name] = item
        if loaded:
            app.state.messages = messages
        for item in loaded.values():
            with _checking("startup", item.name):
                await item.extension.startup(core)
                _check_tables(core_tables)
        for item in loaded.values():
            logger.info("Loaded extension %s version %s", item.name, item.version)
        app.state.extensions = tuple(loaded.values())
        if loaded:
            app.openapi_schema = None
        yield
    finally:
        app.state.messages = base_messages
        app.state.extensions = ()
        if len(app.routes) != original_route_count:
            del app.routes[original_route_count:]
            app.openapi_schema = None
