import logging
from asyncio import Semaphore
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from secrets import token_bytes

from fastapi import Depends, FastAPI, HTTPException
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from sqlalchemy import inspect, select
from starlette.responses import HTMLResponse, JSONResponse

from app.ai.catalogue import load_catalogue, load_pricing
from app.ai.metering import Metering, interrupt_stale_actions, recover_pending_calls
from app.ai.presets import load_presets
from app.ai.providers.claude import ClaudeAdapter
from app.ai.providers.compatible import CompatibleAdapter
from app.ai.providers.openai_text import OpenAIAdapter
from app.ai.router import AiRouter
from app.api.assist import router as assist_router
from app.api.assist import tools_router
from app.api.assist_adoptions import router as assist_adoptions_router
from app.api.assist_content import publish_assist_content
from app.api.bundles import router as bundles_router
from app.api.credentials import router as credentials_router
from app.api.current_user import router as current_user_router
from app.api.entities import router as entities_router
from app.api.health import router
from app.api.ideas import router as ideas_router
from app.api.manuscript_import import router as manuscript_import_router
from app.api.meta import VERSION
from app.api.meta import router as meta_router
from app.api.model_presets import router as model_presets_router
from app.api.outline import router as outline_router
from app.api.outputs import router as outputs_router
from app.api.payers import router as payers_router
from app.api.playground import router as playground_router
from app.api.projects import router as projects_router
from app.api.reviews import router as reviews_router
from app.api.scenes import router as scenes_router
from app.api.usage import router as usage_router
from app.api.writing import router as writing_router
from app.core.auth import enforce_request
from app.core.config import Settings
from app.core.crypto import master_keyring
from app.core.download_tickets import DownloadTickets
from app.core.errors import install_error_handlers
from app.core.i18n import load_messages
from app.core.identity.local import LocalOwner, LocalStartupError
from app.core.request_protections import RequestProtections, protect_access_log
from app.core.security import LoginThrottle, Passwords
from app.core.web import ApiNosniff, WebMount, WebStaticFiles
from app.db.migrations.runner import MigrationError, migration_plan, pending_migrations
from app.db.models import User
from app.db.session import make_engine, make_session_factory, make_write_session_factory
from app.extensions import Core
from app.extensions.api import router as extensions_router
from app.extensions.loader import LoadedExtension, discover_extensions, load_extensions
from app.services.assist.runs import interrupt_stale_runs
from app.services.manuscript_import.worker import ReaderProcesses
from app.services.review.runs import recover as recover_reviews
from app.services.runner import Runner

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    extensions: tuple[LoadedExtension, ...] | None = None,
    local_owner: LocalOwner | None = None,
) -> FastAPI:
    configured = settings if settings is not None else Settings()
    web_dir = configured.web_dir
    web_build_available = web_dir is not None and (web_dir / "index.html").is_file()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        if configured.public_url is not None:
            if configured.public_origin not in configured.allowed_origins:
                logger.warning(
                    "INKSTAGE_PUBLIC_URL is missing from the effective allowed origins "
                    "(INKSTAGE_ALLOWED_ORIGINS). Browser writes from the public URL "
                    "will be refused."
                )
            if configured.cookie_secure != (configured.public_url.scheme == "https"):
                logger.warning(
                    "INKSTAGE_COOKIE_SECURE disagrees with the scheme of "
                    "INKSTAGE_PUBLIC_URL. Use Secure cookies with HTTPS and "
                    "disable Secure only for HTTP development."
                )
        if web_dir is not None and not web_build_available:
            logger.warning(
                "INKSTAGE_WEB_DIR has no built web app (index.html is missing). "
                "The API will start without the web app."
            )
        application.state.download_tickets = DownloadTickets()
        keyring = master_keyring(configured.master_keys)
        application.state.keyring = keyring
        catalogue = load_catalogue(configured.models_file)
        pricing = load_pricing(configured.pricing_file)
        application.state.official_prices_as_of = pricing.official_prices_as_of
        application.state.model_presets = load_presets(
            configured.presets_file,
            application.state.messages,
            allow_private=(
                configured.allow_private_base_urls and configured.outbound_proxy is None
            ),
        )
        passwords = Passwords(configured)
        await passwords.initialize()
        application.state.passwords = passwords
        application.state.login_throttle = LoginThrottle(configured.login_max_failures)
        configured.prepare_data_dir()
        assert configured.database_url is not None
        engine = make_engine(configured.database_url)
        read = make_session_factory(engine, read_only=True)
        write = make_write_session_factory(engine)
        application.state.session_factory = read
        application.state.write_session_factory = write
        runner = Runner()
        application.state.runner = runner
        reader_processes = ReaderProcesses()
        application.state.reader_processes = reader_processes
        meter = Metering(read, write, pricing.prices)
        has_runs = has_reviews = has_pending = False

        async def settle_runs() -> None:
            if has_runs or has_reviews:
                async with meter.completion.begin() as session:
                    if has_runs:
                        await interrupt_stale_runs(
                            session, settle_pending=has_pending, payers=meter.payers
                        )
                    # A downgrade can remove review tables after startup.
                    if has_reviews and await (await session.connection()).run_sync(
                        lambda conn: inspect(conn).has_table("review_runs")
                    ):
                        await recover_reviews(
                            session,
                            (await session.scalars(select(User.id))).all(),
                            settle_pending=has_pending,
                            payers=meter.payers,
                        )

        async with AsyncExitStack() as cleanup:
            cleanup.push_async_callback(engine.dispose)
            cleanup.push_async_callback(settle_runs)
            cleanup.push_async_callback(meter.drain)
            cleanup.push_async_callback(runner.shutdown)
            cleanup.push_async_callback(reader_processes.close)
            loaded = discover_extensions() if extensions is None else extensions
            meter.payers = {payer.id: payer for item in loaded for payer in item.payers}
            async with engine.connect() as connection:
                if any(item.migrations is not None for item in loaded):
                    plan = migration_plan(configured, loaded)
                    current = await connection.run_sync(
                        lambda conn: {
                            item.version_table: item.current(conn) for item in plan
                        }
                    )
                    pending = pending_migrations(plan, current)
                    if pending:
                        raise MigrationError(
                            pending[0].name,
                            "are pending. Run python -m app.cli migrate.",
                        )
                (
                    has_users,
                    has_runs,
                    has_pending,
                    has_reviews,
                ) = await connection.run_sync(
                    lambda conn: (
                        inspect(conn).has_table("users"),
                        inspect(conn).has_table("assist_runs"),
                        inspect(conn).has_table("model_call_pending"),
                        inspect(conn).has_table("review_runs"),
                    )
                )
            if local_owner is None and not any(
                item.identity is not None for item in loaded
            ):
                if has_users:
                    await identity.initialize(write)
                elif configured.local_network:
                    raise LocalStartupError("network_password")
            if has_runs or has_pending or has_reviews:
                async with write.begin() as session:
                    owners = (await session.scalars(select(User.id))).all()
                    if has_pending:
                        await recover_pending_calls(
                            session, owners, payers=meter.payers
                        )
                    if has_runs:
                        await interrupt_stale_runs(
                            session, owners, settle_pending=False, payers=meter.payers
                        )
                    if has_reviews:
                        await recover_reviews(
                            session,
                            owners,
                            settle_pending=False,
                            payers=meter.payers,
                        )
            await interrupt_stale_actions(
                engine, write, configured.action_stale_minutes, payers=meter.payers
            )
            ai = AiRouter(
                meter,
                catalogue,
                keyring,
                {
                    "anthropic": ClaudeAdapter(configured),
                    "openai": OpenAIAdapter(configured),
                    "openai_compatible": CompatibleAdapter(configured),
                },
            )
            application.state.ai = ai
            core = Core(read, write, ai, runner, configured)
            async with load_extensions(application, core, loaded, default_identity):
                yield

    application = FastAPI(
        title="Inkstage",
        version=VERSION,
        lifespan=lifespan,
        dependencies=[Depends(enforce_request)],
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    application.state.settings = configured
    application.state.messages = load_messages()
    application.state.extensions = ()
    identity = local_owner if local_owner is not None else LocalOwner(configured)
    application.state.identity = identity
    application.state.manuscript_key = token_bytes(32)
    application.state.manuscript_uploads = Semaphore(4)
    application.state.manuscript_slots = Semaphore(2)
    install_error_handlers(application)
    protect_access_log()
    application.add_middleware(RequestProtections, settings=configured)
    application.add_middleware(ApiNosniff)
    application.include_router(router)
    application.include_router(meta_router)
    application.include_router(current_user_router)
    first_identity_route = len(application.routes)
    for identity_router in identity.routers():
        application.include_router(identity_router)
    default_identity = slice(first_identity_route, len(application.routes))
    application.include_router(assist_router)
    application.include_router(reviews_router)
    application.include_router(tools_router)
    application.include_router(assist_adoptions_router)
    application.include_router(projects_router)
    application.include_router(bundles_router)
    application.include_router(manuscript_import_router)
    application.include_router(entities_router)
    application.include_router(ideas_router)
    application.include_router(outline_router)
    application.include_router(outputs_router)
    application.include_router(scenes_router)
    application.include_router(writing_router)
    application.include_router(playground_router)
    application.include_router(usage_router)
    application.include_router(credentials_router)
    application.include_router(model_presets_router)
    application.include_router(extensions_router)
    application.include_router(payers_router)

    base_openapi = application.openapi

    def openapi_schema() -> dict[str, object]:
        if application.openapi_schema is not None:
            return application.openapi_schema
        document = base_openapi()
        publish_assist_content(document)
        return document

    application.openapi = openapi_schema  # type: ignore[method-assign]

    # FastAPI's built-in docs routes bypass application dependencies.
    @application.get("/openapi.json", include_in_schema=False)
    async def openapi() -> JSONResponse:
        return JSONResponse(application.openapi())

    async def docs() -> HTMLResponse:
        if not configured.docs_enabled:
            raise HTTPException(404)
        return get_swagger_ui_html(openapi_url="/openapi.json", title=application.title)

    async def redoc() -> HTMLResponse:
        if not configured.docs_enabled:
            raise HTTPException(404)
        return get_redoc_html(openapi_url="/openapi.json", title=application.title)

    application.add_api_route("/docs", docs, include_in_schema=False)
    application.add_api_route("/redoc", redoc, include_in_schema=False)

    if web_dir is not None and web_build_available:
        application.router.routes.append(
            WebMount("/", app=WebStaticFiles(directory=web_dir), name="web")
        )

    return application


app = create_app()
