from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.append_only import AppendOnlyMixin
from app.core.ownership import ProjectChildMixin
from app.db.base import Base, utc_now
from app.db.models.projects import project_child_constraints
from app.db.types import UTCDateTime


class Entity(ProjectChildMixin, Base):
    __tablename__ = "entities"
    __table_args__ = (
        *project_child_constraints(__tablename__),
        UniqueConstraint(
            "id", "owner_id", "project_id", name="uq_entities_id_owner_project"
        ),
        Index("ix_entities_project_kind", "project_id", "kind"),
        Index("ix_entities_project_name", "project_id", "name"),
        CheckConstraint(
            "kind IN ('character','place','faction','item','lore')", name="kind"
        ),
        CheckConstraint("revision >= 1", name="positive_revision"),
    )

    kind: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(200))
    aliases: Mapped[list[str]] = mapped_column(JSON(none_as_null=True))
    summary: Mapped[str | None] = mapped_column(String(2000))
    data: Mapped[dict[str, object]] = mapped_column(JSON(none_as_null=True))
    provenance: Mapped[str | None] = mapped_column(String(24))
    sources: Mapped[list[dict[str, object]]] = mapped_column(JSON(none_as_null=True))
    secret: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    revision: Mapped[int] = mapped_column(default=1)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class EntityRevision(AppendOnlyMixin, ProjectChildMixin, Base):
    __tablename__ = "entity_revisions"
    __table_args__ = (
        *project_child_constraints(__tablename__),
        ForeignKeyConstraint(
            ("entity_id", "owner_id"), ("entities.id", "entities.owner_id")
        ),
        ForeignKeyConstraint(
            ("entity_id", "owner_id", "project_id"),
            ("entities.id", "entities.owner_id", "entities.project_id"),
            name="fk_entity_revisions_entity_owner_project",
        ),
        UniqueConstraint(
            "entity_id", "revision", name="uq_entity_revisions_entity_revision"
        ),
        CheckConstraint("revision >= 1", name="positive_revision"),
    )

    entity_id: Mapped[UUID]
    revision: Mapped[int]
    snapshot: Mapped[dict[str, object]] = mapped_column(JSON(none_as_null=True))
    note: Mapped[str | None] = mapped_column(String(500))
