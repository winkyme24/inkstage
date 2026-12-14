from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.ai.router import AiRouter
from app.core.auth import CurrentUser
from app.db.session import SessionDependency

router = APIRouter(prefix="/api/payers", tags=["models"])


class PayerInfo(BaseModel):
    id: str
    unit: str
    reserves: bool


@router.get("")
async def list_payers(
    request: Request, user: CurrentUser, session: SessionDependency
) -> list[PayerInfo]:
    ai: AiRouter = request.app.state.ai
    return [
        PayerInfo(id=payer.id, unit=payer.unit, reserves=payer.reserves)
        for payer in ai.meter.payers.values()
        if await payer.available(session, user.id)
    ]
