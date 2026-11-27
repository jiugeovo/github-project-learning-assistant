"""Public snapshot shapes and Markdown for both new and restored reviews."""
from .review import prepare_batches
from .review_recheck import OUTCOME_LABELS


def public_snapshot(snapshot, batches=None):
    if batches is None:
        batches = prepare_batches(snapshot)
    contexts = snapshot.get('context_batches', [{} for _ in batches])
    return {k: snapshot[k] for k in ('id', 'repo_path', 'scope', 'base_commit', 'target_commit', 'fingerprint', 'created_at')} | {
        'files': [{k: f.get(k) for k in ('path', 'old_path', 'status', 'skipped', 'diff')} for f in snapshot['files']],
        'batches': [{k: b[k] for k in ('paths', 'unit_count')} | {
            'context': [{k: e[k] for k in ('id', 'path', 'side', 'start_line', 'end_line', 'kind')}
                        for e in contexts[i].get('evidence', [])],
            'symbols': contexts[i].get('symbols', []), 'context_omitted': contexts[i].get('omitted_candidates', 0)}
                    for i, b in enumerate(batches)], 'batch_count': len(batches),
        'uncovered': snapshot.get('uncovered', []), 'options': snapshot['options'],
        'untracked_paths': snapshot.get('untracked_paths', []), 'context_summary': snapshot.get('context_summary'),
        'recheck_of': snapshot.get('recheck_of')}


def feedback_label(finding):
    if finding['decision'] == 'dismissed':
        return {'false_positive': '误报', 'deferred': '暂不处理'}.get(finding.get('dismiss_reason'), '已忽略（原因未分类）')
    return '已接受' if finding['decision'] == 'accepted' else '待核对'


def export_review(detail):
    snapshot, result = detail['snapshot'], detail.get('result') or {}
    lines = ['# 本地代码审阅', '', f"仓库 `{snapshot['repo_path']}`", f"范围 {snapshot['scope']}",
             f"基准 `{snapshot['base_commit']}`", f"目标指纹 `{snapshot['fingerprint']}`", f"模型 {detail['model']}",
             f"状态 {detail['status']}", f"改动目的 {detail['purpose']}", '']
    mode = snapshot['options'].get('context_mode', 'direct')
    modes = {'direct': 'M1 直接审阅', 'crossfile': 'M2 跨文件审阅', 'agent': 'M3 快照补读'}
    lines += ['审阅方式 ' + modes.get(mode, mode), '']
    if error := detail.get('error'):
        lines += [f"审阅未完成 · {error['message']}（{error['code']}）", '']
    if snapshot.get('recheck_of'):
        origin = snapshot['recheck_of']
        lines += [f"来自原意见 {origin['review_id']}/{origin['finding_id']} · {origin['title']}", '']
    memory_context = detail.get('memory_context')
    if memory_context:
        entries = memory_context['entries']
        state = f"开启，匹配 {len(entries)} 条" if memory_context['enabled'] else '关闭'
        lines += [f'项目记忆 {state}', '']
        checks = {check['label']: check for check in result.get('memory_checks', [])}
        statuses = {'applies': '适用', 'not_applicable': '不适用', 'insufficient': '证据不足', 'unverified': '待核对'}
        for entry in entries:
            lines += [f"- {entry['label']} {entry['title']}（记忆 #{entry['id']} · {entry['updated_at']}）",
                      f"  - 保存时的理由 {entry['reason']}"]
            check = checks.get(entry['label'])
            if check:
                lines += [f"  - 本次核对 {statuses[check['status']]} · {check['reason']}"]
                lines += [f"  - 当前证据 `{e['path']}` {e['side']} L{e['start_line']}–L{e['end_line']}" for e in check['evidence']]
        if entries:
            lines.append('')
    exploration = result.get('exploration')
    actions = exploration['actions'] if exploration else detail.get('read_steps', [])
    if exploration or actions:
        lines += [f'## 取证记录 · {len(actions)} 个动作', '']
        for i, action in enumerate(actions, 1):
            tool = '搜索' if action['tool'] == 'search_code' else '读行'
            side = {'old': '修改前', 'new': '修改后'}.get(action.get('side'), '')
            if action['status'] == 'rejected':
                description = f'{tool} · 未获有效结果'
            elif action['tool'] == 'search_code':
                description = f"搜索{side}源码 · {action['matches']} 处匹配"
            else:
                description = f"{action['evidence_id']} · {side} `{action['path']}` L{action['start_line']}–L{action['end_line']}"
            lines.append(f'{i}. {description}')
        if exploration:
            lines.append('模型结束取证' if exploration['stop_reason'] == 'model_finished' else '取证轮次已用完')
        lines.append('')
    if result:
        if snapshot['target_commit']:
            lines += [f"目标提交 `{snapshot['target_commit']}`", '']
        coverage = result['coverage']
        omitted = snapshot['batches'][detail['batch_index']].get('context_omitted', 0)
        if omitted:
            lines += [f'本批补充预算未纳入 {omitted} 个检索候选。', '']
        lines += [f"批次 {coverage['batch_index'] + 1}/{coverage['batch_count']}，本次仅覆盖 {coverage['unit_count']} 段修改。", '', result['summary'], '']
        if result['simulated']:
            lines += ['离线演练，不代表真实缺陷判断。', '']
        for call in result['calls']:
            input_tokens = call['input_tokens'] if call['input_tokens'] is not None else '未返回'
            output_tokens = call['output_tokens'] if call['output_tokens'] is not None else '未返回'
            lines += [f"调用耗时 {call['duration_ms']} ms。输入 {input_tokens} / 输出 {output_tokens} Token。", '']
        if checked := result.get('behavior_check'):
            outcomes = {'matches': '符合预期', 'mismatch': '不符', 'insufficient': '证据不足'}
            lines += ['## 源码路径核对', '', checked['scenario'], '']
            for step in checked['steps']:
                refs = '、'.join(f"{e['id']} {e['side']} `{e['path']}` L{e['start_line']}–{e['end_line']}"
                                for e in step['evidence'])
                lines.append(f"- {step['operation']} → {step['value']}（{refs}）")
            lines += ['', '预期 ' + checked['expected'], '静态推断 ' + checked['actual'],
                      '判定 ' + outcomes[checked['outcome']], '']
        if coverage.get('context'):
            lines += ['## 跨文件证据', '']
            lines += [f"- `{e['path']}` {e['side']} L{e['start_line']}–L{e['end_line']}，{e['kind']}" for e in coverage['context']]
            lines.append('')
        for f in result['findings']:
            loc = f['location']
            label = '人工意见' if f.get('source') == 'manual' else f['severity']
            location = f"L{loc['start_line']}"
            if loc['end_line'] != loc['start_line']:
                location += f"–L{loc['end_line']}"
            lines += [f"## [{label}] {f['title']}", '', f"位置 `{loc['path']}` {loc['side']} {location}",
                      f"触发条件 {f['trigger']}", f"影响 {f['impact']}"]
            if f['explanation']:
                lines.append(f"说明 {f['explanation']}")
            if f['suggestion']:
                lines.append(f"建议 {f['suggestion']}")
            lines += [f"人工反馈 {feedback_label(f)} {f['note']}", '']
            lines += [f"- `{e['path']}` {e['side']} L{e['start_line']}–L{e['end_line']}" for e in f['evidence']]
            lines.append('')
            for record in f.get('rechecks', []):
                lines.append(f"- 复查 {record['created_at']} · 快照 {record['fingerprint'][:12]} · {OUTCOME_LABELS[record['outcome']]} {record['note']}")
    skipped = [f for f in snapshot['files'] if f['skipped']]
    if skipped or snapshot['uncovered']:
        lines += ['', '## 未覆盖内容', '']
        lines += [f"- `{f['path']}` — {f['skipped']}" for f in skipped]
        lines += [f"- `{f['path']}` — {f['reason']}" for f in snapshot['uncovered']]
    return '\n'.join(lines) + '\n'
