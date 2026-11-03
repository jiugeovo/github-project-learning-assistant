"""Versioned last-turn regeneration, using only temporary data and fake models."""
import asyncio
import json
import sqlite3
import threading

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from app.config import Settings
from app.db import Store
from app.domain import AppError
from app.main import create_app
from app.model import AnswerEngine
from test_api import StubEngine, StubGitHub, session, wait_task
from test_store import FILE, REPO


class RecordingEngine(StubEngine):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.started = threading.Event()
        self.release = threading.Event()
        self.release.set()

    async def answer(self, repo, files, question, history):
        self.calls.append({'repo': repo, 'files': files, 'question': question, 'history': history})
        self.started.set()
        while not self.release.is_set():
            await asyncio.sleep(0.01)
        if self.fail:
            raise AppError('model_timeout', '模型超时。')
        number = len(self.calls)
        return {'content': f'回答-{number}：中文与代码块\n```python\nhello()\n```', 'citations': [
            {'id': 'C1', 'path': 'main.py', 'start_line': number, 'end_line': number,
             'url': f"https://github.com/{repo['full_name']}/blob/{repo['commit']}/main.py#L{number}"},
        ]}


class CountingGitHub(StubGitHub):
    def __init__(self):
        self.read_count = 0

    async def read_files(self, repo, paths):
        self.read_count += 1
        return await super().read_files(repo, paths)


def ask(client, sid, question='hello 如何工作？'):
    response = client.post(f'/api/sessions/{sid}/messages', json={'question': question})
    assert response.status_code == 202
    assert wait_task(client, response.json())['status'] == 'succeeded'
    return client.get(f'/api/sessions/{sid}').json()['messages'][-1]


def regenerate(client, sid, answer, **body):
    return client.post(f"/api/sessions/{sid}/messages/{answer['id']}/regenerate",
                       json=body or {'expected_version': answer['version']})


def test_versions_restart_export_and_latest_followup(tmp_path):
    settings = Settings(data_dir=tmp_path, mode='offline')
    engine, github = RecordingEngine(), CountingGitHub()
    with TestClient(create_app(settings, github, engine)) as client:
        sid = session(client)
        original = ask(client, sid)
        assert original['version'] == 1
        response = regenerate(client, sid, original)
        assert response.status_code == 202
        assert wait_task(client, response.json())['status'] == 'succeeded'
        detail = client.get(f'/api/sessions/{sid}').json()
        assert len(detail['messages']) == 2  # No duplicate user question.
        updated = detail['messages'][-1]
        assert updated['id'] == original['id']
        assert updated['created_at'] == original['created_at']
        assert updated['version'] == 2
        assert updated['versions'][0] == original['versions'][0]
        assert updated['content'] == updated['versions'][1]['content']
        assert updated['citations'] == updated['versions'][1]['citations']
        assert engine.calls[-1]['history'] == []
        assert engine.calls[-1]['question'] == 'hello 如何工作？'
        assert engine.calls[-1]['repo']['commit'] == detail['repo']['commit']
        assert github.read_count == 1  # Regeneration reads the stored snapshot, not GitHub.
        count = len(engine.calls)
        exported = client.get(f'/api/sessions/{sid}/export').text
        assert '回答（第 2 版，最新）' in exported
        assert '回答-2' in exported and '回答-1' not in exported
        assert '```python\nhello()\n```' in exported
        assert updated['citations'][0]['url'] in exported
        assert len(engine.calls) == count and github.read_count == 1
    with TestClient(create_app(settings, github, engine)) as reopened:
        restored = reopened.get(f'/api/sessions/{sid}').json()['messages'][-1]
        assert restored == updated
        ask(reopened, sid, '它返回什么？')
        assert [item['content'] for item in engine.calls[-1]['history']] == ['hello 如何工作？', updated['content']]
        assert regenerate(reopened, sid, restored).json()['error']['code'] == 'not_last_answer'


def test_regenerate_later_turn_excludes_all_target_versions_and_uses_added_files(tmp_path):
    engine, github = RecordingEngine(), CountingGitHub()
    with TestClient(create_app(Settings(data_dir=tmp_path, mode='offline'), github, engine)) as client:
        sid = session(client)
        first = ask(client, sid, '第一个问题')
        second = ask(client, sid, '它具体怎么做？')
        added = client.post(f'/api/sessions/{sid}/files', json={'paths': ['other.py']}).json()
        assert wait_task(client, added)['status'] == 'succeeded'
        for expected in (2, 3):
            response = regenerate(client, sid, second)
            assert wait_task(client, response.json())['status'] == 'succeeded'
            second = client.get(f'/api/sessions/{sid}').json()['messages'][-1]
            assert second['version'] == expected
            history = engine.calls[-1]['history']
            assert [item['content'] for item in history] == ['第一个问题', first['content']]
            assert engine.calls[-1]['question'] == '它具体怎么做？'
            assert {file['path'] for file in engine.calls[-1]['files']} == {'main.py', 'other.py'}
            assert len(client.get(f'/api/sessions/{sid}').json()['messages']) == 4
        assert github.read_count == 2


def test_failure_keeps_original_retry_succeeds_once(tmp_path):
    settings, engine = Settings(data_dir=tmp_path, mode='offline'), RecordingEngine()
    with TestClient(create_app(settings, StubGitHub(), engine)) as client:
        sid = session(client)
        original = ask(client, sid)
        engine.fail = True
        failed = regenerate(client, sid, original).json()
        assert wait_task(client, failed)['error']['code'] == 'model_timeout'
        assert client.get(f'/api/sessions/{sid}').json()['messages'][-1] == original
    engine.fail = False
    with TestClient(create_app(settings, StubGitHub(), engine)) as client:
        detail = client.get(f'/api/sessions/{sid}').json()
        assert detail['messages'][-1] == original
        assert detail['last_task']['id'] == failed['id']
        retry = client.post(f"/api/tasks/{failed['id']}/retry").json()
        assert wait_task(client, retry)['status'] == 'succeeded'
        assert client.get(f'/api/sessions/{sid}').json()['messages'][-1]['version'] == 2
        assert client.post(f"/api/tasks/{failed['id']}/retry").status_code == 409
        assert client.post(f"/api/tasks/{retry['id']}/retry").status_code == 409


def test_busy_and_stale_requests_cannot_duplicate_generation(tmp_path):
    engine = RecordingEngine()
    with TestClient(create_app(Settings(data_dir=tmp_path, mode='offline'), StubGitHub(), engine)) as client:
        sid = session(client)
        original = ask(client, sid)
        engine.started.clear()
        engine.release.clear()
        try:
            task = regenerate(client, sid, original).json()
            assert engine.started.wait(timeout=2)
            assert regenerate(client, sid, original).json()['error']['code'] == 'busy'
            assert client.post(f'/api/sessions/{sid}/messages', json={'question': '重复'}).status_code == 409
            assert client.get(f'/api/sessions/{sid}').json()['messages'][-1] == original
        finally:
            engine.release.set()
        assert wait_task(client, task)['status'] == 'succeeded'
        assert regenerate(client, sid, original).json()['error']['code'] == 'stale_answer'
        assert len(engine.calls) == 2


def test_regenerate_rejects_wrong_session_user_and_invalid_version(tmp_path):
    engine = RecordingEngine()
    with TestClient(create_app(Settings(data_dir=tmp_path, mode='offline'), StubGitHub(), engine)) as client:
        sid = session(client)
        original = ask(client, sid)
        other = session(client, 'https://github.com/demo/other')
        assert regenerate(client, other, original).status_code == 404
        assert regenerate(client, sid, {'id': 'missing', 'version': 1}).status_code == 404
        user = client.get(f'/api/sessions/{sid}').json()['messages'][0]
        assert regenerate(client, sid, user, expected_version=1).json()['error']['code'] == 'not_last_answer'
        for value in (0, -1, '1', True, 1.5):
            assert regenerate(client, sid, original, expected_version=value).status_code == 422
        assert client.post(f"/api/sessions/{sid}/messages/{original['id']}/regenerate", json={}).status_code == 422
        assert len(engine.calls) == 1


def test_failed_regeneration_cannot_be_retried_after_new_turn(tmp_path):
    engine = RecordingEngine()
    with TestClient(create_app(Settings(data_dir=tmp_path, mode='offline'), StubGitHub(), engine)) as client:
        sid = session(client)
        original = ask(client, sid)
        engine.fail = True
        failed = regenerate(client, sid, original).json()
        assert wait_task(client, failed)['status'] == 'failed'
        engine.fail = False
        ask(client, sid, '下一轮')
        assert client.post(f"/api/tasks/{failed['id']}/retry").json()['error']['code'] == 'not_last_answer'
        assert len(engine.calls) == 3


def test_invalid_regenerated_citations_preserve_old_version(tmp_path):
    responses = [
        {'content': '`hello` 返回 "你好" [C1]。', 'citation_ids': ['C1'], 'insufficient': False},
        {'content': '`hello` 调用 `database_write` [C1]。', 'citation_ids': ['C1'], 'insufficient': False},
    ]
    engine = AnswerEngine(Settings(), chat_model=FakeListChatModel(responses=[json.dumps(r, ensure_ascii=False) for r in responses]))
    with TestClient(create_app(Settings(data_dir=tmp_path, mode='offline'), StubGitHub(), engine)) as client:
        sid = session(client)
        original = ask(client, sid, 'hello')
        failed = regenerate(client, sid, original).json()
        assert wait_task(client, failed)['error']['code'] == 'citation_invalid'
        detail = client.get(f'/api/sessions/{sid}').json()
        assert len(detail['messages']) == 2
        assert detail['messages'][-1] == original


def test_legacy_migration_preserves_ids_text_and_is_idempotent(tmp_path):
    store = Store(tmp_path)
    store.initialize()
    sid = store.create_session(REPO, [FILE], 'offline')
    store.save_answer(sid, '旧问题', {'content': '旧回答', 'citations': []})
    original = store.detail(sid)['messages']
    # Simulate the previous schema, exclusively inside this temporary test DB.
    with store.connection() as connection:
        connection.execute('DROP TABLE answer_versions')
    store.initialize()
    store.initialize()
    assert store.detail(sid)['messages'] == original
    answer = original[-1]
    task = store.new_task('regenerate', {'message_id': answer['id'], 'expected_version': 1}, sid)
    store.update_task(task['id'], 'running')
    store.complete_task(task['id'], {'content': '新回答', 'citations': []}, 'offline')
    store.initialize()
    updated = store.detail(sid)['messages'][-1]
    assert [v['content'] for v in updated['versions']] == ['旧回答', '新回答']


def test_interrupted_regeneration_reopens_without_losing_history(tmp_path):
    store = Store(tmp_path)
    store.initialize()
    sid = store.create_session(REPO, [FILE], 'offline')
    store.save_answer(sid, '问题', {'content': '原回答', 'citations': []})
    original = store.detail(sid)['messages'][-1]
    payload = {'message_id': original['id'], 'expected_version': 1}
    task = store.new_task('regenerate', payload, sid)
    store.update_task(task['id'], 'running')
    store.initialize()
    assert store.task(task['id'])['status'] == 'interrupted'
    assert store.detail(sid)['messages'][-1] == original
    retry = store.new_task('regenerate', payload, sid, retry_of=task['id'])
    store.update_task(retry['id'], 'running')
    store.complete_task(retry['id'], {'content': '新回答', 'citations': []}, 'offline')
    assert store.detail(sid)['messages'][-1]['version'] == 2


def test_version_projection_and_task_success_are_one_transaction(tmp_path):
    store = Store(tmp_path)
    store.initialize()
    sid = store.create_session(REPO, [FILE], 'offline')
    store.save_answer(sid, '问题', {'content': '原回答', 'citations': []})
    original = store.detail(sid)['messages'][-1]
    task = store.new_task('regenerate', {'message_id': original['id'], 'expected_version': 1}, sid)
    store.update_task(task['id'], 'running')
    with store.connection() as connection:
        connection.execute("""CREATE TRIGGER fail_task_save BEFORE UPDATE OF status ON tasks
                              WHEN NEW.status='succeeded' BEGIN SELECT RAISE(ABORT, 'test disk failure'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        store.complete_task(task['id'], {'content': '新回答', 'citations': []}, 'offline')
    assert store.detail(sid)['messages'][-1] == original
    assert store.task(task['id'])['status'] == 'running'
