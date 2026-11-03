"""Task status and explicit retries; execution remains in the workflow service."""
from fastapi import APIRouter
from .domain import AppError


def tasks_router(store, launch):
    router = APIRouter()
    @router.get('/api/tasks/{tid}')
    async def task(tid: str):
        return store.task(tid)

    @router.post('/api/tasks/{tid}/retry', status_code=202)
    async def retry(tid: str):
        old = store.task(tid, internal=True)
        if old['status'] not in {'failed', 'interrupted'}:
            raise AppError('not_retryable', '只能重试失败或中断的任务。', 409)
        return launch(old['kind'], old['payload'], old['session_id'], old['id'])

    return router
