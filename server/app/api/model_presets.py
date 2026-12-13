from fastapi import APIRouter, Request

from app.ai.presets import ModelPreset
from app.core.auth import CurrentUser
from app.core.i18n import translate

router = APIRouter(prefix="/api/model-presets")


@router.get("")
async def list_model_presets(request: Request, user: CurrentUser) -> list[ModelPreset]:
    presets: tuple[ModelPreset, ...] = request.app.state.model_presets
    messages: dict[str, dict[str, str]] = request.app.state.messages
    return [
        preset.model_copy(
            update={
                "gaps": tuple(
                    translate(messages, key, user.locale, {}) for key in preset.gaps
                )
            }
        )
        for preset in presets
    ]
