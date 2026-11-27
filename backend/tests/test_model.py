import json

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from app.config import Settings
from app.domain import AppError
from app.model import AnswerEngine


REPO = {"full_name": "example/sample", "commit": "a" * 40, "description": "A Python example"}
FILES = [
    {"path": "README.md", "content": "# Sample\n\nA small Python scheduler.\n", "size": 36, "sha": "b" * 40},
    {"path": "sample.py", "content": "class Scheduler:\n    def run_pending(self):\n        return []\n\nclass Job:\n    pass\n",
     "size": 81, "sha": "c" * 40},
    {"path": "tests/test_sample.py", "content": "def test_scheduler():\n    assert True\n", "size": 37, "sha": "d" * 40},
]


def engine_with(*responses):
    model = FakeListChatModel(responses=[json.dumps(item, ensure_ascii=False) for item in responses])
    return AnswerEngine(Settings(), chat_model=model)


@pytest.mark.asyncio
async def test_answer_citations_are_server_bound_to_commit():
    engine = engine_with({"content": "查看 Scheduler 定义 [C1]。", "citation_ids": ["C1"], "insufficient": False})
    result = await engine.answer(REPO, FILES, "Scheduler 如何实现？", [])
    assert not result["insufficient"]
    citation = result["citations"][0]
    assert citation["id"] == "C1"
    assert citation["path"] == "sample.py"
    assert f"/blob/{REPO['commit']}/sample.py#L" in citation["url"]
    assert 1 <= citation["start_line"] <= citation["end_line"] <= 6
    assert engine.settings.model_last_request == 'succeeded'


@pytest.mark.asyncio
@pytest.mark.parametrize("response", [
    {"content": "答案 [C999]", "citation_ids": ["C999"]},
    {"content": "答案 [C2]", "citation_ids": ["C1"]},
    {"content": "没有来源的确定回答", "citation_ids": []},
])
async def test_answer_rejects_invalid_citations(response):
    with pytest.raises(AppError) as caught:
        await engine_with(response).answer(REPO, FILES, "Scheduler", [])
    assert caught.value.code == "citation_invalid"


@pytest.mark.asyncio
async def test_model_cannot_supply_own_file_or_line():
    response = {"content": "答案", "citation_ids": ["C1"], "path": "unread.py", "start_line": 999}
    with pytest.raises(AppError) as caught:
        await engine_with(response).answer(REPO, FILES, "Scheduler", [])
    assert caught.value.code == "model_invalid_response"


@pytest.mark.asyncio
async def test_missing_live_configuration_reports_names_only():
    with pytest.raises(AppError) as caught:
        await AnswerEngine(Settings()).answer(REPO, FILES, "Scheduler", [])
    assert caught.value.code == "model_not_configured"
    assert "OPENAI_BASE_URL" in caught.value.message
    assert "OPENAI_MODEL" in caught.value.message
    assert "OPENAI_API_KEY" not in caught.value.message


@pytest.mark.asyncio
async def test_request_state_does_not_claim_network_for_offline_or_empty_retrieval():
    settings = Settings(mode='offline')
    await AnswerEngine(settings).answer(REPO, FILES, 'Scheduler', [])
    assert settings.model_last_request == 'not_run'
    settings = Settings()
    await AnswerEngine(settings).reading_guide(REPO, [])
    assert settings.model_last_request == 'not_run'


@pytest.mark.asyncio
async def test_base_url_required_even_when_key_and_model_exist():
    with pytest.raises(AppError) as caught:
        await AnswerEngine(Settings(openai_api_key="test-secret", openai_model="test-model")).answer(REPO, FILES, "Scheduler", [])
    assert caught.value.code == "model_not_configured"
    assert "test-secret" not in caught.value.message


@pytest.mark.parametrize('budget', [8192, None])
def test_local_compatible_endpoint_uses_placeholder_key_without_user_secret(monkeypatch, budget):
    from app import model_client as module

    captured = {}

    class ModelStub:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(module, "ChatOpenAI", ModelStub)
    engine = AnswerEngine(Settings(openai_base_url="http://127.0.0.1:11434/v1", openai_model="qwen", model_max_output_tokens=budget, model_thinking_mode='off'))
    assert engine._live_model() is engine._live_model()
    assert captured["api_key"] == "ollama"
    assert captured["base_url"] == "http://127.0.0.1:11434/v1"
    if budget is None:
        assert 'max_tokens' not in captured
    else:
        assert captured['max_tokens'] == budget
    assert captured['timeout'] == 600
    assert captured['extra_body'] == {'chat_template_kwargs': {'enable_thinking': False}}


@pytest.mark.asyncio
async def test_history_rewrites_query_and_retrieves_again(monkeypatch):
    from app import model as module
    calls = []
    real_select = module.select_chunks

    def capture(files, question, history):
        calls.append((question, history))
        return real_select(files, question, history)

    monkeypatch.setattr(module, "select_chunks", capture)
    chunks = module._bounded_chunks(FILES, real_select(FILES, "它具体怎么运行？\nScheduler run_pending", []))
    chunk_id = next(c["id"] for c in chunks if "def run_pending" in c["text"])
    engine = engine_with({"query": "Scheduler run_pending"},
                         {"content": f"查看 run_pending [{chunk_id}]", "citation_ids": [chunk_id]})
    history = [{"role": "user", "content": "介绍 Scheduler"},
               {"role": "assistant", "content": "它有 run_pending 方法。"}]
    result = await engine.answer(REPO, FILES, "它具体怎么运行？", history)
    assert calls[0][0] == "它具体怎么运行？\nScheduler run_pending"
    assert calls[0][1] == history
    assert result["citations"][0]["path"] == "sample.py"


@pytest.mark.asyncio
async def test_explicit_user_method_skips_rewrite(monkeypatch):
    from app import model as module
    captured = []
    select = module.select_chunks
    def capture(files, question, history):
        captured.append(question)
        return select(files, question, history)
    monkeypatch.setattr(module, "select_chunks", capture)
    engine = engine_with({"content": "资料不足，请补充文件。", "citation_ids": [], "insufficient": True})
    result = await engine.answer(REPO, FILES, "Scheduler.run_pending 是什么？", [{"role": "user", "content": "Job"}])
    assert len(result['generation']['calls']) == 1
    assert result['generation']['strategy'] == 'direct'
    assert "Scheduler.run_pending" in captured[0]


@pytest.mark.asyncio
async def test_insufficient_answer_can_have_no_citations():
    engine = engine_with({"content": "现有文件没有数据库实现，请补充存储模块。", "citation_ids": [], "insufficient": True})
    result = await engine.answer(REPO, FILES, "Scheduler 数据库存储方式？", [])
    assert result["insufficient"] is True
    assert result["citations"] == []


@pytest.mark.asyncio
async def test_guide_paths_come_from_validated_chunks():
    engine = engine_with({"steps": [{"title": "先读用途", "reason": "理解使用方式", "chunk_id": "C1"}], "insufficient": False})
    result = await engine.reading_guide(REPO, FILES)
    assert result["steps"][0]["path"] == "README.md"
    assert result["steps"][0]["citation"]["path"] == "README.md"


@pytest.mark.asyncio
async def test_guide_rejects_unread_chunk():
    engine = engine_with({"steps": [{"title": "不存在的文件", "reason": "编造", "chunk_id": "C999"}]})
    with pytest.raises(AppError) as caught:
        await engine.reading_guide(REPO, FILES)
    assert caught.value.code == "citation_invalid"


@pytest.mark.asyncio
async def test_offline_uses_fake_chain_without_live_model(monkeypatch):
    def forbidden(self):
        raise AssertionError("offline must not create a live model")

    monkeypatch.setattr(AnswerEngine, "_live_model", forbidden)
    engine = AnswerEngine(Settings(mode="offline"))
    offline_repo = {**REPO, "mode": "offline", "synthetic": True}
    result = await engine.answer(offline_repo, FILES, "Scheduler 是什么？", [])
    assert "离线样例" in result["content"]
    assert result["citations"] and result["citations"][0]["url"] == ""
    guide = await engine.reading_guide(offline_repo, FILES)
    assert guide["steps"] and "离线样例" in guide["steps"][0]["title"]


@pytest.mark.asyncio
async def test_offline_unknown_question_does_not_invent_answer():
    result = await AnswerEngine(Settings(mode="offline")).answer(
        {**REPO, "mode": "offline"}, FILES, "明天北京会下雨吗？", [],
    )
    assert result["insufficient"] is True
    assert result["citations"] == []


@pytest.mark.asyncio
async def test_bad_json_is_actionable():
    engine = AnswerEngine(Settings(), chat_model=FakeListChatModel(responses=["not json"]))
    with pytest.raises(AppError) as caught:
        await engine.answer(REPO, FILES, "Scheduler", [])
    assert caught.value.code == "model_invalid_response"


@pytest.mark.asyncio
async def test_timeout_does_not_retry():
    slow = FakeListChatModel(responses=[json.dumps({"content": "晚到", "citation_ids": ["C1"]})], sleep=0.2)
    engine = AnswerEngine(Settings(model_timeout=0.01), chat_model=slow)
    with pytest.raises(AppError) as caught:
        await engine.answer(REPO, FILES, "Scheduler", [])
    assert caught.value.code == "model_timeout"
    assert engine.settings.model_last_request == 'failed'


@pytest.mark.asyncio
@pytest.mark.parametrize("question", ["", "  ", "a" * 4001])
async def test_question_size_validation(question):
    with pytest.raises(AppError) as caught:
        await AnswerEngine(Settings()).answer(REPO, FILES, question, [])
    assert caught.value.code == "invalid_question"


def test_guide_prioritizes_main_classes_public_api_and_test():
    from app.model import _bounded_chunks, _guide_chunks
    code = """class LibraryError(Exception):
    pass

class ScheduleError(Exception):
    pass

class ConfigError(Exception):
    pass

class Scheduler:
    def __init__(self):
        self.jobs = []
    def run_pending(self):
        return self.jobs

class Job:
    def __init__(self):
        self.callback = None
    def do(self, callback):
        self.callback = callback
    def run(self):
        self.callback()

def run_pending():
    return Scheduler().run_pending()
"""
    files = [*FILES[:1], {"path": "schedule/__init__.py", "content": code, "size": len(code), "sha": "a" * 40}, FILES[-1]]
    chunks = _bounded_chunks(files, _guide_chunks(files))
    combined = "\n".join(chunk["text"] for chunk in chunks)
    assert "class Scheduler:" in combined
    assert "class Job:" in combined
    assert "def run_pending():" in combined
    assert any(chunk["path"].startswith("tests/") for chunk in chunks)

@pytest.mark.asyncio
@pytest.mark.parametrize('budget', [1800, None])
async def test_truncated_model_output_is_actionable_and_not_retried(budget):
    from langchain_core.messages import AIMessage
    from langchain_core.runnables import RunnableLambda
    calls = []
    response = AIMessage(content='', response_metadata={'finish_reason': 'length'},
        usage_metadata={'input_tokens': 20, 'output_tokens': 1800, 'total_tokens': 1820})
    engine = AnswerEngine(Settings(model_max_output_tokens=budget), chat_model=RunnableLambda(lambda _: response))
    with pytest.raises(AppError) as caught:
        await engine.invoke_json('Return JSON', {}, {}, calls=calls, purpose='code_review')
    assert caught.value.code == 'model_output_truncated'
    assert ('服务端' if budget is None else str(budget)) in caught.value.message
    assert len(calls) == 1
    assert calls[0]['output_tokens'] == 1800
    assert engine.settings.model_last_request == 'failed'
