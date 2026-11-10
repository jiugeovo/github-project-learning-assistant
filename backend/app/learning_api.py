"""Read only saved source, and persist personal learning state."""
import asyncio

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator


class Note(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: str = Field(min_length=1, max_length=4000)
    path: str = Field(default='', max_length=2048)

    @field_validator('text')
    @classmethod
    def nonempty_text(cls, text):
        if not text.strip():
            raise ValueError('笔记不能为空。')
        return text.strip()


class LearningUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: str | None = Field(default=None, max_length=120)
    archived: bool | None = None
    current_path: str | None = Field(default=None, max_length=2048)
    current_line: int | None = Field(default=None, ge=1, le=1000000, strict=True)
    completed: list[StrictInt] | None = Field(default=None, max_length=20)
    notes: list[Note] | None = Field(default=None, max_length=100)


def learning_router(store):
    router = APIRouter(prefix='/api/sessions')

    @router.get('/{sid}/source')
    async def source(sid: str, path: str = Query(min_length=1, max_length=2048)):
        return store.source(sid, path)

    @router.put('/{sid}/learning')
    async def learning(sid: str, body: LearningUpdate):
        return store.save_learning(sid, body.model_dump(exclude_none=True))

    @router.delete('/{sid}')
    async def delete(sid: str):
        await asyncio.to_thread(store.delete_session, sid)
        return {'deleted': True}

    return router
