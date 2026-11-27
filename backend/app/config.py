"""Project-local configuration. Offline and live data never share a database."""
from contextlib import contextmanager, nullcontext
import json
import logging
import os
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
from .local_lock import lock_file
from .local_secrets import read_protected_bytes, write_atomic, write_protected_bytes

ROOT = Path(__file__).resolve().parents[2]
logger = logging.getLogger('learning_assistant')


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: ROOT / 'data' / 'live')
    mode: str = 'live'
    retrieval_backend: str = 'legacy'
    answer_strategy: str = 'retrieval'
    github_token: str = ''
    github_proxy: str = ''
    openai_api_key: str = ''
    openai_base_url: str = ''
    openai_model: str = ''
    model_timeout: float = 600.0
    model_config_path: Path | None = None
    model_config_error: str | None = None
    model_last_request: str = 'not_run'
    model_source_name: str = ''
    model_options: list[str] = field(default_factory=list)
    model_max_output_tokens: int | None = None
    model_thinking_mode: str = 'default'

    @property
    def model_configured(self) -> bool:
        return self.mode == 'offline' or bool(not self.model_config_error and self.openai_model and self.openai_base_url)

    @property
    def settings_path(self) -> Path:
        return self.model_config_path or self.data_dir / 'model-settings.json'

    @classmethod
    def from_env(cls):
        load_dotenv(ROOT / '.env', override=False)
        output_limit = os.getenv('MODEL_MAX_OUTPUT_TOKENS', '').strip()
        mode = os.getenv('APP_MODE', 'live')
        if mode not in {'live', 'offline'}:
            raise ValueError('APP_MODE must be live or offline')
        retrieval_backend = os.getenv('RETRIEVAL_BACKEND', 'legacy')
        if retrieval_backend not in {'legacy', 'sqlite_fts5'}:
            raise ValueError('RETRIEVAL_BACKEND must be legacy or sqlite_fts5')
        answer_strategy = os.getenv('ANSWER_STRATEGY', 'retrieval')
        if answer_strategy not in {'retrieval', 'readonly_agent'}:
            raise ValueError('ANSWER_STRATEGY must be retrieval or readonly_agent')
        return cls(
            answer_strategy=answer_strategy,
            retrieval_backend=retrieval_backend,
            data_dir=ROOT / 'data' / mode,
            mode=mode,
            github_token=os.getenv('GITHUB_TOKEN', ''),
            github_proxy=os.getenv('GITHUB_PROXY', ''),
            openai_api_key=os.getenv('OPENAI_API_KEY', ''),
            openai_base_url=os.getenv('OPENAI_BASE_URL', ''),
            openai_model=os.getenv('OPENAI_MODEL', ''),
            model_timeout=float(os.getenv('MODEL_TIMEOUT', '600')),
            model_max_output_tokens=validate_output_tokens(int(output_limit)) if output_limit else None,
            model_config_path=ROOT / 'data' / 'model-settings.json',
        )


def validate_model_settings(base_url: str, model: str, timeout: float) -> tuple[str, str, float]:
    base_url, model = base_url.strip().rstrip('/'), model.strip()
    if base_url:
        try:
            parsed = urlsplit(base_url)
            valid = (parsed.scheme in {'http', 'https'} and bool(parsed.hostname)
                     and not parsed.username and not parsed.password
                     and not parsed.query and not parsed.fragment)
            parsed.port  # Validate malformed ports without restricting localhost endpoints.
        except ValueError:
            valid = False
        if not valid:
            raise ValueError('Base URL 必须是有效的 HTTP 或 HTTPS 地址，不能包含账号、密码、查询参数或片段。')
    if not model:
        model = ''
    if not 1 <= timeout <= 600:
        raise ValueError('超时时间必须在 1 到 600 秒之间。')
    return base_url, model, float(timeout)


@contextmanager
def _locked_settings(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix('.lock').open('a+b') as stream:
        lock_file(stream)
        yield


def _credential_path(path: Path, reference: str) -> Path:
    if not isinstance(reference, str) or not re.fullmatch(r'[a-f0-9]{32}', reference):
        raise ValueError('无效的模型密钥引用。')
    return path.parent / 'model-credentials' / f'{reference}.bin'


def _load_api_key(path: Path, values: dict, base_url: str) -> str:
    reference = values.get('api_key_ref')
    if reference is None:
        api_key = values.get('api_key', '')
    else:
        credential = json.loads(read_protected_bytes(_credential_path(path, reference)))
        if credential.get('base_url') != base_url:
            raise ValueError('模型密钥与服务地址不匹配。')
        api_key = credential.get('api_key')
    if not isinstance(api_key, str):
        raise ValueError('无效的模型密钥。')
    return api_key


def load_model_settings(settings: Settings, *, migrate_legacy: bool = False) -> None:
    path = settings.settings_path
    if not path.is_file():
        return
    try:
        with _locked_settings(path) if migrate_legacy else nullcontext():
            values = json.loads(path.read_text(encoding='utf-8'))
            base_url, model, timeout = validate_model_settings(
                values.get('base_url', ''), values.get('model', ''), values.get('timeout', 600)
            )
            api_key = _load_api_key(path, values, base_url)
            source_name = values.get('source_name', '')
            models = validate_model_options(values.get('models', []))
            max_output_tokens = validate_output_tokens(values.get('max_output_tokens'))
            thinking_mode = values.get('thinking_mode', 'default')
            if thinking_mode not in {'default', 'off'}:
                raise ValueError('思考模式必须是 default 或 off。')
            if not isinstance(source_name, str) or len(source_name) > 80:
                raise ValueError

            settings.openai_base_url = base_url
            settings.openai_model = model
            settings.openai_api_key = api_key
            settings.model_timeout = timeout
            settings.model_max_output_tokens = max_output_tokens
            settings.model_thinking_mode = thinking_mode
            settings.model_source_name, settings.model_options = source_name.strip(), models
            if migrate_legacy and 'api_key' in values:
                _save_locked(settings, values.get('api_key_ref'))
            settings.model_config_error = None
    except (OSError, ValueError, TypeError, AttributeError):
        settings.openai_base_url = settings.openai_model = settings.openai_api_key = ''
        settings.model_timeout = 600
        settings.model_max_output_tokens = None
        settings.model_thinking_mode = 'default'
        settings.model_source_name, settings.model_options = '', []
        settings.model_config_error = '本机模型配置无法读取。原文件将保留，请重新保存设置。'
        return


def validate_model_options(models: list[str]) -> list[str]:
    if not isinstance(models, list) or len(models) > 50:
        raise ValueError('最多配置 50 个模型。')
    if any(not isinstance(model, str) or len(model) > 200 for model in models):
        raise ValueError('模型 ID 必须是至多 200 字符的文本。')
    return list(dict.fromkeys(model.strip() for model in models if model.strip()))


def validate_output_tokens(value: int | None) -> int | None:
    if value is None:
        return None
    if type(value) is not int or not 256 <= value <= 32768:
        raise ValueError('最大输出 Token 必须是 256 到 32768 之间的整数。')
    return value


def save_model_settings(settings: Settings) -> None:
    path = settings.settings_path
    with _locked_settings(path):
        try:
            previous = json.loads(path.read_text(encoding='utf-8')).get('api_key_ref')
        except (FileNotFoundError, ValueError, AttributeError):
            previous = None
        _save_locked(settings, previous)


def _save_locked(settings: Settings, previous: str | None) -> None:
    path = settings.settings_path
    reference = uuid.uuid4().hex if settings.openai_api_key else None
    content = json.dumps({
        'base_url': settings.openai_base_url,
        'model': settings.openai_model,
        'api_key_ref': reference,
        'timeout': settings.model_timeout,
        'source_name': settings.model_source_name,
        'models': settings.model_options,
        'max_output_tokens': settings.model_max_output_tokens,
        'thinking_mode': settings.model_thinking_mode,
    }, ensure_ascii=False, indent=2)
    credential = _credential_path(path, reference) if reference else None
    try:
        if credential is not None:
            write_protected_bytes(credential, json.dumps({
                'api_key': settings.openai_api_key, 'base_url': settings.openai_base_url,
            }).encode())
        write_atomic(path, content.encode())
    except OSError:
        if credential is not None:
            _discard_credential(credential)
        raise
    if isinstance(previous, str) and re.fullmatch(r'[a-f0-9]{32}', previous):
        _discard_credential(_credential_path(path, previous))


def _discard_credential(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.warning('无法清理已替换的本机模型凭证文件。')
