"""HTTP workflow: background work computes results; one DB transaction commits them."""
from contextlib import asynccontextmanager, nullcontext
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from .chatgpt_api import chatgpt_router
from .config import ROOT, Settings, load_model_settings
from .db import Store
from .domain import AppError
from .github import GitHubClient
from .model import AnswerEngine
from .readonly_agent import ReadOnlyAgentEngine
from .settings_api import settings_router
from .learning_api import project_router
from .jobs import JobRunner
from .project_service import ProjectService
from .tasks_api import tasks_router
from .review_store import ReviewStore
from .review_api import review_router
from .review_service import ReviewService

DEFAULT_FRONTEND = ROOT / 'frontend' / 'dist'


def create_app(settings=None, github=None, engine=None, *, frontend_dir=DEFAULT_FRONTEND, chatgpt=None):
    settings = settings or Settings.from_env()
    load_model_settings(settings)
    store = Store(settings.data_dir, retrieval_backend=settings.retrieval_backend)
    reviews = ReviewStore(store)
    github = github or GitHubClient(settings)
    if settings.answer_strategy not in {'retrieval', 'readonly_agent'}:
        raise ValueError('answer_strategy must be retrieval or readonly_agent')
    engine = engine or (ReadOnlyAgentEngine(settings) if settings.answer_strategy == 'readonly_agent' else AnswerEngine(settings))
    runner = JobRunner()
    projects = ProjectService(settings, store, reviews, github, engine, runner, chatgpt=chatgpt)

    @asynccontextmanager
    async def lifespan(app):
        with chatgpt.storage.claim() if chatgpt is not None else nullcontext():
            load_model_settings(settings, migrate_legacy=True)
            store.initialize()
            reviews.initialize()
            try:
                yield
            finally:
                await runner.shutdown()

    app = FastAPI(title='鉴微 · 程序员的 AI 助手', lifespan=lifespan)
    app.state.store = store
    app.state.settings = settings
    app.state.review_store = reviews

    @app.middleware('http')
    async def local_only(request: Request, call_next):
        hostname = request.url.hostname
        if hostname not in {'127.0.0.1', 'localhost', '::1', 'testserver'}:
            return JSONResponse({'error': {'code': 'invalid_host', 'message': '服务仅供本机访问。'}}, status_code=400)
        origin = request.headers.get('origin')
        oauth_callback = chatgpt is not None and request.method == 'GET' and request.url.path == '/auth/callback'
        if origin and not oauth_callback:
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
        result = {'status': 'ok', 'mode': settings.mode, 'model_configured': settings.model_configured,
                  'review_source_tools': True}
        if chatgpt is not None:
            result['chatgpt_available'] = True
            result['chatgpt_question_available'] = settings.mode == 'live'
        return result

    @app.get('/api/runtime')
    async def runtime():
        return {'product': 'yuema', 'protocol': 2}

    app.include_router(settings_router(settings, engine, runner))
    app.include_router(project_router(projects))
    app.include_router(tasks_router(store, projects.launch))
    app.include_router(review_router(ReviewService(settings, engine, reviews, runner, chatgpt=chatgpt)))
    if chatgpt is not None:
        app.include_router(chatgpt_router(chatgpt))

    # API misses must not be swallowed by the browser app.
    @app.api_route('/api/{path:path}', methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'])
    async def missing_api(path: str):
        raise AppError('not_found', '接口不存在。', 404)

    if frontend_dir is not None and frontend_dir.is_dir():
        app.mount('/', StaticFiles(directory=frontend_dir, html=True), name='frontend')
    return app
