from fastapi import APIRouter
from sqlalchemy import literal, select
from sqlalchemy.exc import SQLAlchemyError

from app.core.errors import AppError
from app.db.session import SessionDependency

router = APIRouter()


@router.get("/api/health")
async def health(
    session: SessionDependency,
) -> dict[str, str]:
    try:
        await session.execute(select(literal(1)))
    except (SQLAlchemyError, OSError) as exc:
        raise AppError("database_unavailable", 503) from exc
    return {"status": "ok", "database": "ok"}
