"""Offline browser-test server with a disposable DB, separate from user data."""
import argparse
import sys
import tempfile
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings
from app.application import DEFAULT_FRONTEND, create_app


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8001)
    parser.add_argument('--frontend-dir', type=Path, default=DEFAULT_FRONTEND)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='yuema-browser-tests-') as directory:
        app = create_app(Settings(mode='offline', data_dir=Path(directory)), frontend_dir=args.frontend_dir)
        uvicorn.run(app, host='127.0.0.1', port=args.port)
