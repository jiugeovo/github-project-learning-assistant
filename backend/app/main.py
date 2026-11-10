"""HTTP workflow: background work computes results; one DB transaction commits them."""
import asyncio
import logging
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator
from .config import ROOT, Settings, load_model_settings
from .db import Store
from .domain import AppError, MAX_FILES
from .github import GitHubClient
from .model import AnswerEngine
from .readonly_agent import ReadOnlyAgentEngine
from .settings_api import settings_router
from .learning_api import learning_router
from .tasks_api import tasks_router

logger = logging.getLogger('learning_assistant')


class PreviewInput(BaseModel):
    url: str = Field(min_length=1, max_length=2048)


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


class QuestionInput(BaseModel):
    question: str = Field(min_length=1, max_length=4000)


class RegenerateInput(BaseModel):
    expected_version: int = Field(ge=1, strict=True)


def export_markdown(detail):
    repo = detail['repo']
    lines = [f"# {repo['full_name']} · 学习记录", '', f"仓库：{repo['url']}", '', f"版本：`{repo['commit']}`", '']
    learning = detail.get('learning') or {}
    if learning.get('title'):
        lines += ['名称：' + learning['title'], '']
    if detail['mode'] == 'offline':
        lines += ['模式：离线样例（简化测试数据）', '']
    lines += ['## 已读取文件', ''] + [f"- `{f['path']}`（{f['line_count']} 行）" for f in detail['files']] + ['']

    def source(citation):
        label = f"{citation['path']} L{citation['start_line']}–L{citation['end_line']}"
        if citation.get('id'):
            label = f"[{citation['id']}] " + label
        return f"[{label}]({citation['url']})" if citation.get('url') else label + '（离线样例）'

    def generation_info(data):
        if not data:
            return []
        label = lambda value: '未返回' if value is None else str(value)
        result = [f"检索片段：{data['chunk_count']}；上下文：{data['context_chars']} 字符；调用：{len(data['calls'])} 次。", '']
        for call in data['calls']:
            purpose = {'rewrite': '检索词改写', 'answer': '回答', 'guide': '阅读建议'}.get(call['purpose'], '模型')
            result += [f"- {purpose}：输入 {label(call['input_tokens'])} / 输出 {label(call['output_tokens'])} Token；缓存命中 {label(call['cache_read_tokens'])} Token。"]
        return result + ['', *data.get('warnings', []), '']

    if detail['guide']:
        lines += ['## 阅读顺序', '']
        for index, step in enumerate(detail['guide'].get('steps', []), 1):
            lines += [f"### {index}. {step['title']}", '', step['reason'], '', source(step['citation']), '']
            if index - 1 in learning.get('completed', []):
                lines += ['阅读状态：已完成', '']
        if detail['guide'].get('insufficient'):
            lines += ['当前已读取资料不足以形成完整阅读顺序。', '']
        lines += generation_info(detail['guide'].get('generation'))
    lines += ['## 问答', '']
    for message in detail['messages']:
        title = '提问' if message['role'] == 'user' else f"回答（第 {message.get('version', 1)} 版，最新）"
        lines += ['### ' + title, '', message['content'], '']
        if message['citations']:
            lines += [f'- {source(c)}' for c in message['citations']] + ['']
        lines += generation_info(message.get('generation'))
    if learning.get('notes'):
        lines += ['## 学习笔记', '']
        for note in learning['notes']:
            if note.get('path'):
                lines += [f"文件：`{note['path']}`", '']
            lines += [note['text'], '']
    return '\n'.join(lines)


def create_app(settings=None, github=None, engine=None):
    settings = settings or Settings.from_env()
    load_model_settings(settings)
    store = Store(settings.data_dir, retrieval_backend=settings.retrieval_backend)
    github = github or GitHubClient(settings)
    if settings.answer_strategy not in {'retrieval', 'readonly_agent'}:
        raise ValueError('answer_strategy must be retrieval or readonly_agent')
    engine = engine or (ReadOnlyAgentEngine(settings) if settings.answer_strategy == 'readonly_agent' else AnswerEngine(settings))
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
            if payload.get('all_files'):
                return await github.read_repository(repo)
            files = await github.read_files(repo, payload['paths'])
            return {'repo': repo, 'files': files}
        detail = store.detail(sid)
        if task['kind'] == 'files':
            if payload.get('all_files'):
                return await github.read_repository(detail['repo'])
            current = {f['path'] for f in detail['files']}
            additional = list(dict.fromkeys(p for p in payload['paths'] if p not in current))
            if len(current | set(additional)) > MAX_FILES:
                raise AppError('file_limit', f'会话最多读取 {MAX_FILES:,} 个文件，请减少新增文件。')
            return await github.read_files(detail['repo'], additional) if additional else []
        files = store.files(sid)
        if task['kind'] == 'guide':
            return await engine.reading_guide(detail['repo'], files)
        retrieval_options = {}
        if store.retrieval_cache is not None:
            retrieval_options['retriever'] = lambda query, history: store.retrieve_chunks(sid, files, query, history)
        if task['kind'] == 'message':
            return await engine.answer(detail['repo'], files, payload['question'], detail['messages'], **retrieval_options)
        if task['kind'] == 'regenerate':
            context = store.regeneration_context(sid, payload['message_id'], payload['expected_version'])
            return await engine.answer(detail['repo'], files, context['question'], context['history'], **retrieval_options)
        raise AppError('unknown_task', '无法识别的任务类型。')

    async def execute(tid):
        store.update_task(tid, 'running')
        try:
            task = store.task(tid, internal=True)
            timeout = 600 if task['payload'].get('all_files') else max(180, settings.model_timeout * 2 + 20)
            result = await asyncio.wait_for(calculate(task), timeout=timeout)
            store.complete_task(tid, result, settings.mode, build_index=False)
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
        else:
            # Source commit already succeeded. Cache cancellation/failure must
            # never relabel that committed task as failed or interrupted.
            if task['kind'] in {'session', 'files'} and store.retrieval_cache is not None:
                await asyncio.to_thread(store.refresh_index, store.task(tid)['session_id'])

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

    app.include_router(settings_router(settings, engine, running))
    app.include_router(learning_router(store))
    app.include_router(tasks_router(store, launch))

    @app.post('/api/previews', status_code=202)
    async def preview(body: PreviewInput):
        return launch('preview', body.model_dump())

    @app.post('/api/sessions', status_code=202)
    async def create_session(body: SessionInput):
        return launch('session', body.model_dump())

    @app.get('/api/sessions')
    async def sessions(archived: bool = False):
        return {'sessions': store.list_sessions(archived)}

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

    @app.post('/api/sessions/{sid}/messages/{mid}/regenerate', status_code=202)
    async def regenerate(sid: str, mid: str, body: RegenerateInput):
        return launch('regenerate', {'message_id': mid, 'expected_version': body.expected_version}, sid)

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
