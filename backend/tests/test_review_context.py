"""Cross-file review must retain the selected Git version and evidence."""
import json
from pathlib import Path
import subprocess
import asyncio
import pytest

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.domain import AppError
from app.local_repository import capture_repository
from app.model import AnswerEngine
from app.review import ReviewEngine
from app.review_context import attach_context
from langchain_core.language_models.fake_chat_models import FakeListChatModel


def test_context_includes_direct_component_dependency(tmp_path):
    files = [
        {'path': 'App.tsx', 'content': '''import { ReviewPane } from './ReviewPane';
export function App() {
  return <ReviewPane />;
}
'''},
        {'path': 'ReviewPane.tsx', 'content': '''export function ReviewPane() {
  const id = location.hash.match(/^#review\\/(.+)$/)?.[1];
  return <div>{id}</div>;
}
'''},
        {'path': 'pages.tsx', 'content': "import { App } from './App';\n" + '\n'.join(
            f'export function Page{i}() {{ return <App />; }}' for i in range(10))},
    ]
    snapshot = {'files': [{'path': 'App.tsx', 'old_path': 'App.tsx', 'status': 'M', 'skipped': None,
        'before': files[0]['content'].replace('<ReviewPane />', 'null'), 'after': files[0]['content']}],
        '_context_input': files, 'context_summary': {}}
    attach_context(snapshot)
    evidence = snapshot['context_batches'][0]['evidence']
    dependency = next((c for c in evidence if c['path'] == 'ReviewPane.tsx'), None)
    assert dependency is not None, 'The navigation review needs the component that restores its URL state'
    assert dependency['kind'] == 'dependency'
    assert 'location.hash' in dependency['text']
    assert len(evidence) <= 8


def make_repository(tmp_path):
    cases = json.loads((Path(__file__).resolve().parents[2] / 'evaluation/review/cases.json').read_text(encoding='utf-8'))['cases']
    case = next(c for c in cases if c['id'] == 'D01')
    repo = tmp_path / 'repo'
    repo.mkdir()
    def git(*args):
        subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True)
    git('init', '-b', 'main')
    git('config', 'user.name', 'Review fixture')
    git('config', 'user.email', 'review@example.invalid')
    for path, content in case['base_files'].items():
        (repo / path).write_text(content, encoding='utf-8')
    git('add', '.')
    git('commit', '-m', 'base')
    git('branch', 'baseline')
    for path, content in case['changes'].items():
        (repo / path).write_text(content, encoding='utf-8')
    return repo, git


def test_crossfile_preview_captures_callers_and_tests(tmp_path):
    repo, _ = make_repository(tmp_path)
    with TestClient(create_app(Settings(mode='offline', data_dir=tmp_path / 'data'))) as client:
        response = client.post('/api/reviews/preview', json={'repo_path': str(repo), 'context_mode': 'crossfile'})
        assert response.status_code == 200
        preview = response.json()
        context = preview['batches'][0]['context']
        assert {'view.py', 'test_view.py'} <= {e['path'] for e in context}
        saved_source = client.get(f"/api/review-snapshots/{preview['id']}/source", params={'path': 'view.py'}).json()
        assert 'profile["name"]' in saved_source['content']
        created = client.post('/api/reviews', json={'snapshot_id': preview['id']}).json()
        rid = created['id']
        source = client.get(f'/api/reviews/{rid}/source', params={'path': 'view.py', 'side': 'new'}).json()
        assert 'profile["name"]' in source['content']
        (repo / 'view.py').write_text('replaced = True\n', encoding='utf-8')
        assert client.post(f'/api/reviews/{rid}/check').json()['stale'] is True
        restored = client.get(f'/api/reviews/{rid}/source', params={'path': 'view.py', 'side': 'new'}).json()
        assert restored['content'] == source['content']


@pytest.mark.parametrize('scope', ['staged', 'branch'])
def test_context_reads_git_objects_not_unstaged_files(tmp_path, scope):
    repo, git = make_repository(tmp_path)
    git('add', 'profiles.py')
    if scope == 'branch':
        git('commit', '-m', 'target')
    (repo / 'view.py').write_text('unstaged_only = True\n', encoding='utf-8')
    snapshot = capture_repository(str(repo), scope, base_ref='baseline', context_mode='crossfile')
    attach_context(snapshot)
    caller = next(file for file in snapshot['context_files'] if file['path'] == 'view.py')
    assert 'profile["name"]' in caller['content']
    fingerprint = snapshot['fingerprint']
    (repo / 'view.py').write_text('another_unstaged_change = True\n', encoding='utf-8')
    assert capture_repository(str(repo), scope, base_ref='baseline', context_mode='crossfile')['fingerprint'] == fingerprint


def test_supplementary_source_supports_but_cannot_anchor_findings(tmp_path):
    repo, _ = make_repository(tmp_path)
    snapshot = capture_repository(str(repo), context_mode='crossfile')
    attach_context(snapshot)
    context = snapshot['context_batches'][0]['evidence'][0]
    finding = {'title': '调用方按字典读取元组', 'severity': 'high', 'location_id': 'E2', 'line': 2,
               'evidence_ids': ['E2', context['id']], 'trigger': 'greeting()', 'impact': '字符串下标失败',
               'explanation': '调用方仍读取 name', 'suggestion': '同步调用方'}
    good = {'summary': '返回结构不兼容', 'findings': [finding]}
    bad = json.loads(json.dumps(good))
    bad['findings'][0].update(location_id=context['id'], line=context['start_line'])
    retracted = json.loads(json.dumps(bad))
    retracted['findings'][0].update(verification='dismissed', explanation='调用方已有保护，候选不成立。')
    settings = Settings(mode='live')
    engine = ReviewEngine(AnswerEngine(settings, chat_model=FakeListChatModel(responses=[json.dumps(good), json.dumps(bad), json.dumps(retracted)])))
    result = asyncio.run(engine.review(snapshot, 0, ''))
    assert any(e['path'] == 'view.py' for e in result['findings'][0]['evidence'])
    with pytest.raises(AppError, match='源码定位无效'):
        asyncio.run(engine.review(snapshot, 0, ''))
    checked = asyncio.run(engine.review(snapshot, 0, ''))
    assert checked['findings'] == []
    assert checked['self_check']['dismissed_candidates'] == 1
