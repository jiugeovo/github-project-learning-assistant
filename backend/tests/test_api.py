import time

from fastapi.testclient import TestClient

from app.config import Settings
from app.domain import AppError
from app.main import create_app
from app.model import AnswerEngine


class StubGitHub:
    async def preview(self, url):
        if not url.startswith('https://github.com/'):
            raise AppError('invalid_url', '请输入公开 GitHub 仓库地址。')
        return {'full_name': url.removeprefix('https://github.com/'), 'url': url, 'commit': 'a' * 40,
                'default_branch': 'main', 'description': '测试', 'recommended_paths': ['main.py'],
                'tree': [{'path': 'main.py', 'size': 16, 'supported': True, 'recommended': True, 'reason': '入口'}]}

    async def read_files(self, repo, paths):
        return [{'path': p, 'content': 'def hello():\n    return "你好"\n', 'size': 32, 'sha': 'b' * 40} for p in paths]


class StubEngine:
    def __init__(self):
        self.fail = False

    async def answer(self, repo, files, question, history):
        if self.fail:
            raise AppError('model_timeout', '模型超时。')
        return {'content': f"{repo['full_name']}：hello 是入口。前文 {len(history)} 条。", 'citations': []}

    async def reading_guide(self, repo, files):
        return {'steps': [{'title': '读入口', 'path': 'main.py', 'reason': '了解 hello',
                           'citation': {'path': 'main.py', 'start_line': 1, 'end_line': 2, 'url': ''}}]}


def wait_task(client, task):
    for _ in range(200):
        current = client.get('/api/tasks/' + task['id']).json()
        if current['status'] in {'failed', 'succeeded', 'interrupted'}:
            return current
        time.sleep(0.01)
    raise AssertionError('Task did not finish')


def session(client, url='https://github.com/demo/python'):
    task = client.post('/api/previews', json={'url': url}).json()
    assert wait_task(client, task)['status'] == 'succeeded'
    creation = client.post('/api/sessions', json={'preview_id': task['id'], 'paths': ['main.py']}).json()
    completed = wait_task(client, creation)
    assert completed['status'] == 'succeeded'
    return completed['result']['session_id']


def test_end_to_end_export_and_reopen(tmp_path):
    settings = Settings(data_dir=tmp_path, mode='offline')
    engine = StubEngine()
    with TestClient(create_app(settings, StubGitHub(), engine)) as c:
        sid = session(c)
        guide = c.post(f'/api/sessions/{sid}/guide', json={}).json()
        assert wait_task(c, guide)['status'] == 'succeeded'
        for question in ['入口？', '它是什么？']:
            task = c.post(f'/api/sessions/{sid}/messages', json={'question': question}).json()
            assert wait_task(c, task)['status'] == 'succeeded'
        detail = c.get(f'/api/sessions/{sid}').json()
        assert len(detail['messages']) == 4
        assert '前文 2 条' in detail['messages'][-1]['content']
        other = session(c, 'https://github.com/demo/other')
        assert c.get(f'/api/sessions/{other}').json()['messages'] == []
        engine.fail = True
        exported = c.get(f'/api/sessions/{sid}/export')
        assert exported.status_code == 200
        assert '入口？' in exported.text and '## 阅读顺序' in exported.text
        assert 'charset=utf-8' in exported.headers['content-type']
        assert 'attachment' in exported.headers['content-disposition']
    with TestClient(create_app(settings, StubGitHub(), StubEngine())) as reopened:
        detail = reopened.get(f'/api/sessions/{sid}').json()
        assert len(detail['messages']) == 4
        assert detail['repo']['commit'] == 'a' * 40
        assert len(reopened.get('/api/sessions').json()['sessions']) == 2


def test_failure_retry_and_input_validation(tmp_path):
    engine = StubEngine()
    with TestClient(create_app(Settings(data_dir=tmp_path, mode='offline'), StubGitHub(), engine)) as c:
        bad = c.post('/api/previews', json={'url': 'https://example.com'}).json()
        assert wait_task(c, bad)['error']['code'] == 'invalid_url'
        assert c.post('/api/sessions', json={'preview_id': 'x', 'paths': []}).status_code == 422
        sid = session(c)
        engine.fail = True
        failed = c.post(f'/api/sessions/{sid}/messages', json={'question': '入口？'}).json()
        assert wait_task(c, failed)['error']['code'] == 'model_timeout'
        assert c.get(f'/api/sessions/{sid}').json()['messages'] == []
        engine.fail = False
        retry = c.post(f"/api/tasks/{failed['id']}/retry").json()
        assert wait_task(c, retry)['status'] == 'succeeded'
        assert len(c.get(f'/api/sessions/{sid}').json()['messages']) == 2
        assert c.post(f"/api/tasks/{failed['id']}/retry").status_code == 409
        assert len(c.get(f'/api/sessions/{sid}').json()['messages']) == 2
        assert c.post(f"/api/tasks/{retry['id']}/retry").status_code == 409
        assert c.get('/api/sessions/missing').status_code == 404
        assert c.post(f'/api/sessions/{sid}/messages', json={'question': '   '}).status_code == 400


def test_local_origin_guard_and_health(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path), StubGitHub(), StubEngine())) as c:
        health = c.get('/api/health').json()
        assert health == {'status': 'ok', 'mode': 'live', 'model_configured': False, 'review_source_tools': True}
        assert c.get('/api/sessions').status_code == 200
        assert c.get('/api/auth/status').status_code == 404
        assert c.post('/api/previews', headers={'Origin': 'https://bad.example'}, json={'url': 'x'}).status_code == 403
        assert c.get('/api/health', headers={'Origin': 'http://testserver.evil.example'}).status_code == 403
        assert c.get('/api/health', headers={'Origin': 'http://testserver'}).status_code == 200
        assert c.get('/api/health', headers={'Host': 'bad.example'}).status_code == 400
        assert c.get('/api/does-not-exist').status_code == 404


def test_model_settings_are_local_redacted_persistent_and_never_probe_provider(tmp_path):
    config_path = tmp_path / 'shared' / 'model-settings.json'
    settings = Settings(data_dir=tmp_path / 'offline', mode='offline', model_config_path=config_path)
    with TestClient(create_app(settings, StubGitHub(), StubEngine())) as c:
        initial = c.get('/api/settings/model')
        assert initial.status_code == 200
        assert initial.json() == {
            'mode': 'offline', 'base_url': '', 'model': '', 'timeout': 600.0, 'max_output_tokens': None, 'thinking_mode': 'default',
            'api_key_configured': False,
            'config_error': None, 'last_request': 'not_run',
            'source_name': '自定义来源', 'models': [],
        }
        saved = c.put('/api/settings/model', json={
            'base_url': 'http://127.0.0.1:11434/v1/', 'model': 'qwen2.5-coder',
            'timeout': 60, 'api_key': 'local-secret',
        })
        assert saved.status_code == 200
        assert saved.json() == {
            'mode': 'offline', 'base_url': 'http://127.0.0.1:11434/v1',
            'model': 'qwen2.5-coder', 'timeout': 60.0, 'max_output_tokens': None, 'thinking_mode': 'default', 'api_key_configured': True,
            'config_error': None, 'last_request': 'not_run',
            'source_name': '127.0.0.1', 'models': ['qwen2.5-coder'],
        }
        assert 'local-secret' not in saved.text
        assert 'api_key' not in saved.json()
        assert c.get('/api/health').json()['mode'] == 'offline'
        assert c.put('/api/settings/model', json={
            'base_url': 'https://user:password@example.com/v1', 'model': 'x', 'timeout': 30,
        }).status_code == 400
        retained = c.put('/api/settings/model', json={
            'base_url': 'http://127.0.0.1:11434/v1', 'model': 'qwen', 'timeout': 45,
        })
        assert retained.status_code == 200
        assert retained.json()['api_key_configured'] is True
        cleared = c.put('/api/settings/model', json={
            'base_url': 'http://localhost:11434/v1', 'model': 'qwen', 'timeout': 45,
            'clear_api_key': True,
        })
        assert cleared.status_code == 200
        assert cleared.json()['api_key_configured'] is False

    settings_reopened = Settings(data_dir=tmp_path / 'offline', mode='offline', model_config_path=config_path)
    with TestClient(create_app(settings_reopened, StubGitHub(), StubEngine())) as reopened:
        restored = reopened.get('/api/settings/model').json()
        assert restored['model'] == 'qwen'
        assert restored['api_key_configured'] is False


def test_live_model_settings_apply_without_restart_and_invalidate_cached_client(tmp_path):
    settings = Settings(data_dir=tmp_path, model_config_path=tmp_path / 'model-settings.json')
    engine = AnswerEngine(settings, chat_model=object())
    with TestClient(create_app(settings, StubGitHub(), engine)) as c:
        saved = c.put('/api/settings/model', json={
            'base_url': 'https://model.example/v1', 'model': 'custom-model', 'timeout': 30,
        })
        assert saved.status_code == 200
        assert saved.json()['mode'] == 'live'
        assert saved.json()['api_key_configured'] is False
        assert settings.model_configured is True
        assert engine._chat_model is None


def test_failed_task_restored_after_restart(tmp_path):
    settings = Settings(data_dir=tmp_path, mode='offline')
    engine = StubEngine()
    with TestClient(create_app(settings, StubGitHub(), engine)) as c:
        sid = session(c)
        engine.fail = True
        task = c.post(f'/api/sessions/{sid}/messages', json={'question': '恢复这个问题'}).json()
        assert wait_task(c, task)['status'] == 'failed'
    with TestClient(create_app(settings, StubGitHub(), StubEngine())) as c:
        restored = c.get(f'/api/sessions/{sid}').json()
        assert restored['active_task'] is None
        assert restored['last_task']['id'] == task['id']
        retry = c.post(f"/api/tasks/{restored['last_task']['id']}/retry").json()
        assert wait_task(c, retry)['status'] == 'succeeded'
        assert c.get(f'/api/sessions/{sid}').json()['messages'][0]['content'] == '恢复这个问题'


def test_offline_actual_components(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path, mode='offline'))) as c:
        task = c.post('/api/previews', json={'url': 'https://github.com/dbader/schedule'}).json()
        preview = wait_task(c, task)
        assert preview['status'] == 'succeeded'
        create = c.post('/api/sessions', json={'preview_id': task['id'], 'paths': preview['result']['recommended_paths']}).json()
        sid = wait_task(c, create)['result']['session_id']
        task = c.post(f'/api/sessions/{sid}/guide', json={}).json()
        assert wait_task(c, task)['status'] == 'succeeded'
        for question in ['Scheduler 的职责是什么？', '它如何执行任务？']:
            task = c.post(f'/api/sessions/{sid}/messages', json={'question': question}).json()
            assert wait_task(c, task)['status'] == 'succeeded'
        detail = c.get(f'/api/sessions/{sid}').json()
        assert detail['repo']['synthetic'] is True
        assert len(detail['messages']) == 4
        assert all(not citation['url'] for m in detail['messages'] for citation in m['citations'])
        assert '离线样例' in c.get(f'/api/sessions/{sid}/export').text

def test_model_output_budget_persists_and_old_updates_preserve_it(tmp_path):
    settings = Settings(data_dir=tmp_path, mode='offline', model_config_path=tmp_path / 'model-settings.json')
    with TestClient(create_app(settings, StubGitHub(), StubEngine())) as client:
        response = client.put('/api/settings/model', json={'base_url': 'http://localhost:11434/v1',
            'model': 'qwen', 'timeout': 600, 'max_output_tokens': 8192, 'thinking_mode': 'off'})
        assert response.status_code == 200
        assert response.json()['max_output_tokens'] == 8192
        updated = client.put('/api/settings/model', json={'base_url': 'http://localhost:11434/v1',
            'model': 'another-model', 'timeout': 600})
        assert updated.json()['max_output_tokens'] == 8192
        assert updated.json()['thinking_mode'] == 'off'
        cleared = client.put('/api/settings/model', json={'base_url': 'http://localhost:11434/v1',
            'model': 'another-model', 'timeout': 600, 'max_output_tokens': None})
        assert cleared.status_code == 200
        assert cleared.json()['max_output_tokens'] is None
        legacy = client.put('/api/settings/model', json={'base_url': 'http://localhost:11434/v1',
            'model': 'qwen', 'timeout': 600})
        assert legacy.json()['max_output_tokens'] is None
    with TestClient(create_app(Settings(data_dir=tmp_path, mode='offline', model_config_path=tmp_path / 'model-settings.json'))) as client:
        assert client.get('/api/settings/model').json()['max_output_tokens'] is None
        assert client.get('/api/settings/model').json()['timeout'] == 600
        assert client.get('/api/settings/model').json()['thinking_mode'] == 'off'
