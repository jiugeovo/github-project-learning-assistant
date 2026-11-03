"""Regression cases for complete definitions and safe cross-file references."""
from pathlib import Path

import pytest

from app.model import _bounded_chunks
from app.evidence import citations_cover_content
from app.retrieval import select_chunks


def retrieve(files, question):
    chunks = _bounded_chunks(files, select_chunks(files, question, []))
    sources = {f['path']: f['content'].splitlines() for f in files}
    assert len(chunks) <= 10
    assert sum(len(c['text']) for c in chunks) <= 28000
    for chunk in chunks:
        assert chunk['text'] == '\n'.join(sources[chunk['path']][chunk['start_line'] - 1:chunk['end_line']])
    return chunks


def test_actual_job_at_includes_assignment_and_return():
    code = (Path(__file__).parent / 'fixtures/schedule/source.py.txt').read_text(encoding='utf-8')
    chunks = retrieve([{'path': 'schedule/__init__.py', 'content': code}], 'Job.at 的完整实现是什么？')
    for line in range(471, 560):
        assert any(c['start_line'] <= line <= c['end_line'] for c in chunks), line
    assert any('self.at_time = datetime.time(hour, minute, second)' in c['text'] for c in chunks)
    tail = next(c for c in chunks if 'self.at_time = datetime.time' in c['text'])
    assert 'Job.at' in tail['enclosing_symbols']
    assert citations_cover_content(f"`Job.at` 通过 `datetime.time(hour, minute, second)` 保存到 `self.at_time`，最后返回 `self` [{tail['id']}]。",
                                  {c['id']: c for c in chunks}, insufficient=False)


def test_long_docstring_does_not_displace_function_body():
    code = 'def compute_total(values):\n    """\n' + '\n'.join(
        '    Documentation about values. ' + 'x' * 90 for _ in range(60)
    ) + '\n    """\n    return sum(values)\n'
    chunks = retrieve([{'path': 'logic.py', 'content': code}], 'compute_total 做了什么？')
    assert any('return sum(values)' in c['text'] for c in chunks)
    assert any('def compute_total' in c['text'] for c in chunks)


@pytest.mark.parametrize('statement,call,entry,target', [
    ('from .worker import build as make_result', 'make_result()', 'pkg/api.py', 'pkg/worker.py'),
    ('from pkg.worker import build', 'build()', 'pkg/api.py', 'pkg/worker.py'),
    ('import pkg.worker as worker', 'worker.build()', 'pkg/api.py', 'pkg/worker.py'),
    ('import pkg.worker', 'pkg.worker.build()', 'pkg/api.py', 'pkg/worker.py'),
    ('from . import worker', 'worker.build()', 'pkg/api.py', 'pkg/worker.py'),
    ('from ..worker import build', 'build()', 'pkg/sub/api.py', 'pkg/worker.py'),
    ('from .worker import build as make_result', 'make_result()', 'src/pkg/api.py', 'src/pkg/worker.py'),
])
def test_cross_file_import_forms(statement, call, entry, target):
    files = [{'path': entry, 'content': f'{statement}\n\ndef public_entry():\n    return {call}\n'},
             {'path': target, 'content': 'def build():\n    return 42\n'}]
    chunks = retrieve(files, 'public_entry 如何工作？')
    assert any(c['path'] == target and 'return 42' in c['text'] for c in chunks)


def test_reexport_resolves_without_executing_imports():
    files = [
        {'path': 'main.py', 'content': 'from pkg import build\n\ndef public_entry():\n    return build()\n'},
        {'path': 'pkg/__init__.py', 'content': 'from .worker import build\nraise RuntimeError("never execute")\n'},
        {'path': 'pkg/worker.py', 'content': 'def build():\n    return 42\n'},
    ]
    assert any(c['path'] == 'pkg/worker.py' for c in retrieve(files, 'public_entry'))


@pytest.mark.parametrize('signature,body', [
    ('make_result', 'return make_result()'),
    ('', 'make_result = lambda: 7\n    return make_result()'),
])
def test_local_binding_does_not_follow_shadowed_import(signature, body):
    files = [
        {'path': 'pkg/api.py', 'content': f'from .worker import build as make_result\n\ndef public_entry({signature}):\n    {body}\n'},
        {'path': 'pkg/worker.py', 'content': 'def build():\n    return 42\n'},
    ]
    assert not any(c['path'] == 'pkg/worker.py' for c in retrieve(files, 'public_entry'))


def test_missing_import_and_import_cycle_are_bounded():
    files = [
        {'path': 'main.py', 'content': 'from a import run\n\ndef public_entry():\n    return run()\n'},
        {'path': 'a.py', 'content': 'from b import run\n'},
        {'path': 'b.py', 'content': 'from a import run\n'},
    ]
    assert retrieve(files, 'public_entry')
    assert retrieve(files[:1], 'public_entry')


def test_ambiguous_src_module_does_not_choose_arbitrarily():
    files = [
        {'path': 'main.py', 'content': 'from worker import build as make_result\n\ndef public_entry():\n    return make_result()\n'},
        {'path': 'worker.py', 'content': 'def build():\n    return 1\n'},
        {'path': 'src/worker.py', 'content': 'def build():\n    return 2\n'},
    ]
    assert {c['path'] for c in retrieve(files, 'public_entry')} == {'main.py'}


def test_huge_function_remains_bounded_and_keeps_named_definition():
    code = 'def enormous():\n' + '\n'.join(f'    value_{i} = {i}' for i in range(1800)) + '\n    return value_1799\n'
    chunks = retrieve([{'path': 'large.py', 'content': code}], 'enormous')
    assert any('def enormous' in c['text'] for c in chunks)
    assert any('return value_1799' in c['text'] for c in chunks)


def test_nested_function_import_call_is_not_treated_as_outer_call():
    files = [
        {'path': 'main.py', 'content': 'from worker import build as make_result\n\ndef public_entry():\n    def unused():\n        return make_result()\n    return 1\n'},
        {'path': 'worker.py', 'content': 'def build():\n    return 42\n'},
    ]
    assert not any(c['path'] == 'worker.py' for c in retrieve(files, 'public_entry'))


def test_module_rebinding_invalidates_import_edge():
    files = [
        {'path': 'main.py', 'content': 'from worker import build as make_result\nmake_result = lambda: 1\n\ndef public_entry():\n    return make_result()\n'},
        {'path': 'worker.py', 'content': 'def build():\n    return 42\n'},
    ]
    assert not any(c['path'] == 'worker.py' for c in retrieve(files, 'public_entry'))
