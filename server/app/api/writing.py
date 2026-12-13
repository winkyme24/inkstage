from fastapi import APIRouter

from app.api.scenes import ReadStore, WriteStore
from app.core.user_text import STORED_TEXT
from app.services.scene_data import Writing

router = APIRouter(prefix="/api/projects/{project_id}/writing")


@router.get("")
async def get_writing(store: ReadStore) -> Writing:
    return Writing.model_validate(store.project.writing, context=STORED_TEXT)


@router.put("")
async def put_writing(data: Writing, store: WriteStore) -> Writing:
    return await store.save_writing(data)
