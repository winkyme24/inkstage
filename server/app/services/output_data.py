from typing import Literal
from uuid import UUID

from app.services.entity_data import StrictFields

type OutputForm = Literal["novel", "screenplay"]


class LayoutChange(StrictFields):
    form: OutputForm
    code: Literal[
        "chapter_transferred",
        "volume_transferred",
        "volume_empty",
        "volume_changed",
        "chapter_restored",
        "volume_restored",
        "scene_joined",
        "chapter_changed",
        "break_added",
    ]
    scene_id: UUID
    other_scene_id: UUID | None = None
    chapter: str | None = None
    volume: str | None = None
