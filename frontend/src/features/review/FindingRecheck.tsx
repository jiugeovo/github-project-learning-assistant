import { useState } from 'react';
import type { FormEvent } from 'react';
import { RotateCcw } from 'lucide-react';
import './finding-recheck.css';

import { outcomeLabels } from './types';
import type { Decision, DismissReason, MemoryAction, Outcome, Recheck, RecheckRecord } from './types';
import type { ReviewSession } from './useReviewSession';
import { ProjectMemoryToggle, RememberSource } from './ProjectMemory';

const changeLabels = {changed: '有改动', added: '已新增', removed: '已删除', unchanged: '内容相同', unavailable: '证据不全'};
const scopes = {worktree: '工作区', staged: '暂存区', branch: '分支'};
const reviewStatuses: Record<string, string> = {queued: '排队中', running: '处理中', succeeded: '已完成', failed: '失败', interrupted: '已中断'};

export function decisionLabel(decision: Decision, reason?: DismissReason) {
  if (decision === 'accepted') return '已接受';
  if (decision === 'unreviewed') return '待核对';
  if (reason === 'false_positive') return '误报';
  if (reason === 'deferred') return '暂不处理';
  return '已忽略（原因未分类）';
}

type FeedbackProps = {
  finding: {id: string; decision: Decision; dismiss_reason?: DismissReason; note: string; rechecks?: RecheckRecord[]};
  busy: boolean;
  onSave: (decision: Decision, note: string, reason?: DismissReason) => void;
  onRecheck: (snapshotId?: string) => void;
  remembered: boolean; onRemember: MemoryAction;
};

export function FindingActions({finding, busy, onSave, onRecheck, remembered, onRemember}: FeedbackProps) {
  const [note, setNote] = useState(finding.note);
  const records = finding.rechecks ?? [];
  return <>
    <label className="review-note"><span>核对备注</span>
      <input aria-label={`核对备注 ${finding.id}`} placeholder="写下理由（可选）" maxLength={1000}
        value={note} disabled={busy} onChange={event => setNote(event.target.value)} />
    </label>
    <div className="review-feedback" role="group" aria-label={`核对问题 ${finding.id}`}>
      <button type="button" aria-pressed={finding.decision === 'accepted'} disabled={busy} onClick={() => onSave('accepted', note)}>接受意见</button>
      <button type="button" aria-pressed={finding.decision === 'dismissed' && finding.dismiss_reason === 'false_positive'} disabled={busy} onClick={() => onSave('dismissed', note, 'false_positive')}>误报</button>
      <button type="button" aria-pressed={finding.decision === 'dismissed' && finding.dismiss_reason === 'deferred'} disabled={busy} onClick={() => onSave('dismissed', note, 'deferred')}>暂不处理</button>
      {finding.decision !== 'unreviewed' && <button type="button" disabled={busy} onClick={() => onSave('unreviewed', note)}>恢复待核对</button>}
      {note !== finding.note && <button type="button" disabled={busy} onClick={() => onSave(finding.decision, note, finding.dismiss_reason)}>保存备注</button>}
    </div>
    {finding.decision === 'dismissed' && finding.dismiss_reason === 'false_positive' &&
      <RememberSource remembered={remembered} basis={finding.note} dirty={note !== finding.note} busy={busy} onChange={onRemember} />}
    <div className="finding-recheck-entry">
      <button type="button" className="text-button" disabled={busy} data-open-evidence onClick={() => onRecheck()}><RotateCcw size={13} />复查这条意见</button>
      {records.length > 0 && <details><summary>复查记录（{records.length}）</summary>
        {[...records].reverse().map(record => <button type="button" disabled={busy} key={record.snapshot_id} data-open-evidence onClick={() => onRecheck(record.snapshot_id)}>
          {new Date(record.created_at).toLocaleString()} · {outcomeLabels[record.outcome]} · {record.fingerprint.slice(0, 8)}
        </button>)}
      </details>}
    </div>
  </>;
}

function FileComparison({file}: {file: Recheck['files'][number]}) {
  const [visible, setVisible] = useState(200);
  const lines = file.diff ? file.diff.split('\n') : [];
  return <>
    <p className="finding-recheck-path">{file.path}{file.path !== file.current_path && <> → {file.current_path}</>}</p>
    {lines.length > 0 && <>
      <p className="finding-recheck-caption">− 上次审阅的代码　+ 本次复查的代码</p>
      <pre className="review-diff finding-recheck-code" aria-label="两次代码的差异">{lines.slice(0, visible).map((line, index) =>
        <span key={index} className={line.startsWith('+') ? 'addition' : line.startsWith('-') ? 'deletion' : line.startsWith('@@') ? 'hunk' : ''}>{line || ' '}</span>)}</pre>
      {lines.length > visible && <button type="button" className="text-button" onClick={() => setVisible(visible + 200)}>继续查看差异</button>}
    </>}
    {file.reason && <p role="status">{file.reason} 请人工核对原触发条件。</p>}
    {file.state === 'changed' && !lines.length && <p>文件路径、换行或文件存在状态有变化。</p>}
    <details open={!lines.length} className="finding-recheck-excerpt">
      <summary>原意见引用 · {file.reference.path} · {file.reference.side === 'old' ? '原改动前' : '原改动后'} L{file.reference.start_line}–{file.reference.end_line}</summary>
      <pre>{file.excerpt.split('\n').map((line, index) => <span key={index}>{file.excerpt_start + index}　{line}{'\n'}</span>)}</pre>
    </details>
  </>;
}

export function RecheckEvidence({detail, session, editable}: {detail: Recheck; session: ReviewSession; editable: boolean}) {
  const {busy, modelAvailable, model, health, setProjectMemory} = session;
  const modelName = health?.mode === 'offline' ? '离线演练' : session.chatgptSelection?.model || model?.model || '当前模型';
  const provider = health?.mode === 'live' ? model?.source_name || model?.base_url : undefined;
  const remembered = !!session.review?.remembered_sources?.[detail.origin.finding_id]?.includes(detail.record.snapshot_id);
  const onRemember: MemoryAction = (remember, reason) => setProjectMemory(detail.origin.finding_id, remember, detail.record.snapshot_id, reason);
  const [fileIndex, setFileIndex] = useState(() => Math.max(0, detail.files.findIndex(file => file.state !== 'unchanged')));
  const [outcome, setOutcome] = useState(detail.record.outcome);
  const [note, setNote] = useState(detail.record.note);
  const [batch, setBatch] = useState(detail.batches.length === 1 ? String(detail.batches[0].index) : '');
  const selectedBatch = detail.batches.find(item => String(item.index) === batch);
  function save(event: FormEvent) {
    event.preventDefault();
    session.saveRecheck(detail, outcome, note);
  }
  return <section className="finding-recheck-detail" aria-label="已保存的复查">
    <h3>{detail.origin.title}</h3><p>原触发条件　{detail.origin.trigger}</p>
    <p className="finding-recheck-caption">{scopes[detail.scope]} · 原快照 {detail.original_fingerprint.slice(0, 8)} → 复查快照 {detail.record.fingerprint.slice(0, 8)} · {new Date(detail.record.created_at).toLocaleString()}</p>
    <div className="recheck-verdict"><strong>{outcomeLabels[detail.record.outcome]}</strong><p>{detail.record.note || '还没有填写复查依据。'}</p></div>
    <label>对照文件<select value={fileIndex} onChange={event => setFileIndex(Number(event.target.value))}>
      {detail.files.map((file, index) => <option key={file.path} value={index}>{file.current_path} · {changeLabels[file.state]}</option>)}
    </select></label>
    {detail.files[fileIndex] && <FileComparison file={detail.files[fileIndex]} key={fileIndex} />}
    {editable && <details className="recheck-edit"><summary>更新人工结论</summary><form onSubmit={save} className="finding-recheck-decision">
      <label>人工复查结论<select value={outcome} disabled={busy} onChange={event => setOutcome(event.target.value as Outcome)}>
        {Object.entries(outcomeLabels).map(([value, label]) => <option value={value} key={value}>{label}</option>)}
      </select></label>
      <label>复查依据<input value={note} maxLength={1000} disabled={busy} onChange={event => setNote(event.target.value)} placeholder="例如，用不存在的用户名测试，页面显示“用户不存在”" /></label>
      <div><button type="submit" className="primary-button" disabled={busy || (outcome === detail.record.outcome && note === detail.record.note)}>保存复查结论</button> <span role="status">已记录 · {outcomeLabels[detail.record.outcome]}</span></div>
    </form></details>}
    {editable && detail.record.outcome !== 'pending' && <RememberSource remembered={remembered} basis={detail.record.note}
      dirty={outcome !== detail.record.outcome || note !== detail.record.note} busy={busy} onChange={onRemember} />}
    {editable && <details className="finding-recheck-model"><summary>模型复审{detail.reviews.length > 0 && `（${detail.reviews.length} 条记录）`}</summary>
      {detail.reviews.map(child => <button className="text-button" type="button" disabled={busy} key={child.id} onClick={() => session.openReview(child.id)}>查看第 {child.batch_index + 1} 批复审 · {reviewStatuses[child.status] ?? child.status}</button>)}
      {detail.batches.length > 0 ? <>
        <label>当前相关批次<select value={batch} disabled={busy} onChange={event => setBatch(event.target.value)}>
          <option value="" disabled>选择要复审的批次</option>
          {detail.batches.map(item => <option key={item.index} value={item.index}>第 {item.index + 1} 批 · {item.paths.join('、')}</option>)}
        </select></label>
        {!!selectedBatch?.context_paths.length && <p>关联证据　{selectedBatch.context_paths.join('、')}</p>}
        <ProjectMemoryToggle session={session}/>
        {provider && <p className="finding-recheck-caption">点击后将原问题、本批改动、关联证据{session.useProjectMemory ? '和匹配的项目记忆' : ''}{detail.context_mode === 'agent' ? '及按需补读的快照源码' : ''}发送到 {provider}，{detail.context_mode === 'agent' ? '最多 3 次模型请求' : '调用一次'}。</p>}
        <button className="text-button" type="button" disabled={busy || !modelAvailable || !selectedBatch} onClick={() => session.start(detail.record.snapshot_id, Number(batch), detail.purpose)}>用{modelName}复审所选批次</button>
      </> : <p>本次 Git 差异中没有包含这些文件的可审批次。可按上面的代码对照记录人工结论。</p>}
    </details>}
  </section>;
}
