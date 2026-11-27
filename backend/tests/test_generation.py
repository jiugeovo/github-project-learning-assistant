"""Cost routing, real usage metadata and durable per-version provenance."""
import asyncio
import json

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel, FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from app.config import Settings
from app.db import Store
from app.domain import AppError
from app.project_views import export_markdown
from app.model import AnswerEngine, _needs_rewrite
from app.model_client import _usage
from test_model import FILES, REPO
from test_store import FILE, REPO as STORE_REPO


ANSWER = {'content': '资料不足，请补充文件。', 'citation_ids': [], 'insufficient': True}


@pytest.mark.parametrize('question,expected', [
    ('Scheduler.run_pending 是什么？', False), ('`run_pending` 如何实现？', False),
    ('Scheduler 有什么作用？', False), ('它具体怎么运行？', True),
    ('what does it return?', True), ('为什么？', True), ('这个函数呢？', True),
])
def test_query_routing(question, expected):
    assert _needs_rewrite(question) is expected


@pytest.mark.asyncio
@pytest.mark.parametrize('rewrite', ['not JSON', '{}', '{"query": ""}', '{"query": 1}'])
async def test_optional_bad_rewrite_falls_back_to_local_history(rewrite):
    model = FakeListChatModel(responses=[rewrite, json.dumps(ANSWER, ensure_ascii=False)])
    result = await AnswerEngine(Settings(), chat_model=model).answer(REPO, FILES, '它如何运行？', [
        {'role': 'user', 'content': 'Scheduler run_pending'},
    ])
    data = result['generation']
    assert data['strategy'] == 'local_fallback' and len(data['calls']) == 2
    assert data['warnings'] and data['calls'][0]['status'] == 'invalid_response'


@pytest.mark.asyncio
async def test_rewrite_timeout_does_not_trigger_second_paid_call():
    model = FakeListChatModel(responses=['{}'], sleep=.1)
    engine = AnswerEngine(Settings(model_timeout=.01), chat_model=model)
    with pytest.raises(AppError) as caught:
        await engine.answer(REPO, FILES, '它如何运行？', [{'role': 'user', 'content': 'Scheduler'}])
    assert caught.value.code == 'model_timeout'


def test_raw_provider_usage_and_unknown_not_invented():
    response = AIMessage(content='{}', response_metadata={'token_usage': {
        'prompt_tokens': 120, 'completion_tokens': 30, 'prompt_tokens_details': {'cached_tokens': 64},
    }, 'secret': 'must-never-leave-server'})
    assert _usage(response) == {'input_tokens': 120, 'output_tokens': 30, 'cache_read_tokens': 64}
    assert _usage(AIMessage(content='{}')) == {'input_tokens': None, 'output_tokens': None, 'cache_read_tokens': None}


@pytest.mark.asyncio
async def test_usage_is_request_local_and_does_not_leak_metadata():
    response = AIMessage(content=json.dumps(ANSWER, ensure_ascii=False), usage_metadata={
        'input_tokens': 100, 'output_tokens': 20, 'total_tokens': 120,
        'input_token_details': {'cache_read': 40},
    }, response_metadata={'headers': {'authorization': 'never-persist-this'}})
    engine = AnswerEngine(Settings(), chat_model=FakeMessagesListChatModel(responses=[response]))
    first, second = await asyncio.gather(
        engine.answer(REPO, FILES, 'Scheduler', []), engine.answer(REPO, FILES, 'run_pending', []),
    )
    for result in (first, second):
        assert len(result['generation']['calls']) == 1
        assert result['generation']['calls'][0]['cache_read_tokens'] == 40
        assert 'never-persist' not in json.dumps(result)
    assert first['generation'] is not second['generation']


def test_generation_versions_survive_restart_and_export(tmp_path):
    store = Store(tmp_path)
    store.initialize()
    sid = store.create_session(STORE_REPO, [FILE], 'offline')
    data = {'strategy': 'direct', 'calls': [], 'warnings': [], 'chunk_count': 1, 'context_chars': 12}
    store.save_answer(sid, '问题', {**ANSWER, 'generation': data})
    original = store.detail(sid)['messages'][-1]
    task = store.new_task('regenerate', {'message_id': original['id'], 'expected_version': 1}, sid)
    store.update_task(task['id'], 'running')
    newer = {**data, 'context_chars': 21}
    store.complete_task(task['id'], {**ANSWER, 'generation': newer}, 'offline')
    store.initialize()
    detail = store.detail(sid)
    versions = detail['messages'][-1]['versions']
    assert versions[0]['generation'] == data and versions[1]['generation'] == newer
    assert detail['messages'][-1]['generation'] == newer
    assert '21 字符' in export_markdown(detail) and '12 字符' not in export_markdown(detail)


def test_existing_version_schema_migrates_without_deleting_versions(tmp_path):
    store = Store(tmp_path)
    store.initialize()
    sid = store.create_session(STORE_REPO, [FILE], 'offline')
    store.save_answer(sid, '历史问题', ANSWER)
    original = store.detail(sid)['messages']
    with store.connection() as c:
        c.execute('ALTER TABLE answer_versions DROP COLUMN generation')
    store.initialize()
    store.initialize()
    assert store.detail(sid)['messages'] == original
