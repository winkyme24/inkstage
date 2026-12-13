import re
from collections.abc import Iterator

FILE_NONCHARACTERS = "\ufffe\uffff"
_DROP = str.maketrans("", "", FILE_NONCHARACTERS)
_INLINE = re.compile(r"([\\\x60*_\[\]<&~])")
_BLOCK = re.compile(r"^([ \t]*)([#\-+>])")
_ORDERED = re.compile(r"^([ \t]*[0-9]+)([.)])(?=[ \t]|$)")
_EDGE_SPACE = re.compile(r"^[ \t]+|[ \t]+$")


def file_text(text: str) -> str:
    return text.translate(_DROP)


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
