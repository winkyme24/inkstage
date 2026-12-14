from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict

from app.core.auth import CurrentUser
from app.core.config import Locale

router = APIRouter()


class CurrentUserOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    display_name: str
    locale: Locale
    password_change_required: bool = False
    first_run: bool = False
    start_password_set: bool = False


@router.get("/api/current-user")
async def current_user(
    user: CurrentUser, request: Request, response: Response
) -> CurrentUserOutput:
    response.headers["Cache-Control"] = "no-store"
    result = CurrentUserOutput.model_validate(user)
    result.password_change_required = getattr(
        request.state, "password_change_required", False
    )
    result.first_run = getattr(request.state, "first_run", False)
    result.start_password_set = getattr(request.state, "start_password_set", False)
    return result
