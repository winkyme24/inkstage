import tomllib

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel
from sqlalchemy import exists, select

from app.core.config import SERVER_DIR, Settings
from app.db.models.accounts import User
from app.db.session import SessionDependency

router = APIRouter()

with (SERVER_DIR / "pyproject.toml").open("rb") as project_file:
    VERSION: str = tomllib.load(project_file)["project"]["version"]


class MetaResponse(BaseModel):
    version: str
    setup_required: bool
    public_url: str | None
    supported_locales: tuple[str, ...]
    default_locale: str


@router.get("/api/meta")
async def meta(
    request: Request, response: Response, session: SessionDependency
) -> MetaResponse:
    settings: Settings = request.app.state.settings
    has_accounts = await session.scalar(select(exists().select_from(User)))
    response.headers["Cache-Control"] = "no-store"
    return MetaResponse(
        version=VERSION,
        setup_required=not has_accounts,
        public_url=settings.public_origin,
        supported_locales=settings.supported_locales,
        default_locale=settings.default_locale,
    )
