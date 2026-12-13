from dataclasses import dataclass
from typing import Literal
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from app.services.output_data import OutputForm
from app.services.text_markdown import file_text, text_lines

XML = '<?xml version="1.0" encoding="UTF-8"?>\n'


@dataclass(frozen=True)
class Paragraph:
    text: str
    indent: bool = False
    centered: bool = False


@dataclass(frozen=True)
class Section:
    kind: Literal["volume", "chapter", "unplaced", "scene"]
    heading: str | None
    level: Literal[1, 2]
    body: list[Paragraph]


@dataclass(frozen=True)
class Publication:
    project_id: UUID
    form: OutputForm
    language: str
    title: str
    author: str
    front: list[Paragraph]
    sections: list[Section]
    contents_heading: str
    untitled_heading: str
    chapter_page_break: bool

    def label(self, heading: str) -> str:
        cleaned = file_text(heading)
        return cleaned if cleaned.strip() else self.untitled_heading


def paragraphs(text: str, *, indent: bool = False) -> list[Paragraph]:
    result = []
    for line in text_lines(file_text(text)):
        if indent and line.startswith("\u3000\u3000"):
            result.append(Paragraph(line[2:], indent=True))
        else:
            result.append(
                Paragraph(line, indent and bool(line) and not line[0].isspace())
            )
    return result


def archive_entry(
    archive: ZipFile, name: str, content: str, *, compression: int = ZIP_DEFLATED
) -> None:
    # ZipInfo uses the ZIP epoch. Use the same platform flag on every host.
    entry = ZipInfo(name)
    entry.create_system = 0
    archive.writestr(entry, content, compress_type=compression)
