import asyncio
import json
import sqlite3
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from test_api import StubEngine, StubGitHub, session, wait_task


def test_damaged_settings_recover_in_page_preserve_file_and_do_not_fall_back(tmp_path):
    path = tmp_path / 'model-settings.json'
    path.write_text('{invalid configuration', encoding='utf-8')
    settings = Settings(data_dir=tmp_path, model_config_path=path,
                        openai_base_url='https://old.invalid/v1', openai_model='old', openai_api_key='old-secret')
    with TestClient(create_app(settings)) as c:
        assert c.get('/api/health').json()['model_configured'] is False
        before = c.get('/api/settings/model').json()
        assert before['config_error']
        assert before['base_url'] == ''
        assert before['api_key_configured'] is False
        saved = c.put('/api/settings/model', json={'base_url': 'http://localhost:11434/v1', 'model': 'qwen', 'clear_api_key': True})
        assert saved.status_code == 200
        assert saved.json()['config_error'] is None
        assert len(list(tmp_path.glob('model-settings.corrupt-*.json'))) == 1
        assert list(tmp_path.glob('model-settings.corrupt-*.json'))[0].read_text(encoding='utf-8') == '{invalid configuration'
    with TestClient(create_app(Settings(data_dir=tmp_path, model_config_path=path))) as c:
        assert c.get('/api/settings/model').json()['model'] == 'qwen'


def test_endpoint_change_requires_explicit_key_choice_and_write_failure_rolls_back(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path, openai_base_url='https://old.invalid/v1', openai_model='old', openai_api_key='old-secret')
    with TestClient(create_app(settings)) as c:
        body = {'base_url': 'https://new.invalid/v1', 'model': 'new'}
        response = c.put('/api/settings/model', json=body)
        assert response.status_code == 409
        assert 'old-secret' not in response.text
        assert settings.openai_base_url == 'https://old.invalid/v1'
        assert c.put('/api/settings/model', json=body | {'clear_api_key': True}).status_code == 200
        assert settings.openai_api_key == ''
        assert c.put('/api/settings/model', json=body | {'api_key': 'new-secret'}).status_code == 200
        def fail(settings):
            raise OSError('simulated secret error')
        monkeypatch.setattr('app.settings_api.save_model_settings', fail)
        failed = c.put('/api/settings/model', json={'base_url': 'https://other.invalid', 'model': 'other', 'clear_api_key': True})
        assert failed.status_code == 500
        assert 'simulated secret' not in failed.text
        assert settings.openai_model == 'new'
        assert settings.openai_api_key == 'new-secret'
        assert c.put('/api/settings/model', json=body, headers={'Origin': 'https://evil.invalid'}).status_code == 403


def test_model_catalog_and_source_name_survive_selection_and_restart(tmp_path):
    settings = Settings(data_dir=tmp_path)
    with TestClient(create_app(settings)) as c:
        saved = c.put('/api/settings/model', json={
            'base_url':'http://localhost:11434/v1', 'model':'coder-a', 'api_key':'private-key',
            'source_name':'我的本地服务', 'models':['coder-a', 'coder-b', 'coder-b', '  '],
        })
        assert saved.status_code == 200
        assert saved.json()['models'] == ['coder-a','coder-b']
        selected = c.put('/api/settings/model', json={
            'base_url':'http://localhost:11434/v1', 'model':'coder-b', 'timeout':45,
        })
        assert selected.status_code == 200
        assert selected.json()['source_name'] == '我的本地服务'
        assert selected.json()['models'] == ['coder-a','coder-b']
        assert 'private-key' not in selected.text
        assert settings.openai_api_key == 'private-key'
        assert settings.openai_model == 'coder-b'
    with TestClient(create_app(Settings(data_dir=tmp_path))) as c:
        restored = c.get('/api/settings/model').json()
        assert restored['model'] == 'coder-b'
        assert restored['models'] == ['coder-a','coder-b']
        assert restored['source_name'] == '我的本地服务'
        assert restored['api_key_configured'] is True


def test_snapshot_reader_and_learning_survive_restart_export_and_isolation(tmp_path):
    settings = Settings(data_dir=tmp_path, mode='offline')
    with TestClient(create_app(settings, StubGitHub(), StubEngine())) as c:
        sid = session(c)
        other = session(c, 'https://github.com/demo/other')
        c.app.state.store.add_files(other, [{'path': 'other-only.py', 'content': 'private_to_other = 1', 'sha': ''}])
        assert c.get(f'/api/sessions/{sid}/source', params={'path': 'other-only.py'}).status_code == 404
        source = c.get(f'/api/sessions/{sid}/source', params={'path': 'main.py'}).json()
        assert source['content'] == 'def hello():\n    return "你好"\n'
        assert source['commit'] == 'a' * 40
        assert source['line_count'] == 2
        for path in ['../.env', str(tmp_path / '.env'), 'unread.py']:
            assert c.get(f'/api/sessions/{sid}/source', params={'path': path}).status_code == 404
        assert c.get('/api/sessions/missing/source', params={'path':'main.py'}).status_code == 404
        assert c.put(f'/api/sessions/{sid}/learning', json={'current_path':'main.py','current_line':3}).status_code == 400
        assert c.put(f'/api/sessions/{sid}/learning', json={'completed':[-1]}).status_code == 400
        assert c.put(f'/api/sessions/{sid}/learning', json={'completed':[True]}).status_code == 422
        assert c.put(f'/api/sessions/{sid}/learning', json={'notes':[{'text':'  '}]}).status_code == 422
        assert c.put(f'/api/sessions/{sid}/learning', json={'current_line':2}).status_code == 400
        guide = c.post(f'/api/sessions/{sid}/guide', json={}).json()
        assert wait_task(c, guide)['status'] == 'succeeded'
        answer = c.post(f'/api/sessions/{sid}/messages', json={'question':'hello?'}).json()
        assert wait_task(c, answer)['status'] == 'succeeded'
        response = c.put(f'/api/sessions/{sid}/learning', json={
            'title':'学习入口', 'archived':True,'current_path':'main.py','current_line':2,
            'completed':[0], 'notes':[{'path':'main.py','text':'函数返回问候语。'}]})
        assert response.status_code == 200
        assert c.get(f'/api/sessions/{other}').json()['learning']['notes'] == []
        assert sid not in {s['id'] for s in c.get('/api/sessions').json()['sessions']}
        assert c.get('/api/sessions?archived=true').json()['sessions'][0]['title'] == '学习入口'
        exported = c.get(f'/api/sessions/{sid}/export').text
        assert '学习入口' in exported and '函数返回问候语。' in exported and '阅读状态：已完成' in exported
    with TestClient(create_app(settings, StubGitHub(), StubEngine())) as c:
        restored = c.get(f'/api/sessions/{sid}').json()
        assert restored['learning']['current_line'] == 2
        assert restored['learning']['completed'] == [0]
        assert len(restored['messages']) == 2
        guide = c.post(f'/api/sessions/{sid}/guide', json={}).json()
        assert wait_task(c, guide)['status'] == 'succeeded'
        assert c.get(f'/api/sessions/{sid}').json()['learning']['completed'] == []
        assert c.delete(f'/api/sessions/{sid}').status_code == 200
        assert c.get(f'/api/sessions/{sid}').status_code == 404
        assert c.get(f'/api/sessions/{other}').status_code == 200
        with sqlite3.connect(tmp_path / 'sessions.sqlite3') as db:
            assert db.execute('pragma foreign_key_check').fetchall() == []


def test_busy_task_blocks_settings_learning_and_deletion(tmp_path):
    class SlowEngine(StubEngine):
        async def answer(self, *args):
            await asyncio.sleep(2)
            return await super().answer(*args)
    with TestClient(create_app(Settings(data_dir=tmp_path, mode='offline'), StubGitHub(), SlowEngine())) as c:
        sid = session(c)
        task = c.post(f'/api/sessions/{sid}/messages', json={'question':'hello?'}).json()
        assert c.put('/api/settings/model', json={}).status_code == 409
        assert c.put(f'/api/sessions/{sid}/learning', json={'title':'busy'}).status_code == 409
        assert c.delete(f'/api/sessions/{sid}').status_code == 409
        assert wait_task(c, task)['status'] == 'succeeded'
