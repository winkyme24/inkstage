import re
from collections.abc import Iterator

_INVALID_FILE_CHARACTER = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ufffe\uffff]"
)
_INLINE = re.compile(r"([\\\x60*_\[<&~])")
_BLOCK = re.compile(r"^([ \t]*)([#\-+>])")
_ORDERED = re.compile(r"^([ \t]*[0-9]+)([.)])(?=[ \t]|$)")
_EDGE_SPACE = re.compile(r"^[ \t]+|[ \t]+$")


def file_text(text: str) -> str:
    return _INVALID_FILE_CHARACTER.sub("", text)


def invalid_file_character_count(text: str) -> int:
    return sum(1 for _ in _INVALID_FILE_CHARACTER.finditer(text))


def text_lines(text: str) -> list[str]:
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def escape_line(line: str) -> str:
    line = _INLINE.sub(r"\\\1", line)
    line = _BLOCK.sub(r"\1\\\2", line)
    line = _ORDERED.sub(r"\1\\\2", line)
    # Keep edge whitespace as text without opening a code block or hard break.
    return _EDGE_SPACE.sub(
        lambda match: "".join(f"&#{ord(char)};" for char in match[0]), line
    )


def markdown_paragraphs(text: str, *, indent: bool = False) -> Iterator[str]:
    for line in text_lines(file_text(text)):
        if not line:
            yield "\u00a0"
        else:
            prefix = "\u3000\u3000" if indent and not line[0].isspace() else ""
            yield prefix + escape_line(line)
