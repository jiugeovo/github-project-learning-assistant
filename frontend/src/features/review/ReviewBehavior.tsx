import { FileCode2 } from 'lucide-react';
import type { Location, ReadStep, ReadStop, Review } from './types';

export function ReviewTrace({actions, stop, onSource}: {
  actions: ReadStep[]; stop?: ReadStop; onSource: (location: Location) => void;
}) {
  if (!actions.length && !stop) return null;
  return <details className="review-analysis review-behavior">
    <summary>取证记录 · {actions.length} 个动作</summary>
    <ol>{actions.map((action, index) => {
      if (action.status === 'rejected') {
        return <li key={index}>{action.tool === 'search_code' ? '搜索' : '读行'} · 未获有效结果</li>;
      }
      const side = action.side === 'old' ? '修改前' : '修改后';
      if (action.tool === 'search_code') return <li key={index}>搜索{side}源码 · {action.matches} 处匹配</li>;
      return <li key={index}><button className="review-location" data-open-evidence type="button" onClick={() => onSource(action)}>
        <FileCode2 size={13}/>{action.evidence_id} · {side} {action.path} L{action.start_line}–{action.end_line}
      </button></li>;
    })}</ol>
    {stop && <p>{stop === 'model_finished' ? '模型结束取证' : '取证轮次已用完'}</p>}
  </details>;
}

export function ReviewBehavior({result, onSource}: {result: NonNullable<Review['result']>; onSource: (location: Location) => void}) {
  const check = result.behavior_check;
  if (!check) return null;
  const labels = {matches: '符合预期', mismatch: '发现不符', insufficient: '证据不足'};
  return <details className="review-analysis review-behavior">
    <summary>源码路径核对 · {labels[check.outcome]}</summary>
    <p>{check.scenario}</p>
    <ol>{check.steps.map((step, index) => <li key={index}>
      <span>{step.operation} → {step.value}</span>
      <div className="review-evidence-links">{step.evidence.map(e =>
        <button key={e.id} className="review-location" data-open-evidence type="button" onClick={() => onSource(e)}>
          <FileCode2 size={13}/>{e.id} · {e.path} L{e.start_line}–{e.end_line}
        </button>)}</div>
    </li>)}</ol>
    <p>预期　{check.expected}</p><p>静态推断　{check.actual}</p>
  </details>;
}
