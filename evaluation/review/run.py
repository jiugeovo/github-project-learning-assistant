"""Fixed code-review cases. Each recorded attempt is made at most once."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'backend'))
from app.config import Settings, load_model_settings
from app.domain import AppError
from app.local_repository import capture_repository
from app.model import AnswerEngine
from app.review import ReviewEngine, prepare_batches

CASE_FILE = Path(__file__).with_name('cases.json')


def load_cases(split='all'):
    raw = CASE_FILE.read_bytes()
    frozen = json.loads(CASE_FILE.with_name('freeze.json').read_text(encoding='utf-8'))
    if hashlib.sha256(raw).hexdigest() != frozen['cases_sha256']:
        raise ValueError('Cases changed after freeze; version the cases before running.')
    return [case for case in json.loads(raw)['cases'] if split == 'all' or case['split'] == split]


def materialize(case, target):
    target.mkdir(parents=True, exist_ok=False)
    def git(*args):
        subprocess.run(['git', '-C', str(target), *args], check=True, capture_output=True)
    git('init', '-b', 'main')
    git('config', 'user.name', 'Review fixed case')
    git('config', 'user.email', 'review@example.invalid')
    git('config', 'core.autocrlf', 'false')
    for name, content in case['base_files'].items():
        file = target / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding='utf-8', newline='\n')
    git('add', '.')
    git('commit', '-m', 'Fixed case baseline')
    for name, content in case['changes'].items():
        file = target / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding='utf-8', newline='\n')
    return target


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


async def run(args):
    cases = load_cases(args.split)
    directory = Path(args.output).resolve()
    settings = Settings.from_env()
    load_model_settings(settings)
    if args.live and (settings.mode != 'live' or not settings.model_configured):
        raise ValueError('Configure a live model before real comparison.')
    engine = ReviewEngine(AnswerEngine(settings))
    review_source_hash = hashlib.sha256((ROOT / 'backend/app/review.py').read_bytes()).hexdigest()
    attempted = 0
    for case in cases:
        original_path = directory / 'responses' / args.strategy / (case['id'] + '.json')
        if args.retry_failed:
            if not original_path.exists() or json.loads(original_path.read_text(encoding='utf-8'))['status'] != 'failed':
                continue
        record_path = directory / ('responses-round2' if args.retry_failed else 'responses') / args.strategy / (case['id'] + '.json')
        if record_path.exists():
            print(case['id'], args.strategy, 'already recorded', flush=True)
            continue
        repository = directory / 'repositories' / case['id']
        if not repository.exists():
            materialize(case, repository)
        options = {'context_mode': 'crossfile'} if args.strategy == 'crossfile' else {}
        snapshot = capture_repository(str(repository), 'worktree', **options)
        if args.strategy == 'crossfile':
            from app.review_context import attach_context
            attach_context(snapshot)
        if len(prepare_batches(snapshot)) != 1:
            raise ValueError('A fixed case must fit one batch.')
        input_path = directory / 'inputs' / args.strategy / (case['id'] + '.json')
        save(input_path, snapshot)
        if not args.live:
            print(case['id'], args.strategy, 'prepared', flush=True)
            continue
        if attempted >= args.max_requests:
            break
        record = {'case_id': case['id'], 'split': case['split'], 'strategy': args.strategy,
                  'model': settings.openai_model, 'base_url': settings.openai_base_url,
                  'cases_sha256': hashlib.sha256(CASE_FILE.read_bytes()).hexdigest(),
                  'review_source_sha256': review_source_hash,
                  'attempt': 2 if args.retry_failed else 1,
                  'request_attempted': True, 'status': 'attempted'}
        save(record_path, record)  # Persist before requesting; reruns never retry an attempt.
        attempted += 1
        started = time.perf_counter()
        try:
            record['result'] = await engine.review(snapshot, 0, case['purpose'])
            record['status'] = 'succeeded'
        except AppError as error:
            record['status'], record['error'] = 'failed', error.detail()
            cause = error.__context__
            if cause is not None:
                message = str(cause).replace(settings.openai_api_key, '[REDACTED]') if settings.openai_api_key else str(cause)
                record['diagnostic'] = {'exception_type': type(cause).__name__, 'message': message[:2000]}
        record['total_ms'] = round((time.perf_counter() - started) * 1000)
        save(record_path, record)
        print(case['id'], args.strategy, record['status'], record['total_ms'], flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default=str(ROOT / 'data/acceptance/review-20261112'))
    parser.add_argument('--strategy', choices=['direct', 'crossfile'], default='direct')
    parser.add_argument('--split', choices=['development', 'acceptance', 'all'], default='development')
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--retry-failed', action='store_true', help='Explicitly run one separately recorded attempt for initially failed cases.')
    parser.add_argument('--max-requests', type=int, default=10)
    args = parser.parse_args()
    if not 1 <= args.max_requests <= 10:
        parser.error('Each strategy has at most 10 fixed cases.')
    asyncio.run(run(args))
