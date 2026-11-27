import { ChevronDown, History } from 'lucide-react';
import { outcomeLabels, statuses } from './types';
import type { ConversationStep } from './types';
import type { ReviewSession } from './useReviewSession';

const time = new Intl.DateTimeFormat('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'});
function label(step: ConversationStep) {
  if (step.kind === 'preview') return '改动预览';
  if (step.kind === 'recheck') return '原意见复查 · ' + outcomeLabels[step.outcome];
  return (step.kind === 'followup' ? '修改后复审' : '代码审阅') + ` · 第 ${step.batch_index + 1} 批 · ${statuses[step.status]}`;
}

export function ConversationHistory({session}: {session: ReviewSession}) {
  const {conversation,review,snapshot,inspection} = session;
  if (!conversation?.steps.length) return null;
  const activeId = (inspection?.tab === 'basis' && inspection.origin?.reviewId === review?.id ? inspection.origin?.recheckId : undefined)
    ?? review?.id ?? snapshot?.id;
  return <details className="chat-steps" key={conversation.id}>
    <summary><History size={14}/>本对话记录 <span>{conversation.steps.length}</span><ChevronDown size={13}/></summary>
    <ol>{conversation.steps.map(step => <li key={step.kind + step.id}>
      <button type="button" disabled={session.navigationBusy} data-open-evidence={step.kind === 'recheck' || undefined}
        aria-current={activeId === step.id ? 'step' : undefined} onClick={() => session.openStep(step)}>
        <span>{label(step)}</span><time dateTime={step.created_at}>{time.format(new Date(step.created_at))}</time>
      </button>
    </li>)}</ol>
  </details>;
}
