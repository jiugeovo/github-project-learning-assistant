"""Project-local configuration. Offline and live data never share a database."""
import os
import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]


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
    model_timeout: float = 45.0
    model_config_path: Path | None = None
    model_config_error: str | None = None
    model_last_request: str = 'not_run'
    model_source_name: str = ''
    model_options: list[str] = field(default_factory=list)

    @property
    def model_configured(self) -> bool:
        return self.mode == 'offline' or bool(not self.model_config_error and self.openai_model and self.openai_base_url)

    @property
    def settings_path(self) -> Path:
        return self.model_config_path or self.data_dir / 'model-settings.json'

    @classmethod
    def from_env(cls):
        load_dotenv(ROOT / '.env', override=False)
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
            model_timeout=float(os.getenv('MODEL_TIMEOUT', '45')),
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
    if not 1 <= timeout <= 300:
        raise ValueError('超时时间必须在 1 到 300 秒之间。')
    return base_url, model, float(timeout)


def load_model_settings(settings: Settings) -> None:
    path = settings.settings_path
    if not path.is_file():
        return
    try:
        values = json.loads(path.read_text(encoding='utf-8'))
        base_url, model, timeout = validate_model_settings(
            values.get('base_url', ''), values.get('model', ''), values.get('timeout', 45)
        )
        api_key = values.get('api_key', '')
        source_name = values.get('source_name', '')
        models = validate_model_options(values.get('models', []))
        if not isinstance(api_key, str):
            raise ValueError
        if not isinstance(source_name, str) or len(source_name) > 80:
            raise ValueError
    except (OSError, ValueError, TypeError, AttributeError):
        settings.openai_base_url = settings.openai_model = settings.openai_api_key = ''
        settings.model_timeout = 45
        settings.model_source_name, settings.model_options = '', []
        settings.model_config_error = '本机模型配置无法读取。原文件将保留，请重新保存设置。'
        return
    settings.openai_base_url = base_url
    settings.openai_model = model
    settings.openai_api_key = api_key
    settings.model_timeout = timeout
    settings.model_config_error = None
    settings.model_source_name, settings.model_options = source_name.strip(), models


def validate_model_options(models: list[str]) -> list[str]:
    if not isinstance(models, list) or len(models) > 50:
        raise ValueError('最多配置 50 个模型。')
    if any(not isinstance(model, str) or len(model) > 200 for model in models):
        raise ValueError('模型 ID 必须是至多 200 字符的文本。')
    return list(dict.fromkeys(model.strip() for model in models if model.strip()))


def save_model_settings(settings: Settings) -> None:
    path = settings.settings_path
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps({
        'base_url': settings.openai_base_url,
        'model': settings.openai_model,
        'api_key': settings.openai_api_key,
        'timeout': settings.model_timeout,
        'source_name': settings.model_source_name,
        'models': settings.model_options,
    }, ensure_ascii=False, indent=2)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent,
                                         prefix=path.name + '.', suffix='.tmp', delete=False) as temp:
            temporary_path = Path(temp.name)
            temp.write(content)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temporary_path, path)
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()
