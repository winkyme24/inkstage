from collections.abc import Iterator

FILE_NONCHARACTERS = "\ufffe\uffff"
_DROP = str.maketrans("", "", FILE_NONCHARACTERS)
_INLINE = str.maketrans({char: "\\" + char for char in "\\`*_[<&~"})
_HEADING = {**_INLINE, ord("#"): r"\#"}
_EDGE_WHITESPACE = (
    " \t\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005"
    "\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000"
)


def file_text(text: str) -> str:
    return text.translate(_DROP)


def text_lines(text: str) -> list[str]:
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def escape_line(line: str, *, heading: bool = False) -> str:
    # Character references keep whitespace through parsers that strip paragraph edges.
    core = line.strip(_EDGE_WHITESPACE)
    start = len(line) - len(line.lstrip(_EDGE_WHITESPACE))
    end = start + len(core)
    escaped = core.translate(_HEADING if heading else _INLINE)
    if core and core[0] in ("-+>" if heading else "#-+>"):
        escaped = "\\" + escaped
    elif core and "0" <= core[0] <= "9":
        marker = 1
        while marker < len(core) and "0" <= core[marker] <= "9":
            marker += 1
        if (
            marker < len(core)
            and core[marker] in ".)"
            and (marker + 1 == len(core) or core[marker + 1] in " \t")
        ):
            escaped = escaped[:marker] + "\\" + escaped[marker:]
    return (
        "".join(f"&#{ord(char)};" for char in line[:start])
        + escaped
        + "".join(f"&#{ord(char)};" for char in line[end:])
    )


def markdown_paragraphs(text: str, *, indent: bool = False) -> Iterator[str]:
    for line in text_lines(file_text(text)):
        if not line:
            yield "&nbsp;"
        else:
            prefix = "\u3000\u3000" if indent and not line[0].isspace() else ""
            yield escape_line(prefix + line)
