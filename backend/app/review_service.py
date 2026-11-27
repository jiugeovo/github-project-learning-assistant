"""Coordinate local Git previews, asynchronous reviews and finding follow-ups."""
import asyncio
from functools import partial

from .chatgpt_responses import ChatGPTModelClient
from .domain import AppError
from .jobs import run_job
from .local_repository import capture_repository, match_review_repository
from .review import ReviewEngine, prepare_batches
from .review_context import attach_context
from .review_recheck import capture_recheck, compare_evidence
from .review_views import public_snapshot


class ReviewService:
    def __init__(self, settings, engine, store, runner, *, chatgpt=None):
        self.settings = settings
        self.reviewer = ReviewEngine(engine)
        self.store = store
        self.runner = runner
        self.chatgpt = chatgpt

    def preview(self, options, conversation_id=None, focus='', project_session_id=None):
        if project_session_id:
            repo = self.store.store.repository(project_session_id)
            if repo is None:
                raise AppError('repository_required', '请先为这条对话选择仓库。', 409)
            options = {**options, 'repo_path': match_review_repository(repo, options['repo_path'])}
        snapshot = capture_repository(**options)
        attach_context(snapshot)
        return self.preview_snapshot(self.store.save_snapshot(snapshot, conversation_id, focus, project_session_id))

    def preview_snapshot(self, snapshot):
        batches = prepare_batches(snapshot)
        view = public_snapshot(snapshot, batches)
        view['conversation_id'] = self.store.conversations.for_snapshot(snapshot['id'])
        for batch, matches in zip(view['batches'], self.store.memories.for_preview(snapshot, batches)):
            batch['memory_matches'] = matches
        return view

    def detail(self, rid):
        detail = self.store.detail(rid)
        detail['snapshot'] = public_snapshot(self.store.snapshot(detail['snapshot_id']))
        detail['conversation_id'] = self.store.conversations.for_snapshot(detail['snapshot_id'])
        sources = self.store.memories.sources(rid)
        if sources:
            detail['remembered_sources'] = sources
        return detail

    @staticmethod
    def _stale(snapshot):
        current = capture_repository(**snapshot['options'])
        return current['fingerprint'] != snapshot['fingerprint']

    def stale(self, rid):
        return self._stale(self.store.snapshot(self.store.snapshot_id_for_review(rid)))

    async def start(self, snapshot_id, batch, purpose, use_project_memory=False, *, chatgpt=None):
        snapshot = self.store.snapshot(snapshot_id)
        batches = prepare_batches(snapshot)
        if not 0 <= batch < len(batches):
            raise AppError('invalid_batch', '没有可审阅的当前批次，请检查跳过内容或重新预览。')
        origin = snapshot.get('recheck_of')
        if origin and batch not in origin['related_batches']:
            raise AppError('invalid_batch', '请选择包含原意见相关文件的批次。')
        if await asyncio.to_thread(self._stale, snapshot):
            raise AppError('stale_preview', '仓库已变化，请重新预览后再开始审阅。', 409)
        reviewer = self.reviewer
        if chatgpt:
            if self.chatgpt is None or self.settings.mode != 'live':
                raise AppError('chatgpt_unavailable', '请在本机真实仓库模式的模型设置里连接 ChatGPT 套餐。', 409)
            profile_id, selected = chatgpt['profile_id'], chatgpt['model']
            self.chatgpt.check_model(profile_id, selected)
            reviewer = ReviewEngine(ChatGPTModelClient(self.chatgpt, profile_id, selected, self.settings))
            model = f'ChatGPT 套餐 · {selected}'
        else:
            if not self.settings.model_configured:
                raise AppError('model_not_configured', '请先在设置中配置模型。', 503)
            model = self.settings.openai_model if self.settings.mode == 'live' else '离线演练'
        entries = await asyncio.to_thread(self.store.memories.for_review, snapshot, batch, batches[batch]) if use_project_memory else []
        memory_context = {'enabled': use_project_memory, 'entries': entries}
        if len(self.runner) >= 4:
            raise AppError('busy', '已有任务正在处理，请稍后重试。', 429)
        rid = self.store.create(snapshot_id, purpose.strip(), batch, model, memory_context)
        self.runner.start(('review', rid), lambda: self._execute(reviewer, rid, snapshot, batch, purpose, memory_context))
        return self.detail(rid)

    async def _execute(self, reviewer, rid, snapshot, batch, purpose, memory_context):
        async def save_result():
            result = await reviewer.review(snapshot, batch, purpose, memory_context,
                                           on_step=partial(self.store.append_read_step, rid))
            self.store.update(rid, 'succeeded', result=result)

        await run_job(partial(self.store.update, rid), save_result,
                      interrupted='服务中断，可用已保存快照重新审阅。',
                      unexpected={'code': 'review_failed', 'message': '审阅失败，请检查服务状态后手动重试。'},
                      log_event='review_failed')

    def feedback(self, rid, fid, decision, note, reason):
        if reason and decision != 'dismissed':
            raise AppError('invalid_feedback', '误报或暂不处理只能用于忽略的意见。')
        self.store.feedback(rid, fid, decision, note, reason)
        return self.detail(rid)

    def open_recheck(self, rid, fid):
        original, finding, _ = self.store.finding_context(rid, fid)
        current = capture_recheck(original, finding, rid)
        sid = self.store.save_recheck(rid, fid, current)
        return self.recheck(rid, fid, sid)

    def recheck(self, rid, fid, sid):
        original, finding, purpose = self.store.finding_context(rid, fid)
        record = next((r for r in finding.get('rechecks', []) if r['snapshot_id'] == sid), None)
        if record is None:
            raise AppError('recheck_not_found', '找不到这条意见对应的复查记录。', 404)
        current = self.store.snapshot(sid)
        origin = current['recheck_of']
        batches = prepare_batches(current)
        contexts = current.get('context_batches')
        choices = []
        for i in origin['related_batches']:
            evidence = contexts[i]['evidence'] if contexts else []
            choices.append({'index': i, 'paths': batches[i]['paths'],
                            'context_paths': sorted({source['path'] for source in evidence})})
        return {'record': record, 'origin': origin, 'purpose': purpose, 'scope': current['scope'],
                'context_mode': current['options'].get('context_mode', 'direct'),
                'original_fingerprint': original['fingerprint'], 'files': compare_evidence(original, current, finding),
                'batches': choices, 'reviews': self.store.child_reviews(sid)}
