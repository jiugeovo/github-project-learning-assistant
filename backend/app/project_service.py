"""Project conversations, saved activity and user-initiated work."""
import asyncio
from functools import partial

from .chatgpt_responses import ChatGPTModelClient
from .domain import AppError, MAX_FILES
from .jobs import run_job
from .local_repository import read_local_project
from .model import AnswerEngine
from .project_views import activity_order, export_markdown
from .review_questions import answer_about_finding


class ProjectService:
    def __init__(self, settings, store, reviews, github, engine, runner, *, chatgpt=None):
        self.settings = settings
        self.store = store
        self.reviews = reviews
        self.github = github
        self.engine = engine
        self.runner = runner
        self.chatgpt = chatgpt

    def launch(self, kind, payload, sid=None, retry_of=None):
        if kind in {'message', 'regenerate'} and (selection := payload.get('chatgpt')):
            if self.chatgpt is None or self.settings.mode != 'live':
                raise AppError('chatgpt_unavailable', '请在本机真实仓库模式的模型设置里连接 ChatGPT 套餐。', 409)
            self.chatgpt.check_model(selection['profile_id'], selection['model'])
        task = self.store.new_task(kind, payload, sid, retry_of, chat_mode=self.settings.mode)
        tid = task['id']
        self.runner.start(('project', tid), lambda: self._execute(tid, kind))
        return task

    def open_local(self, repo_path, sid=None):
        path = repo_path.strip()
        if not path:
            raise AppError('invalid_repository', '请填写本地 Git 仓库目录。')
        return self.launch('session', {'repo_path': path}, sid)

    def ask(self, sid, question, reference=None, *, chatgpt=None, context=None):
        question = question.strip()
        if not question:
            raise AppError('empty_question', '请输入问题。')
        payload = {'question': question}
        # Older clients can explicitly withhold repository material for a turn.
        if context == 'general':
            payload['repository_available'] = False
        elif context == 'repository':
            payload['repository_available'] = True
        if chatgpt:
            payload['chatgpt'] = chatgpt
        if reference:
            if not sid or context == 'general':
                raise AppError('invalid_review_context', '请在关联项目的对话里追问这条意见。', 422)
            self.reviews.project_finding(sid, reference['review_id'], reference['finding_id'])
            payload['review'] = reference
        return self.launch('message', payload, sid)

    def detail(self, sid):
        detail = self.store.detail(sid)
        reviews = self.reviews.for_project(sid)
        return {**detail, 'project_reviews': reviews,
                'activity': activity_order(detail['messages'], reviews['reviews'])}

    def review_activity(self, sid):
        reviews = self.reviews.for_project(sid)
        return {**reviews, 'activity': activity_order(self.store.message_order(sid), reviews['reviews'])}

    def export(self, sid):
        detail = self.store.detail(sid)
        reviews = [review for review in self.reviews.for_project(sid)['reviews'] if review['status'] == 'succeeded']
        return export_markdown(detail, reviews)

    async def delete(self, sid):
        await asyncio.to_thread(self.store.delete_session, sid, delete_reviews=self.reviews.conversations.delete_for_session)

    async def _calculate(self, task):
        payload, sid, kind = task['payload'], task['session_id'], task['kind']
        if kind == 'preview':
            return await self.github.preview(payload['url'])
        if kind == 'session':
            if 'repo_path' in payload:
                return await asyncio.to_thread(read_local_project, payload['repo_path'])
            preview = self.store.task(payload['preview_id'])
            if preview['kind'] != 'preview' or preview['status'] != 'succeeded' or preview['session_id'] not in (None, sid):
                raise AppError('preview_required', '请先完成仓库预览。')
            repo = preview['result']
            if payload.get('all_files'):
                return await self.github.read_repository(repo)
            return {'repo': repo, 'files': await self.github.read_files(repo, payload['paths'])}
        detail = self.store.detail(sid)
        repo = detail['repo']
        if kind == 'files':
            if repo.get('source') == 'local':
                raise AppError('fixed_local_snapshot', '本地源码已按固定提交读取。读取新版本请新建项目对话。', 409)
            if payload.get('all_files'):
                return await self.github.read_repository(repo)
            current = {f['path'] for f in detail['files']}
            additional = list(dict.fromkeys(p for p in payload['paths'] if p not in current))
            if len(current | set(additional)) > MAX_FILES:
                raise AppError('file_limit', f'会话最多读取 {MAX_FILES:,} 个文件，请减少新增文件。')
            return await self.github.read_files(repo, additional) if additional else []
        if kind == 'guide':
            return await self.engine.reading_guide(repo, self.store.files(sid))
        if kind == 'message':
            context = {'question': payload['question'], 'history': detail['messages'], 'review': payload.get('review'),
                       'repository_available': payload.get('repository_available', payload.get('context') != 'general'),
                       'before': task['created_at']}
        elif kind == 'regenerate':
            context = self.store.regeneration_context(sid, payload['message_id'], payload['expected_version'])
        else:
            raise AppError('unknown_task', '无法识别的任务类型。')
        engine = self.engine
        if selection := payload.get('chatgpt'):
            client = ChatGPTModelClient(self.chatgpt, selection['profile_id'], selection['model'],
                                        self.settings, task='问答')
            engine = AnswerEngine(self.settings, model_client=client)
        if context['review']:
            return await answer_about_finding(engine, self.reviews, repo, sid, context['review'],
                                              context['question'], context['history'])
        history = list(context['history'])
        if not context['repository_available']:
            repo = None
            # A 0.4.0 text-only turn must not add saved file paths to the provider request.
            history = [{'role': m['role'], 'content': m['content']} for m in history]
        if repo:
            for review in self.reviews.for_project(sid)['reviews']:
                if review['status'] == 'succeeded' and review['created_at'] <= context['before']:
                    label = '离线演练审阅' if review['simulated'] else '审阅摘要（静态分析）'
                    history.append({'role': 'assistant', 'created_at': review['created_at'],
                                    'content': f"{label} · {review['purpose']}\n{review['summary']}"})
            history.sort(key=lambda item: item['created_at'])
        files = self.store.files(sid) if repo else []
        retrieval_options = {}
        if repo and self.store.retrieval_cache is not None:
            retrieval_options['retriever'] = lambda query, history: self.store.retrieve_chunks(sid, files, query, history)
        answer = await engine.answer(repo, files, context['question'], history, **retrieval_options)
        if answer.get('generation') is not None:
            answer['generation']['repository_available'] = repo is not None
        return answer

    async def _execute(self, tid, kind):
        async def save_result():
            task = self.store.task(tid, internal=True)
            timeout = 600 if task['payload'].get('all_files') else max(180, self.settings.model_timeout * 2 + 20)
            try:
                result = await asyncio.wait_for(self._calculate(task), timeout=timeout)
            except TimeoutError:
                raise AppError('timeout', '处理超时，请检查网络后重试。', 504) from None
            self.store.complete_task(tid, result, self.settings.mode, build_index=False)

        succeeded = await run_job(partial(self.store.update_task, tid), save_result,
                                  interrupted='服务中断，点击重试继续。',
                                  unexpected={'code': 'internal_error', 'message': '任务处理失败，请重试；重复发生时检查服务状态。'},
                                  log_event=f'task_failed kind={kind}')
        if succeeded and kind in {'session', 'files'} and self.store.retrieval_cache is not None:
            # The saved result remains succeeded even if the derived index fails.
            await asyncio.to_thread(self.store.refresh_index, self.store.task(tid)['session_id'])
