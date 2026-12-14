from typing import Annotated, Literal, NoReturn

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from app.core.app_error import AppError


class Allowed(BaseModel):
    state: Literal["allowed"] = "allowed"


class Trial(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    state: Literal["trial"] = "trial"
    remaining: int
    limits: dict[str, JsonValue] | None = None


class Locked(BaseModel):
    state: Literal["locked"] = "locked"
    reason: str


FeatureState = Annotated[Allowed | Trial | Locked, Field(discriminator="state")]


def feature_locked(feature: str, reason: str) -> NoReturn:
    raise AppError("feature.locked", 403, {"feature": feature, "reason": reason})
