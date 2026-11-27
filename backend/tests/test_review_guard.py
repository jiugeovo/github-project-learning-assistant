from copy import deepcopy

import pytest

from app.config import Settings
from app.domain import AppError
from app.review import ReviewEngine


class FixtureProvider:
    def __init__(self):
        self.settings = Settings()
        self.requests = 0

    async def invoke_json(self, instructions, payload, offline_response, *, calls, purpose):
        self.requests += 1
        return {'summary': '可继续审阅的合成样例。', 'findings': []}


@pytest.mark.asyncio
async def test_final_review_payload_blocks_secrets_before_provider_invocation():
    provider = FixtureProvider()
    reviewer = ReviewEngine(provider)
    ordinary = {
        'scope': 'worktree', 'base_commit': '0' * 40, 'options': {'context_mode': 'crossfile'},
        'files': [{'path': 'page.py', 'old_path': 'page.py', 'status': 'M', 'skipped': None,
                   'before': 'page_size = 3\n', 'after': 'page_size = 4\n'}],
        'context_batches': [{'evidence': [{'id': 'C1', 'path': 'tests/test_page.py',
                                          'text': 'api_key = "example-key"', 'start_line': 7, 'end_line': 7,
                                          'kind': 'test', 'side': 'new'}]}],
    }
    fixture_secret = 'fixture-secret-SR37'
    changed = deepcopy(ordinary)
    changed['files'][0]['before'] += f'API_KEY = "{fixture_secret}"\n'
    crossfile = deepcopy(ordinary)
    crossfile['context_batches'][0]['evidence'][0]['text'] = f'access_token = "{fixture_secret}"'
    memory = {'enabled': True, 'entries': [{
        'label': 'M1', 'kind': 'false_positive', 'title': '历史结论', 'trigger': '',
        'reason': f'client_secret = "{fixture_secret}"', 'truncated': False, 'evidence_ids': [],
    }]}
    for snapshot, intent, memories, location in [
        (changed, '', None, 'page.py（修改前） L2'),
        (crossfile, '', None, 'tests/test_page.py（修改后） L7'),
        (ordinary, f'apiKey = "{fixture_secret}"', None, '审阅关注点'),
        (ordinary, '', memory, '项目记忆'),
    ]:
        with pytest.raises(AppError) as blocked:
            await reviewer.review(snapshot, 0, intent, memories)
        assert blocked.value.code == 'review_sensitive_input'
        assert location in blocked.value.message
        assert fixture_secret not in blocked.value.message
        assert provider.requests == 0
    result = await reviewer.review(ordinary, 0, '核对分页边界')
    assert result['findings'] == [] and provider.requests == 1
