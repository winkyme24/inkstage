import re
from collections.abc import Iterator

from pydantic import ValidationError

from app.core.errors import AppError
from app.services.assist.tools import ImportedOutline, ImportMarker, json_items
from app.services.outline_data import BulkNode

WHITESPACE = re.compile(r"\s+|\S")
PARAGRAPH_BREAK = re.compile(r"(?:\r\n|[\n\r])[^\S\r\n]*(?:\r\n|[\n\r])")
BODY_LIMIT = 4000
TITLE_LIMIT = 200


def normalized(text: str) -> tuple[str, list[int]]:
    chars = []
    offsets = []
    for part in WHITESPACE.finditer(text):
        value = part.group()
        chars.append(" " if value.isspace() else value)
        offsets.append(part.start())
    return "".join(chars), offsets


def body_parts(body: str) -> Iterator[str]:
    while len(body) > BODY_LIMIT:
        boundary = max(
            (match.end() for match in PARAGRAPH_BREAK.finditer(body, 0, BODY_LIMIT)),
            default=BODY_LIMIT,
        )
        yield body[:boundary]
        body = body[boundary:]
    yield body


def import_nodes(output: str, text: str, depth: int) -> tuple[ImportedOutline, bool]:
    values = json_items(output, "markers")
    normal_text, offsets = normalized(text)
    matches: list[tuple[int, ImportMarker]] = []
    first_marker = None
    cursor = 0
    for value in values:
        try:
            marker = ImportMarker.model_validate(value)
        except ValidationError:
            continue
        if first_marker is None:
            first_marker = marker
        prefix, _ = normalized(marker.starts_with)
        index = normal_text.find(prefix, cursor) if prefix.strip() else -1
        if index >= 0:
            matches.append((offsets[index], marker))
            cursor = index + 1
    if first_marker is None:
        raise AppError("assist.unparseable_output", 422)

    partial = len(matches) != len(values)
    if not matches:
        matches = [(0, first_marker)]
    roots: list[BulkNode] = []
    lineage: list[BulkNode] = []
    for index, (start, marker) in enumerate(matches):
        end = matches[index + 1][0] if index + 1 < len(matches) else len(text)
        level = min(marker.level, depth, len(lineage) + 1)
        partial |= level != marker.level
        del lineage[level - 1 :]
        siblings = lineage[-1].children if lineage else roots
        for number, body in enumerate(body_parts(text[start if index else 0 : end]), 1):
            counter = f" ({number})" if number > 1 else ""
            title = marker.title[: TITLE_LIMIT - len(counter)] + counter
            siblings.append(BulkNode(title=title, body=body, state=marker.state))
        # Keep continuations before child text in tree order.
        lineage.append(siblings[-1])
    return ImportedOutline(nodes=roots), partial
