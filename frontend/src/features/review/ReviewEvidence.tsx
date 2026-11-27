import { useEffect, useState } from 'react';
import type { RefObject } from 'react';
import { ChevronDown, ExternalLink, FileCode2, PanelRightClose, ShieldCheck } from 'lucide-react';
import { errorMessage } from '../../api';
import { EditorSourceButton } from '../../components/HostActions';
import { inEditor, workbenchLink } from '../../workbenchHost';
import { reviewApi, reviewSourcePath } from './api';
import { decisionLabel, RecheckEvidence } from './FindingRecheck';
import { ReviewSourceLines, useReviewSource } from './ReviewSource';
import { outcomeLabels } from './types';
import type { EvidenceSelection, EvidenceTab, Finding, Location, Recheck, Snapshot } from './types';
import type { ReviewSession } from './useReviewSession';

function DiffEvidence({snapshot, initialPath}: {snapshot: Snapshot; initialPath: string}) {
  const [selectedPath, setSelectedPath] = useState(initialPath);
  const [visibleDiffLines, setVisibleDiffLines] = useState(300);
  const file = snapshot.files.find(f => f.path === selectedPath);
  const lines = file?.diff.split('\n') || [];
  return <div className="review-diff-panel">
    <div className="review-file-toolbar"><FileCode2 size={16} /><select aria-label="查看变更文件" value={selectedPath} onChange={e => {setSelectedPath(e.target.value); setVisibleDiffLines(300);}}>
      {!snapshot.files.length && <option value="">没有变更文件</option>}
      {snapshot.files.map(f => <option key={f.path} value={f.path}>{f.status} · {f.path}{f.skipped ? ' · 跳过' : ''}</option>)}
    </select></div>
    {file?.old_path !== file?.path && <p className="review-code-note">{file?.old_path} → {file?.path}</p>}
    {file?.skipped ? <div className="review-code-placeholder"><FileCode2 size={28} /><h3>此文件已跳过</h3><p>{file.skipped}</p></div> : <pre className="review-diff" aria-label="代码差异">
      {lines.slice(0, visibleDiffLines).map((line, i) => <span key={i} className={line.startsWith('+') ? 'addition' : line.startsWith('-') ? 'deletion' : line.startsWith('@@') ? 'hunk' : ''}>{line || ' '}</span>)}
    </pre>}
    {lines.length > visibleDiffLines && <button type="button" className="review-load-more" onClick={() => setVisibleDiffLines(n => n + 300)}>继续显示差异 · 剩余 {lines.length - visibleDiffLines} 行<ChevronDown size={13} /></button>}
    {!!snapshot.untracked_paths?.length && !snapshot.options.include_untracked && <details className="review-skipped"><summary>{snapshot.untracked_paths.length} 个未跟踪文件未纳入<ChevronDown size={13} /></summary><p>勾选“包含未跟踪文件”后重新预览可将它们纳入。</p><ul>{snapshot.untracked_paths.map(p => <li key={p}>{p}</li>)}</ul></details>}
    {(snapshot.files.some(f => f.skipped) || snapshot.uncovered.length > 0) && <details className="review-skipped"><summary>未覆盖内容及原因<ChevronDown size={13} /></summary><ul>
      {snapshot.files.filter(f => f.skipped).map(f => <li key={f.path}><code>{f.path}</code> — {f.skipped}</li>)}
      {snapshot.uncovered.map((f, i) => <li key={i}><code>{f.path}</code> — {f.reason}</li>)}
    </ul></details>}
    <div className="review-code-footer"><span><ShieldCheck size={12} />固定快照</span><span>修改前 <i className="deletion-key" /> / 修改后 <i className="addition-key" /></span></div>
  </div>;
}

function SourceEvidence({sid, rid, location}: {sid: string; rid?: string; location: Location}) {
  const {source, error} = useReviewSource(sid, rid, location);
  const [sourceExtra, setSourceExtra] = useState(8);
  if (error) return <p role="alert">{error}</p>;
  if (!source) return <p role="status">正在读取快照源码…</p>;
  const sourceStart = Math.max(1, location.start_line - sourceExtra);
  const sourceEnd = Math.min(source.line_count, location.end_line + sourceExtra);
  return <section className="review-source-panel" aria-label="审阅源码证据">
    <div className="review-source-heading"><FileCode2 size={15} /><span>{source.path}</span><b>{source.side === 'old' ? '修改前' : '修改后'}</b></div>
    <ReviewSourceLines content={source.content} start={sourceStart} end={sourceEnd} range={location} />
    {(sourceStart > 1 || sourceEnd < source.line_count) && <button type="button" className="review-load-more" onClick={() => setSourceExtra(n => n + 40)}>前后多显示 40 行<ChevronDown size={13} /></button>}
    <div className="review-code-footer"><span>快照 {source.fingerprint.slice(0, 8)}</span><span>L{location.start_line}–{location.end_line} / {source.line_count} 行</span>
      <EditorSourceButton path={reviewSourcePath(sid, rid, location)} line={location.start_line}/></div>
  </section>;
}

function OriginalBasis({session, selection}: {session: ReviewSession; selection: EvidenceSelection}) {
  const origin = selection.origin!;
  const {reviewId, findingId, recheckId} = origin;
  const local = session.review?.id === reviewId;
  const finding = local ? session.review?.result?.findings.find(f => f.id === findingId) : undefined;
  const [remoteFinding, setRemoteFinding] = useState<Finding>();
  const [fetched, setFetched] = useState<Recheck>();
  const [error, setError] = useState('');
  const saved = selection.savedRecheck;
  useEffect(() => {
    let current = true;
    async function read() {
      if (saved) return;
      if (recheckId) {
        const r = await reviewApi.recheck(reviewId, findingId, recheckId);
        if (current) setFetched(r);
      } else if (!local) {
        const r = await reviewApi.detail(reviewId);
        const f = r.result?.findings.find(item => item.id === findingId);
        if (!f) throw new Error('找不到这条原意见。');
        if (current) setRemoteFinding(f);
      }
    }
    void read().catch(cause => {if (current) setError(errorMessage(cause));});
    return () => {current=false;};
  }, [reviewId,findingId,recheckId,local,saved]);
  const detail = saved || fetched;
  const opinion = finding || remoteFinding;
  const memory = session.snapshot?.batches[session.batch]?.memory_matches?.find(m => m.review_id === reviewId && m.finding_id === findingId && !m.recheck_snapshot_id);
  const link = workbenchLink(`#review/${reviewId}/findings/${findingId}${recheckId ? '/rechecks/' + recheckId : ''}`);
  return <section className="source-basis" aria-label="原复查依据">
    {finding && (finding.rechecks?.length ?? 0) > 1 && <label>复查版本<select value={recheckId} disabled={session.busy}
      onChange={e => session.inspectFinding(finding,'basis',selection.location,e.target.value)}>
      {finding.rechecks!.map(record => <option value={record.snapshot_id} key={record.snapshot_id}>{new Date(record.created_at).toLocaleString()} · {outcomeLabels[record.outcome]}</option>)}</select></label>}
    {error ? <p role="alert">{error}</p> : detail ? <RecheckEvidence detail={detail} session={session} editable={local} /> :
      !recheckId && opinion ? <><h3>{opinion.title}</h3><p>原触发条件　{opinion.trigger}</p>
        <div className="recheck-verdict"><strong>{decisionLabel(opinion.decision,opinion.dismiss_reason)}</strong><p>{opinion.note || memory?.reason || '原意见未填写人工备注。'}</p></div>
        {!opinion.rechecks?.length && <p>这条意见尚无已保存的复查记录。</p>}</> : <p role="status">正在读取原依据…</p>}
    {!local && <a {...link} target={inEditor ? undefined : '_blank'} rel="noreferrer" className="basis-permalink">在原审阅中打开<ExternalLink size={13} /></a>}
  </section>;
}

export function ReviewInspector({session, onClose, closeRef}: {session: ReviewSession; onClose: () => void; closeRef: RefObject<HTMLButtonElement | null>}) {
  const {inspection: selection, snapshot, review, batch, inspect} = session;
  if (!selection || !snapshot) return null;
  const {tab, location, origin} = selection;
  const tabs: [EvidenceTab,string][] = [];
  if (location) tabs.push(['source','源码证据']);
  if (origin) tabs.push(['basis','原复查依据']);
  tabs.push(['diff','代码差异']);
  const finding = origin && review?.result?.findings.find(f => f.id === origin.findingId);
  const firstPath = snapshot.batches[batch]?.paths[0] || snapshot.files[0]?.path || '';
  return <aside className="review-inspector" id="review-inspector" aria-label="当前证据" onKeyDown={e => {
    if (e.key === 'Escape' && !e.defaultPrevented) {e.preventDefault(); onClose();}
  }}>
    <header><h2>当前证据</h2><button ref={closeRef} type="button" onClick={onClose} aria-label="收起证据"><PanelRightClose size={16}/>收起</button></header>
    <div className="inspector-tabs" role="group" aria-label="证据视图">
      {tabs.map(([key,label]) => <button type="button" key={key} aria-pressed={tab === key} onClick={() => inspect({...selection,tab:key})}>{label}</button>)}
    </div>
    <div className="inspector-scroll" key={tab + (origin?.findingId || '')}>
      {session.error && <p className="review-message error" role="alert">{session.error}</p>}
      {tab === 'source' && location && <>
        <SourceEvidence key={[snapshot.id, location.path,location.side,location.start_line,location.end_line].join('/')} sid={snapshot.id} rid={review?.id} location={location}/>
        {!!finding?.evidence.length && <div className="inspector-references"><h3>原意见的引用</h3>{finding.evidence.map(e =>
          <button type="button" className="text-button" key={e.id} onClick={() => inspect({...selection,location:e})}>{e.path} · {e.side === 'old' ? '修改前' : '修改后'} L{e.start_line}–{e.end_line}</button>)}</div>}
      </>}
      {tab === 'basis' && origin && <OriginalBasis key={[origin.reviewId,origin.findingId,origin.recheckId].join('/')} session={session} selection={selection}/>}
      {tab === 'diff' && <DiffEvidence key={snapshot.id + '/' + batch} snapshot={snapshot} initialPath={firstPath}/>}
    </div>
  </aside>;
}
