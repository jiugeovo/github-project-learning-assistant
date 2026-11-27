"""Saved project activity and its Markdown representation."""


def _activity(messages, reviews):
    items = [('message', item) for item in messages] + [('review', item) for item in reviews]
    return sorted(items, key=lambda entry: entry[1]['created_at'])


def activity_order(messages, reviews):
    return [{'kind': kind, 'id': item['id']} for kind, item in _activity(messages, reviews)]


def export_markdown(detail, reviews=()):
    repo = detail['repo']
    learning = detail.get('learning') or {}
    if repo:
        lines = [f"# {repo['full_name']} · 项目对话", '', f"仓库：{repo.get('local_path') or repo['url']}", '',
                 f"版本：`{repo['commit']}`", '']
    else:
        lines = ['# ' + (learning.get('title') or '开发对话'), '']
    if repo and learning.get('title'):
        lines += ['名称：' + learning['title'], '']
    if detail['mode'] == 'offline':
        lines += ['模式：离线样例（简化测试数据）', '']
    if repo:
        lines += ['## 已读取文件', ''] + [f"- `{f['path']}`（{f['line_count']} 行）" for f in detail['files']] + ['']

    def source(citation):
        label = f"{citation['path']} L{citation['start_line']}–L{citation['end_line']}"
        if citation.get('id'):
            label = f"[{citation['id']}] " + label
        if citation.get('review_id'):
            side = '修改前' if citation['side'] == 'old' else '修改后'
            return label + f"（审阅 {citation['review_id']} · {side}）"
        return f"[{label}]({citation['url']})" if citation.get('url') else label

    def generation_info(data):
        if not data:
            return []
        label = lambda value: '未返回' if value is None else str(value)
        result = ([f"回答用量 · {len(data['calls'])} 次模型调用", ''] if not data['chunk_count'] else
                  [f"检索片段：{data['chunk_count']}；上下文：{data['context_chars']} 字符；调用：{len(data['calls'])} 次。", ''])
        for call in data['calls']:
            purpose = {'lookup_request': '补查请求', 'rewrite': '检索词改写', 'answer': '回答', 'guide': '阅读建议', 'chat': '回答'}.get(call['purpose'], '模型')
            result += [f"- {purpose}：输入 {label(call['input_tokens'])} / 输出 {label(call['output_tokens'])} Token；缓存命中 {label(call['cache_read_tokens'])} Token。"]
        return result + ['', *data.get('warnings', []), '']

    if detail['guide']:
        lines += ['## 阅读顺序', '']
        for index, step in enumerate(detail['guide'].get('steps', []), 1):
            lines += [f"### {index}. {step['title']}", '', step['reason'], '', source(step['citation']), '']
            if index - 1 in learning.get('completed', []):
                lines += ['阅读状态：已完成', '']
        if detail['guide'].get('insufficient'):
            lines += ['当前已读取资料不足以形成完整阅读顺序。', '']
        lines += generation_info(detail['guide'].get('generation'))
    lines += ['## 对话记录', '']
    for kind, message in _activity(detail['messages'], reviews):
        if kind == 'review':
            lines += ['### 代码审阅', '', message['purpose'], '', message['summary'], '']
            if message.get('check_outcome') == 'insufficient':
                lines += ['源码路径核对 · 证据不足', '']
            for finding in message['findings']:
                loc = finding['location']
                label = '人工意见' if finding.get('source') == 'manual' else finding['severity']
                lines += [f"- [{label}] {finding['title']} · `{loc['path']}` L{loc['start_line']}"]
            lines.append('')
            continue
        title = '提问' if message['role'] == 'user' else f"回答（第 {message.get('version', 1)} 版，最新）"
        lines += ['### ' + title, '', message['content'], '']
        if message['citations']:
            lines += [f'- {source(c)}' for c in message['citations']] + ['']
        lines += generation_info(message.get('generation'))
    if learning.get('notes'):
        lines += ['## 学习笔记', '']
        for note in learning['notes']:
            if note.get('path'):
                lines += [f"文件：`{note['path']}`", '']
            lines += [note['text'], '']
    return '\n'.join(lines)
