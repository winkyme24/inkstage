import tomllib
from datetime import date
from importlib.metadata import version
from typing import cast

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from app.core.config import SERVER_DIR, Locale, Settings
from app.db.session import SessionDependency
from app.services.accounts import accounts_exist

router = APIRouter()


def project_version() -> str:
    try:
        with (SERVER_DIR / "pyproject.toml").open("rb") as project_file:
            return str(tomllib.load(project_file)["project"]["version"])
    except FileNotFoundError:
        # A wheel carries the version from pyproject.toml in its distribution metadata.
        return version("inkstage-server")


VERSION = project_version()


class MetaResponse(BaseModel):
    version: str
    setup_required: bool
    public_url: str | None
    supported_locales: tuple[Locale, ...]
    default_locale: Locale
    official_prices_as_of: date | None = None


@router.get("/api/meta")
async def meta(
    request: Request, response: Response, session: SessionDependency
) -> MetaResponse:
    settings: Settings = request.app.state.settings
    has_accounts = await accounts_exist(session)
    response.headers["Cache-Control"] = "no-store"
    return MetaResponse(
        version=VERSION,
        setup_required=not has_accounts,
        public_url=settings.public_origin,
        supported_locales=cast(tuple[Locale, ...], settings.supported_locales),
        default_locale=cast(Locale, settings.default_locale),
        official_prices_as_of=request.app.state.official_prices_as_of,
    )
