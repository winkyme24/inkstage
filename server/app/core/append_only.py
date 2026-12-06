from sqlalchemy import event
from sqlalchemy.orm import Session


class AppendOnlyMixin:
    """Marks records protected by the shared append-only migration triggers."""


@event.listens_for(Session, "before_flush")
def reject_append_only_mutation(
    session: Session,
    flush_context: object,
    instances: object,
) -> None:
    if any(isinstance(row, AppendOnlyMixin) for row in session.dirty | session.deleted):
        raise ValueError("Audit and usage entries are append-only")
