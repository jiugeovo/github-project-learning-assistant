import asyncio
import json
import subprocess
import time

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from app.config import Settings
from app.domain import AppError
from app.local_repository import capture_repository
from app.main import create_app
from app.model import AnswerEngine
from app.review import ReviewEngine, prepare_batches


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args])


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / '项目'
    root.mkdir()
    git(root, 'init', '-b', 'main')
    git(root, 'config', 'user.email', 'test@example.invalid')
    git(root, 'config', 'user.name', 'Review fixture')
    (root / 'sum.py').write_text('def add(a, b):\n    return a + b\n', encoding='utf-8')
    (root / '.gitignore').write_text('.env\n', encoding='utf-8')
    git(root, 'add', '.')
    git(root, 'commit', '-m', 'base')
    return root


def test_worktree_and_staged_capture_different_bytes_without_mutating_git(repo):
    (repo / 'sum.py').write_text('def add(a, b):\n    return a - b\n', encoding='utf-8')
    git(repo, 'add', 'sum.py')
    (repo / 'sum.py').write_text('def add(a, b):\n    return a * b\n', encoding='utf-8')
    (repo / '新文件.py').write_text('value = 1\n', encoding='utf-8')
    (repo / '.env').write_text('PRIVATE_VALUE=not-for-review', encoding='utf-8')
    before = git(repo, 'status', '--porcelain=v1', '-z')
    index_bytes = (repo / '.git/index').read_bytes()
    staged = capture_repository(str(repo), 'staged')
    working = capture_repository(str(repo), 'worktree', include_untracked=True)
    assert 'a - b' in staged['files'][0]['after']
    assert 'a * b' in next(f for f in working['files'] if f['path'] == 'sum.py')['after']
    assert any(f['path'] == '新文件.py' for f in working['files'])
    assert not any(f['path'] == '.env' for f in working['files'])
    assert git(repo, 'status', '--porcelain=v1', '-z') == before
    assert (repo / '.git/index').read_bytes() == index_bytes


def test_branch_rename_delete_and_frozen_content(repo):
    base = git(repo, 'rev-parse', 'HEAD').decode().strip()
    git(repo, 'checkout', '-b', 'feature')
    git(repo, 'mv', 'sum.py', 'renamed.py')
    git(repo, 'commit', '-m', 'rename')
    snapshot = capture_repository(str(repo), 'branch', base_ref='main', head_ref='feature')
    assert snapshot['base_commit'] == base
    assert snapshot['files'][0]['old_path'] == 'sum.py'
    assert snapshot['files'][0]['path'] == 'renamed.py'
    assert snapshot['files'][0]['status'] == 'R'
    (repo / 'renamed.py').unlink()
    deleted = capture_repository(str(repo), 'worktree')
    assert deleted['files'][0]['after'] is None
    assert deleted['files'][0]['before'].startswith('def add')
    assert snapshot['files'][0]['after'].startswith('def add')


def test_sensitive_files_and_outside_symlink_are_not_read(repo, tmp_path):
    (repo / '.env.local').write_text('SECRET=local', encoding='utf-8')
    outside = tmp_path / 'outside.py'
    outside.write_text('secret = 42', encoding='utf-8')
    try:
        (repo / 'linked.py').symlink_to(outside)
    except OSError:
        pass
    snapshot = capture_repository(str(repo), 'worktree', include_untracked=True)
    assert all(f.get('after') is None for f in snapshot['files'])
    assert all(f.get('skipped') for f in snapshot['files'])
    assert 'SECRET=local' not in json.dumps(snapshot)
    assert 'secret = 42' not in json.dumps(snapshot)


def test_review_batches_cover_large_changes_and_validate_locations(repo):
    (repo / 'sum.py').write_text(''.join(f'value_{i} = {i}\n' for i in range(2000)), encoding='utf-8')
    snapshot = capture_repository(str(repo), 'worktree')
    batches = prepare_batches(snapshot)
    assert len(batches) > 1
    covered = set()
    for batch in batches:
        assert len(json.dumps(batch['units'], ensure_ascii=False)) <= 22000
        for unit in batch['units']:
            for e in unit['evidence']:
                if e['side'] == 'new':
                    covered.update(e['changed_lines'])
    assert covered == set(range(1, 2001))


def response(snapshot):
    batch = prepare_batches(snapshot)[0]
    e = next(e for u in batch['units'] for e in u['evidence'] if e['side'] == 'new' and e['changed_lines'])
    return {'summary': '检查加法行为。', 'findings': [{'title': '加法函数改为减法', 'severity': 'high',
            'location_id': e['id'], 'line': 2, 'evidence_ids': [e['id']], 'trigger': 'a=1，b=2',
            'impact': '预期得到3，实际得到-1。', 'explanation': 'return a - b 改变了 add 的计算。',
            'suggestion': '恢复 a + b。'}]}


def test_model_findings_require_a_changed_line_and_snapshot_evidence(repo):
    (repo / 'sum.py').write_text('def add(a, b):\n    return a - b\n', encoding='utf-8')
    snapshot = capture_repository(str(repo), 'worktree')
    good = response(snapshot)
    bad = json.loads(json.dumps(good))
    bad['findings'][0]['line'] = 1  # Unchanged context cannot anchor a new defect.
    settings = Settings(mode='live', openai_model='test', openai_base_url='http://unused.invalid')
    model = FakeListChatModel(responses=[json.dumps(good), json.dumps(bad)])
    engine = ReviewEngine(AnswerEngine(settings, chat_model=model))
    result = asyncio.run(engine.review(snapshot, 0, ''))
    assert result['findings'][0]['location']['start_line'] == 2
    assert result['findings'][0]['location']['side'] == 'new'
    with pytest.raises(AppError) as error:
        asyncio.run(engine.review(snapshot, 0, ''))
    assert error.value.code == 'review_invalid_response'


def test_review_api_preview_result_feedback_export_and_restart(repo, tmp_path):
    (repo / 'sum.py').write_text('def add(a, b):\n    return a - b\n', encoding='utf-8')
    settings = Settings(data_dir=tmp_path / 'data', mode='live', openai_model='test', openai_base_url='http://unused.invalid')
    mock = FakeListChatModel(responses=[json.dumps(response(capture_repository(str(repo), 'worktree')))])
    with TestClient(create_app(settings, engine=AnswerEngine(settings, chat_model=mock))) as client:
        preview = client.post('/api/reviews/preview', json={'repo_path': str(repo), 'scope': 'worktree'}).json()
        assert preview['batch_count'] == 1
        created = client.post('/api/reviews', json={'snapshot_id': preview['id'], 'purpose': '保持加法行为'}).json()
        rid = created['id']
        for _ in range(100):
            detail = client.get('/api/reviews/' + rid).json()
            if detail['status'] not in {'queued', 'running'}:
                break
            time.sleep(.01)
        assert detail['status'] == 'succeeded', detail
        finding = detail['result']['findings'][0]
        update = client.patch(f'/api/reviews/{rid}/findings/{finding["id"]}', json={'decision': 'accepted', 'note': '已确认'})
        assert update.status_code == 200
        (repo / 'sum.py').write_text('def add(a, b):\n    return a + b\n', encoding='utf-8')
        assert client.post(f'/api/reviews/{rid}/check').json()['stale'] is True
        old = client.get(f'/api/reviews/{rid}/source', params={'path': 'sum.py', 'side': 'new'}).json()
        assert 'a - b' in old['content']
        assert client.get(f'/api/reviews/{rid}/source', params={'path': '../outside.py', 'side': 'new'}).status_code == 404
        assert '加法函数改为减法' in client.get(f'/api/reviews/{rid}/export').text
        stale = client.post('/api/reviews', json={'snapshot_id': preview['id']})
        assert stale.status_code == 409
    with TestClient(create_app(settings)) as client:
        restored = client.get('/api/reviews/' + rid).json()
        assert restored['result']['findings'][0]['decision'] == 'accepted'
        assert client.get('/api/reviews').json()['reviews'][0]['id'] == rid
        history = client.get('/api/reviews', params={'include_previews': True}).json()
        assert history['reviews'][0]['title'] == finding['title']
        assert history['previews'] == [{'id': preview['id'], 'repo_path': preview['repo_path']}]


def test_offline_zero_findings_are_explicitly_simulated(repo, tmp_path):
    (repo / 'sum.py').write_text('def add(a, b):\n    return a - b\n', encoding='utf-8')
    with TestClient(create_app(Settings(data_dir=tmp_path / 'data', mode='offline'))) as client:
        preview = client.post('/api/reviews/preview', json={'repo_path': str(repo)}).json()
        rid = client.post('/api/reviews', json={'snapshot_id': preview['id']}).json()['id']
        for _ in range(100):
            detail = client.get('/api/reviews/' + rid).json()
            if detail['status'] not in {'queued', 'running'}:
                break
            time.sleep(.01)
        assert detail['status'] == 'succeeded'
        assert detail['result']['findings'] == []
        assert detail['result']['simulated'] is True
