"""Start the local service owned by a VS Code extension host."""
import argparse
import json
import os
from pathlib import Path
import socket
import sys
from threading import Thread

import uvicorn

from app.application import create_app
from app.chatgpt_auth import ChatGPTConnection
from app.config import Settings
from app.local_lock import lock_file


def serve(settings):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
        chatgpt = ChatGPTConnection(settings.data_dir.parent / 'chatgpt-connection.bin',
                                    f'http://127.0.0.1:{port}/auth/callback') if settings.mode == 'live' else None
        app = create_app(settings, frontend_dir=None, chatgpt=chatgpt)
        server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, access_log=False, log_level='warning'))

        def wait_for_editor():
            os.read(sys.stdin.fileno(), 1)
            server.should_exit = True

        Thread(target=wait_for_editor, daemon=True).start()
        print(json.dumps({'product': 'yuema', 'port': port}), flush=True)
        server.run(sockets=[listener])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--storage', type=Path, required=True)
    parser.add_argument('--mode', choices=['live', 'offline'], default='live')
    args = parser.parse_args()
    storage = args.storage.resolve()
    storage.mkdir(parents=True, exist_ok=True)
    settings = Settings(
        mode=args.mode,
        data_dir=storage / args.mode,
        model_config_path=storage / 'model-settings.json',
    )
    with (storage / 'editor.lock').open('a+b') as lock:
        try:
            lock_file(lock)
        except OSError:
            print(json.dumps({'product': 'yuema', 'error': '另一窗口正在使用鉴微本机服务，请回到该窗口或关闭它后重试。'}), flush=True)
            return
        serve(settings)


if __name__ == '__main__':
    main()
