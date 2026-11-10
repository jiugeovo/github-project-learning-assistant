import pytest
from functools import partial
from app.retrieval_index import SnapshotIndex


@pytest.fixture(autouse=True, params=["baseline", "contentless", "compressed"])
def storage_variant(monkeypatch, request):
    monkeypatch.setitem(globals(), "SnapshotIndex", partial(SnapshotIndex, storage_mode=request.param))


def retrieve(tmp_path, files, question, history=None):
    index = SnapshotIndex(tmp_path / 'ts.sqlite3')
    index.build(files)
    result = index.select_chunks(question, history)
    sources = {f['path']: f['content'].splitlines() for f in files}
    for chunk in result:
        assert chunk['text'] == '\n'.join(sources[chunk['path']][chunk['start_line'] - 1:chunk['end_line']])
    return result


def test_ts_definition_beats_test_and_docs_noise(tmp_path):
    files = [{'path': 'src/rules.ts', 'content': 'const LIMIT = 3\nexport function normalizeLabel(value: string) {\n  if (value.length > LIMIT) throw Error("long")\n  return value.trim()\n}\n'}]
    files += [{'path': f'tests/noise{i}.spec.ts', 'content': '// normalizeLabel normalizeLabel normalizeLabel\n' * 80} for i in range(150)]
    chunks = retrieve(tmp_path, files, 'normalizeLabel implementation')
    assert chunks[0]['path'] == 'src/rules.ts'
    assert chunks[0]['start_line'] == 2
    assert any('const LIMIT = 3' in c['text'] for c in chunks)


def test_qualified_ts_method_follows_relative_alias(tmp_path):
    files = [
        {'path': 'src/api.ts', 'content': 'import { assemble as make } from "./worker.ts"\nexport class Processor {\n async execute(input: string) {\n  return make(input)\n }\n}\n'},
        {'path': 'src/worker.ts', 'content': 'export function assemble(value: string) {\n return value + "done"\n}\n'},
        {'path': 'src/other.ts', 'content': 'class Other {\n execute() { return 0 }\n}\n'},
    ]
    chunks = retrieve(tmp_path, files, 'Processor.execute')
    assert chunks[0]['path'] == 'src/api.ts'
    assert chunks[0]['start_line'] == 3
    assert any(c['path'] == 'src/worker.ts' for c in chunks)


def test_tsx_arrow_and_schema_history_anchor(tmp_path):
    files = [
        {'path': 'src/schema.ts', 'content': 'export const itemSchema = z.object({\n status: z.string().default("active"),\n})\n'},
        {'path': 'src/view.tsx', 'content': 'export const Card = () => <div>hi</div>\n'},
    ]
    chunks = retrieve(tmp_path, files, '这个 status 默认是什么？', [{'role': 'user', 'content': 'Explain itemSchema'}])
    assert chunks[0]['path'] == 'src/schema.ts'
    assert 'itemSchema' in chunks[0]['symbols']
    assert retrieve(tmp_path, files, 'Card')[0]['path'] == 'src/view.tsx'


def test_ts_import_shadow_does_not_infer_dependency(tmp_path):
    files = [
        {'path': 'api.ts', 'content': 'import { build } from "./worker.ts"\nexport function publicEntry(build: () => string) {\n return build()\n}'},
        {'path': 'worker.ts', 'content': 'export function build() { return "wrong" }'},
    ]
    assert all(c['path'] != 'worker.ts' for c in retrieve(tmp_path, files, 'publicEntry'))


def test_ts_comments_and_strings_are_not_definitions(tmp_path):
    files = [{'path': 'a.ts', 'content': '// function fake() {}\nconst text = "class Fake {}"\nexport function actual() { return 1 }'}]
    chunks = retrieve(tmp_path, files, 'fake actual')
    assert all('fake' not in c.get('symbols', []) and 'Fake' not in c.get('symbols', []) for c in chunks)


def test_current_symbol_beats_followup_anchor(tmp_path):
    files = [{'path': 'a.ts', 'content': 'export function previous() { return 1 }\nexport function nextChoice() { return 2 }'}]
    chunks = retrieve(tmp_path, files, 'nextChoice', [{'role': 'user', 'content': 'previous'}])
    assert 'nextChoice' in chunks[0]['symbols']


def test_ambiguous_bare_field_does_not_erase_specific_history(tmp_path):
    files = [{'path': 'schema.ts', 'content': 'export const recordSchema = z.object({\n status: z.string().default("active"),\n})'}]
    files += [{'path': f'other{i}.ts', 'content': 'export function status() { return "unrelated" }'} for i in range(4)]
    chunks = retrieve(tmp_path, files, '这个 status 默认是什么？', [{'role': 'user', 'content': 'recordSchema'}])
    assert chunks[0]['path'] == 'schema.ts'


def test_ts_arrow_parameter_shadows_import(tmp_path):
    files = [
        {'path': 'api.ts', 'content': 'import { build } from "./worker.ts"\nexport const publicEntry = (build: () => string) => build()'},
        {'path': 'worker.ts', 'content': 'export function build() { return "wrong" }'},
    ]
    assert all(c['path'] != 'worker.ts' for c in retrieve(tmp_path, files, 'publicEntry'))


def test_ts_destructured_parameter_and_local_shadows_import(tmp_path):
    for source in (
        'export function publicEntry({ build }: Options) { return build() }',
        'export const publicEntry = ({ build }: Options) => build()',
        'export function publicEntry(options: Options) { const { build } = options; return build() }',
    ):
        files = [
            {'path': 'api.ts', 'content': 'import { build } from "./worker.ts"\n' + source},
            {'path': 'worker.ts', 'content': 'export function build() { return "wrong" }'},
        ]
        assert all(c['path'] != 'worker.ts' for c in retrieve(tmp_path, files, 'publicEntry'))


def test_method_keeps_immediately_associated_explanatory_comments(tmp_path):
    source = """export class Queue {
  /** Completes once the queue is empty, without cancelling active work. */
  // New submissions are still permitted.
  async drain() {
    await this.pending
  }
}
"""
    chunks = retrieve(tmp_path, [{'path': 'queue.ts', 'content': source}], 'Queue.drain')
    target = next(c for c in chunks if 'Queue.drain' in c.get('symbols', []))
    assert target['start_line'] == 2
    assert 'without cancelling active work' in target['text']
    assert 'New submissions' in target['text']
    assert 'async drain' in target['text']


def test_exported_function_and_variable_keep_doc_comments(tmp_path):
    source = """/** Normalize labels before saving. */
export function cleanLabel(value: string) { return value.trim() }
/** Default status for a newly saved item. */
export const itemSchema = z.object({ status: z.string().default('active') })
"""
    files = [{'path': 'domain.ts', 'content': source}]
    for question, start in [('cleanLabel', 1), ('itemSchema', 3)]:
        chunks = retrieve(tmp_path, files, question)
        assert chunks[0]['start_line'] == start
        assert chunks[0]['text'].startswith('/**')


def test_detached_or_previous_statement_comments_do_not_attach(tmp_path):
    source = """export function before() { return 1 } // This describes before only.
export function after() { return 2 }
/** Detached module discussion. */

export function last() { return 3 }
"""
    files = [{'path': 'domain.ts', 'content': source}]
    for question, start in [('after', 2), ('last', 5)]:
        chunks = retrieve(tmp_path, files, question)
        target = next(c for c in chunks if question in c.get('symbols', []))
        assert target['start_line'] == start
        assert 'describes before' not in target['text']
        assert 'Detached module' not in target['text']
