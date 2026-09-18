from app.fixtures import FIXTURES
from app.retrieval import select_chunks


def schedule_files():
    return [{"path": path, "content": content} for path, content in FIXTURES["dbader/schedule"].items()]


def test_symbol_retrieval_preserves_actual_source_lines():
    files = schedule_files()
    chunks = select_chunks(files, "Scheduler 是如何注册 Job 的？", [])
    assert chunks
    assert any("class Scheduler" in chunk["text"] for chunk in chunks)
    assert any("class Job" in chunk["text"] for chunk in chunks)
    by_path = {file["path"]: file["content"].splitlines() for file in files}
    for chunk in chunks:
        assert chunk["text"] == "\n".join(by_path[chunk["path"]][chunk["start_line"] - 1:chunk["end_line"]])
    assert len({chunk["id"] for chunk in chunks}) == len(chunks)


def test_followup_uses_recent_conversation():
    chunks = select_chunks(schedule_files(), "它是怎么实现的？", [{"role": "user", "content": "run_pending 的职责是什么？"}])
    assert any("def run_pending" in chunk["text"] for chunk in chunks)


def test_explicit_current_question_beats_older_history():
    files = [{"path": "a.py", "content": "def alpha():\n    return 'alpha'\n"}, {"path": "b.py", "content": "def beta():\n    return 'beta'\n"}]
    history = [{"role": "assistant", "content": "alpha " * 300}]
    assert select_chunks(files, "beta", history)[0]["path"] == "b.py"


def test_unrelated_question_returns_no_evidence():
    assert select_chunks(schedule_files(), "quantum entanglement cosmology", []) == []
    assert select_chunks([], "Scheduler", []) == []


def test_path_query_retrieves_each_selected_file():
    for file in schedule_files():
        chunks = select_chunks([file], file["path"], [])
        assert chunks
        assert all(chunk["path"] == file["path"] for chunk in chunks)


def test_syntax_error_still_searches_text():
    file = {"path": "broken.py", "content": "def important(:\n    something\n"}
    result = select_chunks([file], "important", [])
    assert result[0]["start_line"] == 1
    assert "important" in result[0]["text"]


def test_bounded_chunks_do_not_cut_line_ranges():
    lines = ["# Scheduler " + "x" * 1100 for _ in range(250)]
    file = {"path": "long.py", "content": "\n".join(lines)}
    result = select_chunks([file], "Scheduler", [])
    assert len(result) <= 10
    assert sum(len(chunk["text"]) for chunk in result) <= 30000
    for chunk in result:
        assert len(chunk["text"]) <= 12000
        assert chunk["text"] == "\n".join(lines[chunk["start_line"] - 1:chunk["end_line"]])


def test_oversize_single_line_is_skipped_without_fake_line_numbers():
    lines = ["long = '" + "x" * 13000 + "'", "def target():", "    return 1"]
    chunks = select_chunks([{"path": "source.py", "content": "\n".join(lines)}], "target", [])
    assert chunks
    assert chunks[0]["start_line"] == 2
    assert chunks[0]["text"] == "\n".join(lines[1:3])


def test_snapshots_do_not_mix_sources():
    old = [{"path": "same.py", "content": "def old_api():\n    return 1"}]
    new = [{"path": "same.py", "content": "def new_api():\n    return 2"}]
    assert "old_api" in select_chunks(old, "old_api", [])[0]["text"]
    result = select_chunks(new, "old_api", [])
    assert all("old_api" not in chunk["text"] for chunk in result)
