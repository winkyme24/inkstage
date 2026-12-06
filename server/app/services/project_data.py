import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.user_text import UserText

Name = Annotated[UserText, Field(min_length=1, max_length=200)]
Language = Annotated[UserText, Field(min_length=1, max_length=255)]
LANGUAGE_TAG = re.compile(
    r"(?:(?:[a-z]{2,3}(?:-[a-z]{3}){0,3}|[a-z]{4,8})"
    r"(?:-[a-z]{4})?(?:-(?:[a-z]{2}|[0-9]{3}))?"
    r"(?:-(?:[a-z0-9]{5,8}|[0-9][a-z0-9]{3}))*"
    r"(?:-[0-9a-wy-z](?:-[a-z0-9]{2,8})+)*"
    r"(?:-x(?:-[a-z0-9]{1,8})+)?|x(?:-[a-z0-9]{1,8})+)",
    re.IGNORECASE | re.ASCII,
)
GRANDFATHERED = frozenset(
    {
        "en-gb-oed",
        "i-ami",
        "i-bnn",
        "i-default",
        "i-enochian",
        "i-hak",
        "i-klingon",
        "i-lux",
        "i-mingo",
        "i-navajo",
        "i-pwn",
        "i-tao",
        "i-tay",
        "i-tsu",
        "sgn-be-fr",
        "sgn-be-nl",
        "sgn-ch-de",
        "art-lojban",
        "cel-gaulish",
        "no-bok",
        "no-nyn",
        "zh-guoyu",
        "zh-hakka",
        "zh-min",
        "zh-min-nan",
        "zh-xiang",
    }
)


class ProjectPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name | None = None
    writing_language: Language | None = None

    @field_validator("writing_language")
    @classmethod
    def validate_language(cls, value: str | None) -> str | None:
        if value is not None and (
            not LANGUAGE_TAG.fullmatch(value) and value.lower() not in GRANDFATHERED
        ):
            raise ValueError("Expected a BCP 47 language tag")
        return value

    @model_validator(mode="after")
    def forbid_null_updates(self) -> "ProjectPatch":
        if any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("Project fields cannot be null")
        return self


class ProjectCreate(ProjectPatch):
    name: Name
    writing_language: Language


type ReviewCheck = Literal["logic", "setting", "knowledge", "motive", "providence"]
type RuleText = Annotated[UserText, Field(min_length=1, max_length=500)]


class ProjectRulePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: RuleText | None = None
    applies_to: ReviewCheck | None = None

    @field_validator("text")
    @classmethod
    def require_text(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("Rule text cannot be null")
        return value


class ProjectRuleCreate(ProjectRulePatch):
    text: RuleText
