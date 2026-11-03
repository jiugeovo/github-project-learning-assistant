import hashlib
import json
from pathlib import Path

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from app.config import ROOT, Settings
from app.domain import AppError
from app.model import AnswerEngine, _bounded_chunks
from app.retrieval import select_chunks


FIXTURE = Path(__file__).parent / 'fixtures/schedule/source.py.txt'
CODE = FIXTURE.read_text(encoding='utf-8')
FILES = [{'path': 'schedule/__init__.py', 'content': CODE}]
RUBRIC = json.loads((ROOT / 'docs/testing/schedule-questions.json').read_text(encoding='utf-8'))
REPO = {'full_name': RUBRIC['repository'], 'commit': RUBRIC['commit']}


def test_pinned_source_matches_original_git_blob_and_line():
    data = CODE.encode('utf-8')
    assert hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest() == '8e12eeb74ed0ccc20991bb96f0f738a1b339228d'
    assert 'def every(self' in CODE.splitlines()[161]


@pytest.mark.parametrize('case', [c for c in RUBRIC['cases'] if c['required']], ids=lambda case: case['id'])
def test_fixed_questions_recall_required_implementation_after_context_bounds(case):
    chunks = _bounded_chunks(FILES, select_chunks(FILES, case['question'], case['history']))
    for item in case['required']:
        assert any(item['symbol'] in c.get('symbols', []) and item['needle'] in c['text'] for c in chunks), item
    for chunk in chunks:
        assert chunk['text'] == '\n'.join(CODE.splitlines()[chunk['start_line'] - 1:chunk['end_line']])


@pytest.mark.asyncio
async def test_source_grounded_answer_pipeline_with_fixed_claims():
    case = RUBRIC['cases'][0]
    chunks = _bounded_chunks(FILES, select_chunks(FILES, case['question'], []))
    ids = {name: next(c['id'] for c in chunks if name in c.get('symbols', []))
           for name in ['every', 'Scheduler.every', 'Job.do']}
    response = {
        'content': f"公开入口 `every` 委托 `default_scheduler.every` [{ids['every']}]。\n"
                   f"`Scheduler.every` 构造并返回 `Job(interval, self)` [{ids['Scheduler.every']}]。\n"
                   f"`Job.do` 通过 `functools.partial` 绑定回调，再调用 `self.scheduler.jobs.append(self)` 注册任务 [{ids['Job.do']}]。",
        'citation_ids': list(ids.values()), 'insufficient': False,
    }
    model = FakeListChatModel(responses=[json.dumps(response, ensure_ascii=False)])
    result = await AnswerEngine(Settings(), chat_model=model).answer(REPO, FILES, case['question'], [])
    assert result['content'] == response['content']
    assert any(c['start_line'] == 162 and c['end_line'] == 170 for c in result['citations'])
    assert all(REPO['commit'] in c['url'] for c in result['citations'])


@pytest.mark.asyncio
async def test_no_database_implementation_returns_information_gap_not_invention():
    response = {'content': '当前资料没有 quantum_database_write 的实现，无法确认数据库保存方式。',
                'citation_ids': [], 'insufficient': True}
    model = FakeListChatModel(responses=[json.dumps(response, ensure_ascii=False)])
    result = await AnswerEngine(Settings(), chat_model=model).answer(REPO, FILES, RUBRIC['cases'][-1]['question'], [])
    assert result['insufficient'] and not result['citations']


@pytest.mark.asyncio
async def test_wrong_claim_identifier_is_rejected_even_with_real_source_id():
    case = RUBRIC['cases'][1]
    chunks = _bounded_chunks(FILES, select_chunks(FILES, case['question'], []))
    cid = next(c['id'] for c in chunks if 'Scheduler.every' in c.get('symbols', []))
    response = {'content': f'`Scheduler.every` 调用 `persist_database` 保存任务 [{cid}]。',
                'citation_ids': [cid], 'insufficient': False}
    model = FakeListChatModel(responses=[json.dumps(response, ensure_ascii=False)])
    with pytest.raises(AppError, match='引用'):
        await AnswerEngine(Settings(), chat_model=model).answer(REPO, FILES, case['question'], [])
