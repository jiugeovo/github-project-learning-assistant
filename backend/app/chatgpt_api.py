"""Account status and model names for the local workbench."""
from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field

from .domain import AppError


class AccountInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    profile_id: str = Field(pattern=r'^[a-f0-9]{32}$')


class SignInInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    profile_id: str | None = Field(default=None, pattern=r'^[a-f0-9]{32}$')
    consent: bool = False


class ChatGPTSelection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    profile_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    model: str = Field(min_length=1, max_length=160)


def chatgpt_router(connection):
    router = APIRouter()

    @router.get('/api/settings/chatgpt')
    async def status():
        async with connection.lock:
            return connection.status()

    @router.post('/api/settings/chatgpt/sign-in')
    async def begin(body: SignInInput):
        return {'authorization_url': await connection.begin(body.profile_id, consent=body.consent)}

    @router.delete('/api/settings/chatgpt/sign-in')
    async def cancel():
        return await connection.cancel()

    @router.put('/api/settings/chatgpt/account')
    async def select(body: AccountInput):
        return await connection.select(body.profile_id)

    @router.post('/api/settings/chatgpt/sign-out')
    async def disconnect(body: AccountInput):
        return await connection.disconnect(body.profile_id)

    @router.get('/api/settings/chatgpt/models')
    async def models(profile_id: str):
        return {'models': await connection.models(profile_id)}

    @router.get('/auth/callback', include_in_schema=False)
    async def callback(state: str = '', code: str = '', client_id: str = '', error: str = ''):
        try:
            message = await connection.complete(state=state, code=code, client_id=client_id, error=error)
            status_code = 200
        except AppError as exc:
            message, status_code = exc.message, exc.status_code
        return HTMLResponse(f'<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
                            f'<title>鉴微 · ChatGPT 授权</title><h1>{escape(message)}</h1>'
                            '<p>可以关闭此页并返回鉴微。</p></html>', status_code=status_code,
                            headers={'Cache-Control': 'no-store', 'Content-Security-Policy': "default-src 'none'"})

    return router
