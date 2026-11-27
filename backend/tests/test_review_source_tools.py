import asyncio
from concurrent.futures import Future
from copy import deepcopy
from threading import Event
import time

import pytest
from fastapi.testclient import TestClient

from app.application import create_app
from app.config import Settings
from app.domain import AppError
from app.review import ReviewEngine
from app.review_exploration import ReadLines, ReviewSources, validated_behavior
from test_code_review import git, repo


class ReviewStub:
    def __init__(self, settings):
        self.settings = settings
        self.requests = []

    async def invoke_json(self, instructions, payload, offline_response, *, calls, purpose):
        self.requests.append((purpose, deepcopy(payload)))
        calls.append(dict(purpose=purpose, status='succeeded', duration_ms=1, input_tokens=100,
                          output_tokens=15, cache_read_tokens=0, mode='live'))
        if purpose == 'review_read_plan':
            if not payload['prior_actions']:
                return {'actions': [{'tool': 'search_code', 'query': 'operation(2, 3)', 'side': 'new'}]}
            hit, = payload['prior_actions'][0]['result']['matches']
            return {'actions': [{'tool': 'read_lines', 'source': hit['source'], 'start_line': 1, 'end_line': 2}]}
        changed = next(e for u in payload['changes'] for e in u['evidence'] if e['side'] == 'new' and e['changed_lines'])
        found = payload['context'][-1]
        assert found['path'] == 'screen.py' and found['text'].endswith('return str(operation(2, 3))')
        ids = [changed['id'], found['id']]
        return {'summary': '减法改变显示值。', 'findings': [{'title': '显示错误的和', 'severity': 'high',
                'location_id': ids[0], 'line': changed['changed_lines'][0], 'evidence_ids': ids,
                'trigger': '展示 2 与 3 的和', 'impact': '显示 -1', 'explanation': '使用减法', 'suggestion': '使用加法'}],
                'behavior_check': {'scenario': '传入 2 与 3', 'steps': [
                    {'operation': '计算并显示', 'value': '-1', 'evidence_ids': ids}],
                    'expected': '5', 'actual': '-1', 'outcome': 'mismatch'}}


def test_agent_review_from_preview_to_saved_evidence(repo, tmp_path):
    screen = repo / 'screen.py'
    screen.write_text('def display_value(operation):\n    return str(operation(2, 3))\n', encoding='utf-8')
    git(repo, 'add', 'screen.py')
    git(repo, 'commit', '-m', 'Fixture display callback')
    (repo / 'sum.py').write_text('def add(a, b):\n    return a - b\n', encoding='utf-8')
    settings = Settings(mode='live', data_dir=tmp_path / 'agent-data', openai_model='stub', openai_base_url='http://unused.invalid')
    model = ReviewStub(settings)
    with TestClient(create_app(settings, engine=model)) as client:
        def start(snapshot_id):
            rid = client.post('/api/reviews', json={'snapshot_id': snapshot_id, 'purpose': '保持显示的和'}).json()['id']
            for _ in range(200):
                current = client.get('/api/reviews/' + rid).json()
                if current['status'] not in {'queued', 'running'}:
                    assert current['status'] == 'succeeded', current['error']
                    return current
                time.sleep(.01)
            pytest.fail('Review did not finish')

        snap = client.post('/api/reviews/preview', json={'repo_path': str(repo), 'context_mode': 'agent'}).json()
        assert snap['options']['context_mode'] == 'agent'
        assert all(e['path'] != 'screen.py' for e in snap['batches'][0]['context'])
        review = start(snap['id'])
        rid = review['id']
        result = review['result']
        assert [name for name, _ in model.requests] == ['review_read_plan', 'review_read_plan', 'code_review']
        assert result['behavior_check']['outcome'] == 'mismatch'
        assert result['findings'][0]['evidence'][-1]['id'] == 'R1'
        assert result['exploration']['actions'][-1]['path'] == 'screen.py'
        assert 'R1' in client.get('/api/reviews/' + rid + '/export').text
        followup = client.post(f'/api/reviews/{rid}/findings/F1/rechecks', json={}).json()
        assert followup['context_mode'] == 'agent'
        assert start(followup['record']['snapshot_id'])['result']['strategy'] == 'agent'
        screen.write_text('different content\n', encoding='utf-8')
        saved = client.get('/api/reviews/' + rid + '/source', params={'path': 'screen.py', 'side':'new'}).json()
        assert 'operation(2, 3)' in saved['content']
        assert client.post('/api/reviews', json={'snapshot_id': snap['id']}).status_code == 409


def test_additional_secret_blocks_next_model_call():
    secret = 'sk-' + 'fixture_only_for_this_local_test_0123456789'
    model = ReviewStub(Settings(mode='live'))
    tools = ReviewSources([('new', 'screen.py', 1, 'def display(operation):\n    return operation(2, 3) # ' + secret)])
    payload = {'changes': [], 'context': []}
    steps = []
    with pytest.raises(AppError) as error:
        asyncio.run(ReviewEngine(model).review_with_sources(
            'review', payload, {}, tools, on_step=lambda seq, step: steps.append(step)))
    assert error.value.code == 'review_sensitive_input'
    assert steps == []
    assert secret not in error.value.message
    assert len(model.requests) == 1
    assert secret not in str(model.requests)


@pytest.mark.parametrize('stop', ['timeout', 'shutdown'])
def test_saved_read_survives_unfinished_verdict(repo, tmp_path, stop):
    (repo / 'sum.py').write_text('def add(a, b):\n    return a - b\n', encoding='utf-8')
    settings = Settings(mode='offline', data_dir=tmp_path / 'progress')
    final_started, verdict = Event(), Future()

    class HoldVerdict:
        async def invoke_json(self, instructions, payload, offline_response, *, calls, purpose):
            if purpose == 'review_read_plan':
                return offline_response
            final_started.set()
            return await asyncio.wrap_future(verdict)

    model = HoldVerdict()
    model.settings = settings
    expected = [{'tool': 'read_lines', 'status': 'ok', 'side': 'new', 'path': 'sum.py',
                 'start_line': 1, 'end_line': 2, 'evidence_id': 'R1'}]
    with TestClient(create_app(settings, engine=model)) as client:
        preview = client.post('/api/reviews/preview', json={'repo_path': str(repo), 'context_mode': 'agent'}).json()
        rid = client.post('/api/reviews', json={'snapshot_id': preview['id']}).json()['id']
        url = '/api/reviews/' + rid
        assert final_started.wait(5)
        running = client.get(url).json()
        assert running['status'] == 'running' and running['read_steps'] == expected
        if stop == 'timeout':
            verdict.set_exception(AppError('model_timeout', '最终判定超时。', 504))
            for _ in range(100):
                if client.get(url).json()['status'] == 'failed':
                    break
                time.sleep(.01)
            else:
                pytest.fail('Timeout was not recorded')

    (repo / 'sum.py').write_text('different working copy\n', encoding='utf-8')
    with TestClient(create_app(settings)) as reopened:
        for _ in range(2):
            saved = reopened.get(url).json()
            assert saved['status'] == ('failed' if stop == 'timeout' else 'interrupted')
            assert saved['error']['code'] == ('model_timeout' if stop == 'timeout' else 'interrupted')
            assert saved['result'] is None and saved['read_steps'] == expected
        source = reopened.get(url + '/source', params={'path': 'sum.py', 'side': 'new'}).json()
        assert source['content'].splitlines() == ['def add(a, b):', '    return a - b']
        exported = reopened.get(url + '/export').text
        assert 'R1' in exported and '`sum.py`' in exported and 'L1–L2' in exported
        assert saved['error']['message'] in exported


def test_missing_evidence_and_contradictory_zero_findings_are_distinct():
    sources = ReviewSources([('old', 'a.py', 8, 'old\nvalue'), ('new', 'a.py', 11, 'new\nvalue')])
    obs, _, added = sources.act(ReadLines(tool='read_lines', source='S2', start_line=1, end_line=2))
    assert obs['error'] == 'invalid_line_range' and added is None
    _, _, added = sources.act(ReadLines(tool='read_lines', source='S2', start_line=11, end_line=11))
    assert (added['side'], added['start_line'], added['text']) == ('new', 11, 'new')
    changed = {**added, 'id': 'E2', 'changed_lines': [11]}
    sample = {'scenario': '读当前值', 'steps': [{'operation': '读取', 'value': 'new', 'evidence_ids': ['E2']}],
              'expected': '缺少约定', 'actual': '缺少调用者的预期', 'outcome': 'insufficient'}
    assert validated_behavior(sample, {'E2': changed}, [])['outcome'] == 'insufficient'
    with pytest.raises(AppError, match='行为核对'):
        validated_behavior({**sample, 'outcome': 'mismatch'}, {'E2': changed}, [])
