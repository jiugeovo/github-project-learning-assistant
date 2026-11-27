"""Invalid model citations must fail the task without polluting history."""
import json

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from app.config import Settings
from app.main import create_app
from app.model import AnswerEngine
from test_api import StubGitHub, session, wait_task


@pytest.mark.parametrize("content,insufficient", [
    ("`hello` 调用 `database_write` [C1]。", False),
    ("`hello` 调用 `database_write` [C1]。", True),
    ("`hello` 返回字符串 [C1]。然后自动写入数据库。", False),
])
def test_invalid_source_coverage_never_saves_an_answer(tmp_path, content, insufficient):
    model = FakeListChatModel(responses=[json.dumps({"content": content, "citation_ids": ["C1"], "insufficient": insufficient})])
    engine = AnswerEngine(Settings(), chat_model=model)
    with TestClient(create_app(Settings(data_dir=tmp_path, mode='offline'), StubGitHub(), engine)) as client:
        sid = session(client)
        task = client.post(f'/api/sessions/{sid}/messages', json={'question': 'hello'}).json()
        failed = wait_task(client, task)
        assert failed['status'] == 'failed'
        assert failed['error']['code'] == 'citation_invalid'
        assert client.get(f'/api/sessions/{sid}').json()['messages'] == []


def test_grounded_response_can_be_saved_and_exported(tmp_path):
    response = {'content': '`hello` 返回 "你好" [C1]。', 'citation_ids': ['C1'], 'insufficient': False}
    model = FakeListChatModel(responses=[json.dumps(response, ensure_ascii=False)])
    engine = AnswerEngine(Settings(), chat_model=model)
    with TestClient(create_app(Settings(data_dir=tmp_path, mode='offline'), StubGitHub(), engine)) as client:
        sid = session(client)
        task = client.post(f'/api/sessions/{sid}/messages', json={'question': 'hello'}).json()
        assert wait_task(client, task)['status'] == 'succeeded'
        detail = client.get(f'/api/sessions/{sid}').json()
        assert len(detail['messages']) == 2
        assert response['content'] in client.get(f'/api/sessions/{sid}/export').text


def test_save_grounded_conclusion_with_suggestion_and_missing_evidence(tmp_path):
    response = {
        'content': '`hello` 返回字符串 [C1]。',
        'citation_ids': ['C1'],
        'suggestion': '例如可以返回下面的示例字符串。\n\n```python\nreturn "[C99]"\n```',
        'limitations': '当前片段未包含页面调用方，页面行为待核对。',
    }
    model = FakeListChatModel(responses=[json.dumps(response, ensure_ascii=False)])
    engine = AnswerEngine(Settings(), chat_model=model)
    with TestClient(create_app(Settings(data_dir=tmp_path, mode='offline'), StubGitHub(), engine)) as client:
        sid = session(client)
        path = f'/api/sessions/{sid}'
        task = wait_task(client, client.post(path + '/messages', json={'question': 'hello 怎么改？'}).json())
        assert task['status'] == 'succeeded', task
        answer = client.get(path).json()['messages'][-1]
        assert [citation['id'] for citation in answer['citations']] == ['C1']
        assert '### 修改建议' in answer['content'] and 'return "[C99]"' in answer['content']
        assert '### 待核对' in answer['content'] and response['limitations'] in answer['content']
