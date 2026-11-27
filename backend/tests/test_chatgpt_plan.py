import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.application import create_app
from app.chatgpt_auth import AUTHORIZE, ISSUER, JWKS_URL, RESOURCE, REVOKE_URL, SCOPES, TOKEN_URL, ChatGPTConnection
from app.chatgpt_responses import ChatGPTModelClient
from app.config import Settings
from app.domain import AppError
from evaluation.review.run import materialize
from test_api import wait_task
from test_finding_recheck import wait_review

ROOT = '/api/settings/chatgpt'
REDIRECT = 'http://127.0.0.1:8128/auth/callback'
MODEL = 'gpt-6.1-sol'
CLIENT_ID = 'oaiapp_fixture'
CASE = json.loads((Path(__file__).resolve().parents[2] / 'evaluation/review/pagination-end-exclusive.json')
                  .read_text(encoding='utf-8'))


@pytest.fixture
def pagination_repo(tmp_path):
    return materialize(CASE, tmp_path / CASE['id'])


def page_items(repository):
    return json.loads(subprocess.check_output(
        [sys.executable, '-B', '-X', 'utf8', '-c',
         "import json; from page import list_page; print(json.dumps(list_page(['A', 'B', 'C'], 1, 3)))"],
        cwd=repository, encoding='utf-8',
    ))


class OpenAIStub:
    def __init__(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.authorization = {}
        self.scope = SCOPES
        self.requests = []
        self.inference = []
        self.identity_overrides = {}
        self.last_id_token = ''
        self.access_token = 'fixture-access'

    def __call__(self, request):
        url = str(request.url)
        self.requests.append(url)
        if url == TOKEN_URL:
            grant = parse_qs(request.content.decode())
            assert grant['resource'] == [RESOURCE]
            assert grant['client_id'] == [CLIENT_ID]
            if grant['grant_type'] == ['refresh_token']:
                assert grant['refresh_token'] == ['fixture-refresh']
                self.access_token = 'fixture-renewed'
                return httpx.Response(200, json={'access_token': self.access_token, 'refresh_token': 'fixture-rotated',
                                                  'token_type': 'Bearer', 'expires_in': 3600})
            assert grant['redirect_uri'] == [REDIRECT] and grant['grant_type'] == ['authorization_code']
            challenge = base64.urlsafe_b64encode(hashlib.sha256(grant['code_verifier'][0].encode()).digest()).rstrip(b'=').decode()
            assert self.authorization['code_challenge'] == [challenge]
            identity = {
                'iss': ISSUER, 'sub': 'fixture-account', 'aud': CLIENT_ID, 'exp': int(time.time()) + 600,
                'nonce': self.authorization['nonce'][0],
                'email': 'fixture@example.invalid',
                **self.identity_overrides,
            }
            id_token = jwt.encode({name: value for name, value in identity.items() if value is not None},
                                  self.key, algorithm='RS256', headers={'kid': 'fixture-key'})
            self.last_id_token = id_token
            if 'chatgpt.tokens.use.direct' not in self.scope.split():
                return httpx.Response(200, json={'id_token': id_token, 'scope': self.scope})
            self.access_token = 'fixture-access'
            return httpx.Response(200, json={'id_token': id_token, 'access_token': self.access_token, 'refresh_token': 'fixture-refresh',
                'token_type': 'Bearer', 'scope': self.scope, 'expires_in': 3600})
        if url == JWKS_URL:
            key = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
            return httpx.Response(200, json={'keys': [{**key, 'kid': 'fixture-key', 'alg': 'RS256', 'use': 'sig'}]})
        if url == REVOKE_URL:
            grant = parse_qs(request.content.decode())
            assert grant == {'token': ['fixture-rotated'], 'token_type_hint': ['refresh_token'], 'client_id': [CLIENT_ID]}
            return httpx.Response(200)
        assert request.headers['Authorization'] == 'Bearer ' + self.access_token
        if url == RESOURCE + '/models':
            return httpx.Response(200, json={'models': [
                {'visibility': 'list', 'slug': MODEL, 'display_name': 'GPT-6.1 Sol'},
                {'visibility': 'hidden', 'slug': 'hidden-model', 'display_name': 'Hidden'},
            ]})
        assert url == RESOURCE + '/responses', url
        body = json.loads(request.content)
        assert set(body) == {'model', 'instructions', 'input', 'store', 'stream'}
        assert body['store'] is False and body['stream'] is True and body['model'] == MODEL
        assert body['input'][0]['role'] == 'user'
        payload = json.loads(body['input'][0]['content'])
        self.inference.append(payload)
        if 'question' in payload:
            assert '程序员的开发助手' in body['instructions']
            if 'repo' not in payload:
                assert 'chunks' not in payload and not payload['can_search']
                result = {'content': '先确认报错发生在哪一行。'}
            elif 'chunks' not in payload:
                result = {'query': payload['question']}
            else:
                chunk = next(item for item in payload['chunks'] if item['path'] == 'page.py' and 'records[start:end]' in item['text'])
                result = {'content': f"`list_page` 使用 `end` 作为切片右边界 [{chunk['id']}]。",
                          'citation_ids': [chunk['id']], 'insufficient': False}
        else:
            modified = next(piece for unit in payload['changes'] for piece in unit['evidence']
                            if piece['side'] == 'new' and piece['changed_lines'])
            caller = next(piece for piece in payload['context'] if piece['path'] == 'page.py')
            result = {'summary': '满页的最后一条记录会被切片漏掉。', 'findings': [{
                'title': '分页少返回一条记录', 'severity': 'high',
                'location_id': modified['id'], 'line': modified['changed_lines'][0], 'evidence_ids': [modified['id'], caller['id']],
                'trigger': "list_page(['A', 'B', 'C'], 1, 3)", 'impact': '只返回 A 和 B。',
                'explanation': 'Python 切片排除 end，下游切片会漏掉已减一算出的末尾索引。',
                'suggestion': '用 start + page_size 作为右边界。',
            }]}
        events = [{'type': 'response.output_text.delta', 'delta': json.dumps(result, ensure_ascii=False)},
                  {'type': 'response.completed', 'response': {'id': 'resp_fixture', 'status': 'completed', 'output': [],
                      'usage': {'input_tokens': 140, 'output_tokens': 42, 'total_tokens': 182, 'input_tokens_details': {'cached_tokens': 8}}}}]
        return httpx.Response(200, headers={'content-type': 'text/event-stream'},
                             text=''.join('data: ' + json.dumps(event) + '\n\n' for event in events))


def begin(client, stub, **body):
    reply = client.post(ROOT + '/sign-in', json=body)
    assert reply.status_code == 200, reply.text
    url = urlsplit(reply.json()['authorization_url'])
    assert url.geturl().split('?')[0] == AUTHORIZE
    stub.authorization = parse_qs(url.query)
    assert stub.authorization['redirect_uri'] == [REDIRECT]
    assert stub.authorization['scope'] == [SCOPES]
    return stub.authorization['state'][0]


def callback(client, state, **query):
    return client.get('/auth/callback', params={'state': state, 'code': 'fixture-code', **query},
                      headers={'Origin': ISSUER})


@pytest.mark.asyncio
@pytest.mark.parametrize('first_failure', ['transport', 'unauthorized'])
async def test_catalog_recovers_only_from_a_transport_failure(tmp_path, monkeypatch, first_failure):
    requests = []

    def catalog(request):
        assert request.method == 'GET' and str(request.url) == RESOURCE + '/models'
        requests.append(request.url.path)
        if first_failure == 'unauthorized':
            return httpx.Response(401)
        if len(requests) == 1:
            raise httpx.ConnectError('catalog connection lost', request=request)
        return httpx.Response(200, json={'models': [
            {'visibility': 'list', 'slug': MODEL, 'display_name': 'GPT-6.1 Sol'}]})

    connection = ChatGPTConnection(tmp_path / 'test.bin', REDIRECT, transport=httpx.MockTransport(catalog))
    async def token(profile):
        return 'fixture-access'
    monkeypatch.setattr(connection, 'access_token', token)
    if first_failure == 'unauthorized':
        with pytest.raises(AppError):
            await connection.models('test-profile')
        assert len(requests) == 1
    else:
        assert await connection.models('test-profile') == [{'id': MODEL, 'name': 'GPT-6.1 Sol'}]
        assert len(requests) == 2


@pytest.mark.asyncio
async def test_chatgpt_stream_error_after_successful_http_response(tmp_path, monkeypatch):
    requests = []

    def provider(request):
        requests.append(str(request.url))
        return httpx.Response(
            200, headers={'Content-Type': 'text/event-stream'},
            text='data: {"type":"error","error":{"code":"server_error","message":"private provider detail"}}\n\n',
        )

    connection = ChatGPTConnection(tmp_path / 'test.bin', REDIRECT, transport=httpx.MockTransport(provider))

    async def token(profile):
        return 'fixture-access'

    monkeypatch.setattr(connection, 'access_token', token)
    monkeypatch.setattr(connection, 'check_model', lambda *args: None)
    client = ChatGPTModelClient(connection, 'test-profile', MODEL, Settings(), task='问答')
    with pytest.raises(AppError) as exc:
        await client.invoke_json('Return JSON', {'question': 'hello'}, {}, calls=[], purpose='answer')
    assert exc.value.code == 'chatgpt_stream_failed'
    assert 'private provider detail' not in exc.value.message
    assert requests == [RESOURCE + '/responses']


def test_chatgpt_plan_review_preserves_fixed_source_and_protected_credentials(tmp_path, pagination_repo):
    stub = OpenAIStub()
    credentials = tmp_path / 'editor' / 'chatgpt.bin'
    service = ChatGPTConnection(credentials, REDIRECT, transport=httpx.MockTransport(stub))
    settings = Settings(mode='live', data_dir=tmp_path / 'data')
    with TestClient(create_app(settings, chatgpt=service), base_url='http://127.0.0.1:8128') as client:
        state = begin(client, stub)
        assert stub.authorization['client_id'] == ['dynamic_agent_client']
        assert stub.authorization['agent_name_hint'] == ['鉴微']
        assert callback(client, 'wrong-state', client_id=CLIENT_ID).status_code == 400
        assert stub.requests == []
        assert callback(client, state, client_id=CLIENT_ID).status_code == 200
        status = client.get(ROOT).json()
        account = status['active_profile']
        assert status['profiles'] == [{'id': account, 'email': 'fixture@example.invalid', 'signed_in': True, 'plan_enabled': True}]
        assert stub.requests == [TOKEN_URL, JWKS_URL]
        if os.name == 'nt':
            assert b'fixture-refresh' not in credentials.read_bytes()
        else:
            assert credentials.stat().st_mode & 0o077 == 0

    # Restart the local service and force expiry to exercise refresh persistence.
    service = ChatGPTConnection(credentials, REDIRECT, transport=httpx.MockTransport(stub))
    saved = service.storage.read()
    saved['profiles'][account]['expires_at'] = 0
    service.storage.write(saved)
    with TestClient(create_app(settings, chatgpt=service), base_url='http://127.0.0.1:8128') as client:
        listed = client.get(ROOT + '/models', params={'profile_id': account})
        assert listed.json() == {'models': [{'id': MODEL, 'name': 'GPT-6.1 Sol'}]}, listed.text
        assert not stub.inference
        assert page_items(pagination_repo) == ['A', 'B']
        preview = client.post('/api/reviews/preview', json={'repo_path': str(pagination_repo)})
        assert preview.status_code == 200, preview.text
        body = {'snapshot_id': preview.json()['id'], 'purpose': CASE['purpose'], 'chatgpt': {'profile_id': account, 'model': MODEL}}
        assert client.post('/api/reviews', json={**body, 'chatgpt': {**body['chatgpt'], 'model': 'hidden-model'}}).status_code == 409
        review = wait_review(client, client.post('/api/reviews', json=body))
        assert review['model'] == 'ChatGPT 套餐 · ' + MODEL
        assert len(stub.inference) == 1
        finding, = review['result']['findings']
        assert finding['location']['path'] == 'pagination.py'
        location = next(item for item in finding['evidence'] if item['path'] == 'page.py')
        source = client.get('/api/reviews/' + review['id'] + '/source', params={'path': location['path'], 'side': location['side']})
        assert source.json()['content'] == CASE['base_files']['page.py']
        (pagination_repo / 'pagination.py').write_text(CASE['fix']['pagination.py'], encoding='utf-8', newline='\n')
        assert page_items(pagination_repo) == ['A', 'B', 'C']
        original = client.get('/api/reviews/' + review['id'] + '/source', params={'path': 'pagination.py', 'side': 'new'})
        assert original.json()['content'] == CASE['changes']['pagination.py']
        call, = review['result']['calls']
        assert (call['input_tokens'], call['output_tokens'], call['cache_read_tokens']) == (140, 42, 8)

        ended = client.post(ROOT + '/sign-out', json={'profile_id': account}).json()
        assert not ended['profiles'][0]['signed_in']
        assert stub.requests[-1] == REVOKE_URL
        state = begin(client, stub, profile_id=account)
        assert stub.authorization['client_id'] == [CLIENT_ID]
        assert stub.authorization.get('agent_name_hint') is None
        assert callback(client, state).status_code == 200


def test_chatgpt_identity_alone_never_authorizes_plan_usage(tmp_path, caplog):
    stub = OpenAIStub()
    service = ChatGPTConnection(tmp_path / 'chatgpt.bin', REDIRECT, transport=httpx.MockTransport(stub))
    settings = Settings(mode='live', data_dir=tmp_path / 'data')
    failures = [
        ({'nonce': 'fixture-bad-nonce'}, '本次登录校验码不匹配（nonce）'),
        ({'nonce': None}, 'ID Token 缺少必填字段 nonce'),
        ({'aud': 'fixture-other-client'}, 'ID Token 的接收方不匹配（aud）'),
    ]
    with TestClient(create_app(settings, chatgpt=service), base_url='http://127.0.0.1:8128') as client:
        for overrides, reason in failures:
            caplog.clear()
            stub.identity_overrides = overrides
            state = begin(client, stub)
            reply = callback(client, state, client_id=CLIENT_ID)
            assert reply.status_code == 502 and '无法验证 ChatGPT 返回的账号身份' in reply.text
            assert client.get(ROOT).json()['profiles'] == []
            messages = [record.getMessage() for record in caplog.records if record.name == 'learning_assistant']
            assert messages == [f'ChatGPT 登录校验失败 [{reason}]']
            for value in (state, stub.authorization['nonce'][0], stub.last_id_token, CLIENT_ID,
                          'fixture-access', 'fixture-refresh', 'fixture-code', 'fixture-account',
                          'fixture@example.invalid', 'fixture-bad-nonce', 'fixture-other-client'):
                assert value not in caplog.text
        stub.identity_overrides = {}
        stub.scope = 'openid profile email'
        assert callback(client, begin(client, stub), client_id=CLIENT_ID).status_code == 200
        status = client.get(ROOT).json()
        assert status['profiles'][0]['signed_in'] and not status['profiles'][0]['plan_enabled']
        assert client.get(ROOT + '/models', params={'profile_id': status['active_profile']}).status_code == 401
        assert stub.requests == [TOKEN_URL, JWKS_URL] * (len(failures) + 1)


def test_chatgpt_plan_answers_and_regenerates_with_saved_source(tmp_path, pagination_repo):
    stub = OpenAIStub()
    service = ChatGPTConnection(tmp_path / 'chatgpt.bin', REDIRECT, transport=httpx.MockTransport(stub))
    settings = Settings(mode='live', data_dir=tmp_path / 'data')
    with TestClient(create_app(settings, chatgpt=service), base_url='http://127.0.0.1:8128') as client:
        health = client.get('/api/health').json()
        assert health['chatgpt_question_available'] and not health['model_configured']
        assert callback(client, begin(client, stub), client_id=CLIENT_ID).status_code == 200
        account = client.get(ROOT).json()['active_profile']
        assert client.get(ROOT + '/models', params={'profile_id': account}).json()['models'] == [
            {'id': MODEL, 'name': 'GPT-6.1 Sol'}]
        created = wait_task(client, client.post('/api/sessions/local', json={'repo_path': str(pagination_repo)}).json())
        assert created['status'] == 'succeeded', created
        path = '/api/sessions/' + created['result']['session_id']
        selection = {'profile_id': account, 'model': MODEL}
        question = 'page.py 的 list_page 怎样使用切片边界 end？'
        request = {'question': question, 'chatgpt': selection}
        hidden = client.post(path + '/messages', json={**request, 'chatgpt': {**selection, 'model': 'hidden-model'}})
        assert hidden.status_code == 409
        asked = wait_task(client, client.post(path + '/messages', json=request).json())
        assert asked['status'] == 'succeeded', asked
        response = client.get(path).json()['messages'][-1]
        assert response['citations'][0]['path'] == 'page.py'
        assert response['generation']['calls'][0]['output_tokens'] == 42
        assert stub.inference[0]['question'] == question

        redone = wait_task(client, client.post(path + '/messages/' + response['id'] + '/regenerate',
                          json={'expected_version': response['version'], 'chatgpt': selection}).json())
        assert redone['status'] == 'succeeded', redone
        assert client.get(path).json()['messages'][-1]['version'] == 2

        secret = 'sk-fixture-unpublishable-01234567890123456'
        blocked = wait_task(client, client.post(path + '/messages',
                            json={**request, 'question': f'请解释 {secret}。'}).json())
        assert blocked['error']['code'] == 'question_sensitive_input'
        assert secret not in blocked['error']['message']
        assert len(stub.inference) == 2
        ordinary = wait_task(client, client.post('/api/sessions/chat', json={
            'question': '帮我分析一条报错', 'chatgpt': selection}).json())
        assert ordinary['status'] == 'succeeded', ordinary
        saved = client.get('/api/sessions/' + ordinary['session_id']).json()
        assert saved['repo'] is None and saved['messages'][-1]['content'] == '先确认报错发生在哪一行。'
        assert saved['messages'][-1]['generation']['calls'][0]['purpose'] == 'answer'
