"""HTTP workflow: background work computes results; one DB transaction commits them."""
import asyncio
import logging
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .config import ROOT, Settings
from .db import Store
from .domain import AppError, MAX_FILES
from .github import GitHubClient
from .model import AnswerEngine

logger = logging.getLogger('learning_assistant')


class PreviewInput(BaseModel):
    url: str = Field(min_length=1, max_length=2048)


class PathsInput(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=MAX_FILES)


class SessionInput(PathsInput):
    preview_id: str = Field(min_length=1, max_length=128)


class QuestionInput(BaseModel):
    question: str = Field(min_length=1, max_length=4000)


def export_markdown(detail):
    repo = detail['repo']
    lines = [f"# {repo['full_name']} · 学习记录", '', f"仓库：{repo['url']}", '', f"版本：`{repo['commit']}`", '']
    if detail['mode'] == 'offline':
        lines += ['模式：离线样例（简化测试数据）', '']
    lines += ['## 已读取文件', ''] + [f"- `{f['path']}`（{f['line_count']} 行）" for f in detail['files']] + ['']

    def source(citation):
        label = f"{citation['path']} L{citation['start_line']}–L{citation['end_line']}"
        if citation.get('id'):
            label = f"[{citation['id']}] " + label
        return f"[{label}]({citation['url']})" if citation.get('url') else label + '（离线样例）'

    if detail['guide']:
        lines += ['## 阅读顺序', '']
        for index, step in enumerate(detail['guide'].get('steps', []), 1):
            lines += [f"### {index}. {step['title']}", '', step['reason'], '', source(step['citation']), '']
        if detail['guide'].get('insufficient'):
            lines += [str(detail['guide']['insufficient']), '']
    lines += ['## 问答', '']
    for message in detail['messages']:
        lines += ['### ' + ('提问' if message['role'] == 'user' else '回答'), '', message['content'], '']
        if message['citations']:
            lines += [f'- {source(c)}' for c in message['citations']] + ['']
    return '\n'.join(lines)


def create_app(settings=None, github=None, engine=None):
    settings = settings or Settings.from_env()
    store = Store(settings.data_dir)
    github = github or GitHubClient(settings)
    engine = engine or AnswerEngine(settings)
    running = set()

    async def calculate(task):
        payload, sid = task['payload'], task['session_id']
        if task['kind'] == 'preview':
            return await github.preview(payload['url'])
        if task['kind'] == 'session':
            preview = store.task(payload['preview_id'])
            if preview['kind'] != 'preview' or preview['status'] != 'succeeded':
                raise AppError('preview_required', '请先完成仓库预览。')
            repo = preview['result']
            files = await github.read_files(repo, payload['paths'])
            return {'repo': repo, 'files': files}
        detail = store.detail(sid)
        if task['kind'] == 'files':
            current = {f['path'] for f in detail['files']}
            additional = list(dict.fromkeys(p for p in payload['paths'] if p not in current))
            if len(current | set(additional)) > MAX_FILES:
                raise AppError('file_limit', '会话最多读取 20 个文件，请减少新增文件。')
            return await github.read_files(detail['repo'], additional) if additional else []
        files = store.files(sid)
        if task['kind'] == 'guide':
            return await engine.reading_guide(detail['repo'], files)
        if task['kind'] == 'message':
            return await engine.answer(detail['repo'], files, payload['question'], detail['messages'])
        raise AppError('unknown_task', '无法识别的任务类型。')

    async def execute(tid):
        store.update_task(tid, 'running')
        try:
            task = store.task(tid, internal=True)
            result = await asyncio.wait_for(calculate(task), timeout=max(180, settings.model_timeout * 2 + 20))
            store.complete_task(tid, result, settings.mode)
        except asyncio.CancelledError:
            store.update_task(tid, 'interrupted', error={'code': 'interrupted', 'message': '服务中断，点击重试继续。'})
            raise
        except AppError as exc:
            store.update_task(tid, 'failed', error=exc.detail())
        except TimeoutError:
            store.update_task(tid, 'failed', error={'code': 'timeout', 'message': '处理超时，请检查网络后重试。'})
        except Exception as exc:
            # Exception text may contain upstream request information or credentials.
            logger.error('task_failed kind=%s exception_type=%s', store.task(tid)['kind'], type(exc).__name__)
            store.update_task(tid, 'failed', error={'code': 'internal_error', 'message': '任务处理失败，请重试；重复发生时检查服务状态。'})

    def launch(kind, payload, sid=None, retry_of=None):
        task = store.new_task(kind, payload, sid, retry_of)
        worker = asyncio.create_task(execute(task['id']))
        running.add(worker)
        worker.add_done_callback(running.discard)
        return task

    @asynccontextmanager
    async def lifespan(app):
        store.initialize()
        yield
        pending = list(running)
        for worker in pending:
            worker.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    app = FastAPI(title='阅码 · GitHub 开源项目学习助手', lifespan=lifespan)
    app.state.store = store
    app.state.settings = settings

    @app.middleware('http')
    async def local_only(request: Request, call_next):
        hostname = request.url.hostname
        if hostname not in {'127.0.0.1', 'localhost', '::1', 'testserver'}:
            return JSONResponse({'error': {'code': 'invalid_host', 'message': '服务仅供本机访问。'}}, status_code=400)
        origin = request.headers.get('origin')
        if origin:
            try:
                parsed = urlsplit(origin)
                request_port = request.url.port or (443 if request.url.scheme == 'https' else 80)
                origin_port = parsed.port or (443 if parsed.scheme == 'https' else 80)
                same_origin = (parsed.scheme == request.url.scheme and parsed.hostname == hostname
                               and origin_port == request_port)
                dev_origin = (parsed.scheme == 'http' and parsed.hostname == hostname
                              and hostname in {'127.0.0.1', 'localhost', '::1'} and origin_port == 5173)
                allowed = ((same_origin or dev_origin) and not parsed.username and not parsed.password
                           and not parsed.path and not parsed.query and not parsed.fragment)
            except ValueError:
                allowed = False
            if not allowed:
                return JSONResponse({'error': {'code': 'invalid_origin', 'message': '请从本机页面访问。'}}, status_code=403)
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['X-Frame-Options'] = 'DENY'
        if request.url.path.startswith('/api'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.exception_handler(AppError)
    async def app_error(request, exc):
        return JSONResponse({'error': exc.detail()}, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return JSONResponse({'error': {'code': 'invalid_input', 'message': '请检查输入内容、文件数量或问题长度。'}}, status_code=422)

    @app.get('/api/health')
    async def health():
        return {'status': 'ok', 'mode': settings.mode, 'model_configured': settings.model_configured}

    @app.post('/api/previews', status_code=202)
    async def preview(body: PreviewInput):
        return launch('preview', body.model_dump())

    @app.get('/api/tasks/{tid}')
    async def task(tid: str):
        return store.task(tid)

    @app.post('/api/tasks/{tid}/retry', status_code=202)
    async def retry(tid: str):
        old = store.task(tid, internal=True)
        if old['status'] not in {'failed', 'interrupted'}:
            raise AppError('not_retryable', '只能重试失败或中断的任务。', 409)
        return launch(old['kind'], old['payload'], old['session_id'], old['id'])

    @app.post('/api/sessions', status_code=202)
    async def create_session(body: SessionInput):
        return launch('session', body.model_dump())

    @app.get('/api/sessions')
    async def sessions():
        return {'sessions': store.list_sessions()}

    @app.get('/api/sessions/{sid}')
    async def session(sid: str):
        return store.detail(sid)

    @app.post('/api/sessions/{sid}/files', status_code=202)
    async def add_files(sid: str, body: PathsInput):
        return launch('files', body.model_dump(), sid)

    @app.post('/api/sessions/{sid}/guide', status_code=202)
    async def guide(sid: str):
        return launch('guide', {}, sid)

    @app.post('/api/sessions/{sid}/messages', status_code=202)
    async def message(sid: str, body: QuestionInput):
        question = body.question.strip()
        if not question:
            raise AppError('empty_question', '请输入问题。')
        return launch('message', {'question': question}, sid)

    @app.get('/api/sessions/{sid}/export')
    async def export(sid: str):
        detail = store.detail(sid)
        return Response(export_markdown(detail), media_type='text/markdown; charset=utf-8',
                        headers={'Content-Disposition': f'attachment; filename="learning-{sid[:8]}.md"'})

    # API misses must not be swallowed by the browser app.
    @app.api_route('/api/{path:path}', methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'])
    async def missing_api(path: str):
        raise AppError('not_found', '接口不存在。', 404)

    dist = ROOT / 'frontend' / 'dist'
    if dist.is_dir():
        app.mount('/', StaticFiles(directory=dist, html=True), name='frontend')
    return app


app = create_app()
