"""Explicit real-service smoke check, without printing secrets or source code."""
import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings
from app.github import GitHubClient
from app.model import AnswerEngine
from app.domain import AppError


async def run(with_model):
    settings = Settings.from_env()
    if settings.mode != 'live':
        raise SystemExit('Use APP_MODE=live for the live verification.')
    github = GitHubClient(settings)
    report = []
    for url in ['https://github.com/dbader/schedule', 'https://github.com/pypa/sampleproject']:
        repo = await github.preview(url)
        preferred = (['README.rst', 'pyproject.toml', 'schedule/__init__.py', 'test_schedule.py', 'docs/examples.rst']
                     if repo['full_name'] == 'dbader/schedule' else ['README.md', 'pyproject.toml', 'src/sample/__init__.py', 'src/sample/simple.py'])
        files = await github.read_files(repo, [p for p in preferred if any(f['path'] == p for f in repo['tree'])])
        item = {'repository': repo['full_name'], 'commit': repo['commit'], 'tree_entries': len(repo['tree']),
                'read_files': [f['path'] for f in files], 'total_bytes': sum(f['size'] for f in files)}
        if with_model:
            engine = AnswerEngine(settings)
            guide = await engine.reading_guide(repo, files)
            answer = await engine.answer(repo, files, '我应该从哪个代码入口开始读？', [])
            followup = await engine.answer(repo, files, '这个入口调用了什么？',
                                          [{'role': 'user', 'content': '我应该从哪个代码入口开始读？'},
                                           {'role': 'assistant', 'content': answer['content']}])
            item.update(guide=guide, answer=answer, followup=followup)
        report.append(item)
        print(json.dumps(item, ensure_ascii=False), flush=True)
    print(json.dumps({'mode': 'live', 'model_tested': with_model, 'results': report}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--with-model', action='store_true', help='Run paid model calls after configuring .env')
    try:
        asyncio.run(run(parser.parse_args().with_model))
    except AppError as exc:
        print(json.dumps({'error': exc.detail()}, ensure_ascii=False), flush=True)
        raise SystemExit(1)
