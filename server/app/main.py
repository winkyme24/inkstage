from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from starlette.responses import HTMLResponse, JSONResponse

from app.api.auth import router as auth_router
from app.api.credentials import router as credentials_router
from app.api.health import router
from app.api.projects import router as projects_router
from app.core.auth import enforce_request
from app.core.config import Settings
from app.core.crypto import master_keyring
from app.core.errors import install_error_handlers
from app.core.i18n import load_messages
from app.core.permissions import load_policy
from app.core.security import LoginThrottle, Passwords
from app.db.session import make_engine, make_session_factory


def create_app(settings: Settings | None = None) -> FastAPI:
    configured = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.policy = load_policy(configured.policy_file)
        application.state.keyring = master_keyring(configured.master_keys)
        passwords = Passwords(configured)
        await passwords.initialize()
        application.state.passwords = passwords
        application.state.login_throttle = LoginThrottle(configured.login_max_failures)
        configured.prepare_data_dir()
        assert configured.database_url is not None
        engine = make_engine(configured.database_url)
        application.state.session_factory = make_session_factory(engine)
        try:
            yield
        finally:
            await engine.dispose()

    application = FastAPI(
        title="Inkstage",
        lifespan=lifespan,
        dependencies=[Depends(enforce_request)],
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    application.state.settings = configured
    application.state.messages = load_messages()
    install_error_handlers(application)
    application.include_router(router)
    application.include_router(auth_router)
    application.include_router(projects_router)
    application.include_router(credentials_router)

    # FastAPI's built-in docs routes bypass application dependencies.
    @application.get("/openapi.json", include_in_schema=False)
    async def openapi() -> JSONResponse:
        return JSONResponse(application.openapi())

    @application.get("/docs", include_in_schema=False)
    async def docs() -> HTMLResponse:
        return get_swagger_ui_html(openapi_url="/openapi.json", title=application.title)

    @application.get("/redoc", include_in_schema=False)
    async def redoc() -> HTMLResponse:
        return get_redoc_html(openapi_url="/openapi.json", title=application.title)

    return application


app = create_app()
