import { useState } from 'react';
import { ArrowLeft, ArrowUpRight, ChevronDown, CircleAlert, CircleCheck, Download, FileCode2, ListChecks, LoaderCircle, MessageSquare, Plus, RefreshCw } from 'lucide-react';
import type { ReviewQuestion } from '../../types';
import { ExportLink } from '../../components/HostActions';
import { inEditor, openChatGPTUsage } from '../../workbenchHost';
import { FindingActions, decisionLabel } from './FindingRecheck';
import { ManualFindingDialog } from './ManualFindingDialog';
import { ReviewMemoryUse } from './ProjectMemory';
import { ReviewBehavior, ReviewTrace } from './ReviewBehavior';
import { pending, severityNames } from './types';
import type { ReviewSession } from './useReviewSession';

export function ReviewFindings({session, onAsk}: {session: ReviewSession; onAsk?: (question: ReviewQuestion) => void}) {
  const {review, snapshot, busy, pollError, checkFreshness, retryPoll, openReview, inspectFinding, feedback, createRecheck, setProjectMemory} = session;
  const [manualReviewId, setManualReviewId] = useState<string | null>(null);
  const result = review?.result;
  const checkedCount = result?.findings.filter(f => f.decision !== 'unreviewed').length || 0;
  const modelFindingCount = result?.findings.filter(f => f.source !== 'manual').length ?? 0;
  const needsEvidence = result?.behavior_check?.outcome === 'insufficient';

  return <section className="review-results" aria-label="审阅结果">
    <div className="review-result-heading"><h2><ListChecks size={16} />审阅结果{result && <span className="review-count">{result.findings.length}</span>}</h2>
      {review && <div className="review-result-tools">
        {review.status === 'succeeded' && result && <button type="button" className="manual-finding-button"
          aria-haspopup="dialog" disabled={busy} onClick={() => setManualReviewId(review.id)}><Plus size={15}/>添加人工意见</button>}
        <button type="button" className="review-icon-button" aria-label="检查代码是否变化" title="检查代码是否变化" disabled={busy} onClick={checkFreshness}><RefreshCw size={15} /></button>
        <ExportLink className="review-icon-button" aria-label="导出记录" title="导出记录"
          path={`/reviews/${review.id}/export`} filename="鉴微-审阅记录.md"><Download size={15}/></ExportLink>
      </div>}
    </div>
    <div className="review-results-body">
      {review && <ReviewMemoryUse review={review} onSource={location => session.inspect({tab:'source', location})}/>}
      {snapshot?.recheck_of && <button type="button" className="text-button" disabled={busy} onClick={() => openReview(snapshot.recheck_of!.review_id, snapshot.recheck_of!.finding_id)}><ArrowLeft size={13} />返回原意见 · {snapshot.recheck_of.title}</button>}
      {pollError && <p className="review-message error" role="alert">{pollError}<button type="button" className="text-button" onClick={retryPoll}>继续检查任务</button></p>}
      {pending(review) && <div className="review-code-placeholder"><LoaderCircle size={26} className="spin" /><h3>正在审阅当前批次</h3>{!inEditor && <p>结果会自动保存，刷新后可从最近审阅恢复。</p>}</div>}
      {review?.error && <div className="review-message error" role="alert">
        {review.error.message}
        {review.error.code === 'chatgpt_usage_limit' && <button type="button" className="text-button" onClick={() => void openChatGPTUsage().catch(() => {})}>管理 ChatGPT 用量</button>}
      </div>}
      {result && <>
        <div className="review-summary"><div className="review-summary-label">{needsEvidence ? <CircleAlert size={15}/> : <CircleCheck size={15}/>}<span>{needsEvidence ? '本批证据待核对' : '本批审阅完成'}</span><small>已核对 {checkedCount}/{result.findings.length}</small></div><p>{result.summary}</p></div>
        <ReviewBehavior result={result} onSource={location => session.inspect({tab: 'source', location})}/>
      </>}
      <ReviewTrace actions={result?.exploration?.actions ?? review?.read_steps ?? []} stop={result?.exploration?.stop_reason}
        onSource={location => session.inspect({tab: 'source', location})}/>
      {result && <>
        <details className="review-usage"><summary><span>{review?.model} · 第{result.coverage.batch_index + 1}/{result.coverage.batch_count}批 · {result.calls.length} 次调用</span><ChevronDown size={13} /></summary>
          <p>{result.coverage.unit_count} 段修改</p>
          {result.calls.map((call, i) => <p key={i}>耗时 {(call.duration_ms / 1000).toFixed(1)}秒 · 输入 {call.input_tokens ?? '未返回'} / 输出 {call.output_tokens ?? '未返回'} Token · 缓存命中 {call.cache_read_tokens ?? '未返回'}</p>)}
        </details>
        {result.coverage.remaining_batches > 0 && <p className="review-message warning">本次未审阅其余 {result.coverage.remaining_batches} 批，请选择对应批次分别审阅。</p>}
        {result.simulated && <p className="review-message warning">离线演练结果，不代表实际代码没有问题。</p>}
        {!modelFindingCount && !result.simulated && (needsEvidence
          ? <p className="review-message warning">证据不足，待核对 · {result.behavior_check?.actual}</p>
          : <div className="review-zero"><CircleCheck size={24} /><p>模型未报告问题</p><span>仅覆盖当前批次，仍需人工核对</span></div>)}
        {result.findings.map((f, index) => <article key={`${review?.id}-${f.id}`} id={`finding-${f.id}`} tabIndex={-1} data-reading-anchor
          className={`review-finding ${f.decision}`} data-selected={session.inspection?.origin?.findingId === f.id}
          onClick={event => {
            if ((event.target as Element).closest('button,a,input,select,textarea,summary,label,details') || window.getSelection()?.toString()) return;
            inspectFinding(f);
          }}>
          <div className="review-finding-heading">{f.source === 'manual'
            ? <span className="manual-finding-label">人工意见</span>
            : <span className={`severity ${f.severity}`}>{severityNames[f.severity]}优先级</span>}
            <span className="review-finding-number">#{index + 1}</span>{f.decision !== 'unreviewed' && <span className="review-decision">{decisionLabel(f.decision, f.dismiss_reason)}</span>}</div>
          <h3><button type="button" data-open-evidence className="finding-title" aria-controls="review-inspector"
            onClick={() => inspectFinding(f)}>{f.title}<ArrowUpRight size={15} /></button></h3>
          <button type="button" className="review-location" data-open-evidence onClick={() => inspectFinding(f)}><FileCode2 size={13} />{f.location.path} · {f.location.side === 'old' ? '修改前' : '修改后'} L{f.location.start_line}{f.location.end_line !== f.location.start_line && `–L${f.location.end_line}`}<ArrowUpRight size={13} /></button>
          <p className="review-impact">{f.impact}</p>
          {f.source === 'manual' ? <p className="manual-finding-trigger"><strong>触发条件</strong> {f.trigger}</p>
            : <details className="review-analysis"><summary>分析与修复建议<ChevronDown size={13} /></summary><dl><dt>触发条件</dt><dd>{f.trigger}</dd><dt>原因与证据</dt><dd>{f.explanation}</dd><dt>修复建议</dt><dd>{f.suggestion}</dd></dl></details>}
          <div className="review-evidence-links">{f.evidence.map(e => <button type="button" className="text-button" key={e.id} data-open-evidence onClick={() => inspectFinding(f,'source',e)}>{e.path} · {e.side === 'old' ? '修改前' : '修改后'} L{e.start_line}–{e.end_line}<ArrowUpRight size={11} /></button>)}</div>
          {onAsk && review && <button type="button" className="text-button" onClick={() => onAsk({review_id:review.id, finding_id:f.id, title:f.title})}><MessageSquare size={14}/>追问这条意见</button>}
          <FindingActions finding={f} busy={busy} onSave={(decision, note, reason) => feedback(f.id, decision, note, reason)}
            remembered={!!review?.remembered_sources?.[f.id]?.includes(review.snapshot_id)}
            onRemember={(remember, reason) => setProjectMemory(f.id, remember, undefined, reason)}
            onRecheck={sid => sid ? inspectFinding(f,'basis',f.location,sid) : createRecheck(f)} />
        </article>)}
      </>}
    </div>
    {review && manualReviewId === review.id && <ManualFindingDialog key={review.id} review={review} busy={busy}
      saveError={session.error} onSave={session.addManualFinding} onClose={() => setManualReviewId(null)}/>}
  </section>;
}
