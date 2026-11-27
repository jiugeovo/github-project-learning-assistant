import { LoaderCircle, Search } from 'lucide-react';
import { inEditor } from '../../workbenchHost';
import type { ReviewOptions, Scope } from './types';
import { modeNames } from './types';
import type { ReviewSession } from './useReviewSession';

export function ReviewSetup({session}: {session: ReviewSession}) {
  const {options, changeOptions, busy, submitting, preview} = session;
  const {repo_path: repoPath, scope, base_ref: baseRef, head_ref: headRef, include_untracked: includeUntracked, context_mode: contextMode} = options;
  return (
    <form className="review-setup" aria-label="审阅范围" onSubmit={event => {event.preventDefault(); preview();}}>
      {!inEditor && <h2>审阅范围</h2>}
      <label>本地 Git 仓库目录<input aria-label="本地 Git 仓库目录" value={repoPath} title={repoPath} placeholder="E:\codex\your-project"
        disabled={busy} readOnly={!!session.project?.repoPath} onChange={event => changeOptions({repo_path: event.target.value})} required />
        {session.project && !session.project.repoPath && <small>填写当前 GitHub 仓库在本机的克隆目录。</small>}</label>
      <label>改动范围<select aria-label="改动范围" value={scope} disabled={busy} onChange={event => changeOptions({scope: event.target.value as Scope})}>
        <option value="worktree">工作区 · 全部本地改动</option><option value="staged">暂存区 · 准备提交的改动</option><option value="branch">分支 · 对照共同基准</option>
      </select></label>
      <label>审阅方式<select aria-label="审阅方式" value={contextMode} disabled={busy} onChange={event => changeOptions({context_mode: event.target.value as ReviewOptions['context_mode']})}>
        <option value="direct">{modeNames.direct}</option><option value="crossfile">{modeNames.crossfile}</option>
        {(session.health?.review_source_tools || contextMode === 'agent') && <option value="agent">{modeNames.agent}</option>}
      </select></label>
      {scope === 'branch' && <div className="review-ref-fields">
        <label>基准分支<input aria-label="基准分支" value={baseRef} disabled={busy} onChange={e => changeOptions({base_ref: e.target.value})} required /></label>
        <label>目标分支<input aria-label="目标分支" value={headRef} disabled={busy} onChange={e => changeOptions({head_ref: e.target.value})} required /></label>
      </div>}
      {scope === 'worktree' && <label className="review-checkbox"><input type="checkbox" checked={includeUntracked} disabled={busy}
        onChange={e => changeOptions({include_untracked: e.target.checked})} />包含未跟踪文件{!inEditor && <span title="遵循 Git 忽略规则">遵循 .gitignore</span>}</label>}
      <button type="submit" className="review-preview-button" disabled={busy || !repoPath.trim()}>{submitting ? <LoaderCircle size={15} className="spin" /> : <Search size={15} />}预览改动</button>
    </form>
  );
}
