import { ArrowUpRight, ChevronDown, Files, GitBranch } from 'lucide-react';
import { contextLabels, modeNames } from './types';
import { MemoryPreview } from './ProjectMemory';
import type { ReviewSession } from './useReviewSession';

export function ReviewMaterials({session}: {session: ReviewSession}) {
  const {snapshot, batch, review, busy, inspect, inspectMemory} = session;
  if (!snapshot) return null;
  const current = snapshot.batches[batch];
  const context = current?.context || [];
  const changedSymbols = current?.symbols || [];
  return <div className="review-materials">
    {!review && current?.memory_matches && <MemoryPreview memories={current.memory_matches} busy={busy}
      onSource={(m,location) => inspectMemory(m,'source',location)} onOrigin={m => inspectMemory(m,'basis')} />}
    <div className="material-actions">
      <button type="button" data-open-evidence className="material-diff" onClick={() => inspect({tab:'diff'})}><Files size={15} />查看代码差异 · {snapshot.files.length} 个文件</button>
      <span>{current && `第 ${batch + 1}/${snapshot.batch_count} 批 · ${current.unit_count} 段修改`}</span>
    </div>
    <details className="review-version"><summary>快照版本</summary>
      <p>{modeNames[snapshot.options.context_mode || 'direct']} · 基准 {snapshot.base_commit.slice(0,8)}{snapshot.target_commit && ' → ' + snapshot.target_commit.slice(0,8)}</p>
      <p>指纹 <code>{snapshot.fingerprint.slice(0,12)}</code>{!!current?.paths.length && ' · 本批 ' + current.paths.join('、')}</p>
    </details>
    {(snapshot.options.context_mode === 'crossfile' || snapshot.options.context_mode === 'agent') && <details className="review-context">
      <summary><span><GitBranch size={14} />跨文件证据 <b>{context.length}</b></span><ChevronDown size={13} /></summary>
      <p className="review-context-symbols">{changedSymbols.length ? changedSymbols.map(symbol => symbol.qualified).join('、') : '本批未定位到可关联的函数或类型定义'}</p>
      <p>已索引 {snapshot.context_summary?.indexed_files || 0} 个文件，跳过 {snapshot.context_summary?.skipped_count || 0} 个。词法候选需核对实际调用关系。</p>
      {!!snapshot.batches[batch]?.context_omitted && <p>另有 {snapshot.batches[batch].context_omitted} 个候选超过本批补充预算，未纳入本次审阅。</p>}
      <div className="review-context-links">{context.map(e => <button type="button" key={e.id} disabled={busy} data-open-evidence onClick={() => inspect({tab:'source',location:e})}>
        <span>{contextLabels[e.kind] || e.kind}</span><code>{e.path}</code><small>L{e.start_line}–{e.end_line}</small><ArrowUpRight size={12} />
      </button>)}</div>
    </details>}
  </div>;
}
