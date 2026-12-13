from typing import Annotated

from pydantic import BeforeValidator, ValidationInfo

STORED_TEXT = object()


def require_unicode(value: str) -> None:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("Text contains an unpaired surrogate") from None


def reject_controls(value: object, info: ValidationInfo) -> object:
    if isinstance(value, str):
        require_unicode(value)
        if info.context is not STORED_TEXT and any(
            ord(char) < 32 and char not in "\t\n\r" for char in value
        ):
            raise ValueError("Text contains a disallowed control character")
    return value


UserText = Annotated[str, BeforeValidator(reject_controls)]


def reject_json_surrogates(value: object) -> object:
    # Free JSON fields can be dumped before their tool or entity schema is known.
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            require_unicode(item)
        elif isinstance(item, dict):
            pending.extend(item.keys())
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    return value


UserJsonObject = Annotated[dict[str, object], BeforeValidator(reject_json_surrogates)]
