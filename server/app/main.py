from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI

from app.api.auth import router as auth_router
from app.api.health import router
from app.core.auth import enforce_request
from app.core.config import Settings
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
        title="Inkstage", lifespan=lifespan, dependencies=[Depends(enforce_request)]
    )
    application.state.settings = configured
    application.state.messages = load_messages()
    install_error_handlers(application)
    application.include_router(router)
    application.include_router(auth_router)
    return application


app = create_app()
