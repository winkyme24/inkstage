from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.core.auth import CurrentUser
from app.db.session import SessionDependency
from app.extensions.features import FeatureState
from app.extensions.loader import LoadedExtension

router = APIRouter(prefix="/api", tags=["extensions"])


class ExtensionInfo(BaseModel):
    name: str
    features: list[str]
    stores_project_data: bool


@router.get("/extensions")
async def list_extensions(request: Request, user: CurrentUser) -> list[ExtensionInfo]:
    extensions: tuple[LoadedExtension, ...] = request.app.state.extensions
    return [
        ExtensionInfo(
            name=item.name,
            stores_project_data=item.stores_project_data,
            features=[
                f"{item.name}.{feature}" for feature in sorted(item.feature_names)
            ],
        )
        for item in extensions
    ]


@router.get("/features")
async def list_features(
    request: Request, user: CurrentUser, session: SessionDependency
) -> dict[str, FeatureState]:
    user_id = user.id
    # Release the connection used by the shared sign-in check before calling
    # extension code, which opens its own short transactions as needed.
    await session.commit()
    extensions: tuple[LoadedExtension, ...] = request.app.state.extensions
    states: dict[str, FeatureState] = {}
    for item in extensions:
        states.update(await item.states(user_id))
    return states
