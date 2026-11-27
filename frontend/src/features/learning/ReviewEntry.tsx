import { ArrowUpRight, GitPullRequest } from 'lucide-react';
import type { ReviewQuestion } from '../../types';
import { severityNames, statuses } from '../review/types';
import type { ProjectReviewEntry, ProjectReviewTarget } from '../review/types';

export function ReviewEntry({entry, onOpen, onAsk}: {
  entry: ProjectReviewEntry;
  onOpen: (target: ProjectReviewTarget) => void;
  onAsk: (question: ReviewQuestion) => void;
}) {
  return <article className="project-review-entry" aria-label="代码审阅记录">
    <header>
      <GitPullRequest size={17}/><strong>代码审阅</strong>
      <span>{entry.simulated ? '离线演练' : entry.check_outcome === 'insufficient' ? '证据不足' : statuses[entry.status]}</span>
      <button type="button" className="text-button" onClick={() => onOpen({reviewId: entry.id})}>打开记录<ArrowUpRight size={13}/></button>
    </header>
    {entry.purpose && <p className="review-entry-purpose">{entry.purpose}</p>}
    {entry.summary && <p>{entry.summary}</p>}
    {entry.error && <p role="alert">{entry.error.message}</p>}
    {!!entry.findings.length && <ul>{entry.findings.map(finding => <li key={finding.id}>
      <button type="button" className="project-review-evidence" onClick={() => onOpen({reviewId: entry.id, findingId: finding.id, location: finding.location})}>
        <strong>{finding.title}</strong>
        <small>{finding.source === 'manual' ? '人工意见' : `${severityNames[finding.severity]}优先级`} · {finding.location.path} L{finding.location.start_line}</small>
      </button>
      <button type="button" aria-label={`追问 ${finding.title}`} className="project-review-question"
        onClick={() => onAsk({review_id: entry.id, finding_id: finding.id, title: finding.title})}>追问</button>
    </li>)}</ul>}
  </article>;
}
