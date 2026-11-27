import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.local_repository import capture_repository
from app.main import create_app
from app.model import AnswerEngine
from app.review import prepare_batches
from app.review_records import migrate_review_records
from app.review_recheck import capture_recheck, compare_evidence
from test_api import StubGitHub, session, wait_task


CASE = json.loads((Path(__file__).resolve().parents[2] / 'evaluation/review/missing-user.json').read_text(encoding='utf-8'))


@pytest.fixture
def user_repo(tmp_path):
    root = tmp_path / 'missing-user'
    root.mkdir()
    def git(*args):
        subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True)
    git('init', '-b', 'main')
    git('config', 'user.name', 'Review test')
    git('config', 'user.email', 'test@example.invalid')
    for path, content in CASE['base_files'].items():
        (root / path).write_text(content, encoding='utf-8')
    git('add', '.')
    git('commit', '-m', 'Existing page behavior')
    for path, content in CASE['changes'].items():
        (root / path).write_text(content, encoding='utf-8')
    return root


def page_result(root, username):
    return subprocess.run([sys.executable, '-X', 'utf8', '-B', '-c',
                           'import sys; from page import display_name; print(display_name(sys.argv[1]))', username],
                          cwd=root, encoding='utf-8', capture_output=True)


class RecordedModel:
    def __init__(self, settings):
        self.settings = settings
        self.requests = []

    async def invoke_json(self, instructions, payload, offline_response, *, calls, purpose):
        self.requests.append(payload)
        if 'previous_finding' in payload:
            return {'summary': '样例复审返回空意见，人工结论需要单独确认。', 'findings': []}
        location = next(e for unit in payload['changes'] for e in unit['evidence'] if e['side'] == 'new' and e['changed_lines'])
        caller = next(e for e in payload['context'] if e['path'] == 'page.py')
        return {'summary': '验收用的固定意见', 'findings': [{
            'title': '缺少账号时页面读取空值', 'severity': 'high', 'location_id': location['id'],
            'line': location['changed_lines'][0], 'evidence_ids': [location['id'], caller['id']],
            'trigger': "display_name('missing')", 'impact': '页面报错', 'explanation': "None 没有 name 字段",
            'suggestion': '页面先判断用户是否存在。'}]}


def wait_review(client, created):
    assert created.status_code == 202, created.text
    url = '/api/reviews/' + created.json()['id']
    for _ in range(150):
        review = client.get(url).json()
        if review['status'] not in {'queued', 'running'}:
            assert review['status'] == 'succeeded', review
            return review
        time.sleep(.02)
    pytest.fail('Review did not finish')


def test_manual_finding_on_completed_empty_review_keeps_original_and_can_recheck(user_repo, tmp_path):
    settings = Settings(mode='offline', data_dir=tmp_path / 'manual-finding')
    app = create_app(settings)
    with TestClient(app) as client:
        local = client.post('/api/sessions/local', json={'repo_path': str(user_repo)})
        sid = wait_task(client, local.json())['result']['session_id']
        preview = client.post('/api/reviews/preview', json={'repo_path': str(user_repo), 'project_session_id': sid})
        assert preview.status_code == 200, preview.text
        reviewed = wait_review(client, client.post('/api/reviews', json={'snapshot_id': preview.json()['id']}))
        rid = reviewed['id']
        review_url = f'/api/reviews/{rid}'
        assert reviewed['result']['findings'] == []
        with app.state.store.connection() as c:
            original = json.loads(c.execute('SELECT result FROM code_reviews WHERE id=?', (rid,)).fetchone()[0])
        sources = client.get(review_url + '/sources').json()['sources']
        assert {'path': 'page.py', 'side': 'new'} in sources
        draft = {'title': '缺失账户时读取空值', 'trigger': "display_name('missing')",
                 'impact': '页面访问 None 的下标时报错。',
                 'location': {'path': 'page.py', 'side': 'new', 'start_line': 5, 'end_line': 6}}
        assert client.post(review_url + '/findings',
                           json={**draft, 'location': {**draft['location'], 'path': '../outside.py'}}).status_code == 404
        assert client.post(review_url + '/findings',
                           json={**draft, 'location': {**draft['location'], 'end_line': 7}}).status_code == 422
        added = client.post(review_url + '/findings', json=draft)
        assert added.status_code == 201, added.text
        payload = added.json()
        assert payload['review']['id'] == rid
        finding, = payload['review']['result']['findings']
        fid = payload['finding_id']
        assert finding['id'] == fid and finding['source'] == 'manual' and finding['location'] == draft['location']
        with app.state.store.connection() as c:
            stored = json.loads(c.execute('SELECT result FROM code_reviews WHERE id=?', (rid,)).fetchone()[0])
        assert stored.pop('manual_findings')[0]['source'] == 'manual' and stored == original
        entries = client.get(f'/api/sessions/{sid}/reviews').json()['reviews']
        assert entries[0]['findings'][0]['source'] == 'manual'
        assert app.state.review_store.project_finding(sid, rid, fid)[1]['title'] == draft['title']
        assert '[人工意见]' in client.get(review_url + '/export').text

        original_source = client.get(review_url + '/source', params={'path': 'page.py', 'side': 'new'}).json()
        (user_repo / 'page.py').write_text(CASE['fix']['page.py'], encoding='utf-8')
        source = client.get(review_url + '/source', params={'path': 'page.py', 'side': 'new'}).json()
        assert source == original_source
        recheck_api = review_url + f'/findings/{fid}/rechecks'
        response = client.post(recheck_api, json={})
        assert response.status_code == 200, response.text
        recheck = response.json()
        assert '+    if user is None:' in recheck['files'][0]['diff']
        record_id = recheck['record']['snapshot_id']
        saved = client.put(f'{recheck_api}/{record_id}', json={'outcome': 'fixed', 'note': '当前代码已补判空。'})
        assert saved.status_code == 200 and saved.json()['outcome'] == 'fixed'
        remembered = client.put(review_url + f'/findings/{fid}/project-memory',
                                json={'remember': True, 'recheck_snapshot_id': record_id})
        assert remembered.status_code == 200, remembered.text

    with app.state.store.connection() as c:
        assert migrate_review_records(c, 0)
        assert migrate_review_records(c)
    with TestClient(create_app(settings)) as restarted:
        entry, = restarted.get(review_url).json()['result']['findings']
        assert entry['source'] == 'manual' and entry['rechecks'][0]['outcome'] == 'fixed'


class ProjectConversationModel(AnswerEngine):
    def __init__(self, settings):
        super().__init__(settings)
        self.fixture = RecordedModel(settings)
        self.answer_inputs = []

    async def invoke_json(self, instructions, payload, offline_response, *, calls, purpose):
        if purpose == 'code_review' and any(e['path'] == 'page.py' for e in payload['context']):
            return await self.fixture.invoke_json(instructions, payload, offline_response, calls=calls, purpose=purpose)
        if purpose == 'answer':
            self.answer_inputs.append(payload)
        return await super().invoke_json(instructions, payload, offline_response, calls=calls, purpose=purpose)


def test_review_and_questions_share_one_project_conversation(user_repo, tmp_path):
    settings = Settings(mode='offline', data_dir=tmp_path / 'project-chat')
    model = ProjectConversationModel(settings)
    with TestClient(create_app(settings, github=StubGitHub(), engine=model)) as client:
        local = client.post('/api/sessions/local', json={'repo_path': str(user_repo)})
        saved = wait_task(client, local.json())
        assert saved['status'] == 'succeeded', saved
        sid = saved['result']['session_id']
        project = f'/api/sessions/{sid}'
        source = client.get(project + '/source', params={'path': 'users.py'}).json()
        assert source['content'] == CASE['base_files']['users.py']
        ordinary = client.post(project + '/messages', json={'question': 'find_user 如何查找用户？'})
        assert wait_task(client, ordinary.json())['status'] == 'succeeded'

        other = session(client)
        preview_input = {'repo_path': str(user_repo), 'project_session_id': other}
        assert client.post('/api/reviews/preview', json=preview_input).status_code == 409
        subprocess.run(['git', '-C', str(user_repo), 'remote', 'add', 'origin', 'git@github.com:demo/python.git'],
                       check=True, capture_output=True)
        assert client.post('/api/reviews/preview', json=preview_input).status_code == 200

        preview_input['project_session_id'] = sid
        preview_response = client.post('/api/reviews/preview', json=preview_input)
        preview_response.raise_for_status()
        preview = preview_response.json()
        review = wait_review(client, client.post('/api/reviews', json={'snapshot_id': preview['id'], 'purpose': '查不到用户'}))
        rid = review['id']
        origin = f'/api/reviews/{rid}/findings/F1'
        reference = {'review_id': rid, 'finding_id': 'F1'}
        followup = {'question': '查不到用户时，display_name 会怎么运行？', 'review': reference}
        assert client.post(f'/api/sessions/{other}/messages', json=followup).status_code == 404
        assert client.get(f'/api/sessions/{other}/reviews').json()['reviews'] == []

        for path, content in CASE['fix'].items():
            (user_repo / path).write_text(content, encoding='utf-8')
        answer = client.post(project + '/messages', json=followup)
        assert wait_task(client, answer.json())['status'] == 'succeeded'
        detail = client.get(project).json()
        entry = detail['project_reviews']['reviews'][0]
        assert entry['id'] == rid and entry['findings'][0]['title'] == '缺少账号时页面读取空值'
        first, _, followup_question, reply = detail['messages']
        assert first['created_at'] < entry['created_at'] < followup_question['created_at']
        assert [item['id'] for item in detail['activity']] == [
            first['id'], detail['messages'][1]['id'], rid, followup_question['id'], reply['id'],
        ]
        assert client.get(project + '/reviews').json()['activity'] == detail['activity']
        assert all(citation['review_id'] == rid and citation['side'] in {'old', 'new'} for citation in reply['citations'])
        assert reply['citations']
        chunks = model.answer_inputs[-1]['chunks']
        assert any(c['path'] == 'after/page.py' and "user['name']" in c['text'] for c in chunks)
        assert all('用户不存在' not in c['text'] for c in chunks if c['path'] == 'after/page.py')
        regenerate = client.post(f"{project}/messages/{reply['id']}/regenerate", json={'expected_version': 1})
        assert wait_task(client, regenerate.json())['status'] == 'succeeded'
        assert model.answer_inputs[-1]['chunks'] == chunks
        exported = client.get(project + '/export').text
        assert exported.index(first['content']) < exported.index('### 代码审阅') < exported.index(followup_question['content'])

        recheck = client.post(origin + '/rechecks', json={}).json()['record']['snapshot_id']
        client.put(origin + '/rechecks/' + recheck, json={'outcome': 'fixed', 'note': '缺失账号时显示提示'}).raise_for_status()
        client.put(origin + '/project-memory', json={'remember': True, 'recheck_snapshot_id': recheck}).raise_for_status()

    with TestClient(create_app(settings)) as reopened:
        detail = reopened.get(project).json()
        assert detail['project_reviews']['reviews'][0]['id'] == rid
        assert detail['messages'][-1]['version'] == 2
        assert detail['messages'][-1]['generation']['review']['review_id'] == rid
        cid = detail['project_reviews']['conversation_id']
        assert reopened.delete(f'/api/review-conversations/{cid}').status_code == 409
        assert reopened.delete(project).status_code == 200
        assert reopened.get('/api/reviews/' + rid).status_code == 404
        memory, = reopened.get('/api/review-memories').json()['memories']
        assert memory['reason'] == '缺失账号时显示提示' and not memory['source_available']


def test_formal_review_memory_toggle_and_frozen_context(user_repo, tmp_path):
    settings = Settings(mode='offline', data_dir=tmp_path / 'review-memory')

    class MemoryCheckModel(RecordedModel):
        async def invoke_json(self, instructions, payload, offline_response, *, calls, purpose):
            result = await super().invoke_json(instructions, payload, offline_response, calls=calls, purpose=purpose)
            if 'project_memories' in payload:
                result['memory_checks'] = [{'label': 'M1', 'status': 'applies', 'reason': '旧记忆',
                                            'evidence_ids': ['M1']}]
            return result

    model = MemoryCheckModel(settings)
    app = create_app(settings, engine=model)
    with TestClient(app) as client:
        with app.state.store.connection() as c:
            c.execute('''INSERT INTO review_memories
                (review_id,finding_id,source_snapshot_id,project,kind,title,trigger,reason,targets,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?)''', ('old-review', 'F1', 'old-snapshot', os.path.normcase(str(user_repo.resolve())),
                 'fixed', '查不到用户', '缺失账号', '之前的保护分支成立', '{"users.py":["find_user"]}', '2026-11-19T12:00:00Z'))
        response = client.post('/api/reviews/preview', json={'repo_path': str(user_repo)})
        response.raise_for_status()
        preview = response.json()
        assert len(preview['batches'][0]['memory_matches']) == 1
        request = {'snapshot_id': preview['id'], 'purpose': '核对缺失账号'}
        off = wait_review(client, client.post('/api/reviews', json=request))
        on = wait_review(client, client.post('/api/reviews', json=request | {'use_project_memory': True}))
        assert off['memory_context'] == {'enabled': False, 'entries': []}
        assert 'project_memories' not in model.requests[0]
        assert {k: v for k, v in model.requests[1].items() if k != 'project_memories'} == model.requests[0]
        frozen = on['memory_context']
        assert frozen['enabled'] and frozen['entries'][0]['reason'] == '之前的保护分支成立'
        assert model.requests[1]['project_memories'][0]['evidence_ids'][0].startswith('E')
        assert 'review_id' not in model.requests[1]['project_memories'][0]
        assert on['result']['memory_checks'][0]['status'] == 'unverified'
        assert on['result']['findings'] == off['result']['findings']
        mid = frozen['entries'][0]['id']
        assert client.delete(f'/api/review-memories/{mid}').status_code == 204
        new = wait_review(client, client.post('/api/reviews', json=request | {'use_project_memory': True}))
        assert new['memory_context'] == {'enabled': True, 'entries': []}
        assert 'project_memories' not in model.requests[2]
    with TestClient(create_app(settings, engine=model)) as client:
        restored = client.get('/api/reviews/' + on['id']).json()
        assert restored['memory_context'] == frozen
        assert restored['snapshot']['fingerprint'] == preview['fingerprint']
        assert '之前的保护分支成立' in client.get('/api/reviews/' + on['id'] + '/export').text


def test_missing_user_feedback_and_linked_recheck(user_repo, tmp_path):
    settings = Settings(mode='offline', data_dir=tmp_path / 'data')
    model = RecordedModel(settings)
    assert page_result(user_repo, 'ada').stdout.strip() == 'Ada'
    failure = page_result(user_repo, 'missing')
    assert failure.returncode != 0 and 'TypeError' in failure.stderr
    with TestClient(create_app(settings, engine=model)) as client:
        preview = client.post('/api/reviews/preview', json={'repo_path': str(user_repo)}).json()
        review = wait_review(client, client.post('/api/reviews', json={'snapshot_id': preview['id'], 'purpose': CASE['purpose']}))
        finding = review['result']['findings'][0]
        review_url = '/api/reviews/' + review['id']
        issue_url = review_url + '/findings/' + finding['id']
        def classify(**fields):
            response = client.patch(issue_url, json=fields)
            assert response.status_code == 200
            return response.json()['result']['findings'][0]

        legacy = classify(decision='dismissed', note='历史忽略')
        assert not legacy.get('dismiss_reason')
        assert '原因未分类' in client.get(review_url + '/export').text
        for reason, label in [('false_positive', '误报'), ('deferred', '暂不处理')]:
            saved = classify(decision='dismissed', dismiss_reason=reason, note='核对理由')
            assert saved['dismiss_reason'] == reason
            assert label + ' 核对理由' in client.get(review_url + '/export').text
        assert classify(decision='dismissed', note='更新备注')['dismiss_reason'] == 'deferred'
        assert classify(decision='dismissed', dismiss_reason='false_positive')['note'] == '更新备注'
        assert not classify(decision='accepted', note='已运行缺失账号样例').get('dismiss_reason')

        for path, source in CASE['fix'].items():
            (user_repo / path).write_text(source, encoding='utf-8')
        assert page_result(user_repo, 'missing').stdout.strip() == '用户不存在'
        assert page_result(user_repo, 'ada').stdout.strip() == 'Ada'
        check = client.post(issue_url + '/rechecks', json={}).json()
        sid = check['record']['snapshot_id']
        saved_url = issue_url + '/rechecks/' + sid
        files = {row['path']: row for row in check['files']}
        assert files['users.py']['state'] == 'unchanged'
        assert '+    if user is None:' in files['page.py']['diff']
        assert check['record']['outcome'] == 'pending' and len(model.requests) == 1
        assert client.post(issue_url + '/rechecks', json={}).json()['record']['snapshot_id'] == sid
        assert client.get(saved_url.replace('/F1/', '/F2/')).status_code == 404
        child = wait_review(client, client.post('/api/reviews', json={'snapshot_id': sid, 'batch_index': check['batches'][0]['index']}))
        assert child['snapshot']['recheck_of']['review_id'] == review['id']
        assert model.requests[-1]['previous_finding']['trigger'] == finding['trigger']
        assert client.get(saved_url).json()['record']['outcome'] == 'pending'
        verdict = {'outcome': 'fixed', 'note': '缺失账号显示用户不存在，Ada 仍能显示。'}
        assert client.put(saved_url, json=verdict).json()['note'] == verdict['note']
        assert '已确认修复' in client.get(review_url + '/export').text
        (user_repo / 'page.py').write_text(CASE['base_files']['page.py'], encoding='utf-8')
        assert client.post('/api/reviews', json={'snapshot_id': sid}).status_code == 409
    with TestClient(create_app(settings, engine=model)) as client:
        restored = client.get(saved_url).json()
        assert restored['record']['outcome'] == 'fixed' and restored['files'] == check['files']
        assert [entry['id'] for entry in restored['reviews']] == [child['id']]
        assert client.get(review_url).json()['result']['findings'][0]['note'] == '已运行缺失账号样例'
        again = client.post(issue_url + '/rechecks', json={}).json()
        assert again['record']['snapshot_id'] != sid and again['record']['outcome'] == 'pending'



def test_project_memory_preview_uses_saved_source_and_current_batch(user_repo, tmp_path):
    import shutil

    settings = Settings(mode='offline', data_dir=tmp_path / 'memory-db')
    model = RecordedModel(settings)
    with TestClient(create_app(settings, engine=model)) as client:
        def preview(root):
            res = client.post('/api/reviews/preview', json={'repo_path': str(root)})
            res.raise_for_status()
            return res.json()
        original = preview(user_repo)
        review = wait_review(client, client.post('/api/reviews', json={'snapshot_id': original['id']}))
        rid = review['id']
        issue = f'/api/reviews/{rid}/findings/F1'
        def remember(**fields):
            return client.put(issue + '/project-memory', json={'remember': True, **fields})
        client.patch(issue, json={'decision': 'dismissed', 'dismiss_reason': 'deferred', 'note': '下次处理'}).raise_for_status()
        assert remember().status_code == 409
        client.patch(issue, json={'decision': 'dismissed', 'dismiss_reason': 'false_positive', 'note': ''}).raise_for_status()
        assert remember().status_code == 422
        assert remember(reason='人工核过调用方').is_success
        assert remember(reason='人工核过调用方').json()['F1'] == [original['id']]
        assert preview(user_repo)['batches'][0]['memory_matches'][0]['kind'] == 'false_positive'
        client.patch(issue, json={'decision':'accepted'}).raise_for_status()
        assert not preview(user_repo)['batches'][0]['memory_matches']

        (user_repo/'page.py').write_text(CASE['fix']['page.py'], encoding='utf-8')
        check = client.post(issue + '/rechecks', json={}).json()
        sid = check['record']['snapshot_id']
        assert remember(recheck_snapshot_id=sid).status_code == 409
        basis = 'missing 显示用户不存在，ada 显示 Ada。'
        client.put(issue+'/rechecks/'+sid, json={'outcome':'fixed', 'note':basis}).raise_for_status()
        assert remember(recheck_snapshot_id=sid).is_success
        subprocess.run(['git','-C',str(user_repo),'commit','-am','Fixed lookup and guard'],check=True,capture_output=True)
        page = user_repo/'page.py'
        fixed = page.read_text(encoding='utf-8')
        page.write_text(fixed.replace("return user['name']", "return str(user['name'])"), encoding='utf-8')
        saved = preview(user_repo)
        picked = saved['batches'][0]['memory_matches']
        assert len(picked) == 1
        m = picked[0]
        assert (m['kind'],m['reason'],m['review_id'],m['recheck_snapshot_id']) == ('fixed',basis,rid,sid)
        assert any(x['kind']=='change' and x['path']=='page.py' and x['symbol']=='display_name' for x in m['matches'])
        elsewhere=tmp_path/'another'/'missing-user'
        shutil.copytree(user_repo, elsewhere)
        assert preview(elsewhere)['batches'][0]['memory_matches'] == []
        page.write_text(fixed+"\n\ndef other():\n    return 1\n", encoding='utf-8')
        direct=client.post('/api/reviews/preview',json={'repo_path':str(user_repo),'context_mode':'direct'}).json()
        assert direct['batches'][0]['memory_matches'] == []
    with TestClient(create_app(settings, engine=model)) as client:
        url='/api/review-snapshots/'+saved['id']+'/preview'
        assert client.get(url).json()['batches'][0]['memory_matches'] == picked
        assert client.get('/api/reviews/'+rid).json()['remembered_sources']['F1'] == [sid]
        client.put(issue+'/rechecks/'+sid, json={'outcome':'still_present','note':basis}).raise_for_status()
        assert not client.get(url).json()['batches'][0]['memory_matches']
        client.put(issue+'/project-memory',json={'remember':True,'recheck_snapshot_id':sid}).raise_for_status()
        assert client.get(url).json()['batches'][0]['memory_matches'][0]['kind'] == 'still_present'
        client.put(issue+'/project-memory',json={'remember':False,'recheck_snapshot_id':sid}).raise_for_status()
        assert client.get(url).json()['batches'][0]['memory_matches'] == []
        assert client.get(issue+'/rechecks/'+sid).json()['record']['note'] == basis
    assert len(model.requests) == 1  # Only the initial recorded fixture review.


def test_preview_limits_candidates_and_keeps_distinct_reasons():
    from app.review_memory import _ranked_matches

    locations = [{'path':'page.py', 'symbol':'display_name', 'side':'new', 'start_line':6, 'end_line':6, 'kind':kind}
                 for kind in ('reference', 'change', 'definition')]
    weak = {'review_id':'file-only', 'targets':{'page.py':[]}}
    strong = [{'review_id':str(i), 'targets':{'page.py':['display_name']}} for i in range(3)]
    result = _ranked_matches([weak, *strong], locations)
    assert [m['review_id'] for m in result] == ['0','1','2']
    assert all(m['matches'] == [locations[1]] for m in result)



def test_one_conversation_contains_previews_reviews_and_rechecks(user_repo, tmp_path):
    settings = Settings(mode='offline', data_dir=tmp_path/'chat-data')
    model = RecordedModel(settings)
    def create_preview(client, cid):
        res = client.post('/api/reviews/preview', json={'repo_path':str(user_repo), 'conversation_id':cid})
        res.raise_for_status()
        assert res.json()['conversation_id'] == cid
        return res.json()['id']

    with TestClient(create_app(settings, engine=model)) as client:
        api = '/api/review-conversations'
        chat = client.post(api, json={}).json()['id']
        snap = create_preview(client, chat)
        review = wait_review(client, client.post('/api/reviews',json={'snapshot_id':snap,'purpose':'缺失账号的显示'}))
        assert review['conversation_id'] == chat
        issue = '/api/reviews/'+review['id']+'/findings/F1'
        (user_repo/'page.py').write_text(CASE['fix']['page.py'], encoding='utf-8')
        check = client.post(issue+'/rechecks',json={}).json()['record']['snapshot_id']
        client.put(issue+'/rechecks/'+check,json={'outcome':'fixed','note':'已核对'}).raise_for_status()
        child = wait_review(client,client.post('/api/reviews',json={'snapshot_id':check}))
        assert child['conversation_id'] == chat
        assert client.post(issue+'/rechecks',json={}).json()['record']['snapshot_id'] == check
        later = create_preview(client, chat)
        current = client.get(api+'/'+chat).json()
        assert current['title'] == '缺失账号的显示'
        assert [(e['kind'],e['id']) for e in current['steps']] == [
            ('preview',snap),('review',review['id']),('recheck',check),('followup',child['id']),('preview',later)]
        assert current['steps'][2]['outcome'] == 'fixed'
        assert len(client.get(api).json()['conversations']) == 1
        second = client.post(api,json={}).json()['id']
        separate = create_preview(client,second)
        assert [x['id'] for x in client.get(api).json()['conversations']] == [second,chat]
        assert [s['id'] for s in client.get(api+'/'+second).json()['steps']] == [separate]
        assert client.post('/api/reviews/preview',json={'repo_path':str(user_repo),'conversation_id':'missing'}).status_code==404
    with TestClient(create_app(settings, engine=model)) as client:
        assert client.get(api+'/'+chat).json() == current
        assert client.get('/api/reviews/'+child['id']).json()['conversation_id'] == chat
        assert client.get('/api/review-snapshots/'+later+'/preview').json()['conversation_id'] == chat

    # Reopen pre-conversation data: only the stored origin proves which snapshots belong together.
    import sqlite3
    with sqlite3.connect(settings.data_dir/'sessions.sqlite3') as c:
        c.execute('DROP TABLE review_chat_snapshots')
        c.execute('DROP TABLE review_conversations')
    app = create_app(settings, engine=model)
    with TestClient(app) as client:
        restored = client.get('/api/reviews/'+review['id']).json()['conversation_id']
        assert client.get('/api/reviews/'+child['id']).json()['conversation_id'] == restored
        assert len(client.get(api+'/'+restored).json()['steps']) == 4
        assert len(client.get(api).json()['conversations']) == 3
        assert client.get(issue+'/rechecks/'+check).json()['record']['note'] == '已核对'
        client.put(issue+'/project-memory', json={'remember': True, 'recheck_snapshot_id': check}).raise_for_status()
        assert client.get('/api/reviews/'+review['id']).json()['remembered_sources'] == {'F1': [check]}
        original_memory = client.get('/api/review-memories').json()['memories'][0]
        assert original_memory['source_available'] is True
        assert client.delete('/api/review-memories/'+str(original_memory['id'])).status_code == 204
        assert client.get(issue+'/rechecks/'+check).status_code == 200
        assert client.get('/api/reviews/'+review['id']).json().get('remembered_sources', {}) == {}
        client.put(issue+'/project-memory', json={'remember': True, 'recheck_snapshot_id': check}).raise_for_status()
        kept_memory = client.get('/api/review-memories').json()['memories'][0]
        assert kept_memory['id'] != original_memory['id']

        # Hold a queued review in place so the busy check is independent of model timing.
        queued = app.state.review_store.create(check, '', 0, '离线演练')
        assert client.delete(api+'/'+restored).status_code == 409
        assert client.get(issue+'/rechecks/'+check).status_code == 200
        app.state.review_store.update(queued, 'interrupted')

        assert client.delete(api+'/'+restored).status_code == 204
        assert client.delete(api+'/'+restored).status_code == 204
        assert client.get(api+'/'+restored).status_code == 404
        for review_id in (review['id'], child['id'], queued):
            assert client.get('/api/reviews/'+review_id).status_code == 404
        for snapshot_id in (snap, check):
            assert client.get('/api/review-snapshots/'+snapshot_id+'/preview').status_code == 404
        assert client.get('/api/review-snapshots/'+later+'/preview').status_code == 200
        remaining_preview = client.get('/api/review-snapshots/'+separate+'/preview').json()
        assert remaining_preview['batches'][0]['memory_matches'][0]['id'] == kept_memory['id']
        assert remaining_preview['batches'][0]['memory_matches'][0]['source_available'] is False
        with app.state.store.connection() as c:
            assert c.execute('SELECT count(*) FROM review_finding_feedback').fetchone()[0] == 0
            assert c.execute('SELECT count(*) FROM review_finding_rechecks').fetchone()[0] == 0
            assert c.execute('SELECT count(*) FROM review_memories').fetchone()[0] == 1
            assert c.execute('PRAGMA foreign_key_check').fetchone() is None
    with TestClient(create_app(settings, engine=model)) as client:
        assert client.get(api+'/'+restored).status_code == 404
        assert len(client.get(api).json()['conversations']) == 2
        assert client.get('/api/review-memories').json()['memories'] == [kept_memory | {'source_available': False}]
        assert client.delete('/api/review-memories/'+str(kept_memory['id'])).status_code == 204
        assert client.get('/api/review-memories').json()['memories'] == []
        assert client.get(api+'/'+separate).status_code == 200


def test_recheck_uses_index_even_if_file_returns_to_head(user_repo):
    # The staged fix is clean relative to HEAD, and the working copy still contains the bug.
    def git(*args):
        subprocess.run(['git', '-C', str(user_repo), *args], check=True, capture_output=True)
    git('add', 'users.py')
    old = capture_repository(str(user_repo), scope='staged')
    source = next(e for u in prepare_batches(old)[0]['units'] for e in u['evidence'] if e['side'] == 'new')
    finding = {'id': 'F1', 'title': '查不到用户', 'trigger': 'missing', 'location': source, 'evidence': [source]}
    git('restore', '--staged', 'users.py')
    fresh = capture_recheck(old, finding, 'original')
    assert fresh['recheck_of']['related_batches'] == []
    diff = compare_evidence(old, fresh, finding)[0]['diff']
    assert "+    return USERS.get(username, {'name': '用户不存在'})" in diff
    assert 'return USERS.get(username)\n' in (user_repo / 'users.py').read_text(encoding='utf-8')


def test_recheck_remaps_batches_and_shows_a_removed_new_file(user_repo):
    helper = user_repo / 'helper.py'
    helper.write_text('def show_name(user):\n    return user["name"]\n', encoding='utf-8')
    original = capture_repository(str(user_repo), include_untracked=True)
    finding = {'id': 'F1', 'title': '缺少姓名', 'trigger': 'missing',
               'location': {'path': 'helper.py', 'side': 'new', 'start_line': 2, 'end_line': 2}, 'evidence': []}
    assert 'helper.py' in prepare_batches(original)[0]['paths']
    # An unrelated edit now occupies the old batch number.
    (user_repo / 'a.md').write_text(''.join(f'Independent paragraph {i} about the release.\n' for i in range(650)), encoding='utf-8')
    current = capture_recheck(original, finding, 'original')
    batches = prepare_batches(current)
    assert current['recheck_of']['related_batches'] == [i for i, batch in enumerate(batches) if 'helper.py' in batch['paths']]
    assert 0 not in current['recheck_of']['related_batches']
    helper.unlink()
    removed = capture_recheck(original, finding, 'original')
    assert not removed['recheck_of']['related_batches']
    comparison = compare_evidence(original, removed, finding)[0]
    assert comparison['state'] == 'removed'
    assert '+++ /dev/null' in comparison['diff']
