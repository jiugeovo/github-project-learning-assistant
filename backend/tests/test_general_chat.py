from fastapi.testclient import TestClient
import pytest

from app.application import create_app
from app.config import Settings
from app.domain import AppError
from app.model import AnswerEngine
from test_api import StubGitHub, wait_task


@pytest.mark.asyncio
async def test_reused_citations_keep_their_own_snapshot_and_cannot_be_invented():
    old = {'id': 'C1', 'path': 'main.py', 'start_line': 9, 'end_line': 10, 'url': '',
           'review_id': 'review-one', 'finding_id': 'F1', 'side': 'old'}
    newer = {'id': 'C1', 'path': 'main.py', 'start_line': 2, 'end_line': 3, 'url': ''}
    history = [{'role': 'assistant', 'content': '`hello` 返回旧值 [C1]。', 'citations': [old]},
               {'role': 'assistant', 'content': '`hello` 返回新值 [C1]。', 'citations': [newer]}]

    class Capture:
        invent = False
        omit = False

        async def invoke_json(self, instructions, payload, demo, *, calls, purpose):
            first, second = [m['sources'][0]['id'] for m in payload['history']]
            assert first != second and 'chunks' not in payload
            if self.omit:
                return {'content': '此前 `hello` 返回旧值。', 'citation_ids': []}
            key = 'C999' if self.invent else first
            return {'content': f'大家好。此前 `hello` 返回旧值 [{key}]。', 'citation_ids': [key]}

    model = Capture()
    engine = AnswerEngine(Settings(), model_client=model)
    answer = await engine.answer({'full_name': 'test'}, [], '整理之前的结论', history)
    saved, = answer['citations']
    assert {k: v for k, v in saved.items() if k != 'id'} == {k: v for k, v in old.items() if k != 'id'}
    model.invent = True
    with pytest.raises(AppError) as error:
        await engine.answer(None, [], '整理之前的结论', history)
    assert error.value.code == 'citation_invalid'
    model.omit = True
    with pytest.raises(AppError) as error:
        await engine.answer(None, [], '整理之前的结论', history)
    assert error.value.code == 'citation_invalid'


@pytest.mark.asyncio
async def test_example_citation_like_text_survives_the_next_turn():
    sample = '展示字面格式 `[C99]`。\n\n```python\nprint("[C11]")\n```'

    class Capture:
        async def invoke_json(self, instructions, payload, demo, *, calls, purpose):
            if payload['history']:
                assert payload['history'][0]['content'] == sample
                assert 'sources' not in payload['history'][0]
            return {'content': sample, 'citation_ids': []}

    engine = AnswerEngine(Settings(), model_client=Capture())
    first = await engine.answer(None, [], '举例显示引用编号', [])
    followup = await engine.answer(None, [], '接着举例', [{'role': 'assistant', **first}])
    assert followup['content'] == sample and followup['citations'] == []


def test_one_conversation_prompt_from_source_lookup_to_meeting_notes(tmp_path):
    requests = []

    class Capture:
        async def invoke_json(self, instructions, payload, offline_response, *, calls, purpose):
            requests.append((instructions, payload, purpose))
            if 'chunks' in payload:
                source = next(c for c in payload['chunks'] if 'def hello' in c['text'])
                key = source['id']
                return {'content': f'`hello` 的行为：\n`main.py` 返回“你好” [{key}]。', 'citation_ids': [key]}
            if '组会' in payload['question']:
                assert '返回“你好”' in payload['history'][-1]['content']
                source = payload['history'][-1]['sources'][0]
                key = source['id']
                return {'content': f'大家好。我们确认 `hello` 的返回值是“你好” [{key}]。欢迎大家提问。',
                        'citation_ids': [key]}
            if payload.get('can_search'):
                return {'query': 'hello'}
            return {'content': '可以用这段程序。\n\n```python\nprint(42)\n```'}

    settings = Settings(mode='offline', data_dir=tmp_path)
    engine = AnswerEngine(settings, model_client=Capture())
    with TestClient(create_app(settings, github=StubGitHub(), engine=engine)) as client:
        def done(path, body):
            response = client.post('/api/' + path, json=body)
            assert response.status_code == 202, response.text
            task = wait_task(client, response.json())
            assert task['status'] == 'succeeded', task
            return task

        assert client.get('/api/sessions').json()['sessions'] == []
        first = done('sessions/chat', {'question': '帮我解释这个 Python 报错。'})
        sid = first['session_id']
        base = 'sessions/' + sid
        detail = client.get('/api/' + base).json()
        assert detail['repo'] is None and detail['files'] == []
        answer = detail['messages'][1]
        assert answer['citations'] == [] and not requests[0][1].get('chunks')
        assert '程序员' in requests[0][0]
        assert client.post('/api/' + base + '/guide', json={}).status_code == 409
        preview = done('previews', {'url': 'https://github.com/demo/example', 'session_id': sid})
        assert done('sessions', {'session_id': sid, 'preview_id': preview['id'], 'paths': ['main.py']})['session_id'] == sid
        done(f'{base}/messages/{answer["id"]}/regenerate', {'expected_version': 1})
        assert not requests[-1][1].get('chunks')
        done(base + '/messages', {'question': 'hello 在哪里定义？'})
        assert requests[-1][2] == 'answer' and requests[-1][1]['chunks']
        initial = client.get('/api/' + base).json()['messages'][-1]['citations'][0]
        count = len(requests)
        done(base + '/messages', {'question': '把刚才的结论整理成一分钟的组会发言。'})
        assert len(requests) == count + 1 and len(requests[-1][1]['history']) == 4
        assert 'chunks' not in requests[-1][1]
        assert len({instructions for instructions, _, _ in requests}) == 1
        assert len(client.get('/api/sessions').json()['sessions']) == 1
    with TestClient(create_app(settings)) as reopened:
        saved = reopened.get('/api/' + base).json()
        assert saved['repo']['full_name'] == 'demo/example' and len(saved['messages']) == 6
        last = saved['messages'][-1]
        assert last['content'].startswith('大家好。') and '“你好”' in last['content'] and len(last['citations']) == 1
        assert {k:v for k,v in last['citations'][0].items() if k != 'id'} == {k:v for k,v in initial.items() if k != 'id'}
        assert '组会发言' in reopened.get('/api/' + base + '/export').text
    with TestClient(create_app(settings, engine=engine)) as legacy:
        task = legacy.post('/api/' + base + '/messages', json={'question': '讨论下一步', 'context': 'general'})
        assert wait_task(legacy, task.json())['status'] == 'succeeded'
        payload = requests[-1][1]
        assert not payload['can_search'] and 'repo' not in payload and 'chunks' not in payload
        assert all('sources' not in msg for msg in payload['history'])


def test_first_failed_chat_can_be_retried_in_the_same_session(tmp_path):
    class OnceOffline(AnswerEngine):
        attempts = 0

        async def answer(self, *args, **kwargs):
            self.attempts += 1
            if self.attempts == 1:
                raise AppError('model_timeout', '模拟超时。', 504)
            return await super().answer(*args, **kwargs)

    settings = Settings(mode='offline', data_dir=tmp_path)
    with TestClient(create_app(settings, engine=OnceOffline(settings))) as client:
        failed = wait_task(client, client.post('/api/sessions/chat', json={'question': '整理今天的计划'}).json())
        assert failed['status'] == 'failed'
        sid = failed['session_id']
        retried = wait_task(client, client.post('/api/tasks/' + failed['id'] + '/retry').json())
        assert retried['status'] == 'succeeded' and retried['session_id'] == sid
    with TestClient(create_app(settings)) as client:
        detail = client.get('/api/sessions/' + sid).json()
        assert detail['repo'] is None and len(detail['messages']) == 2
        assert client.get('/api/sessions').json()['sessions'][0]['title'] == '整理今天的计划'
        report = client.get('/api/sessions/' + sid + '/export').text
        assert '整理今天的计划' in report and '已读取文件' not in report
