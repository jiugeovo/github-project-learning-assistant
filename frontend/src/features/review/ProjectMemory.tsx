import { useEffect, useRef, useState } from 'react';
import { ArrowUpRight, Bookmark, BookmarkCheck, Trash2, X } from 'lucide-react';
import { errorMessage } from '../../api';
import { reviewApi } from './api';
import { contextLabels, outcomeLabels } from './types';
import type { Location, MemoryAction, MemoryMatch, ProjectMemory, Review } from './types';
import type { ReviewSession } from './useReviewSession';
import './project-memory.css';

type RememberProps = {remembered: boolean; basis: string; dirty: boolean; busy: boolean; onChange: MemoryAction};
const memoryLabel = (kind: ProjectMemory['kind']) => kind === 'false_positive' ? '误报' : outcomeLabels[kind];
const memoryChecks = {applies:'适用', not_applicable:'不适用', insufficient:'证据不足', unverified:'待核对'};

export function ProjectMemoryToggle({session}: {session: ReviewSession}) {
  return <label className="review-memory-toggle"><input type="checkbox" checked={session.useProjectMemory}
    disabled={session.busy} onChange={event => session.setUseProjectMemory(event.target.checked)}/>参考项目记忆</label>;
}

export function ReviewMemoryUse({review, onSource}: {review: Review; onSource: (location: Location) => void}) {
  const context = review.memory_context;
  if (!context) return null;
  if (!context.enabled) return <p className="review-memory-state">项目记忆已关闭</p>;
  if (!context.entries.length) return <p className="review-memory-state">项目记忆已开启，本批无匹配</p>;
  return <details className="review-memory-use">
    <summary>本次审阅的项目记忆 · {context.entries.length} 条</summary>
    {context.entries.map(entry => {
      const check = review.result?.memory_checks?.find(item => item.label === entry.label);
      return <article key={entry.id}>
        <strong>{entry.title}</strong>
        <p>历史结论 {memoryLabel(entry.kind)} · {entry.reason}</p>
        {check && <><p>本次核对 {memoryChecks[check.status]} · {check.reason}</p>
          {check.evidence.map(evidence => <button key={evidence.id} className="text-button" type="button" data-open-evidence
            onClick={() => onSource(evidence)}>{evidence.path} L{evidence.start_line}–{evidence.end_line}</button>)}
        </>}
      </article>;
    })}
  </details>;
}

export function RememberSource({remembered, basis, dirty, busy, onChange}: RememberProps) {
  const [reason, setReason] = useState('');
  const needsReason = !remembered && !basis.trim();
  return <div className="remember-source">
    {needsReason && <label>下次要核对什么<input maxLength={1000} value={reason} disabled={busy || dirty}
      onChange={event => setReason(event.target.value)} /></label>}
    <button type="button" className="text-button" disabled={busy || dirty || (needsReason && !reason.trim())}
      onClick={() => onChange(!remembered, needsReason ? reason.trim() : undefined)}>
      {remembered ? <BookmarkCheck size={15} /> : <Bookmark size={15} />}
      {remembered ? '移出项目记忆' : '记到本项目'}
    </button>
    {dirty ? <small>请先保存上面的修改</small> : remembered && <small role="status">已记到本项目</small>}
  </div>;
}

export function MemoryPreview({memories, busy, onSource, onOrigin}: {memories: MemoryMatch[]; busy: boolean;
  onSource: (memory: MemoryMatch, location: Location) => void; onOrigin: (memory: MemoryMatch) => void}) {
  return <section className="project-memory-preview" aria-label="项目记忆预览">
    <div className="memory-heading"><Bookmark size={15} /><h3>项目记忆预览</h3><span>{memories.length} 条候选</span></div>
    {memories.length === 0 ? <p>本批改动没有匹配的项目记忆。</p> : <>
      <p>按本批改动和关联源码选出，仅供本地预览。</p>
      {memories.map(m => {
        const id = `memory-${m.review_id}-${m.finding_id}-${m.recheck_snapshot_id ?? 'feedback'}`;
        return <article key={id} id={id} data-reading-anchor tabIndex={-1}>
          <header><span>{memoryLabel(m.kind)}</span>
            <button type="button" className="finding-title" data-open-evidence aria-controls="review-inspector"
              onClick={() => onSource(m,m.matches[0])}>{m.title}</button></header>
          <p><b>当时的依据</b>　{m.reason}</p>
          <p><b>原触发条件</b>　{m.trigger}</p>
          <b>为什么选中</b>
          <ul>{m.matches.map(hit => <li key={`${hit.kind}-${hit.path}-${hit.start_line}`}>
            {hit.kind === 'change' ? '本批修改' : `本批的${contextLabels[hit.kind] || '关联证据'}涉及`}
            <button type="button" className="text-button" disabled={busy} data-open-evidence onClick={() => onSource(m,hit)}>
              {hit.path}{hit.symbol && <> · {hit.symbol}</>} L{hit.start_line}{hit.end_line !== hit.start_line && `–${hit.end_line}`}{hit.side === 'old' && '（修改前）'}
            </button>，原意见也引用了{hit.symbol ? '这处定义' : '这个文件'}。
          </li>)}</ul>
          {m.source_available
            ? <button type="button" className="text-button" data-open-evidence onClick={() => onOrigin(m)}>{m.recheck_snapshot_id ? '查看原复查依据' : '查看原意见'}<ArrowUpRight size={13} /></button>
            : <small className="memory-source-deleted">来源对话已删除</small>}
        </article>;
      })}
    </>}
  </section>;
}

export function ProjectMemoryManager({session, onClose}: {session: ReviewSession; onClose: () => void}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const [memories, setMemories] = useState<ProjectMemory[] | null>(null);
  const [loadError, setLoadError] = useState('');
  const [targetId, setTargetId] = useState<number | null>(null);
  const [attempted, setAttempted] = useState(false);
  const {navigationBusy, error} = session;

  useEffect(() => {
    const element = dialog.current;
    if (element && !element.open) element.showModal();
    let active = true;
    void reviewApi.memories().then(result => {
      if (active) setMemories(result.memories);
    }).catch(cause => {
      if (active) setLoadError(errorMessage(cause));
    });
    return () => {active = false;};
  }, []);

  async function confirmDelete(memory: ProjectMemory) {
    setAttempted(true);
    if (await session.deleteProjectMemory(memory)) {
      setMemories(list => list?.filter(item => item.id !== memory.id) ?? null);
      setTargetId(null);
      requestAnimationFrame(() => closeButton.current?.focus());
    }
  }

  return <dialog ref={dialog} className="review-delete-dialog project-memory-manager" aria-labelledby="project-memory-title"
    aria-busy={navigationBusy} onClose={onClose} onCancel={event => {if (navigationBusy) event.preventDefault();}}>
    <header><h2 id="project-memory-title">项目记忆</h2>
      <button ref={closeButton} type="button" aria-label="关闭项目记忆" disabled={navigationBusy} onClick={() => dialog.current?.close()}><X size={19}/></button>
    </header>
    {loadError ? <p role="alert" className="review-message error">{loadError}</p>
      : !memories ? <p role="status">正在读取项目记忆…</p>
      : !memories.length ? <p>暂未保存项目记忆。</p>
      : <ul>{memories.map(memory => <li key={memory.id}>
        <div className="memory-record-head"><strong>{memory.title}</strong>
          <button type="button" className="review-chat-delete" title="删除项目记忆" aria-label={'删除项目记忆 ' + memory.title}
            disabled={navigationBusy} onClick={() => {setTargetId(memory.id);setAttempted(false);}}><Trash2 size={16}/></button>
        </div>
        <small>{memory.project} · {memoryLabel(memory.kind)}</small>
        <p>{memory.reason}</p>
        {!memory.source_available && <small className="memory-source-deleted">来源对话已删除</small>}
        {targetId === memory.id && <div className="memory-delete-confirmation">
          <p>确定永久删除这条项目记忆？</p>
          {attempted && error && <p role="alert" className="review-message error">{error}</p>}
          <div className="review-delete-actions">
            <button type="button" disabled={navigationBusy} onClick={() => setTargetId(null)}>取消</button>
            <button type="button" className="review-delete-confirm" disabled={navigationBusy} onClick={() => void confirmDelete(memory)}>删除项目记忆</button>
          </div>
        </div>}
      </li>)}</ul>}
  </dialog>;
}
