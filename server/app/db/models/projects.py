from datetime import datetime

from sqlalchemy import String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.ownership import OwnedMixin
from app.db.base import Base, utc_now
from app.db.types import UTCDateTime


class Project(OwnedMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("id", "owner_id", name="uq_projects_id_owner_id"),
    )

    name: Mapped[str] = mapped_column(String(200))
    writing_language: Mapped[str] = mapped_column(String(255))
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
