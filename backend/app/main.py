"""Browser server entry point."""
import os

from .application import create_app
from .chatgpt_auth import ChatGPTConnection
from .config import Settings


settings = Settings.from_env()
port = os.getenv('JIANWEI_WEB_PORT')
chatgpt = ChatGPTConnection(settings.data_dir / 'chatgpt-connection.bin',
                            f'http://127.0.0.1:{int(port)}/auth/callback') if port and settings.mode == 'live' else None
app = create_app(settings, chatgpt=chatgpt)
