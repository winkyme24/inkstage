from collections.abc import Callable, Iterator
from inspect import getclosurevars, isfunction, unwrap

import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import iter_route_contexts

from app.core.request_protections import SAFE_METHODS
from app.db.session import WriteSession, get_write_session, write_session


def _dependencies(dependant: Dependant) -> Iterator[Callable[..., object] | None]:
    yield dependant.call
    for child in dependant.dependencies:
        yield from _dependencies(child)


def _uses_writer(call: Callable[..., object], seen: set[object]) -> bool:
    call = unwrap(call)
    if call in seen or not isfunction(call):
        return False
    seen.add(call)
    if call is unwrap(write_session) or call is get_write_session:
        return True
    # The request's regular session is database-enforced read-only. The
    # standard writer is available by dependency, helper or app state.
    if "write_session_factory" in call.__code__.co_names:
        return True
    names = getclosurevars(call)
    return any(
        _uses_writer(value, seen)
        for value in (*names.globals.values(), *names.nonlocals.values())
        if isfunction(value) and value.__module__.startswith(("app.", "tests."))
    )


def _assert_safe_routes(app: FastAPI) -> None:
    for route in iter_route_contexts(app.routes):
        methods = route.methods or set()
        if not methods & SAFE_METHODS:
            continue
        calls = (
            _dependencies(route.dependant)
            if route.dependant is not None
            else (route.endpoint,)
        )
        assert not any(
            _uses_writer(call, set()) for call in calls if call is not None
        ), f"Safe methods {methods & SAFE_METHODS} use a writer at {route.path}"


def test_safe_routes_do_not_use_write_sessions(app: FastAPI) -> None:
    _assert_safe_routes(app)


def test_route_check_detects_a_write_dependency(app: FastAPI) -> None:
    @app.head("/sample")
    async def sample(session: WriteSession) -> None:
        pass

    with pytest.raises(AssertionError, match="/sample"):
        _assert_safe_routes(app)
