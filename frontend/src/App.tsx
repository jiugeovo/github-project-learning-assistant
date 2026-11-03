import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import {
  ArrowDownToLine,
  ArrowRight,
  ArrowUp,
  BookOpen,
  Check,
  ChevronRight,
  CircleAlert,
  Clock3,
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
  RefreshCw,
  Sparkles,
  X,
} from "lucide-react";
import { api, apiPut, errorMessage, safeExternalUrl } from "./api";
import type {
  Citation,
  LearningState,
  Health,
  Message,
  ModelSettings,
  RepoPreview,
  SessionDetail,
  SessionSummary,
  Task,
} from "./types";

import { ModelSettingsPanel } from "./components/ModelSettingsPanel";
import { Markdown, Source, MessageCard, GenerationDetails } from "./components/Messages";

import { HistoryPanel } from "./components/HistoryPanel";
import { FilePanel } from "./components/FilePanel";
import { Composer } from "./components/Composer";
import { ModelSelector } from "./components/ModelSelector";
import { SourceReader } from "./components/SourceReader";
import { LearningPanel } from "./components/LearningPanel";
import "./workbench.css";
import { isPending, store } from './sessionStorage';
import { useSessionRestore } from './hooks/useSessionRestore';
import { useTaskPolling } from './hooks/useTaskPolling';
import { MAX_FILES, MAX_FILE_BYTES, MAX_BYTES } from './limits';

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState(false);
  const [modelSettings, setModelSettings] = useState<ModelSettings | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [modelChanging, setModelChanging] = useState(false);
  const [modelError, setModelError] = useState('');
  const [history, setHistory] = useState<SessionSummary[]>([]);
  const [historySearch, setHistorySearch] = useState("");
  const [session, setSession] = useState<SessionDetail | null>(null);
  const [preview, setPreview] = useState<RepoPreview | null>(null);
  const [previewId, setPreviewId] = useState<string | null>(null);
  const [task, setTask] = useState<Task | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const requestLock = useRef(false);
  const serviceMode = useRef("live");
  const [url, setUrl] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [filter, setFilter] = useState("");
  const [fileScope, setFileScope] = useState<"all" | "loaded" | "recommended">("all");
  const [visibleFiles, setVisibleFiles] = useState(120);
  const [question, setQuestion] = useState("");
  const [mobilePanel, setMobilePanel] = useState<
    "history" | "workspace" | "chat"
  >("workspace");
  const [workspaceTab, setWorkspaceTab] = useState<"files" | "guide" | "source">("files");
  const [sourceTarget, setSourceTarget] = useState<Citation | null>(null);
  const [showArchived, setShowArchived] = useState(false);
  const [historyCollapsed, setHistoryCollapsed] = useState(false);
  const archiveFilter = useRef(false);
  archiveFilter.current = showArchived;
  const historyRequest = useRef(0);
  const activeSessionId = useRef<string | null>(null);
  const learningQueue = useRef<Promise<unknown>>(Promise.resolve());
  const learningRevision = useRef(0);
  activeSessionId.current = session?.id ?? null;
  const mainContent = useRef<HTMLElement>(null);
  const historySearchInput = useRef<HTMLInputElement>(null);
  const fileSearchInput = useRef<HTMLInputElement>(null);
  const messagesEnd = useRef<HTMLDivElement>(null);
  const messagesContainer = useRef<HTMLDivElement>(null);
  const previousConversation = useRef<{ id?: string; count: number }>({ count: 0 });
  const questionInput = useRef<HTMLTextAreaElement>(null);
  const { pollError, syncing, retryPolling } = useTaskPolling(task, setTask, serviceMode, async (next, isCurrent) => {
    if (next.result?.tree && next.result.full_name) {
      const result = next.result as RepoPreview;
      setSession(null);
      rememberSession(null);
      setPreview(result);
      setPreviewId(next.id);
      setSelected(
        result.recommended_paths
          .filter((path) =>
            result.tree.some(
              (file) =>
                file.path === path && file.supported && file.size <= MAX_FILE_BYTES,
            ),
          )
          .slice(0, MAX_FILES),
      );
      setWorkspaceTab("files");
      setMobilePanel("workspace");
      setFilter("");
      setFileScope("all");
      setNotice("目录已载入。读取整个仓库后即可开始学习。");
    } else {
      const sessionId = next.result?.session_id ?? next.session_id;
      if (sessionId) {
        const detail = await api<SessionDetail>(
          `/sessions/${encodeURIComponent(sessionId)}`,
        );
        if (!isCurrent()) return;
        acceptSession(detail);
        if (next.kind.includes("guide")) {
          setWorkspaceTab("guide");
          setNotice("阅读路径已生成并保存。");
        }
        if (next.kind.includes("message") || next.kind.includes("answer")) {
          setQuestion("");
          setMobilePanel("chat");
        } else if (next.kind === "regenerate") {
          setMobilePanel("chat");
          setNotice("新回答已保存，旧版本仍可查看。");
        } else if (!next.kind.includes("guide"))
          setNotice(detail.repo.import_summary ? `整仓读取完成：${detail.files.length.toLocaleString()} 个文件已保存到本地，问答按需检索相关片段。` : "已保存到本机会话。");
      }
      await refreshHistory();
    }
  });

  const busy = submitting || syncing || modelChanging || isPending(task);
  useEffect(() => {
    let cancelled = false;
    void api<ModelSettings>('/settings/model').then(saved => {if (!cancelled) setModelSettings(saved);})
      .catch(() => {if (!cancelled) setModelError('无法读取模型配置，请在设置中重试。');});
    return () => {cancelled = true;};
  }, []);
  const modelAvailable =
    !!health && (health.mode === "offline" || health.model_configured);
  const repo = session?.repo ?? preview;
  const loadedPaths = new Set(session?.files.map((file) => file.path) ?? []);
  const selectedFiles = (repo?.tree ?? []).filter(
    (file) => selected.includes(file.path) && !loadedPaths.has(file.path),
  );
  const totalCount = loadedPaths.size + selectedFiles.length;
  const totalBytes =
    (session?.files.reduce((sum, file) => sum + file.size, 0) ?? 0) +
    selectedFiles.reduce((sum, file) => sum + file.size, 0);
  const limitExceeded = totalCount > MAX_FILES || totalBytes > MAX_BYTES;
  const tree = (repo?.tree ?? []).filter((file) =>
    file.path.toLowerCase().includes(filter.toLowerCase()) &&
    (fileScope === "all" || (fileScope === "loaded" ? loadedPaths.has(file.path) : file.recommended)),
  );
  const filteredHistory = history.filter((item) => `${item.title ?? ""} ${item.full_name}`.toLowerCase().includes(historySearch.trim().toLowerCase()));

  const refreshHistory = useCallback(async () => {
    const request = ++historyRequest.current;
    const response = await api<{ sessions: SessionSummary[] }>(`/sessions${archiveFilter.current ? "?archived=true" : ""}`);
    if (request === historyRequest.current) setHistory(response.sessions);
  }, []);
  useEffect(() => { void refreshHistory().catch(cause => setError(errorMessage(cause))); }, [showArchived, refreshHistory]);

  const rememberSession = (id: string | null) => {
    store(`yuema.${serviceMode.current}.session`, id);
    const address = new URL(window.location.href);
    if (id) address.searchParams.set("session", id);
    else address.searchParams.delete("session");
    window.history.replaceState(null, "", address);
  };

  const acceptSession = useCallback((next: SessionDetail) => {
    setSession(next);
    setSourceTarget(null);
    setPreview(null);
    setPreviewId(null);
    setSelected([]);
    setFilter("");
    setFileScope("all");
    rememberSession(next.id);
  }, []);

  const trackTask = useCallback((next: Task) => {
    setTask(next);
    setNotice("");
    if (isPending(next))
      store(`yuema.${serviceMode.current}.pending-task`, next.id);
  }, []);

  useSessionRestore({ serviceMode, setHealth, setHealthError, setError, setWorkspaceTab, refreshHistory, acceptSession, trackTask });


  useEffect(() => {
    // Restore a saved conversation at its beginning; scroll only after a new
    // answer in the current conversation, never while reading an old one.
    const count = session?.messages.length ?? 0;
    if (previousConversation.current.id !== session?.id) {
      messagesContainer.current?.scrollTo({ top: 0, behavior: "instant" });
    } else if (count > previousConversation.current.count && task?.status === "succeeded" && task.kind === "message") {
      messagesEnd.current?.scrollIntoView({
        behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
        block: "nearest",
      });
    }
    previousConversation.current = { id: session?.id, count };
  }, [session?.id, session?.messages.length, task?.status, task?.kind]);

  async function action(operation: () => Promise<void>) {
    if (requestLock.current || syncing || isPending(task)) return;
    requestLock.current = true;
    setSubmitting(true);
    setError("");
    setNotice("");
    try {
      await operation();
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      requestLock.current = false;
      setSubmitting(false);
    }
  }

  function loadPreview(event: FormEvent) {
    event.preventDefault();
    if (!url.trim()) return;
    void action(async () =>
      trackTask(await api<Task>("/previews", { url: url.trim() })),
    );
  }

  function openSession(id: string) {
    void action(async () => {
      const detail = await api<SessionDetail>(
        `/sessions/${encodeURIComponent(id)}`,
      );
      acceptSession(detail);
      setQuestion("");
      setTask(null);
      setMobilePanel("workspace");
      setWorkspaceTab(detail.learning?.current_path ? "source" : detail.guide ? "guide" : "files");
      if (detail.active_task)
        trackTask(
          typeof detail.active_task === "string"
            ? await api<Task>(
              `/tasks/${encodeURIComponent(detail.active_task)}`,
            )
            : detail.active_task,
        );
      else if (
        detail.last_task?.status === "failed" ||
        detail.last_task?.status === "interrupted"
      )
        trackTask(detail.last_task);
    });
  }

  function newSession() {
    if (busy) return;
    resetWorkspace();
  }

  function resetWorkspace() {
    setSession(null);
    setPreview(null);
    setPreviewId(null);
    setTask(null);
    setSelected([]);
    setQuestion("");
    setError("");
    setNotice("");
    setUrl("");
    setFilter("");
    setFileScope("all");
    setWorkspaceTab("files");
    setMobilePanel("workspace");
    rememberSession(null);
  }

  function readFiles(allFiles = true) {
    if (!repo || (!allFiles && (!selectedFiles.length || limitExceeded))) return;
    const scope = allFiles ? { all_files: true } : { paths: selectedFiles.map(file => file.path) };
    void action(async () =>
      trackTask(
        await api<Task>(
          session ? `/sessions/${session.id}/files` : "/sessions",
          session
            ? scope
            : {
              preview_id: previewId,
              ...scope,
            },
        ),
      ),
    );
  }

  function generateGuide() {
    if (!session || !modelAvailable) return;
    void action(async () =>
      trackTask(await api<Task>(`/sessions/${session.id}/guide`, {})),
    );
  }

  function ask(event: FormEvent) {
    event.preventDefault();
    if (!question.trim() || !session || !modelAvailable) return;
    void action(async () =>
      trackTask(
        await api<Task>(`/sessions/${session.id}/messages`, {
          question: question.trim(),
        }),
      ),
    );
  }

  function regenerateAnswer(message: Message) {
    if (!session || !modelAvailable) return;
    void action(async () => trackTask(await api<Task>(
      `/sessions/${session.id}/messages/${encodeURIComponent(message.id)}/regenerate`,
      { expected_version: message.version ?? 1 },
    )));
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
    setSourceTarget({ ...citation }); setWorkspaceTab("source"); setMobilePanel("workspace");
  }
  async function saveLearning(update: Partial<LearningState>) {
    if (!session) return;
    const id = session.id;
    const revision = ++learningRevision.current;
    const previous = session.learning;
    if (previous) setSession(current => current?.id === id ? { ...current, learning: { ...current.learning!, ...update } } : current);
    const pending = learningQueue.current.then(() => apiPut<LearningState>(`/sessions/${encodeURIComponent(id)}/learning`, update));
    learningQueue.current = pending.catch(() => { });
    let learning: LearningState;
    try { learning = await pending; }
    catch (cause) {
      if (revision === learningRevision.current) setSession(current => current?.id === id ? { ...current, learning: previous } : current);
      throw cause;
    }
    if (activeSessionId.current === id && revision === learningRevision.current) setSession(current => current?.id === id ? { ...current, learning } : current);
    if ('current_path' in update && activeSessionId.current === id) setSourceTarget(null);
    if ('title' in update || 'archived' in update) await refreshHistory();
  }
  async function deleteSession(id: string) {
    const response = await fetch(`/api/sessions/${encodeURIComponent(id)}`, { method: "DELETE" });
    if (!response.ok) throw new Error("删除失败，请重试。");
    if (activeSessionId.current === id) resetWorkspace();
    await refreshHistory();
  }
  function askFromSource(text: string) {
    const draft = question ? `${question}\n\n${text}` : text;
    if (draft.length > 4000) { setError("加入代码后问题超过 4000 字符，请先缩短草稿或选中范围。"); return; }
    setQuestion(draft);
    setMobilePanel("chat"); setTimeout(() => questionInput.current?.focus(), 0);
  }

  async function selectModel(model: string) {
    if (!modelSettings || model === modelSettings.model || busy || requestLock.current) return;
    requestLock.current = true; setModelChanging(true); setModelError('');
    try {
      const saved = await apiPut<ModelSettings>('/settings/model', {
        base_url: modelSettings.base_url, model, timeout: modelSettings.timeout,
      });
      setModelSettings(saved);
    } catch (cause) {setModelError(errorMessage(cause));}
    finally {requestLock.current = false; setModelChanging(false);}
  }

  const failedTask =
    task?.status === "failed" || task?.status === "interrupted";

  function changeWorkspaceTab(event: KeyboardEvent<HTMLButtonElement>) {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const tabs = session ? ["files", "source", "guide"] as const : ["files", "guide"] as const;
    const index = tabs.findIndex(tab => tab === workspaceTab);
    const next = event.key === "Home" ? tabs[0] : event.key === "End" ? tabs[tabs.length - 1] : tabs[(index + (event.key === "ArrowLeft" ? tabs.length - 1 : 1)) % tabs.length];
    setWorkspaceTab(next);
    document.getElementById(`${next}-tab`)?.focus();
  }

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content" onClick={() => {
        setMobilePanel("workspace");
        requestAnimationFrame(() => mainContent.current?.focus());
      }}>
        跳转到工作区
      </a>
      <header className="topbar">
        <a className="brand" href="/" aria-label="阅码首页">
          <span className="brand-icon">
            <Code2 size={23} strokeWidth={2.2} />
          </span>
          <span>阅码</span>
          <span className="brand-subtitle">开源项目学习助手</span>
        </a>
        <div className="topbar-context"><span>工作台</span>{repo && <><ChevronRight size={13} /><strong>{repo.full_name}</strong></>}</div>
        <div className="topbar-actions">
          <div
            className={`service-pill ${health?.mode === "offline" ? "offline" : healthError ? "disconnected" : ""}`}
          >
            <span className="status-dot" />
            {healthError
              ? "服务未连接"
              : health?.mode === "offline"
                ? "离线样例"
                : "本机工作区"}
          </div>
          <button type="button" className="history-toggle" aria-label={historyCollapsed ? "展开历史" : "收起历史"} onClick={() => setHistoryCollapsed(value => !value)}><History size={17} /></button>
          <ModelSettingsPanel busy={busy} onHealth={setHealth} settingsOpen={settingsOpen} setSettingsOpen={setSettingsOpen}
            onSettings={saved => {setModelSettings(saved); setModelError('');}} />
          <button type="button" className="icon-button" aria-label="新建学习会话" title="新建学习会话" disabled={busy} onClick={newSession}><Plus size={19} /></button>
        </div>
      </header>

      <nav className="mobile-navigation" aria-label="切换工作区域">
        {(
          [
            { id: "history", label: "历史", icon: History },
            { id: "workspace", label: "资料", icon: BookOpen },
            { id: "chat", label: "问答", icon: MessageSquare },
          ] as const
        ).map((item) => (
          <button
            key={item.id}
            className={mobilePanel === item.id ? "active" : ""}
            aria-current={mobilePanel === item.id ? "page" : undefined}
            onClick={() => setMobilePanel(item.id)}
          >
            <item.icon size={17} />
            {item.label}
          </button>
        ))}
      </nav>

      <div className={`app-grid ${session ? "has-session" : ""} ${historyCollapsed ? "history-collapsed" : ""}`}>
        <HistoryPanel {...{ history, filteredHistory, session, busy, mobilePanel, newSession, historySearchInput, historySearch, setHistorySearch, showArchived, setShowArchived, openSession }} onDelete={id => void action(() => deleteSession(id))} />

        <main
          ref={mainContent}
          tabIndex={-1}
          id="main-content"
          className={`workspace-panel ${mobilePanel === "workspace" ? "mobile-visible" : ""}`}
        >
          <div className="workspace-heading">
            <div>
              <span className="eyebrow">REPOSITORY</span>
              <h1>{repo ? "项目资料" : "开始一次探索"}</h1>
              <p className="workspace-subtitle">{repo ? "选好上下文，让每个回答有据可查。" : "从一个仓库，读懂一种实现。"}</p>
            </div>
            {repo && <span className="workspace-state"><span className="status-dot" />{session ? "已载入" : "待创建"}</span>}
          </div>
          <div className="status-region" aria-live="polite">
            {healthError && (
              <div className="banner warning">
                <CircleAlert size={16} />
                <span>无法连接后端服务。</span>
                <button
                  onClick={() => {
                    void api<Health>("/health")
                      .then((value) => {
                        setHealth(value);
                        setHealthError(false);
                        return refreshHistory();
                      })
                      .catch(() => setHealthError(true));
                  }}
                >
                  重新连接
                </button>
              </div>
            )}
            {health?.mode === "offline" && (
              <div className="banner info">
                <Sparkles size={16} />
                <span>离线样例模式：使用固定仓库与示例回答。</span>
              </div>
            )}
            {health?.mode !== "offline" &&
              health &&
              !health.model_configured && (
                <div className="banner warning">
                  <CircleAlert size={16} />
                  <span>
                    聊天模型尚未配置。可以先载入仓库和选择文件，再配置本机模型后提问。
                  </span>
                  <span>请使用右上角模型设置。</span>
                </div>
              )}
            {error && (
              <div className="banner error" role="alert">
                <CircleAlert size={16} />
                <span>{error}</span>
                <button
                  className="icon-button"
                  aria-label="关闭错误提示"
                  onClick={() => setError("")}
                >
                  <X size={14} />
                </button>
              </div>
            )}
            {(busy || failedTask || pollError) && (
              <div
                className={`banner ${failedTask || pollError ? "error" : "info"}`}
                role={failedTask || pollError ? "alert" : "status"}
              >
                {busy && !pollError ? (
                  <LoaderCircle className="spin" size={16} />
                ) : (
                  <CircleAlert size={16} />
                )}
                <span>
                  {pollError ||
                    (failedTask
                      ? task?.error?.message || "上次操作已中断，可以手动重试。"
                      : submitting
                        ? "正在提交…"
                        : "正在处理，结果将自动保存。")}
                </span>
                {pollError ? (
                  <button
                    onClick={() => {
                      retryPolling();
                    }}
                  >
                    恢复查询
                  </button>
                ) : failedTask ? (
                  <button
                    disabled={submitting}
                    onClick={() =>
                      void action(async () =>
                        trackTask(
                          await api<Task>(`/tasks/${task!.id}/retry`, {}),
                        ),
                      )
                    }
                  >
                    重试
                  </button>
                ) : null}
              </div>
            )}
            {notice && !busy && (
              <div className="banner success">
                <Check size={16} />
                <span>{notice}</span>
              </div>
            )}
          </div>

          {!repo && (
            <div className="welcome-intro">
              <div className="welcome-mark">
                <FolderGit2 size={34} strokeWidth={1.6} />
              </div>
              <h2>把源码变成你的学习路径。</h2>
              <p>
                输入公开代码仓库，整仓读取后，从入口一路读到实现。
              </p>
            </div>
          )}
          {!session && (
            <form className="repo-form" onSubmit={loadPreview}>
              <label htmlFor="repo-url">GitHub 仓库地址</label>
              <div className="repo-input-wrap">
                <Github size={19} />
                <input
                  id="repo-url"
                  type="url"
                  value={url}
                  onChange={(event) => setUrl(event.target.value)}
                  placeholder="https://github.com/dbader/schedule"
                  required
                  disabled={busy}
                  autoComplete="url"
                />
                <button
                  className="primary-button compact"
                  type="submit"
                  disabled={busy || !url.trim()}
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
              {!repo && (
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
              )}
            </form>
          )}

          {session && <LearningPanel key={session.id} session={session} busy={busy} onSave={saveLearning} onDelete={() => deleteSession(session.id)} />}
          {repo ? (
            <>
              <section className={`repo-card ${workspaceTab === "source" ? "reader-repo" : ""}`} aria-label="仓库信息">
                <div className="repo-card-title">
                  <FolderGit2 size={19} />
                  <h2>{repo.full_name}</h2>
                  <a
                    href={safeExternalUrl(repo.url)}
                    target="_blank"
                    rel="noopener noreferrer"
                    aria-label="在 GitHub 查看仓库"
                  >
                    <ExternalLink size={15} />
                  </a>
                </div>
                {repo.description && <p>{repo.description}</p>}
                <div className="repo-meta">
                  <span>
                    <GitBranch size={13} />
                    {repo.default_branch}
                  </span>
                  <span title={repo.commit}>{repo.commit.slice(0, 8)}</span>
                  <span>{repo.tree.length} 个目录条目</span>
                </div>
                <div className="repo-stats">
                  <div><strong>{session?.files.length ?? selectedFiles.length}</strong><span>{session ? "已读取文件" : "已选文件"}</span></div>
                  <div><strong>{session?.guide?.steps.length ?? "—"}</strong><span>阅读步骤</span></div>
                  <div><strong>{session ? Math.floor(session.messages.length / 2) : 0}</strong><span>问答轮次</span></div>
                </div>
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
                {session && <button role="tab" id="source-tab" aria-controls="source-panel" tabIndex={workspaceTab === "source" ? 0 : -1} aria-selected={workspaceTab === "source"} onKeyDown={changeWorkspaceTab} onClick={() => setWorkspaceTab("source")}><Code2 size={16} />源码阅读</button>}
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
              {workspaceTab === "source" && session ? <div id="source-panel" role="tabpanel" aria-labelledby="source-tab"><SourceReader key={session.id} session={session} target={sourceTarget} busy={busy} onPosition={(path, line) => saveLearning({ current_path: path, current_line: line })} onAsk={askFromSource} /></div> : workspaceTab === "files" ? (
                <FilePanel {...{ session, repo, busy, recommend, fileSearchInput, filter, setFilter, setVisibleFiles, tree, fileScope, setFileScope, loadedPaths, visibleFiles, selected, setSelected, totalCount, totalBytes, readFiles, selectedFiles, limitExceeded, openSource }} />
              ) : (
                <section
                  id="guide-panel"
                  role="tabpanel"
                  aria-labelledby="guide-tab"
                  className="guide-panel"
                >
                  <div className="section-description">
                    <p>
                      {session?.guide
                        ? "顺着源码，逐步建立对项目的理解。"
                        : "从入口、核心实现到测试，组织阅读顺序。"}
                    </p>
                    <button
                      className="text-button"
                      onClick={generateGuide}
                      disabled={busy || !session || !modelAvailable}
                    >
                      <RefreshCw size={13} />
                      {session?.guide ? "重新生成" : "生成路径"}
                    </button>
                  </div>
                  {session?.guide?.steps.length ? (
                    <ol className="guide-steps">
                      {session.guide.steps.map((step, index) => (
                        <li key={`${step.path}-${index}`}>
                          <span className="step-number">
                            {String(index + 1).padStart(2, "0")}
                          </span>
                          <div>
                            <label className="step-complete"><input type="checkbox" aria-label={`标记完成步骤 ${index + 1}`} checked={session.learning?.completed.includes(index) ?? false} disabled={busy} onChange={event => { const completed = session.learning?.completed ?? []; void saveLearning({ completed: event.target.checked ? [...completed, index] : completed.filter(item => item !== index) }).catch(cause => setError(errorMessage(cause))); }} />已读</label>
                            <h3>{step.title}</h3>
                            <div className="markdown guide-reason">
                              <Markdown text={step.reason} />
                            </div>
                            {step.citation && (
                              <Source citation={step.citation} onOpen={openSource} />
                            )}
                          </div>
                        </li>
                      ))}
                    </ol>
                  ) : (
                    <div className="guide-empty">
                      <BookOpen size={28} />
                      <h3>为这个项目整理一条阅读路径</h3>
                      <p>
                        {!session
                          ? "先选择文件并创建学习会话。"
                          : !modelAvailable
                            ? "配置聊天模型后，可以生成阅读建议。"
                            : "根据已读取的源码，找到值得先看的文件。"}
                      </p>
                      <button
                        className="primary-button"
                        disabled={busy || !session || !modelAvailable}
                        onClick={generateGuide}
                      >
                        <Sparkles size={16} />
                        生成阅读路径
                      </button>
                    </div>
                  )}
                  {session?.guide?.insufficient && (
                    <div className="banner warning">
                      <CircleAlert size={16} />
                      <span>
                        {typeof session.guide.insufficient === "string"
                          ? session.guide.insufficient
                          : "当前资料不足以形成完整阅读路径，可以补充入口、源码或测试文件。"}
                      </span>
                    </div>
                  )}
                  <GenerationDetails data={session?.guide?.generation} />
                </section>
              )}
            </>
          ) : (
            <div className="start-steps">
              <div>
                <span>01</span>
                <div>
                  <strong>找到入口</strong>
                  <p>浏览目录，挑选值得先看的文件</p>
                </div>
              </div>
              <div>
                <span>02</span>
                <div>
                  <strong>读懂关系</strong>
                  <p>沿着阅读路径，理解模块如何协作</p>
                </div>
              </div>
              <div>
                <span>03</span>
                <div>
                  <strong>带着问题深入</strong>
                  <p>连续追问，回到源码核对答案</p>
                </div>
              </div>
            </div>
          )}
        </main>

        <section
          className={`chat-panel ${mobilePanel === "chat" ? "mobile-visible" : ""}`}
          aria-label="源码问答"
        >
          <div className="chat-heading">
            <div>
              <span className="chat-heading-icon">
                <MessageSquare size={18} />
              </span>
              <div className="chat-title-copy"><h2>源码问答</h2><small>{repo ? repo.full_name : "从理解开始，而不只是得到答案"}</small></div>
              {session && (
                <span className="chat-count">
                  {Math.floor(session.messages.length / 2)} 轮
                </span>
              )}
            </div>
            {session && (
              <a
                className="icon-button export-button"
                href={`/api/sessions/${encodeURIComponent(session.id)}/export`}
                download
                title="导出 Markdown"
                aria-label="导出 Markdown 学习记录"
              >
                <ArrowDownToLine size={17} />
                <span>导出</span>
              </a>
            )}
          </div>
          <div className="chat-context">
            <span className={session ? "status-dot" : "status-dot muted"} />
            <span className="context-pill">
              {session
                ? `${session.files.length} 个已读取文件 · ${session.repo.commit.slice(0, 8)}`
                : "载入仓库后开始对话"}
            </span>
            {session?.mode === "offline" && (
              <span className="offline-label">离线样例</span>
            )}
          </div>
          <div className="messages" ref={messagesContainer}>
            {!session?.messages.length ? (
              <div className="chat-empty">
                <div className="conversation-art">
                  <span className="art-code">
                    <Code2 size={26} />
                  </span>
                  <span className="art-message">
                    <MessageSquare size={22} />
                  </span>
                  <span className="art-spark">✦</span>
                </div>
                <span className="empty-kicker">你的源码阅读搭档</span>
                <h3>好问题，是读懂代码的开始。</h3>
                <p>
                  从整体结构到一个函数的细节，
                  <br />
                  回答会附上可核对的源码位置。
                </p>
                <div className="question-suggestions">
                  {[
                    "这个项目应该从哪里开始读？",
                    "核心模块之间是怎样协作的？",
                    "测试覆盖了哪些使用场景？",
                  ].map((text) => (
                    <button
                      key={text}
                      disabled={!session || busy || !modelAvailable}
                      onClick={() => {
                        setQuestion(text);
                        questionInput.current?.focus();
                      }}
                    >
                      <span>{text}</span>
                      <ChevronRight size={14} />
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              session.messages.map((message, index) => (
                <MessageCard
                  key={message.id}
                  message={message}
                  offline={session.mode === "offline"}
                  canRegenerate={message.role === "assistant" && index === session.messages.length - 1 && modelAvailable}
                  busy={busy}
                  regenerating={busy && task?.kind === "regenerate" && index === session.messages.length - 1}
                  onRegenerate={() => regenerateAnswer(message)}
                  onSource={openSource}
                />
              ))
            )}
            {busy && session && (
              <div className="chat-thinking" role="status">
                <LoaderCircle size={15} className="spin" />
                正在处理当前任务…
              </div>
            )}
            {(failedTask || pollError) && mobilePanel === "chat" && (
              <div className="chat-task-error" role="alert">
                <CircleAlert size={16} />
                <p>{pollError || task?.error?.message || "任务已中断。"}</p>
                <button
                  className="text-button"
                  onClick={() => setMobilePanel("workspace")}
                >
                  到资料区重试
                </button>
              </div>
            )}
            <div ref={messagesEnd} />
          </div>
          {error && mobilePanel === "chat" && (
            <div className="banner error chat-input-error" role="alert">
              <CircleAlert size={16} />
              <span>{error}</span>
              <button
                className="icon-button"
                aria-label="关闭问答错误提示"
                onClick={() => setError("")}
              >
                <X size={14} />
              </button>
            </div>
          )}
          <Composer {...{ question, setQuestion, questionInput, session, busy, modelAvailable, ask }}
            modelSelector={<ModelSelector settings={modelSettings} busy={busy} error={modelError} onSelect={selectModel} onManage={() => setSettingsOpen(true)} />} />
          <div className="chat-footnote">
            <Clock3 size={11} />
            问答自动保存在本机
          </div>
        </section>
      </div>

    </div>
  );
}
