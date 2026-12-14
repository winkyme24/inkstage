from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict

from app.core.auth import CurrentUser
from app.core.config import Locale

router = APIRouter()


class CurrentUserOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    display_name: str
    locale: Locale


@router.get("/api/current-user")
async def current_user(user: CurrentUser, response: Response) -> CurrentUserOutput:
    response.headers["Cache-Control"] = "no-store"
    return CurrentUserOutput.model_validate(user)
