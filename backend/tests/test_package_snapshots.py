"""Real fixed source cases, separate from synthetic offline teaching fixtures."""
import hashlib
import json
from pathlib import Path

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from app.config import Settings
from app.model import AnswerEngine, _bounded_chunks
from app.retrieval import select_chunks


ROOT = Path(__file__).parent / 'fixtures/packages'
MANIFEST = json.loads((ROOT / 'manifest.json').read_text(encoding='utf-8'))
FILES = [{'path': item['path'], 'content': (ROOT / item['fixture']).read_text(encoding='utf-8')}
         for item in MANIFEST]
CASES = [
    ('canonicalize_name 怎样规范化包名？', 'packaging/utils.py', 'canonicalize_name', 'while "--" in value:'),
    ('canonicalize_name validate=True 时何时抛出 InvalidName？', 'packaging/utils.py', 'canonicalize_name', 'raise InvalidName'),
    ('DotEnv.set_as_environment_variables 如何保留现有环境变量？', 'dotenv/main.py', 'DotEnv.set_as_environment_variables', 'not self.override'),
    ('DotEnv.parse 怎样调用 parse_stream 解析文件？', 'dotenv/parser.py', 'parse_stream', 'yield parse_binding(reader)'),
]


def test_fixed_source_hashes():
    for item in MANIFEST:
        assert hashlib.sha256((ROOT / item['fixture']).read_bytes()).hexdigest() == item['sha256']


@pytest.mark.parametrize('question,path,symbol,needle', CASES)
def test_recall_after_budget_and_exact_line_binding(question, path, symbol, needle):
    chunks = _bounded_chunks(FILES, select_chunks(FILES, question, []))
    assert any(c['path'] == path and symbol in c.get('symbols', []) and needle in c['text'] for c in chunks)
    contents = {f['path']: f['content'].splitlines() for f in FILES}
    for chunk in chunks:
        assert chunk['text'] == '\n'.join(contents[chunk['path']][chunk['start_line'] - 1:chunk['end_line']])


@pytest.mark.asyncio
async def test_reviewed_claim_citation_and_information_gap():
    question = CASES[0][0]
    chunks = _bounded_chunks(FILES, select_chunks(FILES, question, []))
    chunk = next(c for c in chunks if 'canonicalize_name' in c.get('symbols', []) and 'while "--" in value:' in c['text'])
    claim = f"`canonicalize_name` 将名称小写化，把下划线和点替换为连字符，并压缩连续连字符 [{chunk['id']}]。"
    model = FakeListChatModel(responses=[json.dumps({'content': claim, 'citation_ids': [chunk['id']], 'insufficient': False}, ensure_ascii=False)])
    # No commit was fetched; the fixed identifier is deliberately a local snapshot label.
    repo = {'full_name': 'local/package-snapshots', 'commit': 'saved-package-source', 'mode': 'offline'}
    result = await AnswerEngine(Settings(), chat_model=model).answer(repo, FILES, question, [])
    assert result['content'] == claim
    assert result['citations'][0]['path'] == 'packaging/utils.py'
    missing = FakeListChatModel(responses=[json.dumps({'content': '当前资料没有数据库写入实现，无法确认。', 'citation_ids': [], 'insufficient': True}, ensure_ascii=False)])
    result = await AnswerEngine(Settings(), chat_model=missing).answer(repo, FILES, 'quantum_database_write 如何保存到数据库？', [])
    assert result['insufficient'] and result['citations'] == []
