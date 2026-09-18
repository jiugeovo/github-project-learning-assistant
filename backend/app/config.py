"""Project-local configuration. Offline and live data never share a database."""
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: ROOT / 'data' / 'live')
    mode: str = 'live'
    github_token: str = ''
    github_proxy: str = ''
    openai_api_key: str = ''
    openai_base_url: str = ''
    openai_model: str = ''
    model_timeout: float = 45.0

    @property
    def model_configured(self) -> bool:
        return self.mode == 'offline' or bool(self.openai_api_key and self.openai_model and self.openai_base_url)

    @classmethod
    def from_env(cls):
        load_dotenv(ROOT / '.env', override=False)
        mode = os.getenv('APP_MODE', 'live')
        if mode not in {'live', 'offline'}:
            raise ValueError('APP_MODE must be live or offline')
        return cls(
            data_dir=ROOT / 'data' / mode,
            mode=mode,
            github_token=os.getenv('GITHUB_TOKEN', ''),
            github_proxy=os.getenv('GITHUB_PROXY', ''),
            openai_api_key=os.getenv('OPENAI_API_KEY', ''),
            openai_base_url=os.getenv('OPENAI_BASE_URL', ''),
            openai_model=os.getenv('OPENAI_MODEL', ''),
            model_timeout=float(os.getenv('MODEL_TIMEOUT', '45')),
        )
