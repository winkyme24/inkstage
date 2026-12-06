from typing import Annotated

from pydantic import AfterValidator, Field

from app.core.user_text import UserText

type Tag = Annotated[
    UserText, AfterValidator(str.strip), Field(min_length=1, max_length=50)
]
type TagList = Annotated[list[Tag], Field(max_length=20)]


def normalize_tags(values: list[str]) -> list[str]:
    tags: dict[str, str] = {}
    for value in values:
        tags.setdefault(value.casefold(), value)
    return list(tags.values())
