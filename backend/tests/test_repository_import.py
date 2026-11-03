import asyncio
import base64
import hashlib
import io
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.domain import AppError, MAX_FILE_BYTES
from app.github import GitHubClient
from app.main import create_app
from app.model import _bounded_chunks
from app.retrieval import select_chunks
from test_api import StubEngine, wait_task


COMMIT = 'a' * 40


def snapshot_client(settings, *, changed=False):
    contents = {f'src/file{i}.ts': (f'export function function{i}() {{ return {i}; }}\n' + '// source line\n' * 2600).encode()
                for i in range(30)}
    contents.update({'README.md': b'# Demo\nTypeScript repository.', 'assets/image.png': b'\x00\x01',
                     'bad.json': b'\x00', 'legacy.txt': b'\xff', 'large.ts': b'x' * (MAX_FILE_BYTES + 1),
                     'dist/built.js': b'compiled', 'link.ts': b'src/file0.ts'})
    tree = []
    for path, payload in contents.items():
        sha = hashlib.sha1(b'blob ' + str(len(payload)).encode() + b'\0' + payload).hexdigest()
        tree.append({'path': path, 'type': 'blob', 'mode': '120000' if path == 'link.ts' else '100644',
                     'size': len(payload), 'sha': sha})
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as zipped:
        for path, payload in contents.items():
            zipped.writestr('demo-' + COMMIT + '/' + path, b'changed' if changed and path == 'src/file0.ts' else payload)
    calls = []

    def handle(request):
        calls.append(request)
        if request.url.host == 'codeload.github.com':
            assert request.url.path == '/owner/demo/zip/' + COMMIT
            assert 'authorization' not in request.headers
            return httpx.Response(200, content=archive.getvalue())
        path = request.url.path
        if path == '/repos/owner/demo':
            return httpx.Response(200, json={'private': False, 'default_branch': 'main'})
        if '/commits/' in path:
            return httpx.Response(200, json={'sha': COMMIT})
        if '/git/trees/' in path:
            return httpx.Response(200, json={'truncated': False, 'tree': tree})
        for entry in tree:
            if path.endswith('/git/blobs/' + entry['sha']):
                return httpx.Response(200, json={'sha': entry['sha'], 'encoding': 'base64',
                                               'content': base64.b64encode(contents[entry['path']]).decode()})
        raise AssertionError(str(request.url))

    return GitHubClient(settings, transport=httpx.MockTransport(handle)), calls


def test_pinned_archive_reads_over_twenty_files_and_one_mib_with_skip_report():
    client, calls = snapshot_client(Settings(github_token='never-send-to-archive'))
    repo = asyncio.run(client.preview('https://github.com/owner/demo'))
    result = asyncio.run(client.read_repository(repo))
    assert len(result['files']) == 31
    summary = result['repo']['import_summary']
    assert summary['loaded_bytes'] > 1024 * 1024
    assert len(summary['skipped']) == 6
    assert {item['path'] for item in summary['skipped']} == {'assets/image.png', 'bad.json', 'legacy.txt', 'large.ts', 'dist/built.js', 'link.ts'}
    assert len([call for call in calls if call.url.host == 'codeload.github.com']) == 1
    assert not any('/git/blobs/' in call.url.path for call in calls)
    chunks = _bounded_chunks(result['files'], select_chunks(result['files'], 'function29', []))
    assert chunks[0]['path'] == 'src/file29.ts'
    assert len(chunks) <= 10 and sum(len(chunk['text']) for chunk in chunks) <= 28000


def test_archive_mismatch_does_not_import_another_version():
    client, _ = snapshot_client(Settings(), changed=True)
    repo = asyncio.run(client.preview('https://github.com/owner/demo'))
    with pytest.raises(AppError) as error:
        asyncio.run(client.read_repository(repo))
    assert error.value.code == 'invalid_snapshot'


def test_whole_repository_create_append_preserves_conversation_and_reopens(tmp_path):
    settings = Settings(data_dir=tmp_path)
    github, _ = snapshot_client(settings)
    with TestClient(create_app(settings, github, StubEngine())) as client:
        preview = client.post('/api/previews', json={'url': 'https://github.com/owner/demo'}).json()
        assert wait_task(client, preview)['status'] == 'succeeded'
        selected = client.post('/api/sessions', json={'preview_id': preview['id'], 'paths': ['src/file0.ts']}).json()
        sid = wait_task(client, selected)['result']['session_id']
        client.put(f'/api/sessions/{sid}/learning', json={'title': '保留的会话', 'notes': [{'text': '已有笔记', 'path': 'src/file0.ts'}]})
        answer = client.post(f'/api/sessions/{sid}/messages', json={'question': 'function0 是什么？'}).json()
        assert wait_task(client, answer)['status'] == 'succeeded'
        whole = client.post(f'/api/sessions/{sid}/files', json={'all_files': True}).json()
        assert wait_task(client, whole)['status'] == 'succeeded'
        detail = client.get(f'/api/sessions/{sid}').json()
        assert len(detail['files']) == 31
        assert len(detail['messages']) == 2
        assert detail['learning']['title'] == '保留的会话'
        assert detail['learning']['notes'][0]['text'] == '已有笔记'
        source = client.get(f'/api/sessions/{sid}/source', params={'path': 'src/file29.ts'}).json()
        assert source['commit'] == COMMIT and 'function29' in source['content']
        creation = client.post('/api/sessions', json={'preview_id': preview['id'], 'all_files': True}).json()
        assert wait_task(client, creation)['status'] == 'succeeded'
    with TestClient(create_app(settings, github, StubEngine())) as client:
        detail = client.get(f'/api/sessions/{sid}').json()
        assert detail['repo']['import_summary']['loaded_files'] == 31
        assert len(detail['files']) == 31 and len(detail['messages']) == 2
