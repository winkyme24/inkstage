from datetime import datetime

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Index,
    LargeBinary,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.ownership import OwnedMixin
from app.db.base import Base
from app.db.types import Nusd, UTCDateTime


class Credential(OwnedMixin, Base):
    __tablename__ = "credentials"
    __table_args__ = (
        UniqueConstraint("id", "owner_id", name="uq_credentials_id_owner_id"),
        CheckConstraint(
            "provider IN ('anthropic', 'openai', 'openai_compatible')",
            name="provider",
        ),
        CheckConstraint("status IN ('active', 'disabled', 'invalid')", name="status"),
        Index(
            "uq_credentials_live_label",
            "owner_id",
            "label",
            unique=True,
            sqlite_where=text("revoked_at IS NULL"),
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    provider: Mapped[str] = mapped_column(String(32))
    label: Mapped[str] = mapped_column(String(120))
    base_url: Mapped[str | None] = mapped_column(String(2048))
    encrypted_key: Mapped[bytes | None] = mapped_column(LargeBinary)
    key_last4: Mapped[str] = mapped_column(String(4))
    tier_models: Mapped[dict[str, str] | None] = mapped_column(JSON(none_as_null=True))
    priority: Mapped[int] = mapped_column(default=0)
    monthly_cap_nusd: Mapped[int | None] = mapped_column(Nusd)
    status: Mapped[str] = mapped_column(String(16), default="active")
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
