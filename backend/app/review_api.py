"""Local review endpoints; all model requests are explicit and asynchronous."""
from typing import Literal

from fastapi import APIRouter, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .chatgpt_api import ChatGPTSelection
from .review_service import ReviewService
from .review_views import export_review


class PreviewInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    conversation_id: str | None = Field(default=None, min_length=1, max_length=64)
    project_session_id: str | None = Field(default=None, min_length=1, max_length=64)
    focus: str = Field(default='', max_length=3000)
    repo_path: str = Field(min_length=1, max_length=4096)
    scope: Literal['worktree', 'staged', 'branch'] = 'worktree'
    base_ref: str = Field(default='main', min_length=1, max_length=200)
    head_ref: str = Field(default='HEAD', min_length=1, max_length=200)
    include_untracked: bool = False
    context_mode: Literal['direct', 'crossfile', 'agent'] = 'crossfile'


class StartInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    snapshot_id: str = Field(min_length=1, max_length=64)
    batch_index: int = Field(default=0, ge=0, strict=True)
    purpose: str = Field(default='', max_length=3000)
    use_project_memory: bool = Field(default=False, strict=True)
    chatgpt: ChatGPTSelection | None = None


class FeedbackInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    decision: Literal['unreviewed', 'accepted', 'dismissed']
    dismiss_reason: Literal['false_positive', 'deferred'] | None = None
    note: str = Field(default='', max_length=1000)


class ManualFindingLocation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    path: str = Field(min_length=1, max_length=2048)
    side: Literal['old', 'new']
    start_line: int = Field(ge=1, strict=True)
    end_line: int = Field(ge=1, strict=True)


class ManualFindingInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    location: ManualFindingLocation
    title: str = Field(min_length=1, max_length=200)
    trigger: str = Field(min_length=1, max_length=2000)
    impact: str = Field(min_length=1, max_length=2000)

    @field_validator('title', 'trigger', 'impact')
    @classmethod
    def nonempty_text(cls, text):
        if not text.strip():
            raise ValueError('人工意见的标题、触发条件和影响不能为空。')
        return text.strip()


class RecheckOutcome(BaseModel):
    model_config = ConfigDict(extra='forbid')
    outcome: Literal['pending', 'fixed', 'still_present']
    note: str = Field(default='', max_length=1000)


class ProjectMemoryInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    remember: bool
    recheck_snapshot_id: str | None = Field(default=None, min_length=1, max_length=64)
    reason: str | None = Field(default=None, max_length=1000)


def review_router(service: ReviewService):
    router = APIRouter()
    reviews = service.store

    @router.get('/api/review-conversations')
    def conversations():
        return {'conversations': reviews.conversations.list()}

    @router.post('/api/review-conversations', status_code=201)
    def new_conversation():
        return reviews.conversations.create()

    @router.get('/api/review-conversations/{cid}')
    def conversation(cid: str):
        return reviews.conversations.detail(cid)

    @router.delete('/api/review-conversations/{cid}', status_code=204)
    def delete_conversation(cid: str):
        reviews.conversations.delete(cid)
        return Response(status_code=204)

    @router.get('/api/review-memories')
    def memories():
        return {'memories': reviews.memories.list()}

    @router.delete('/api/review-memories/{mid}', status_code=204)
    def delete_memory(mid: int):
        reviews.memories.delete(mid)
        return Response(status_code=204)

    @router.post('/api/reviews/preview')
    def preview(body: PreviewInput):
        options = body.model_dump(exclude={'conversation_id', 'focus', 'project_session_id'})
        return service.preview(options, body.conversation_id, body.focus, body.project_session_id)

    @router.get('/api/review-snapshots/{sid}/preview')
    def saved_preview(sid: str):
        return service.preview_snapshot(reviews.snapshot(sid))

    @router.get('/api/reviews')
    def history(include_previews: bool = False):
        data = {'reviews': reviews.list()}
        if include_previews:
            data['previews'] = reviews.recent_previews()
        return data

    @router.get('/api/review-snapshots/{sid}/source')
    async def snapshot_source(sid: str, path: str = Query(min_length=1), side: Literal['old', 'new'] = 'new'):
        return reviews.snapshot_source(sid, path, side)

    @router.post('/api/reviews', status_code=202)
    async def start(body: StartInput):
        return await service.start(body.snapshot_id, body.batch_index, body.purpose, body.use_project_memory,
                                   chatgpt=body.chatgpt.model_dump() if body.chatgpt else None)

    @router.get('/api/reviews/{rid}')
    async def detail(rid: str):
        return service.detail(rid)

    @router.post('/api/reviews/{rid}/check')
    def freshness(rid: str):
        return {'stale': service.stale(rid)}

    @router.get('/api/reviews/{rid}/source')
    async def source(rid: str, path: str = Query(min_length=1), side: Literal['old', 'new'] = 'new'):
        return reviews.source(rid, path, side)

    @router.get('/api/reviews/{rid}/sources')
    def sources(rid: str):
        return {'sources': reviews.source_options(rid)}

    @router.post('/api/reviews/{rid}/findings', status_code=201)
    def manual_finding(rid: str, body: ManualFindingInput):
        fid = reviews.add_manual_finding(rid, body.model_dump())
        return {'finding_id': fid, 'review': service.detail(rid)}

    @router.patch('/api/reviews/{rid}/findings/{fid}')
    async def feedback(rid: str, fid: str, body: FeedbackInput):
        note = body.note if 'note' in body.model_fields_set else None
        return service.feedback(rid, fid, body.decision, note, body.dismiss_reason)

    @router.put('/api/reviews/{rid}/findings/{fid}/project-memory')
    def project_memory(rid: str, fid: str, body: ProjectMemoryInput):
        reviews.memories.set(rid, fid, body.recheck_snapshot_id, body.remember, body.reason)
        return reviews.memories.sources(rid)

    @router.post('/api/reviews/{rid}/findings/{fid}/rechecks')
    def open_current_recheck(rid: str, fid: str):
        return service.open_recheck(rid, fid)

    @router.get('/api/reviews/{rid}/findings/{fid}/rechecks/{sid}')
    def read_recheck(rid: str, fid: str, sid: str):
        return service.recheck(rid, fid, sid)

    @router.put('/api/reviews/{rid}/findings/{fid}/rechecks/{sid}')
    def record_outcome(rid: str, fid: str, sid: str, body: RecheckOutcome):
        return reviews.save_recheck_outcome(rid, fid, sid, body.outcome, body.note)

    @router.get('/api/reviews/{rid}/export')
    async def export(rid: str):
        return Response(export_review(service.detail(rid)), media_type='text/markdown; charset=utf-8',
                        headers={'Content-Disposition': f'attachment; filename="review-{rid[:8]}.md"'})

    return router
