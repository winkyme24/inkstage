from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict

from app.core.auth import CurrentUser
from app.core.config import Locale
from app.core.user_preferences import LocaleChange, mark_onboarded, set_locale
from app.db.session import WriteSession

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
    result.first_run = not user.onboarded
    result.start_password_set = getattr(request.state, "start_password_set", False)
    return result


@router.put("/api/current-user/locale", status_code=204)
async def change_locale(
    request: Request, data: LocaleChange, user: CurrentUser, session: WriteSession
) -> None:
    await set_locale(request, session, user, data.locale)


@router.post("/api/current-user/setup-complete", status_code=204)
async def complete_setup(
    request: Request, user: CurrentUser, session: WriteSession
) -> None:
    await mark_onboarded(request, session, user)
