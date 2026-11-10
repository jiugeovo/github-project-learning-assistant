from app.db import Store


REPO = {'full_name': 'demo/python', 'url': 'https://github.com/demo/python', 'commit': 'a' * 40, 'tree': []}
FILE = {'path': 'main.py', 'content': 'print("你好")\n', 'sha': '1', 'size': 16}


def test_atomic_save_and_restart(tmp_path):
    store = Store(tmp_path)
    store.initialize()
    sid = store.create_session(REPO, [FILE], 'offline')
    task = store.new_task('message', {'question': '入口在哪？'}, sid)
    store.update_task(task['id'], 'running')
    store.complete_task(task['id'], {'content': 'main.py', 'citations': []}, 'offline')
    reopened = Store(tmp_path)
    reopened.initialize()
    assert reopened.task(task['id'])['status'] == 'succeeded'
    assert [m['role'] for m in reopened.detail(sid)['messages']] == ['user', 'assistant']
    assert reopened.files(sid)[0]['content'] == FILE['content']


def test_interrupted_task_and_isolation(tmp_path):
    store = Store(tmp_path)
    store.initialize()
    first = store.create_session(REPO, [FILE], 'offline')
    second = store.create_session(REPO, [FILE], 'offline')
    task = store.new_task('message', {'question': '待处理'}, first)
    store.update_task(task['id'], 'running')
    store.initialize()
    assert store.task(task['id'])['status'] == 'interrupted'
    assert store.detail(first)['last_task']['id'] == task['id']
    assert store.detail(first)['last_task']['status'] == 'interrupted'
    assert store.detail(first)['messages'] == store.detail(second)['messages'] == []


def test_save_limit_rolls_back(tmp_path, monkeypatch):
    # Exercise rollback at a small configured limit, not the obsolete default.
    monkeypatch.setattr("app.db.MAX_FILES", 20)
    import pytest
    from app.domain import AppError
    store = Store(tmp_path)
    store.initialize()
    sid = store.create_session(REPO, [FILE], 'offline')
    with pytest.raises(AppError):
        store.add_files(sid, [{'path': f'{i}.py', 'content': 'x', 'size': 1} for i in range(21)])
    assert len(store.files(sid)) == 1
