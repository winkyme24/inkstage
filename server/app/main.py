from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.health import router
from app.core.config import Settings
from app.core.errors import install_error_handlers
from app.core.i18n import load_messages
from app.db.session import make_engine, make_session_factory


def create_app(settings: Settings | None = None) -> FastAPI:
    configured = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        configured.prepare_data_dir()
        assert configured.database_url is not None
        engine = make_engine(configured.database_url)
        application.state.session_factory = make_session_factory(engine)
        try:
            yield
        finally:
            await engine.dispose()

    application = FastAPI(title="Inkstage", lifespan=lifespan)
    application.state.settings = configured
    application.state.messages = load_messages()
    install_error_handlers(application)
    application.include_router(router)
    return application


app = create_app()
