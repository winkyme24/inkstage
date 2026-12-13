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
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.ownership import ProjectChildMixin
from app.db.base import Base, utc_now
from app.db.models.projects import project_child_constraints
from app.db.types import UTCDateTime


class OutlineNode(ProjectChildMixin, Base):
    __tablename__ = "outline_nodes"
    __table_args__ = (
        *project_child_constraints("outline_nodes"),
        UniqueConstraint(
            "id", "owner_id", "project_id", name="uq_outline_nodes_id_owner_project"
        ),
        ForeignKeyConstraint(
            ("parent_id", "owner_id", "project_id"),
            ("outline_nodes.id", "outline_nodes.owner_id", "outline_nodes.project_id"),
        ),
        ForeignKeyConstraint(
            ("origin_item_id", "owner_id", "project_id"),
            ("assist_items.id", "assist_items.owner_id", "assist_items.project_id"),
        ),
        CheckConstraint("revision >= 1", name="revision"),
        CheckConstraint("state IN ('fixed', 'rough', 'open')", name="state"),
        CheckConstraint("position IS NOT NULL OR parent_id IS NULL", name="unplaced"),
        CheckConstraint(
            "unplaced_order IS NULL OR position IS NULL", name="unplaced_order"
        ),
        CheckConstraint("length(title) BETWEEN 1 AND 200", name="title_length"),
        CheckConstraint("length(body) <= 4000", name="body_length"),
        CheckConstraint("length(purpose) <= 1000", name="purpose_length"),
        Index("ix_outline_nodes_siblings", "project_id", "parent_id", "position"),
    )

    parent_id: Mapped[UUID | None]
    position: Mapped[int | None] = mapped_column(BigInteger)
    unplaced_order: Mapped[int | None] = mapped_column(BigInteger)
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str | None] = mapped_column(Text)
    purpose: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(16), server_default="rough")
    pinned: Mapped[bool] = mapped_column(server_default=false())
    entity_ids: Mapped[list[str]] = mapped_column(JSON(none_as_null=True))
    origin_item_id: Mapped[UUID | None]
    revision: Mapped[int] = mapped_column(server_default="1")
    same_as_revision: Mapped[int | None]
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    deletion: Mapped[dict[str, str | None] | None] = mapped_column(
        JSON(none_as_null=True)
    )

    @property
    def effective_revision(self) -> int:
        return (
            self.same_as_revision
            if self.same_as_revision is not None
            else self.revision
        )
