"""Opt-in, bounded live acceptance using a new isolated database.

Calls GitHub and the configured model, so run explicitly with --live.
No retries, no changes to normal learning history, no credentials in output.
"""
import argparse
from dataclasses import replace
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from app.config import ROOT, Settings
from app.main import create_app
from app.model import AnswerEngine


class AcceptanceEngine(AnswerEngine):
    def __init__(self, settings):
        super().__init__(settings)
        self.outputs = []

    async def invoke_json(self, instructions, payload, offline_response, **kwargs):
        result = await super().invoke_json(instructions, payload, offline_response, **kwargs)
        self.outputs.append({'purpose': kwargs['purpose'], 'result': result,
                             'sources': [{key: c.get(key, []) for key in ('id', 'path', 'start_line', 'end_line', 'symbols', 'enclosing_symbols')}
                                         for c in payload.get('chunks', [])]})
        return result


class NoNetwork:
    def __getattr__(self, name):
        raise AssertionError('Restore and export must not request network services')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', help='Allow the bounded, paid model calls')
    args = parser.parse_args()
    if not args.live:
        parser.error('Pass --live to permit real model usage.')
    original = Settings.from_env()
    if not original.model_configured or original.mode != 'live':
        raise SystemExit('Configure live mode, model base URL/name/key in .env first.')
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:6]
    directory = ROOT / 'data' / 'acceptance' / run_id
    settings = replace(original, data_dir=directory)
    engine = AcceptanceEngine(settings)
    report = {'started_at': datetime.now(timezone.utc).isoformat(), 'steps': [], 'status': 'running'}

    def wait_task(client, response, label):
        if response.status_code != 202:
            raise RuntimeError(f'{label}: HTTP {response.status_code}')
        task = response.json()
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            task = client.get('/api/tasks/' + task['id']).json()
            if task['status'] == 'succeeded':
                report['steps'].append({'step': label, 'status': 'passed', 'task_id': task['id']})
                print(f'{label}: passed', flush=True)
                return task
            if task['status'] in {'failed', 'interrupted'}:
                error = task.get('error') or {}
                report['steps'].append({'step': label, 'status': 'failed', 'error': error})
                raise RuntimeError(f"{label}: {error.get('code', task['status'])}")
            time.sleep(.25)
        raise RuntimeError(f'{label}: acceptance deadline')

    def load(client, name):
        preview = wait_task(client, client.post('/api/previews', json={'url': 'https://github.com/' + name}), name + ': preview')
        repo = preview['result']
        created = wait_task(client, client.post('/api/sessions', json={
            'preview_id': preview['id'], 'paths': repo['recommended_paths'],
        }), name + ': snapshot')
        return created['result']['session_id']

    try:
        with TestClient(create_app(settings, engine=engine)) as client:
            sid = load(client, 'dbader/schedule')
            report['session_id'] = sid
            base = '/api/sessions/' + sid
            wait_task(client, client.post(base + '/guide'), 'reading-guide')
            for label, question in [
                ('qualified-symbol', 'Scheduler.every 如何创建 Job？'),
                ('long-function', 'Job.at 如何解析时间字符串？最后如何保存时间并返回？'),
                ('follow-up', '它最终返回的是时间对象还是任务对象？'),
            ]:
                wait_task(client, client.post(base + '/messages', json={'question': question}), label)
            detail = client.get(base).json()
            last = detail['messages'][-1]
            wait_task(client, client.post(base + '/messages/' + last['id'] + '/regenerate', json={
                'expected_version': last['version'],
            }), 'answer-version')
            wait_task(client, client.post(base + '/messages', json={
                'question': 'quantum_database_write 方法如何把任务写入数据库？',
            }), 'missing-source')
            other_sid = load(client, 'pypa/sampleproject')
            other = client.get('/api/sessions/' + other_sid).json()
            assert not other['messages'] and other['repo']['full_name'] == 'pypa/sampleproject'
            detail = client.get(base).json()
            assert len(detail['messages']) == 8 and detail['messages'][5]['version'] == 2
            sources = {file['path']: file['content'].splitlines() for file in client.app.state.store.files(sid)}
            for message in detail['messages']:
                for version in message.get('versions', []):
                    for citation in version['citations']:
                        assert 1 <= citation['start_line'] <= citation['end_line'] <= len(sources[citation['path']])
                        assert '/blob/' + detail['repo']['commit'] + '/' in citation['url']
            exported = client.get(base + '/export').text
            report['commit'] = detail['repo']['commit']
            report['file_count'] = len(detail['files'])
            report['other_commit'] = other['repo']['commit']
            report['guide'] = detail['guide']
            report['messages'] = detail['messages']
            report['steps'].append({'step': 'source-links-and-session-isolation', 'status': 'passed'})
        with TestClient(create_app(settings, github=NoNetwork(), engine=NoNetwork())) as reopened:
            restored = reopened.get(base).json()
            assert restored['messages'] == detail['messages']
            assert restored['files'] == detail['files'] and restored['guide'] == detail['guide']
            assert restored['repo']['commit'] == detail['repo']['commit']
            assert reopened.get(base + '/export').text == exported
            report['steps'].append({'step': 'restart-and-offline-export', 'status': 'passed'})
        report['status'] = 'passed'
        report['semantic_review'] = 'pending manual source comparison'
    except Exception as exc:
        report['status'] = 'failed'
        # RuntimeError messages above are locally generated and contain no secrets.
        report['failure'] = str(exc) if type(exc) is RuntimeError else type(exc).__name__
        print('Acceptance failed: ' + report['failure'], flush=True)
    finally:
        report['model_outputs'] = engine.outputs
        report['finished_at'] = datetime.now(timezone.utc).isoformat()
        directory.mkdir(parents=True, exist_ok=True)
        (directory / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print('Report: ' + str(directory / 'result.json'), flush=True)
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
