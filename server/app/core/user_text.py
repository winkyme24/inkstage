from typing import Annotated

from pydantic import BeforeValidator, ValidationInfo

STORED_TEXT = object()


def reject_controls(value: object, info: ValidationInfo) -> object:
    if (
        info.context is not STORED_TEXT
        and isinstance(value, str)
        and any(ord(char) < 32 and char not in "\t\n\r" for char in value)
    ):
        raise ValueError("Text contains a disallowed control character")
    return value


UserText = Annotated[str, BeforeValidator(reject_controls)]
