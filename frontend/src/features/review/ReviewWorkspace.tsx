import { useLayoutEffect, useRef, useState } from 'react';
import type { MouseEvent } from 'react';
import { Bookmark, FolderGit2, GitBranch, GitPullRequest, PanelLeftOpen, Plus, SlidersHorizontal, X } from 'lucide-react';
import { ModelSettingsPanel } from '../../components/ModelSettingsPanel';
import { WorkbenchHeader } from '../../components/WorkbenchHeader';
import { inEditor } from '../../workbenchHost';
import type { ReviewQuestion } from '../../types';
import { ReviewSidebar } from './ReviewSidebar';
import { ConversationHistory } from './ConversationHistory';
import { ReviewSetup } from './ReviewSetup';
import { ReviewComposer } from './ReviewComposer';
import { ReviewInspector } from './ReviewEvidence';
import { ReviewFindings } from './ReviewFindings';
import { ReviewMaterials } from './ReviewMaterials';
import { ProjectMemoryManager } from './ProjectMemory';
import { useReviewSession } from './useReviewSession';
import { scopeNames, statuses } from './types';
import type { ProjectReview } from './types';
import './review.css';

export function ReviewWorkspace({project, onClose, onAsk}: {
  project?: ProjectReview; onClose?: () => void; onAsk?: (question: ReviewQuestion) => void;
}) {
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [memoryOpen, setMemoryOpen] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const session = useReviewSession(project);
  const {review, snapshot, inspection, health, busy} = session;
  const scroll = useRef<HTMLDivElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const sidebarButton = useRef<HTMLButtonElement>(null);
  const sidebarWasOpen = useRef(false);
  const returnPoint = useRef<{anchor: HTMLElement; offset: number} | null>(null);
  const movingIntoEvidence = useRef(false);
  const returning = useRef(false);
  const previousView = useRef('');
  const contextKey = (session.conversation?.id ?? '') + '/' + (review?.id ?? snapshot?.id ?? 'setup') + '/' + session.batch;

  useLayoutEffect(() => {
    if (sidebarOpen) document.querySelector<HTMLButtonElement>('#review-chats .sidebar-dismiss')?.focus({preventScroll:true});
    else if (sidebarWasOpen.current) sidebarButton.current?.focus({preventScroll:true});
    sidebarWasOpen.current = sidebarOpen;
  }, [sidebarOpen]);

  function captureOrigin(event: MouseEvent<HTMLElement>) {
    const target = event.target as Element;
    const button = target.closest<HTMLElement>('[data-open-evidence]') ??
      (!target.closest('button,a,input,select,textarea,summary,label,details') && !window.getSelection()?.toString() ? target.closest<HTMLElement>('.review-finding') : null);
    if (!button || !scroll.current) return;
    const anchor = button.closest<HTMLElement>('[data-reading-anchor]') ?? button;
    if (!inspection || returnPoint.current?.anchor !== anchor) {
      returnPoint.current = {anchor, offset:anchor.getBoundingClientRect().top - scroll.current.getBoundingClientRect().top};
    }
    movingIntoEvidence.current = true;
  }
  function closeEvidence() {
    returning.current = true;
    session.closeEvidence();
  }
  useLayoutEffect(() => {
    const pane = scroll.current;
    if (!pane) return;
    const newContext = previousView.current !== contextKey;
    if (newContext) {
      previousView.current = contextKey;
      pane.scrollTop = 0;
      returnPoint.current = null;
    }
    const point = returnPoint.current;
    if (inspection && (movingIntoEvidence.current || newContext)) {
      if (!point && inspection.origin) {
        const anchor = document.getElementById('finding-' + inspection.origin.findingId);
        if (anchor) {
          pane.scrollTop += anchor.getBoundingClientRect().top - pane.getBoundingClientRect().top - 16;
          returnPoint.current = {anchor, offset:anchor.getBoundingClientRect().top - pane.getBoundingClientRect().top};
        }
      } else if (point?.anchor.isConnected) {
        pane.scrollTop += point.anchor.getBoundingClientRect().top - pane.getBoundingClientRect().top - point.offset;
      }
      closeButton.current?.focus({preventScroll:true});
    } else if (!inspection && returning.current && point?.anchor.isConnected) {
      pane.scrollTop += point.anchor.getBoundingClientRect().top - pane.getBoundingClientRect().top - point.offset;
      point.anchor.focus({preventScroll:true});
    }
    movingIntoEvidence.current = false;
    returning.current = false;
  }, [contextKey, inspection]);

  const repoName = snapshot?.repo_path.split(/[\\/]/).pop();
  const batch = snapshot?.batches[session.batch];
  const symbol = batch?.symbols?.length === 1 ? batch.symbols[0].name : undefined;
  const heading = snapshot?.recheck_of ? '修改后复审' : review ? '提交前代码审阅' :
    snapshot ? (symbol ? `复核 ${symbol} 的改动` : '本次改动预览') : '开始本地审阅';
  function dismissSidebar() {
    setSidebarOpen(false);
  }

  const modelSettings = <ModelSettingsPanel busy={busy} settingsOpen={settingsOpen} setSettingsOpen={setSettingsOpen}/>;
  return <div className={`workbench-frame${project ? ' embedded-review' : ''}`}>
    {!project && <WorkbenchHeader archive health={health} disconnected={session.healthError}>{modelSettings}</WorkbenchHeader>}
    <div className="review-workspace" data-sidebar={sidebarOpen ? 'open' : 'closed'}>
      {!project && <ReviewSidebar session={session} onDismiss={dismissSidebar}/>}
      {sidebarOpen && <button type="button" className="sidebar-backdrop" aria-label="关闭对话列表" onClick={dismissSidebar}/>}
      <main className="review-main">
        <header className="review-header">
          <div className="review-breadcrumb">
            {!project && <button type="button" ref={sidebarButton} className="sidebar-trigger" aria-label="打开对话列表" aria-controls="review-chats"
              aria-expanded={sidebarOpen} onClick={() => setSidebarOpen(!sidebarOpen)}><PanelLeftOpen size={18}/></button>}
            <FolderGit2 size={17} aria-hidden="true"/><strong title={snapshot?.repo_path}>{repoName || (project ? '项目审阅' : '本地仓库')}</strong>
          </div>
          {project && <div className="embedded-review-actions">
            <button type="button" className="icon-button" aria-label="项目记忆" title="项目记忆" onClick={() => setMemoryOpen(true)}><Bookmark size={16}/></button>
            {modelSettings}
            <button type="button" className="icon-button" aria-label="返回对话" title="返回对话" onClick={onClose}><X size={20}/></button>
          </div>}
        </header>
        <div className="review-body" data-inspecting={!!inspection}>
          <section className="review-thread" aria-label="当前审阅">
            <div className="review-thread-scroll" ref={scroll} onClickCapture={captureOrigin}>
              <div className="review-transcript">
                <div className="thread-heading"><div>
                  <h1>{heading}</h1>
                  {snapshot && <p><GitBranch size={13}/>{scopeNames[snapshot.scope]}<span>·</span>{snapshot.files.length} 个变更文件<span>·</span><code>{snapshot.base_commit.slice(0,8)}{snapshot.target_commit && ' → ' + snapshot.target_commit.slice(0,8)}</code></p>}
                </div>{review && <span className="review-state">{statuses[review.status]}</span>}</div>
                {session.error && <p className="review-message error" role="alert">{session.error}</p>}
                {session.notice && <p className="review-message" role="status">{session.notice}</p>}
                {session.stale && <p className="review-message warning" role="alert">结果已过期，下面显示的仍是历史快照，不能当作当前代码的审阅。</p>}
                <ConversationHistory session={session}/>
                {snapshot ? <>
                  {review?.purpose && <p className="review-request"><span>本次关注点</span>{review.purpose}</p>}
                  <div className="preview-tools"><button type="button" disabled={busy} onClick={() => session.changeOptions({})}><SlidersHorizontal size={14}/>{review ? '在本对话继续预览' : '调整审阅范围'}</button></div>
                  <ReviewMaterials session={session}/>
                  {review && <ReviewFindings session={session} onAsk={onAsk}/>}
                </> : session.initializing ? <p role="status">正在打开审阅对话…</p> : session.conversation || project ? <ReviewSetup session={session}/> :
                  <section className="review-welcome">
                    {!inEditor && <>
                      <span className="review-welcome-icon"><GitPullRequest size={24} aria-hidden="true" /></span>
                      <p>选择本地 Git 仓库，预览差异后再审阅改动。</p>
                    </>}
                    <button className="review-preview-button" type="button" onClick={session.newConversation}><Plus size={16}/>创建审阅对话</button>
                  </section>}
              </div>
            </div>
            {(session.conversation || project) && <ReviewComposer session={session} onSettings={() => setSettingsOpen(true)}/>}
          </section>
          <ReviewInspector session={session} onClose={closeEvidence} closeRef={closeButton}/>
        </div>
      </main>
    </div>
    {memoryOpen && <ProjectMemoryManager session={session} onClose={() => setMemoryOpen(false)}/>}
  </div>;
}
