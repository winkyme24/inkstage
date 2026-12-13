from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    event,
    false,
)
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Mapped, Mapper, mapped_column

from app.core.ownership import ProjectChildMixin
from app.db.base import Base, utc_now
from app.db.models.projects import project_child_constraints
from app.db.types import UTCDateTime


def _project_reference(column: str, target: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        (column, "owner_id", "project_id"),
        (f"{target}.id", f"{target}.owner_id", f"{target}.project_id"),
    )


class Scene(ProjectChildMixin, Base):
    __tablename__ = "scenes"
    __table_args__ = (
        *project_child_constraints("scenes"),
        UniqueConstraint("id", "owner_id", "project_id"),
        _project_reference("place_id", "entities"),
        ForeignKeyConstraint(
            ("chosen_version_id", "id", "owner_id", "project_id"),
            (
                "scene_versions.id",
                "scene_versions.scene_id",
                "scene_versions.owner_id",
                "scene_versions.project_id",
            ),
            name="fk_scenes_chosen_version",
            use_alter=True,
        ),
        CheckConstraint("status IN ('idea', 'draft')", name="status"),
        CheckConstraint("revision >= 1", name="revision"),
        CheckConstraint("narrative_pos > 0", name="narrative_pos"),
        CheckConstraint("budget_nusd >= 0", name="budget"),
        Index("ix_scenes_project_position", "project_id", "narrative_pos", "id"),
    )

    title: Mapped[str] = mapped_column(String(200))
    narrative_pos: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(16), server_default="idea")
    place_id: Mapped[UUID | None]
    brief: Mapped[dict[str, object]] = mapped_column(JSON(none_as_null=True))
    chosen_version_id: Mapped[UUID | None]
    budget_nusd: Mapped[int | None] = mapped_column(BigInteger)
    revision: Mapped[int] = mapped_column(server_default="1")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class SceneCast(ProjectChildMixin, Base):
    __tablename__ = "scene_cast"
    __table_args__ = (
        *project_child_constraints("scene_cast"),
        _project_reference("scene_id", "scenes"),
        _project_reference("character_id", "entities"),
        UniqueConstraint("scene_id", "character_id"),
    )

    scene_id: Mapped[UUID]
    character_id: Mapped[UUID]
    note: Mapped[str | None] = mapped_column(Text)


class SceneNode(ProjectChildMixin, Base):
    __tablename__ = "scene_nodes"
    __table_args__ = (
        *project_child_constraints("scene_nodes"),
        _project_reference("scene_id", "scenes"),
        _project_reference("node_id", "outline_nodes"),
        UniqueConstraint("scene_id", "node_id"),
        Index("ix_scene_nodes_project_node", "project_id", "node_id"),
    )

    scene_id: Mapped[UUID]
    node_id: Mapped[UUID]


class SceneVersion(ProjectChildMixin, Base):
    __tablename__ = "scene_versions"
    __table_args__ = (
        *project_child_constraints("scene_versions"),
        _project_reference("scene_id", "scenes"),
        _project_reference("run_id", "assist_runs"),
        _project_reference("action_id", "actions"),
        _project_reference("call_id", "model_calls"),
        _project_reference("import_id", "manuscript_receipts"),
        UniqueConstraint("id", "scene_id", "owner_id", "project_id"),
        CheckConstraint(
            "origin IN ('generated', 'author', 'edited', 'mixed', 'imported')",
            name="origin",
        ),
        CheckConstraint(
            "saved_as IN ('generated', 'kept', 'chosen', "
            "'before_replace', 'conflict', 'base', 'imported')",
            name="saved_as",
        ),
        CheckConstraint(
            "(origin = 'generated') = (saved_as = 'generated')", name="generated_origin"
        ),
        CheckConstraint("flavour IN ('expected', 'surprise')", name="flavour"),
        CheckConstraint("format IN ('prose', 'screenplay')", name="format"),
        ForeignKeyConstraint(
            ("source_version_id", "scene_id", "owner_id", "project_id"),
            (
                "scene_versions.id",
                "scene_versions.scene_id",
                "scene_versions.owner_id",
                "scene_versions.project_id",
            ),
        ),
        CheckConstraint(
            "stop IN ('max_tokens', 'cancelled', 'failed', 'interrupted')", name="stop"
        ),
        CheckConstraint("char_count >= 0", name="char_count"),
        CheckConstraint("length(note) <= 200", name="note_length"),
        Index("ix_scene_versions_scene_created", "scene_id", "created_at", "id"),
        Index(
            "ix_scene_versions_number",
            "scene_id",
            "format",
            "version_number",
            unique=True,
        ),
    )

    scene_id: Mapped[UUID]
    # Imported provenance placeholders stand for erased sources without a version.
    version_number: Mapped[int | None]
    origin: Mapped[str] = mapped_column(String(16))
    saved_as: Mapped[str] = mapped_column(String(16))
    parent_ids: Mapped[list[str]] = mapped_column(JSON(none_as_null=True))
    flavour: Mapped[str | None] = mapped_column(String(16))
    title: Mapped[str | None] = mapped_column(String(200))
    format: Mapped[str] = mapped_column(String(16), server_default="prose")
    content: Mapped[dict[str, object]] = mapped_column(JSON(none_as_null=True))
    char_count: Mapped[int]
    text_hash: Mapped[str | None] = mapped_column(String(64))
    stop: Mapped[str | None] = mapped_column(String(16))
    run_id: Mapped[UUID | None]
    action_id: Mapped[UUID | None]
    call_id: Mapped[UUID | None]
    import_id: Mapped[UUID | None]
    source_version_id: Mapped[UUID | None]
    manifest: Mapped[dict[str, object]] = mapped_column(JSON(none_as_null=True))
    note: Mapped[str | None] = mapped_column(String(200))
    ever_chosen: Mapped[bool] = mapped_column(server_default=false())
    erased_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


@event.listens_for(SceneVersion, "before_update")
def reject_version_row_update(
    mapper: Mapper[SceneVersion], connection: Connection, row: SceneVersion
) -> None:
    # The store's explicit scoped statements are the only mutation paths.
    raise ValueError("Scene versions cannot be changed through ORM rows")


class SceneDraft(ProjectChildMixin, Base):
    __tablename__ = "scene_drafts"
    __table_args__ = (
        *project_child_constraints("scene_drafts"),
        _project_reference("scene_id", "scenes"),
        UniqueConstraint("scene_id", "format"),
        ForeignKeyConstraint(
            ("source_version_id", "scene_id", "owner_id", "project_id"),
            (
                "scene_versions.id",
                "scene_versions.scene_id",
                "scene_versions.owner_id",
                "scene_versions.project_id",
            ),
        ),
        CheckConstraint("format IN ('prose', 'screenplay')", name="format"),
        CheckConstraint("revision >= 1", name="revision"),
    )

    scene_id: Mapped[UUID]
    format: Mapped[str] = mapped_column(String(16), server_default="prose")
    source_version_id: Mapped[UUID | None]
    text: Mapped[str] = mapped_column(Text)
    text_hash: Mapped[str] = mapped_column(String(64))
    parent_ids: Mapped[list[str]] = mapped_column(JSON(none_as_null=True))
    missing_parent_count: Mapped[int] = mapped_column(server_default="0")
    missing_model_parent: Mapped[bool] = mapped_column(server_default=false())
    revision: Mapped[int] = mapped_column(server_default="1")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class OutputLayout(ProjectChildMixin, Base):
    __tablename__ = "output_layouts"
    __table_args__ = (
        *project_child_constraints("output_layouts"),
        UniqueConstraint("project_id", "form"),
        CheckConstraint("form IN ('novel', 'screenplay')", name="form"),
        CheckConstraint("revision >= 1", name="revision"),
    )

    form: Mapped[str] = mapped_column(String(16))
    settings: Mapped[dict[str, object]] = mapped_column(JSON(none_as_null=True))
    marks: Mapped[list[dict[str, object]]] = mapped_column(JSON(none_as_null=True))
    act_records: Mapped[list[dict[str, object]]] = mapped_column(
        JSON(none_as_null=True), default=list
    )
    revision: Mapped[int] = mapped_column(server_default="1")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class ManuscriptReceipt(ProjectChildMixin, Base):
    __tablename__ = "manuscript_receipts"
    __table_args__ = (
        *project_child_constraints("manuscript_receipts"),
        UniqueConstraint(
            "id",
            "owner_id",
            "project_id",
            name="uq_manuscript_receipts_id_owner_id_project_id",
        ),
        Index("ix_manuscript_receipts_owner_id_project_id", "owner_id", "project_id"),
    )

    removed: Mapped[bool] = mapped_column(server_default=false())
    data: Mapped[dict[str, object]] = mapped_column(JSON(none_as_null=True))


def _adaptation_version(column: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        (column, "scene_id", "owner_id", "project_id"),
        (
            "scene_versions.id",
            "scene_versions.scene_id",
            "scene_versions.owner_id",
            "scene_versions.project_id",
        ),
    )


class SceneAdaptation(ProjectChildMixin, Base):
    __tablename__ = "scene_adaptations"
    __table_args__ = (
        *project_child_constraints("scene_adaptations"),
        _project_reference("scene_id", "scenes"),
        _adaptation_version("chosen_version_id"),
        _adaptation_version("checked_version_id"),
        UniqueConstraint("scene_id", "form"),
        CheckConstraint("form = 'screenplay'", name="form"),
    )

    scene_id: Mapped[UUID]
    form: Mapped[str] = mapped_column(String(16))
    chosen_version_id: Mapped[UUID | None]
    checked_version_id: Mapped[UUID | None]
    checked_explicitly: Mapped[bool] = mapped_column(server_default=false())
