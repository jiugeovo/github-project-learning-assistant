import pytest

from app.evidence import citations_cover_content


CHUNKS = {
    "C1": {"path": "sample.py", "text": "    def every(self, interval=1):\n        return Job(interval, self)", "symbols": ["Scheduler.every"]},
    "C2": {"path": "sample.py", "text": "    def do(self, callback):\n        self.scheduler.jobs.append(self)", "symbols": ["Job.do"]},
    "C3": {"path": "README.md", "text": "# Other project\nInstallation guide."},
}


@pytest.mark.parametrize("content", [
    "`Scheduler.every` 返回 `Job` [C1]。",
    "`Scheduler.every` 返回 `Job`。[C1]",
    "`Scheduler.every` 返回 `Job` [C1]。\n`Job.do` 调用 `append` [C2]。",
    "1. `Scheduler.every` 返回 `Job`。[C1]\n2. `Job.do` 调用 `append`。[C2]",
    "## 阅读位置\n- `sample.py` 第 1–2 行 [C1]",
    "`Scheduler.every` returns `Job` [C1].",
])
def test_claim_level_source_coverage_accepts_supported_identifiers(content):
    assert citations_cover_content(content, CHUNKS, insufficient=False)


@pytest.mark.parametrize("content", [
    "`Scheduler.every` 返回 `Job` [C3]。",  # valid ID, unrelated README
    "`Scheduler.every` 调用 `persist_database` [C1]。",  # one matching name is not enough
    "`Job.do` 调用 `append` [C1]。\n`Scheduler.every` 返回 `Job` [C2]。",  # swapped citations
    "`Scheduler.every` 返回 `Job` [C1]。之后自动保存数据库。",  # unmarked claim
    "1. `Scheduler.every` 返回 `Job` [C1]。\n2. 自动保存数据库。",
    "阅读 `unread.py` [C1]。",
    "答案 [C1]。",  # no lexical/source anchor
    "[C1]",
    "`Scheduler.every` 返回 `Job` [C999]。",
])
def test_source_coverage_rejects_missing_or_wrong_claim_sources(content):
    assert not citations_cover_content(content, CHUNKS, insufficient=False)


def test_insufficient_does_not_bypass_checks_on_cited_claims():
    assert citations_cover_content("没有数据库实现，请补充文件。", CHUNKS, insufficient=True)
    assert not citations_cover_content("`Scheduler.every` 调用 `database_write` [C1]。", CHUNKS, insufficient=True)
    assert not citations_cover_content("任务没有进入数据库。", CHUNKS, insufficient=True)


def test_code_block_is_bound_to_its_explanation_and_citation():
    content = '返回 Job：\n```python\nreturn Job(interval, self)\n```\n[C1]'
    assert citations_cover_content(content, CHUNKS, insufficient=False)


def test_same_symbols_do_not_prove_semantic_correctness():
    # Deliberately wrong: every creates a Job, it does not delete it. The local
    # guard cannot establish that distinction; the fixed QA rubric must.
    assert citations_cover_content("`Scheduler.every` 删除 `Job` [C1]。", CHUNKS, insufficient=False)


def test_qualified_module_prefix_comes_only_from_cited_source_path():
    chunks = {'C1': {'path': 'schedule/__init__.py', 'text': 'def every():\n    return default_scheduler.every()', 'symbols': ['every']}}
    assert citations_cover_content('`schedule.every` 委托 `default_scheduler.every` [C1]。', chunks, insufficient=False)
    assert not citations_cover_content('`unread.every` 委托 `default_scheduler.every` [C1]。', chunks, insufficient=False)


def test_pronoun_continuation_requires_same_source_function_and_own_citation():
    chunks = {
        'C1': {'path': 'one.py', 'text': 'def convert(value):', 'symbols': ['convert']},
        'C2': {'path': 'one.py', 'text': '    return int(value)', 'enclosing_symbols': ['convert']},
        'C3': {'path': 'other.py', 'text': 'def convert(value):\n    return None', 'symbols': ['convert']},
    }
    assert citations_cover_content('`convert` 接收参数 [C1]。之后它转为整数 [C2]。', chunks, insufficient=False)
    assert not citations_cover_content('之后它转为整数 [C2]。', chunks, insufficient=False)
    assert not citations_cover_content('`convert` 接收参数 [C1]。之后它转为整数 [C3]。', chunks, insufficient=False)
    assert not citations_cover_content('`convert` 接收参数 [C1]。之后它转为整数。', chunks, insufficient=False)


def test_live_missing_source_response_is_not_mistaken_for_uncited_code_claim():
    response = '本轮源码片段中没有 `quantum_database_write` 方法，也没有任何数据库写入逻辑，因此无法判断它如何把任务写入数据库。需要提供 `quantum_database_write` 的定义，以及它调用的数据库连接、会话或持久化相关代码。'
    assert citations_cover_content(response, CHUNKS, insufficient=True)
    assert not citations_cover_content(response + '它使用 SQLite 写入任务。', CHUNKS, insufficient=True)
