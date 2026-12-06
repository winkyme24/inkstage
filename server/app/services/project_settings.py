from collections.abc import Mapping
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
)

from app.core.user_text import STORED_TEXT, UserText

type Genre = Literal[
    "wuxia",
    "xianxia",
    "xuanhuan",
    "fantasy",
    "scifi",
    "apocalypse",
    "infinite_flow",
    "system",
    "suspense",
    "mystery",
    "thriller",
    "horror",
    "supernatural",
    "crime",
    "history",
    "alt_history",
    "intrigue",
    "palace",
    "military",
    "espionage",
    "urban",
    "workplace",
    "business",
    "family",
    "youth",
    "literary",
    "biography",
    "romance",
    "sweet_romance",
    "angst",
    "lgbtq",
    "comedy",
    "time_travel",
    "rebirth",
    "esports",
    "sports",
    "light_novel",
    "children",
    "other",
]
type TargetForm = Literal[
    "web_serial",
    "novel",
    "short_drama",
    "film",
    "series",
    "animation",
    "comic",
    "audio_drama",
]
type Rigour = Literal["high", "medium", "low"]


class ProjectRigour(BaseModel):
    model_config = ConfigDict(extra="forbid")

    logic: Rigour = "medium"
    setting: Rigour = "medium"


class ProjectSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    theme: Annotated[UserText, Field(max_length=4000)] | None = None
    genres: list[Genre] = Field(default_factory=list, max_length=5)
    genre_other: Annotated[UserText, Field(min_length=1, max_length=100)] | None = (
        Field(default=None, validate_default=True)
    )
    target_forms: list[TargetForm] = Field(default_factory=list, max_length=8)
    rigour: ProjectRigour = Field(default_factory=ProjectRigour)

    @field_validator("schema_version", mode="before")
    @classmethod
    def validate_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("Expected an integer schema version")
        return value

    @field_validator("genres", "target_forms")
    @classmethod
    def validate_unique(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values):
            raise ValueError("Codes must be unique")
        return values

    @field_validator("genre_other")
    @classmethod
    def validate_genre_other(
        cls, value: str | None, info: ValidationInfo
    ) -> str | None:
        # Invalid genres already have their own field error.
        if "genres" in info.data:
            has_other = "other" in info.data["genres"]
            if has_other and (value is None or not value.strip()):
                raise ValueError("Other genre needs a name")
            if not has_other and value is not None:
                raise ValueError("Other genre name requires the other genre code")
        return value

    @classmethod
    def from_storage(cls, payload: Mapping[str, object]) -> Self:
        data = dict(payload)
        version = data.get("schema_version", 0)
        if type(version) is int and version == 0:
            data["schema_version"] = 1
        return cls.model_validate(data, context=STORED_TEXT)
