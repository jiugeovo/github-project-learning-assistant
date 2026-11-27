"""Sign in with ChatGPT for a local installation."""
import asyncio
import base64
from dataclasses import dataclass
import hashlib
import hmac
import logging
import re
import secrets
import time
from urllib.parse import urlencode
import uuid

import httpx

from .chatgpt_storage import ChatGPTStorage
from .domain import AppError

ISSUER = 'https://auth.openai.com'
AUTHORIZE = ISSUER + '/api/accounts/authorize'
TOKEN_URL = ISSUER + '/api/accounts/oauth/token'
REVOKE_URL = ISSUER + '/api/accounts/oauth/revoke'
JWKS_URL = ISSUER + '/.well-known/jwks.json'
RESOURCE = 'https://api.openai.com/v1'
PLAN_SCOPES = {'resource.invoke', 'chatgpt.tokens.use.direct'}
SCOPES = 'openid profile email offline_access resource.invoke chatgpt.tokens.use.direct'
INITIAL_CLIENT = 'dynamic_agent_client'
IDENTITY_CLAIMS = ('exp', 'aud', 'iss', 'sub', 'nonce')
EXPIRED_CODES = {'invalid_grant', 'invalid_refresh_token', 'token_expired', 'refresh_token_expired',
                 'refresh_token_invalidated', 'refresh_token_reused'}
logger = logging.getLogger('learning_assistant')


@dataclass(frozen=True)
class SignInAttempt:
    state: str
    nonce: str
    verifier: str
    expires: float
    profile_id: str | None
    client_id: str


def _jwt():
    try:
        import jwt
        from jwt.algorithms import has_crypto
        if has_crypto:
            return jwt
    except ImportError:
        pass
    raise AppError('chatgpt_dependencies', '连接 ChatGPT 前，请安装新版 requirements.lock 中的 Python 依赖。', 503)


def _has_plan(profile):
    return bool(profile.get('access_token') and PLAN_SCOPES.issubset(profile.get('scopes', [])))


def _invalid_identity(reason):
    # Only log fixed reasons. Token values and exception messages can contain credentials.
    logger.warning('ChatGPT 登录校验失败 [%s]', reason)
    return AppError('chatgpt_invalid_identity', '无法验证 ChatGPT 返回的账号身份，请重新连接。', 502)


def inference_error(status, code=None, request_id=None):
    # Only forward machine-readable fields, never upstream text containing request data.
    suffix = f'（请求 {request_id}）' if request_id and re.fullmatch(r'[A-Za-z0-9_-]{1,100}', request_id) else ''
    if status == 401:
        return AppError('chatgpt_auth', 'ChatGPT 未接受这次授权，请重新连接该账号。' + suffix, 401)
    if status == 403:
        detail = '当前账号或工作区无法使用 ChatGPT 套餐。' if code == 'subscription_sharing_user_not_eligible' else 'ChatGPT 拒绝了这次请求，请核对套餐授权、模型和服务可用区域。'
        return AppError('chatgpt_permission', detail + suffix, 403)
    if status == 429:
        return AppError('chatgpt_usage_limit', 'ChatGPT 当前达到用量或请求频率限制，请在 ChatGPT 查看用量。' + suffix, 429)
    if status == 503:
        return AppError('chatgpt_unavailable', 'ChatGPT 套餐通道暂不可用，请稍后手动重试。' + suffix, 503)
    if code == 'subscription_sharing_unsupported_capability':
        return AppError('chatgpt_unsupported', '所选模型或审阅请求暂不受 ChatGPT 套餐通道支持。' + suffix, 400)
    return AppError('chatgpt_request_failed', f'ChatGPT 请求失败（HTTP {status}）。' + suffix, 502)


class ChatGPTConnection:
    def __init__(self, path, redirect_uri, *, transport=None):
        self.storage = ChatGPTStorage(path)
        self.redirect_uri = redirect_uri
        self.transport = transport
        self.lock = asyncio.Lock()
        self.attempt = None
        self.registration_retry = None
        self.state = None
        self.catalogs = {}
        self.catalog_revision = uuid.uuid4().hex
        self.notice = ''

    def http(self, timeout=15):
        return httpx.AsyncClient(timeout=timeout, transport=self.transport, follow_redirects=False)

    def _state(self):
        if self.state is None:
            self.state = self.storage.read() or {'host_id': f'urn:uuid:{uuid.uuid4()}', 'active': None, 'profiles': {}}
        return self.state

    def _save(self, state):
        self.storage.write(state)
        self.state = state

    def _profile(self, profile_id):
        profile = self._state()['profiles'].get(profile_id)
        if profile is None:
            raise AppError('chatgpt_profile_missing', '找不到这个 ChatGPT 账号，请重新选择。', 404)
        return profile

    def _save_profile(self, profile_id, profile, *, activate=False):
        state = self._state()
        self._save({**state, 'active': profile_id if activate else state['active'],
                    'profiles': {**state['profiles'], profile_id: profile}})

    def status(self):
        state = self._state()
        if self.attempt and time.monotonic() >= self.attempt.expires:
            self.attempt = None
            self.notice = '等待 ChatGPT 授权已超时，可以重新连接。'
        return {'available': True, 'connecting': self.attempt is not None, 'active_profile': state['active'],
                'catalog_revision': self.catalog_revision, 'notice': self.notice, 'profiles': [
                    {'id': key, 'email': profile['email'] or 'ChatGPT 账号', 'signed_in': bool(profile.get('signed_in')),
                     'plan_enabled': _has_plan(profile)}
                    for key, profile in state['profiles'].items()]}

    async def begin(self, profile_id=None, *, consent=False):
        _jwt()  # Fail locally before starting an authorization we could not verify.
        async with self.lock:
            state = self._state()
            profile = self._profile(profile_id) if profile_id else None
            if not self.storage.path.exists():
                self._save(state)
            client_id = profile['client_id'] if profile else self.registration_retry or INITIAL_CLIENT
            attempt = SignInAttempt(secrets.token_urlsafe(32), secrets.token_urlsafe(32),
                                    secrets.token_urlsafe(48), time.monotonic() + 300, profile_id, client_id)
            challenge = base64.urlsafe_b64encode(hashlib.sha256(attempt.verifier.encode()).digest()).rstrip(b'=').decode()
            params = {
                'client_id': client_id,
                'ext_agent_host_id': state['host_id'],
                'response_type': 'code', 'redirect_uri': self.redirect_uri,
                'scope': SCOPES, 'resource': RESOURCE, 'state': attempt.state, 'nonce': attempt.nonce,
                'code_challenge_method': 'S256', 'code_challenge': challenge,
            }
            if client_id == INITIAL_CLIENT:
                params['agent_name_hint'] = '鉴微'
            elif profile and profile['email']:
                params['login_hint'] = profile['email']
            if profile and consent:
                params['prompt'] = 'consent'
            self.attempt, self.notice = attempt, ''
            return AUTHORIZE + '?' + urlencode(params)

    async def cancel(self):
        async with self.lock:
            self.attempt, self.registration_retry, self.notice = None, None, ''
            return self.status()

    async def _exchange(self, client, grant, *, prior=None):
        response = await client.post(TOKEN_URL, data={**grant, 'resource': RESOURCE})
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        if response.is_error:
            code = body.get('error')
            if prior is not None and isinstance(code, str) and code in EXPIRED_CODES:
                raise AppError('chatgpt_reconnect', 'ChatGPT 授权已失效，请重新连接该账号。', 401)
            if prior is None and code == 'invalid_grant':
                raise AppError('chatgpt_code_expired', 'ChatGPT 登录凭证已过期，请重新连接。', 401)
            raise AppError('chatgpt_token_exchange', 'ChatGPT 未能签发授权，请重新连接后再试。', 502)
        scopes = body.get('scope', ' '.join(prior['scopes']) if prior else '')
        access, refresh = body.get('access_token'), body.get('refresh_token')
        expires = body.get('expires_in')
        granted = scopes.split() if isinstance(scopes, str) else []
        valid_bearer = isinstance(access, str) and access and str(body.get('token_type', '')).lower() == 'bearer'
        valid_expiry = type(expires) is int and expires > 0
        if PLAN_SCOPES.issubset(granted) and not (valid_bearer and valid_expiry):
            raise AppError('chatgpt_invalid_token', 'ChatGPT 返回的授权信息不完整。', 502)
        return {
            'access_token': access if valid_bearer and valid_expiry else None,
            'refresh_token': refresh if isinstance(refresh, str) and refresh else (prior or {}).get('refresh_token'),
            'scopes': granted, 'expires_at': time.time() + expires if valid_expiry else 0,
        }, body.get('id_token')

    async def _identity(self, client, id_token, client_id, nonce):
        jwt = _jwt()
        if id_token is None or id_token == '':
            raise _invalid_identity('ID Token 缺失')
        try:
            key_id = jwt.get_unverified_header(id_token).get('kid')
        except (jwt.PyJWTError, TypeError, ValueError):
            raise _invalid_identity('ID Token 格式无效') from None
        if not isinstance(key_id, str) or not key_id:
            raise _invalid_identity('ID Token 缺少有效的签名密钥标识（kid）')

        try:
            response = await client.get(JWKS_URL)
            response.raise_for_status()
        except httpx.HTTPError:
            logger.warning('ChatGPT 登录校验失败 [无法获取 OpenAI 签名公钥（JWKS）]')
            raise
        try:
            keys = response.json()['keys']
        except (KeyError, TypeError, ValueError):
            raise _invalid_identity('OpenAI 签名公钥列表格式无效（JWKS）') from None
        if not isinstance(keys, list):
            raise _invalid_identity('OpenAI 签名公钥列表格式无效（JWKS）')
        key = next((item for item in keys if isinstance(item, dict) and item.get('kid') == key_id), None)
        if key is None:
            raise _invalid_identity('OpenAI 公钥列表里没有匹配的签名公钥（kid）')
        try:
            public_key = jwt.PyJWK.from_dict(key, algorithm='RS256')
        except (jwt.PyJWTError, KeyError, TypeError, ValueError):
            raise _invalid_identity('匹配的 OpenAI 签名公钥格式无效') from None

        try:
            identity = jwt.decode(id_token, public_key, algorithms=['RS256'], audience=client_id, issuer=ISSUER,
                                  options={'require': list(IDENTITY_CLAIMS)})
        except jwt.MissingRequiredClaimError as exc:
            field = exc.claim if exc.claim in IDENTITY_CLAIMS else '未知字段'
            raise _invalid_identity(f'ID Token 缺少必填字段 {field}') from None
        except (jwt.PyJWTError, TypeError, ValueError) as exc:
            reasons = {
                jwt.InvalidSignatureError: 'ID Token 签名校验失败',
                jwt.InvalidAlgorithmError: 'ID Token 签名算法无效（alg）',
                jwt.InvalidAudienceError: 'ID Token 的接收方不匹配（aud）',
                jwt.InvalidIssuerError: 'ID Token 的签发方不匹配（iss）',
                jwt.ExpiredSignatureError: 'ID Token 已过期（exp）',
                jwt.ImmatureSignatureError: 'ID Token 尚未生效（iat 或 nbf）',
                jwt.InvalidIssuedAtError: 'ID Token 的签发时间格式无效（iat）',
                jwt.exceptions.InvalidSubjectError: 'ID Token 的账号标识格式无效（sub）',
                jwt.exceptions.InvalidJTIError: 'ID Token 的凭证标识格式无效（jti）',
            }
            raise _invalid_identity(reasons.get(type(exc), 'ID Token 内容或字段格式无效')) from None
        if identity['nonce'] != nonce:
            raise _invalid_identity('本次登录校验码不匹配（nonce）')
        if not identity['sub']:
            raise _invalid_identity('ID Token 的账号标识为空（sub）')
        if identity.get('azp', client_id) != client_id:
            raise _invalid_identity('ID Token 的授权方不匹配（azp）')
        return identity

    async def complete(self, *, state, code, client_id, error):
        async with self.lock:
            pending = self.attempt
            if not (pending and time.monotonic() < pending.expires and hmac.compare_digest(state.encode(), pending.state.encode())):
                raise AppError('chatgpt_invalid_state', '这次 ChatGPT 授权已过期或与当前窗口不匹配。', 400)
            self.attempt, self.registration_retry = None, None
            issued_id = client_id if pending.client_id == INITIAL_CLIENT else pending.client_id
            try:
                if error:
                    raise AppError('chatgpt_cancelled', 'ChatGPT 授权未完成。可以返回鉴微重新连接。')
                profile = self._profile(pending.profile_id) if pending.profile_id else None
                if (not code or not issued_id or issued_id == INITIAL_CLIENT or
                        (client_id and client_id != issued_id)):
                    raise AppError('chatgpt_registration', 'ChatGPT 注册信息不完整，请重新连接。', 400)
                async with self.http() as client:
                    tokens, id_token = await self._exchange(client, {
                        'grant_type': 'authorization_code', 'client_id': issued_id, 'code': code,
                        'code_verifier': pending.verifier, 'redirect_uri': self.redirect_uri,
                    })
                    identity = await self._identity(client, id_token, issued_id, pending.nonce)
                if profile and profile['subject'] != identity['sub']:
                    raise AppError('chatgpt_account_mismatch', '返回的 ChatGPT 账号与选中的连接不一致。', 409)
                profile_id = pending.profile_id or uuid.uuid4().hex
                email = identity.get('email')
                self._save_profile(profile_id, {'client_id': issued_id, 'subject': identity['sub'],
                    'signed_in': True, 'email': email if isinstance(email, str) else '', **tokens}, activate=True)
                self._invalidate_catalog(profile_id)
            except httpx.HTTPError:
                self.notice = '无法完成 ChatGPT 授权，请检查网络后重试。'
                raise AppError('chatgpt_connection', self.notice, 503) from None
            except AppError as exc:
                if exc.code == 'chatgpt_code_expired' and pending.profile_id is None:
                    self.registration_retry = issued_id
                self.notice = exc.message
                raise
            self.notice = '已连接 ChatGPT 套餐。' if PLAN_SCOPES.issubset(tokens['scopes']) else '已登录 ChatGPT，请授权使用套餐后再审阅。'
            return self.notice

    async def select(self, profile_id):
        async with self.lock:
            profile = self._profile(profile_id)
            self._save_profile(profile_id, profile, activate=True)
            self.notice = ''
            return self.status()

    def _forget_tokens(self, profile_id, profile):
        self._save_profile(profile_id, {key: profile[key] for key in ('client_id', 'subject', 'email')})
        self._invalidate_catalog(profile_id)

    def _invalidate_catalog(self, profile_id):
        self.catalogs.pop(profile_id, None)
        self.catalog_revision = uuid.uuid4().hex

    async def disconnect(self, profile_id):
        async with self.lock:
            profile = self._profile(profile_id)
            confirmed = True
            if refresh := profile.get('refresh_token'):
                try:
                    async with self.http(8) as client:
                        response = await client.post(REVOKE_URL, data={
                            'token': refresh, 'token_type_hint': 'refresh_token', 'client_id': profile['client_id'],
                        })
                    confirmed = response.status_code == 200
                except httpx.HTTPError:
                    confirmed = False
            if self.attempt and self.attempt.profile_id == profile_id:
                self.attempt = None
            self._forget_tokens(profile_id, profile)
            self.notice = '已退出 ChatGPT 账号。' if confirmed else '本机已退出。可在 ChatGPT 设置中确认取消授权。'
            return self.status()

    async def access_token(self, profile_id):
        async with self.lock:
            profile = self._profile(profile_id)
            if not _has_plan(profile):
                raise AppError('chatgpt_plan_required', '请先在模型设置连接 ChatGPT 并授权使用套餐。', 401)
            if profile['expires_at'] > time.time() + 60:
                return profile['access_token']
            if not profile.get('refresh_token'):
                self._forget_tokens(profile_id, profile)
                raise AppError('chatgpt_reconnect', 'ChatGPT 授权已到期，请重新连接。', 401)
            try:
                async with self.http() as client:
                    tokens, _ = await self._exchange(client, {
                        'grant_type': 'refresh_token', 'client_id': profile['client_id'],
                        'refresh_token': profile['refresh_token'],
                    }, prior=profile)
            except httpx.HTTPError:
                raise AppError('chatgpt_connection', '无法更新 ChatGPT 授权，请检查网络后重试。', 503) from None
            except AppError as exc:
                if exc.code == 'chatgpt_reconnect':
                    self._forget_tokens(profile_id, profile)
                raise
            updated = {**profile, **tokens}
            self._save_profile(profile_id, updated)
            if not _has_plan(updated):
                self._invalidate_catalog(profile_id)
                raise AppError('chatgpt_plan_required', 'ChatGPT 账号需要重新授权使用套餐。', 401)
            return updated['access_token']

    async def models(self, profile_id):
        token = await self.access_token(profile_id)
        try:
            for attempt in range(2):
                try:
                    async with self.http() as client:
                        response = await client.get(RESOURCE + '/models', headers={'Authorization': 'Bearer ' + token})
                    break
                except httpx.TransportError:
                    if attempt:
                        raise
            if not response.is_success:
                raise inference_error(response.status_code, request_id=response.headers.get('x-request-id'))
            models = [{'id': item['slug'], 'name': item['display_name']} for item in response.json()['models']
                      if item.get('visibility') == 'list' and item.get('slug') and item.get('display_name')]
        except httpx.HTTPError:
            raise AppError('chatgpt_connection', '无法读取 ChatGPT 可用模型，请检查网络后重试。', 503) from None
        except (TypeError, KeyError, ValueError, AttributeError):
            raise AppError('chatgpt_models_invalid', 'ChatGPT 返回的模型列表格式不正确。', 502) from None
        self.catalogs[profile_id] = {model['id'] for model in models}
        return models

    def check_model(self, profile_id, model):
        if self._state()['active'] != profile_id or not _has_plan(self._profile(profile_id)):
            raise AppError('chatgpt_plan_required', 'ChatGPT 连接已变更，请重新选择模型。', 409)
        if model not in self.catalogs.get(profile_id, set()):
            raise AppError('chatgpt_model_unavailable', '请刷新并选择该 ChatGPT 账号可用的模型。', 409)
