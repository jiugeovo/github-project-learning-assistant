"""Catch recognizable credentials in the exact request before inference."""
import re

from .domain import AppError

_PRIVATE_KEY = re.compile(
    r'-----BEGIN (?:RSA |EC |ENCRYPTED |OPENSSH |DSA )?PRIVATE KEY-----'
    r'(?:\s|\\n)+[A-Za-z0-9+/=]{16,}'
)
_TOKEN = re.compile(
    r'(?<![\w-])(?:sk-[A-Za-z0-9_-]{24,}|gh[pousr]_[A-Za-z0-9]{30,}'
    r'|github_pat_[A-Za-z0-9_]{35,})(?![\w-])'
)
_BEARER = re.compile(r'\bBearer[ \t]+([A-Za-z0-9._~+/-]{24,})', re.IGNORECASE)
_ASSIGNMENT = re.compile(
    r'''(?<![\w-])(?:[\w-]+[_-])?(?:api[_-]?key|access[_-]?token|refresh[_-]?token'''
    r'''|client[_-]?secret|secret[_-]?key|password)['"]?\s*(?::\s*(?:str|string)\s*)?[:=]\s*'''
    r'''(?P<quote>['"])(?P<value>[^'"\r\n]{6,})(?P=quote)''',
    re.IGNORECASE,
)
_PLACEHOLDER = re.compile(
    r'(?:your|example|dummy|test|placeholder)[-_ ]?(?:api[-_ ]?)?(?:key|token|secret|password)'
    r'|change[-_ ]?me|replace[-_ ]?me|x{6,}', re.IGNORECASE,
)
_AREAS = {
    'purpose': '审阅关注点',
    'changes': '本批改动',
    'context': '跨文件证据',
    'previous_finding': '原审阅意见',
    'project_memories': '项目记忆',
}


def _placeholder(value: str) -> bool:
    return bool(value.startswith(('<', '${', '{{')) or _PLACEHOLDER.fullmatch(value))


def _match(text: str) -> tuple[str, int] | None:
    for kind, pattern in (('私钥', _PRIVATE_KEY), ('访问令牌', _TOKEN)):
        if match := pattern.search(text):
            return kind, match.start()
    for match in _BEARER.finditer(text):
        if not _placeholder(match[1]):
            return '访问令牌', match.start()
    for match in _ASSIGNMENT.finditer(text):
        if not _placeholder(match['value'].strip()):
            return '明文密钥或密码', match.start()
    return None


def _inspect(value, location: str, start_line: int | None = None) -> tuple[str, str] | None:
    if isinstance(value, str):
        if hit := _match(value):
            kind, offset = hit
            if start_line is not None:
                line_number = start_line + value.count('\n', 0, offset)
                location += f' L{line_number}'
            return location, kind
    elif isinstance(value, list):
        for item in value:
            if hit := _inspect(item, location):
                return hit
    elif isinstance(value, dict):
        path = value.get('path')
        if isinstance(path, str):
            if hit := _match(path):
                return location + '的文件名', hit[0]
            location = ' '.join(path.splitlines())[:160]
            if value.get('side') in {'old', 'new'}:
                location += '（修改前）' if value['side'] == 'old' else '（修改后）'
        line = value.get('start_line')
        for key, item in value.items():
            if hit := _inspect(item, location, line if key == 'text' and type(line) is int else None):
                return hit
    return None


def _sensitive_input(payload: dict, areas: dict, default: str) -> tuple[str, str] | None:
    for field, value in payload.items():
        if hit := _inspect(value, areas.get(field, default)):
            return hit
    return None


def check_review_payload(payload: dict) -> None:
    if hit := _sensitive_input(payload, _AREAS, '审阅材料'):
        location, kind = hit
        raise AppError('review_sensitive_input',
                       f'已拦截审阅请求。{location} 疑似含有{kind}。移除敏感内容后请重新预览。', 422)


def check_question_payload(payload: dict) -> None:
    areas = {'question': '当前问题', 'history': '近期对话', 'chunks': '相关源码'}
    if hit := _sensitive_input(payload, areas, '问答材料'):
        location, kind = hit
        raise AppError('question_sensitive_input',
                       f'已拦截问答请求。{location} 疑似含有{kind}。请移除敏感内容后再试。', 422)
