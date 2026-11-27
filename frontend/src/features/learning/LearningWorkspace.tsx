import { useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import {
  ArrowRight,
  ArrowUp,
  BookOpen,
  Code2,
  ExternalLink,
  FileCode2,
  FolderGit2,
  GitBranch,
  Github,
  History,
  LoaderCircle,
  MessageSquare,
  Plus,
} from "lucide-react";
import { safeExternalUrl } from "../../api";
import { isPending, pollUntil } from "../../pollUntil";
import type { Citation, ReviewQuestion } from "../../types";
import { editorWorkspacePath, inEditor } from '../../workbenchHost';

import { ModelSettingsPanel } from "../../components/ModelSettingsPanel";
import { WorkbenchHeader } from "../../components/WorkbenchHeader";

import { HistoryPanel } from "../../components/HistoryPanel";
import { FilePanel } from "../../components/FilePanel";
import { SourceReader } from "../../components/SourceReader";
import { LearningPanel } from "../../components/LearningPanel";
import { MAX_FILES, MAX_FILE_BYTES, MAX_BYTES } from '../../limits';

import { useLearningSession } from './useLearningSession';
import { useLearningProgress } from './useLearningProgress';
import { LearningConversation } from './LearningConversation';
import { LearningGuide } from './LearningGuide';
import { LearningStatus } from './LearningStatus';
import { LearningStart } from './LearningStart';
import { ProjectReviewDialog } from './ProjectReviewDialog';
import type { ProjectReviewTarget } from '../review/types';
import { PredictionExercise } from './exercises/PredictionExercise';
import './learning.css';

export function LearningWorkspace() {
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [historySearch, setHistorySearch] = useState('');
  const [url, setUrl] = useState('');
  const [repoKind, setRepoKind] = useState<'github' | 'local'>(editorWorkspacePath ? 'local' : 'github');
  const [localPath, setLocalPath] = useState(editorWorkspacePath);
  const [selected, setSelected] = useState<string[]>([]);
  const [filter, setFilter] = useState('');
  const [fileScope, setFileScope] = useState<'all' | 'loaded' | 'recommended'>('all');
  const [visibleFiles, setVisibleFiles] = useState(120);
  const [question, setQuestion] = useState('');
  const [reviewQuestion, setReviewQuestion] = useState<ReviewQuestion | null>(null);
  const [reviewDialog, setReviewDialog] = useState<{target?: ProjectReviewTarget} | null>(null);
  const [mobilePanel, setMobilePanel] = useState<'history' | 'workspace' | 'chat'>('chat');
  const [workspaceTab, setWorkspaceTab] = useState<'files' | 'guide' | 'source'>('files');
  const [sourceTarget, setSourceTarget] = useState<Citation | null>(null);
  const [historyCollapsed, setHistoryCollapsed] = useState(false);
  const [exerciseOpen, setExerciseOpen] = useState(false);
  const exerciseEntry = useRef<HTMLButtonElement>(null);
  const mainContent = useRef<HTMLElement>(null);
  const historySearchInput = useRef<HTMLInputElement>(null);
  const fileSearchInput = useRef<HTMLInputElement>(null);
  const questionInput = useRef<HTMLTextAreaElement>(null);

  function clearFileSelection() {
    setSelected([]); setFilter(''); setFileScope('all');
  }
  const learning = useLearningSession({
    onPreviewLoaded(result) {
      setExerciseOpen(false);
      setSelected(result.recommended_paths.filter(path => result.tree.some(file => file.path === path && file.supported && file.size <= MAX_FILE_BYTES)).slice(0, MAX_FILES));
      setWorkspaceTab('files'); setMobilePanel('workspace'); setFilter(''); setFileScope('all');
    },
    onSessionChanged() {
      setSourceTarget(null);
      clearFileSelection();
    },
    onSessionOpened(detail) {
      setExerciseOpen(false);
      setQuestion(''); setReviewQuestion(null); setReviewDialog(null);
      setMobilePanel(detail.repo && !inEditor ? 'workspace' : 'chat');
      setWorkspaceTab(detail.learning?.current_path ? 'source' : detail.guide ? 'guide' : 'files');
    },
    onTaskCompleted(kind) {
      if (kind.includes('guide')) setWorkspaceTab('guide');
      if (kind.includes('message') || kind.includes('answer')) { setQuestion(''); setMobilePanel('chat'); }
      else if (kind === 'regenerate') setMobilePanel('chat');
      else if (kind === 'session') setMobilePanel('chat');
    },
    onReset() {
      setExerciseOpen(false);
      clearFileSelection(); setQuestion(''); setReviewQuestion(null); setReviewDialog(null);
      setUrl(''); setLocalPath(editorWorkspacePath); setWorkspaceTab('files'); setMobilePanel('chat');
    },
  });
  const {health, healthError, history, showArchived, setShowArchived, session, setSession, preview,
    setError, busy, modelAvailable, refreshHistory, refreshReviews, action, generateGuide, deleteSession, openSession, newSession} = learning;
  const saveLearning = useLearningProgress(session, setSession, refreshHistory, () => setSourceTarget(null));
  const repo = session?.repo ?? preview;
  const sessionId = session?.id;
  const reviewHistory = session?.project_reviews;
  const pendingReview = reviewHistory?.reviews.some(isPending);
  useEffect(() => {
    if (!sessionId || !pendingReview || reviewDialog) return;
    return pollUntil(() => refreshReviews(sessionId), pending => pending, undefined, 1000);
  }, [sessionId, pendingReview, reviewDialog, refreshReviews]);
  const loadedPaths = new Set(session?.files.map(file => file.path) ?? []);
  const selectedFiles = (repo?.tree ?? []).filter(file => selected.includes(file.path) && !loadedPaths.has(file.path));
  const totalCount = loadedPaths.size + selectedFiles.length;
  const totalBytes = (session?.files.reduce((sum, file) => sum + file.size, 0) ?? 0) + selectedFiles.reduce((sum, file) => sum + file.size, 0);
  const limitExceeded = totalCount > MAX_FILES || totalBytes > MAX_BYTES;
  const tree = (repo?.tree ?? []).filter(file => file.path.toLowerCase().includes(filter.toLowerCase()) &&
    (fileScope === 'all' || (fileScope === 'loaded' ? loadedPaths.has(file.path) : file.recommended)));
  const filteredHistory = history.filter(item => `${item.title ?? ''} ${item.full_name}`.toLowerCase().includes(historySearch.trim().toLowerCase()));

  function loadRepository(event: FormEvent) {
    event.preventDefault();
    if (repoKind === 'local') learning.loadLocal(localPath);
    else learning.loadPreview(url);
  }
  function readFiles(allFiles = true) {
    if (!repo || (!allFiles && (!selectedFiles.length || limitExceeded))) return;
    learning.readFiles(allFiles ? {all_files: true} : {paths: selectedFiles.map(file => file.path)});
  }
  function ask(event: FormEvent) {
    event.preventDefault();
    learning.ask(question, reviewQuestion ? {review_id: reviewQuestion.review_id, finding_id: reviewQuestion.finding_id} : undefined);
  }
  function openExercise() {
    setExerciseOpen(true); setMobilePanel('workspace');
    requestAnimationFrame(() => mainContent.current?.focus());
  }
  function recommend() {
    let count = loadedPaths.size;
    let size = session?.files.reduce((sum, file) => sum + file.size, 0) ?? 0;
    const paths: string[] = [];
    for (const path of repo?.recommended_paths ?? []) {
      const file = repo?.tree.find((entry) => entry.path === path);
      if (
        file &&
        file.supported &&
        !loadedPaths.has(path) &&
        file.size <= MAX_FILE_BYTES &&
        count < MAX_FILES &&
        size + file.size <= MAX_BYTES
      ) {
        paths.push(path);
        count++;
        size += file.size;
      }
    }
    setSelected(paths);
  }

  function openSource(citation: Citation) {
    if (!session) return;
    if (citation.review_id && citation.side) {
      openReview({reviewId: citation.review_id, findingId: citation.finding_id, location: {...citation, side: citation.side}});
      return;
    }
    setExerciseOpen(false);
    setSourceTarget({ ...citation }); setWorkspaceTab("source"); setMobilePanel("workspace");
  }
  function askFromSource(text: string) {
    const draft = question ? `${question}\n\n${text}` : text;
    if (draft.length > 4000) { setError("加入代码后问题超过 4000 字符，请先缩短草稿或选中范围。"); return; }
    setQuestion(draft);
    setReviewQuestion(null);
    setMobilePanel("chat"); setTimeout(() => questionInput.current?.focus(), 0);
  }
  function openReview(target?: ProjectReviewTarget) {
    if (session?.repo) setReviewDialog({target});
  }
  function askAboutReview(reference: ReviewQuestion) {
    setReviewQuestion(reference);
    setMobilePanel('chat');
    requestAnimationFrame(() => questionInput.current?.focus());
  }
  function changeWorkspaceTab(event: KeyboardEvent<HTMLButtonElement>) {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const tabs = session?.repo ? ["files", "source", "guide"] as const : ["files", "guide"] as const;
    const index = tabs.findIndex(tab => tab === workspaceTab);
    const next = event.key === "Home" ? tabs[0] : event.key === "End" ? tabs[tabs.length - 1] : tabs[(index + (event.key === "ArrowLeft" ? tabs.length - 1 : 1)) % tabs.length];
    setWorkspaceTab(next);
    document.getElementById(`${next}-tab`)?.focus();
  }

  const isLocal = repoKind === 'local';
  const repositoryForm = !session?.repo && (
    <form className="repo-form" onSubmit={loadRepository}>
      <div className="repo-kind" role="group" aria-label="仓库来源">
        <button type="button" aria-pressed={!isLocal} disabled={busy} onClick={() => setRepoKind('github')}><Github size={14}/>GitHub</button>
        <button type="button" aria-pressed={isLocal} disabled={busy} onClick={() => setRepoKind('local')}><FolderGit2 size={14}/>本地 Git</button>
      </div>
      <label htmlFor="repo-url">{isLocal ? '本地 Git 仓库目录' : 'GitHub 仓库地址'}</label>
      <div className="repo-input-wrap">
        {isLocal ? <FolderGit2 size={19}/> : <Github size={19}/>}
        <input
          id="repo-url"
          type={isLocal ? 'text' : 'url'}
          value={isLocal ? localPath : url}
          onChange={event => (isLocal ? setLocalPath : setUrl)(event.target.value)}
          placeholder={isLocal ? 'E:\\codex\\your-project' : 'https://github.com/dbader/schedule'}
          required
          disabled={busy}
          autoComplete={isLocal ? 'off' : 'url'}
        />
        <button
          className="primary-button compact"
          type="submit"
          disabled={busy || !(isLocal ? localPath : url).trim()}
          aria-label="载入仓库"
        >
          {busy ? (
            <LoaderCircle size={18} className="spin" />
          ) : (
            <ArrowRight size={19} />
          )}
          <span className="compact-label">载入</span>
        </button>
      </div>
      {!inEditor && (isLocal ? <p className="repo-source-hint">从当前 Git 提交读取源码，载入后可审阅工作区改动。</p> : !repo && (
        <div className="try-example">
          <span>试试</span>
          <button
            type="button"
            disabled={busy}
            onClick={() => setUrl("https://github.com/dbader/schedule")}
          >
            dbader/schedule <ArrowUp size={12} />
          </button>
          <button type="button" disabled={busy} onClick={() => setUrl("https://github.com/pypa/sampleproject")}>
            pypa/sampleproject <ArrowUp size={12} />
          </button>
        </div>
      ))}
    </form>
  );

  const editorHistory = inEditor && (mobilePanel === 'history' || (mobilePanel === 'chat' && !session));
  const historyPanel = <HistoryPanel {...{ history, filteredHistory, session, busy, mobilePanel, newSession, historySearchInput, historySearch, setHistorySearch, showArchived, setShowArchived, openSession }}
    onDelete={id => void action(() => deleteSession(id))}
    onAll={inEditor && mobilePanel === 'chat' && !showArchived ? () => setMobilePanel('history') : undefined}/>;
  const panels = [
    {id: "history", label: "历史", icon: History},
    {id: "workspace", label: inEditor ? "项目" : "资料", icon: BookOpen},
    {id: "chat", label: "对话", icon: MessageSquare},
  ] as const;
  const navigation = <nav className="mobile-navigation" aria-label="切换工作区域">
    {(inEditor ? [panels[2], panels[0], panels[1]] : panels).map(item => (
      <button type="button" key={item.id} className={mobilePanel === item.id ? "active" : ""}
        aria-current={mobilePanel === item.id ? "page" : undefined} onClick={() => setMobilePanel(item.id)}>
        {!inEditor && <item.icon size={17}/>}
        {item.label}
      </button>
    ))}
  </nav>;
  const settings = <ModelSettingsPanel busy={busy} settingsOpen={settingsOpen} setSettingsOpen={setSettingsOpen}/>;
  const newConversation = <button type="button" className="icon-button" aria-label="新建对话" title="新建对话" disabled={busy} onClick={newSession}><Plus size={19}/></button>;
  const singlePanel = !session?.repo || exerciseOpen;
  const focusClass = singlePanel ? (mobilePanel === 'workspace' ? 'learning-focus' : 'chat-focus') : '';

  return (
    <div className="workbench-frame app-shell">
      <a className="skip-link" href="#main-content" onClick={() => {
        setMobilePanel("workspace");
        requestAnimationFrame(() => mainContent.current?.focus());
      }}>
        跳转到工作区
      </a>
      {inEditor ? <>
        <header className="editor-toolbar">{navigation}<div>{settings}{newConversation}</div></header>
        <LearningStatus learning={learning}/>
      </> : <>
        <WorkbenchHeader health={health} disconnected={!!healthError}>
          <button type="button" className="history-toggle" aria-label={historyCollapsed ? "展开历史" : "收起历史"} onClick={() => setHistoryCollapsed(value => !value)}><History size={17}/></button>
          {settings}{newConversation}
        </WorkbenchHeader>
        {navigation}
      </>}

      <div className={`app-grid ${session ? "has-session" : ""} ${focusClass} ${historyCollapsed ? "history-collapsed" : ""}`}>
        {!inEditor && historyPanel}

        <LearningConversation learning={learning} repo={repo} mobilePanel={mobilePanel} setMobilePanel={setMobilePanel}
          question={question} setQuestion={setQuestion} questionInput={questionInput} ask={ask} openSource={openSource}
          onManage={() => setSettingsOpen(true)} reviewQuestion={reviewQuestion} clearReviewQuestion={() => setReviewQuestion(null)}
          openReview={openReview} askAboutReview={askAboutReview}
          onDiscussCode={code => {
            const draft = [question.trimEnd(), '请解释这段代码：\n' + code].filter(Boolean).join('\n\n');
            if (draft.length > 4000) { setError('加入代码后消息超过 4000 字符，请缩短草稿或选取部分代码。'); return; }
            setQuestion(draft); setReviewQuestion(null); setMobilePanel('chat');
            requestAnimationFrame(() => questionInput.current?.focus());
          }}
          history={editorHistory ? historyPanel : undefined} onOpenProject={() => {setExerciseOpen(false); setMobilePanel('workspace');}}/>

        <main
          ref={mainContent}
          tabIndex={-1}
          id="main-content"
          className={`workspace-panel ${mobilePanel === "workspace" ? "mobile-visible" : ""}`}
        >
          <div className="learning-view-switch" role="group" aria-label="选择学习内容">
            {singlePanel && <button type="button" onClick={() => {setExerciseOpen(false); setMobilePanel('chat');}}><MessageSquare size={14}/>返回对话</button>}
            <button type="button" aria-pressed={!exerciseOpen} onClick={() => setExerciseOpen(false)}><FileCode2 size={14} />项目资料</button>
            <button type="button" ref={exerciseEntry} aria-pressed={exerciseOpen} aria-controls="prediction-panel" onClick={openExercise}><BookOpen size={14} />预测练习</button>
          </div>
          <div hidden={!exerciseOpen}><PredictionExercise onClose={() => {setExerciseOpen(false); exerciseEntry.current?.focus();}} /></div>
          <div className="learning-materials" hidden={exerciseOpen}>
          {!inEditor && repo && <div className="workspace-heading">
            <div>
              <h1>项目资料</h1>
            </div>
                  {repo && <span className="workspace-state"><span className="status-dot" />{session?.repo ? "已载入" : "待载入"}</span>}
          </div>}
          {!inEditor && <LearningStatus learning={learning}/>}

          {!inEditor && !repo ? <LearningStart onPractice={openExercise}>{repositoryForm}</LearningStart> : repositoryForm}

          {session && <LearningPanel key={session.id} session={session} busy={busy} onSave={saveLearning} onDelete={() => deleteSession(session.id)} />}
          {repo ? (
            <>
              <section className={`repo-card ${workspaceTab === "source" ? "reader-repo" : ""}`} aria-label="仓库信息">
                <div className="repo-card-title">
                  <FolderGit2 size={19} />
                  <h2>{repo.full_name}</h2>
                  {repo.url && <a
                    href={safeExternalUrl(repo.url)}
                    target="_blank"
                    rel="noopener noreferrer"
                    aria-label="在 GitHub 查看仓库"
                  >
                    <ExternalLink size={15} />
                  </a>}
                </div>
                {!inEditor && repo.description && <p>{repo.description}</p>}
                <div className="repo-meta">
                  <span>
                    <GitBranch size={13} />
                    {repo.default_branch}
                  </span>
                  <span title={repo.commit}>{repo.commit.slice(0, 8)}</span>
                  <span>{repo.tree.length} 个目录条目</span>
                </div>
                {!inEditor && <div className="repo-stats">
                  <div><strong>{session?.files.length ?? selectedFiles.length}</strong><span>{session ? "已读取文件" : "已选文件"}</span></div>
                  <div><strong>{session?.guide?.steps.length ?? "—"}</strong><span>阅读步骤</span></div>
                  <div><strong>{session ? Math.floor(session.messages.length / 2) : 0}</strong><span>问答轮次</span></div>
                </div>}
              </section>
              <div
                className="workspace-tabs"
                role="tablist"
                aria-label="仓库资料"
              >
                <button
                  role="tab"
                  tabIndex={workspaceTab === "files" ? 0 : -1}
                  onKeyDown={changeWorkspaceTab}
                  aria-selected={workspaceTab === "files"}
                  aria-controls="files-panel"
                  id="files-tab"
                  onClick={() => setWorkspaceTab("files")}
                >
                  <FileCode2 size={16} />
                  文件<span>{session?.files.length ?? 0}</span>
                </button>
                {session?.repo && <button role="tab" id="source-tab" aria-controls="source-panel" tabIndex={workspaceTab === "source" ? 0 : -1} aria-selected={workspaceTab === "source"} onKeyDown={changeWorkspaceTab} onClick={() => setWorkspaceTab("source")}><Code2 size={16} />源码阅读</button>}
                <button
                  role="tab"
                  tabIndex={workspaceTab === "guide" ? 0 : -1}
                  onKeyDown={changeWorkspaceTab}
                  aria-selected={workspaceTab === "guide"}
                  aria-controls="guide-panel"
                  id="guide-tab"
                  onClick={() => setWorkspaceTab("guide")}
                >
                  <BookOpen size={16} />
                  阅读路径
                </button>
              </div>
              {workspaceTab === "source" && session?.repo ? <div id="source-panel" role="tabpanel" aria-labelledby="source-tab"><SourceReader key={session.id} session={session} target={sourceTarget} busy={busy} onPosition={(path, line) => saveLearning({ current_path: path, current_line: line })} onAsk={askFromSource} /></div> : workspaceTab === "files" ? (
                <FilePanel {...{ repo, busy, recommend, fileSearchInput, filter, setFilter, setVisibleFiles, tree, fileScope, setFileScope, loadedPaths, visibleFiles, selected, setSelected, totalCount, totalBytes, readFiles, selectedFiles, limitExceeded, openSource }} session={session?.repo ? session : null}/>
              ) : (
                <LearningGuide {...{busy, modelAvailable, generateGuide, saveLearning, openSource, setError}} session={session?.repo ? session : null}/>
              )}
            </>
          ) : null}
          </div>
        </main>

      </div>
      {session?.repo && reviewDialog && <ProjectReviewDialog
        project={{sessionId: session.id, repoPath: session.repo.local_path, conversationId: reviewHistory?.conversation_id,
          target: reviewDialog.target, onChange: () => {void refreshReviews(session.id); void refreshHistory().catch(() => {});}}}
        onClose={() => {setReviewDialog(null); void refreshReviews(session.id);}}
        onAsk={askAboutReview}/>}
    </div>
  );
}
