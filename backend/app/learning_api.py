"""HTTP contract for project conversations, saved source and learning state."""
from typing import Literal

from fastapi import APIRouter, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

from .chatgpt_api import ChatGPTSelection
from .domain import MAX_FILES


class PreviewInput(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    session_id: str | None = Field(default=None, min_length=1, max_length=128)


class PathsInput(BaseModel):
    paths: list[str] = Field(default_factory=list, max_length=MAX_FILES)
    all_files: bool = False

    @model_validator(mode='after')
    def reading_scope(self):
        if not self.all_files and not self.paths:
            raise ValueError('请选择文件或读取整个仓库。')
        return self


class SessionInput(PathsInput):
    preview_id: str = Field(min_length=1, max_length=128)
    session_id: str | None = Field(default=None, min_length=1, max_length=128)


class LocalProjectInput(BaseModel):
    repo_path: str = Field(min_length=1, max_length=4096)
    session_id: str | None = Field(default=None, min_length=1, max_length=128)


class ReviewReference(BaseModel):
    review_id: str = Field(min_length=1, max_length=64)
    finding_id: str = Field(min_length=1, max_length=64)


class QuestionInput(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    review: ReviewReference | None = None
    chatgpt: ChatGPTSelection | None = None
    context: Literal['general', 'repository'] | None = Field(default=None, json_schema_extra={'deprecated': True})


class RegenerateInput(BaseModel):
    expected_version: int = Field(ge=1, strict=True)
    chatgpt: ChatGPTSelection | None = None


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


def project_router(project):
    router = APIRouter(prefix='/api')
    store = project.store

    @router.post('/previews', status_code=202)
    async def preview(body: PreviewInput):
        return project.launch('preview', {'url': body.url}, body.session_id)

    @router.post('/sessions', status_code=202)
    async def create_session(body: SessionInput):
        return project.launch('session', body.model_dump(exclude={'session_id'}), body.session_id)

    @router.post('/sessions/local', status_code=202)
    async def local_session(body: LocalProjectInput):
        return project.open_local(body.repo_path, body.session_id)

    @router.post('/sessions/chat', status_code=202)
    async def start_chat(body: QuestionInput):
        return project.ask(None, body.question, body.review.model_dump() if body.review else None,
                           chatgpt=body.chatgpt.model_dump() if body.chatgpt else None, context=body.context)

    @router.get('/sessions')
    async def sessions(archived: bool = False):
        return {'sessions': store.list_sessions(archived)}

    @router.get('/sessions/{sid}')
    async def session(sid: str):
        return project.detail(sid)

    @router.post('/sessions/{sid}/files', status_code=202)
    async def add_files(sid: str, body: PathsInput):
        return project.launch('files', body.model_dump(), sid)

    @router.post('/sessions/{sid}/guide', status_code=202)
    async def guide(sid: str):
        return project.launch('guide', {}, sid)

    @router.post('/sessions/{sid}/messages', status_code=202)
    async def message(sid: str, body: QuestionInput):
        return project.ask(sid, body.question, body.review.model_dump() if body.review else None,
                           chatgpt=body.chatgpt.model_dump() if body.chatgpt else None, context=body.context)

    @router.post('/sessions/{sid}/messages/{mid}/regenerate', status_code=202)
    async def regenerate(sid: str, mid: str, body: RegenerateInput):
        payload = {'message_id': mid, 'expected_version': body.expected_version}
        if body.chatgpt:
            payload['chatgpt'] = body.chatgpt.model_dump()
        return project.launch('regenerate', payload, sid)

    @router.get('/sessions/{sid}/export')
    async def export(sid: str):
        return Response(project.export(sid), media_type='text/markdown; charset=utf-8',
                        headers={'Content-Disposition': f'attachment; filename="learning-{sid[:8]}.md"'})

    @router.get('/sessions/{sid}/source')
    async def source(sid: str, path: str = Query(min_length=1, max_length=2048)):
        return store.source(sid, path)

    @router.put('/sessions/{sid}/learning')
    async def learning(sid: str, body: LearningUpdate):
        return store.save_learning(sid, body.model_dump(exclude_none=True))

    @router.delete('/sessions/{sid}')
    async def delete(sid: str):
        await project.delete(sid)
        return {'deleted': True}

    @router.get('/sessions/{sid}/reviews')
    def project_reviews(sid: str):
        return project.review_activity(sid)

    return router
