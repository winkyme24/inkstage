from typing import Annotated

from pydantic import BeforeValidator, ValidationInfo

STORED_TEXT = object()


def reject_controls(value: object, info: ValidationInfo) -> object:
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError("Text contains an unpaired surrogate") from None
        if info.context is not STORED_TEXT and any(
            ord(char) < 32 and char not in "\t\n\r" for char in value
        ):
            raise ValueError("Text contains a disallowed control character")
    return value


UserText = Annotated[str, BeforeValidator(reject_controls)]
