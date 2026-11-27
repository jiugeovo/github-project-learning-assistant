"""Store ChatGPT credentials in the local runtime."""
from contextlib import contextmanager
import json
from pathlib import Path

from .domain import AppError
from .local_lock import lock_file
from .local_secrets import read_protected_bytes, write_protected_bytes


class ChatGPTStorage:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def claim(self):
        # OAuth refresh credentials rotate, so one service owns the file.
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_suffix('.lock').open('a+b') as stream:
            try:
                lock_file(stream)
            except OSError:
                raise RuntimeError('已有鉴微服务使用这个本机数据目录，请连接它的端口。') from None
            yield

    def read(self):
        try:
            return json.loads(read_protected_bytes(self.path))
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            raise AppError('chatgpt_storage', '无法读取本机的 ChatGPT 授权记录。', 500) from None

    def write(self, value):
        try:
            write_protected_bytes(self.path, json.dumps(value, ensure_ascii=False).encode())
        except OSError:
            raise AppError('chatgpt_storage', '无法保存 ChatGPT 授权，请检查本机数据目录。', 500) from None
