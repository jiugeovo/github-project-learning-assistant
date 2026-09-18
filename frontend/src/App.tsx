import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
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
  FileText,
  FolderGit2,
  GitBranch,
  Github,
  History,
  LoaderCircle,
  MessageSquare,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  X,
} from "lucide-react";
import { api, errorMessage, safeExternalUrl } from "./api";
import type {
  Citation,
  Health,
  RepoPreview,
  SessionDetail,
  SessionSummary,
  Task,
} from "./types";

const MAX_FILES = 20;
const MAX_BYTES = 1024 * 1024;
const isPending = (task: Task | null) =>
  task?.status === "queued" || task?.status === "running";
const bytesLabel = (size: number) =>
  size < 1024 ? `${size} B` : `${(size / 1024).toFixed(1)} KiB`;
const readStored = (key: string) => {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
};
const store = (key: string, value: string | null) => {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {
    /* Session remains usable without storage. */
  }
};

function Markdown({ text }: { text: string }) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      skipHtml
      components={{
        a: ({ href, children }) =>
          safeExternalUrl(href) ? (
            <a
              href={safeExternalUrl(href)}
              target="_blank"
              rel="noopener noreferrer"
            >
              {children}
            </a>
          ) : (
            <span>{children}</span>
          ),
        img: ({ alt }) => (
          <span className="omitted-image">
            {alt ? `[图片：${alt}]` : "[图片]"}
          </span>
        ),
      }}
    >
      {text}
    </ReactMarkdown>
  );
}

function Source({ citation }: { citation: Citation }) {
  const href = safeExternalUrl(citation.url);
  const content = (
    <>
      {citation.id && <strong>[{citation.id}]</strong>}
      <FileCode2 size={13} />
      <span>{citation.path}</span>
      <small>
        L{citation.start_line}
        {citation.end_line !== citation.start_line
          ? `–${citation.end_line}`
          : ""}
      </small>
      {href && <ExternalLink size={11} />}
    </>
  );
  return href ? (
    <a
      className="source-link"
      href={href}
      target="_blank"
      rel="noopener noreferrer"
    >
      {content}
    </a>
  ) : (
    <span className="source-link">{content}</span>
  );
}

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState(false);
  const [history, setHistory] = useState<SessionSummary[]>([]);
  const [session, setSession] = useState<SessionDetail | null>(null);
  const [preview, setPreview] = useState<RepoPreview | null>(null);
  const [previewId, setPreviewId] = useState<string | null>(null);
  const [task, setTask] = useState<Task | null>(null);
  const [pollError, setPollError] = useState("");
  const [pollVersion, setPollVersion] = useState(0);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const requestLock = useRef(false);
  const serviceMode = useRef("live");
  const [url, setUrl] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [filter, setFilter] = useState("");
  const [visibleFiles, setVisibleFiles] = useState(120);
  const [question, setQuestion] = useState("");
  const [mobilePanel, setMobilePanel] = useState<
    "history" | "workspace" | "chat"
  >("workspace");
  const [workspaceTab, setWorkspaceTab] = useState<"files" | "guide">("files");
  const messagesEnd = useRef<HTMLDivElement>(null);
  const questionInput = useRef<HTMLTextAreaElement>(null);
  const busy = submitting || syncing || isPending(task);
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
    file.path.toLowerCase().includes(filter.toLowerCase()),
  );

  const refreshHistory = useCallback(async () => {
    const response = await api<{ sessions: SessionSummary[] }>("/sessions");
    setHistory(response.sessions);
  }, []);

  const rememberSession = (id: string | null) => {
    store(`yuema.${serviceMode.current}.session`, id);
    const address = new URL(window.location.href);
    if (id) address.searchParams.set("session", id);
    else address.searchParams.delete("session");
    window.history.replaceState(null, "", address);
  };

  const acceptSession = useCallback((next: SessionDetail) => {
    setSession(next);
    setPreview(null);
    setPreviewId(null);
    setSelected([]);
    setFilter("");
    rememberSession(next.id);
  }, []);

  const trackTask = useCallback((next: Task) => {
    setTask(next);
    setPollError("");
    setNotice("");
    if (isPending(next))
      store(`yuema.${serviceMode.current}.pending-task`, next.id);
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function initialize() {
      const healthResult = await api<Health>("/health").catch(() => null);
      if (cancelled) return;
      setHealth(healthResult);
      setHealthError(!healthResult);
      serviceMode.current = healthResult?.mode ?? "live";
      const previousMode = readStored("yuema.last-mode");
      if (previousMode && previousMode !== serviceMode.current) {
        const address = new URL(window.location.href);
        address.searchParams.delete("session");
        window.history.replaceState(null, "", address);
      }
      store("yuema.last-mode", serviceMode.current);
      try {
        await refreshHistory();
        const id =
          new URL(window.location.href).searchParams.get("session") ||
          readStored(`yuema.${serviceMode.current}.session`);
        if (id) {
          const saved = await api<SessionDetail>(
            `/sessions/${encodeURIComponent(id)}`,
          );
          if (cancelled) return;
          acceptSession(saved);
          setWorkspaceTab(saved.guide ? "guide" : "files");
          if (saved.active_task) {
            const active =
              typeof saved.active_task === "string"
                ? await api<Task>(
                    `/tasks/${encodeURIComponent(saved.active_task)}`,
                  )
                : saved.active_task;
            if (!cancelled) trackTask(active);
          } else if (
            saved.last_task?.status === "failed" ||
            saved.last_task?.status === "interrupted"
          ) {
            trackTask(saved.last_task);
          }
        }
        const pending = readStored(`yuema.${serviceMode.current}.pending-task`);
        if (pending && !cancelled) {
          try {
            const restored = await api<Task>(
              `/tasks/${encodeURIComponent(pending)}`,
            );
            if (!cancelled) trackTask(restored);
          } catch {
            store(`yuema.${serviceMode.current}.pending-task`, null);
          }
        }
      } catch (cause) {
        if (!cancelled) setError(errorMessage(cause));
      }
    }
    void initialize();
    return () => {
      cancelled = true;
    };
  }, [acceptSession, refreshHistory, trackTask]);

  useEffect(() => {
    if (!task) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const id = task.id;
    async function poll() {
      try {
        const next = await api<Task>(`/tasks/${encodeURIComponent(id)}`);
        if (cancelled) return;
        if (next.status === "succeeded") setSyncing(true);
        setTask(next);
        setPollError("");
        if (isPending(next)) {
          timer = setTimeout(() => void poll(), 1000);
          return;
        }
        store(`yuema.${serviceMode.current}.pending-task`, null);
        if (next.status !== "succeeded") return;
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
                    file.path === path && file.supported && file.size <= 262144,
                ),
              )
              .slice(0, MAX_FILES),
          );
          setWorkspaceTab("files");
          setMobilePanel("workspace");
          setFilter("");
          setNotice("目录已载入。调整要读取的文件，然后创建学习会话。");
        } else {
          const sessionId = next.result?.session_id ?? next.session_id;
          if (sessionId) {
            const detail = await api<SessionDetail>(
              `/sessions/${encodeURIComponent(sessionId)}`,
            );
            if (cancelled) return;
            acceptSession(detail);
            if (next.kind.includes("guide")) {
              setWorkspaceTab("guide");
              setNotice("阅读路径已生成并保存。");
            }
            if (next.kind.includes("message") || next.kind.includes("answer")) {
              setQuestion("");
              setMobilePanel("chat");
            } else if (!next.kind.includes("guide"))
              setNotice("已保存到本机会话。");
          }
          await refreshHistory();
        }
      } catch (cause) {
        if (!cancelled) setPollError(errorMessage(cause));
      } finally {
        if (!cancelled) setSyncing(false);
      }
    }
    void poll();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
    // Task id identifies one immutable operation; status changes must not restart polling.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [task?.id, pollVersion, acceptSession, refreshHistory]);

  useEffect(() => {
    messagesEnd.current?.scrollIntoView({
      behavior: "smooth",
      block: "nearest",
    });
  }, [session?.messages.length]);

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
      setWorkspaceTab(detail.guide ? "guide" : "files");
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
    setWorkspaceTab("files");
    setMobilePanel("workspace");
    rememberSession(null);
  }

  function readFiles() {
    if (!selectedFiles.length || limitExceeded) return;
    void action(async () =>
      trackTask(
        await api<Task>(
          session ? `/sessions/${session.id}/files` : "/sessions",
          session
            ? { paths: selectedFiles.map((file) => file.path) }
            : {
                preview_id: previewId,
                paths: selectedFiles.map((file) => file.path),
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
        file.size <= 262144 &&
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

  const failedTask =
    task?.status === "failed" || task?.status === "interrupted";
  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">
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

      <div className="app-grid">
        <aside
          className={`history-panel ${mobilePanel === "history" ? "mobile-visible" : ""}`}
          aria-label="学习历史"
        >
          <button className="new-session" onClick={newSession} disabled={busy}>
            <Plus size={18} />
            新的学习会话
          </button>
          <div className="panel-eyebrow">
            <span>学习历史</span>
            <span>
              {history.length ? String(history.length).padStart(2, "0") : ""}
            </span>
          </div>
          <div className="history-list">
            {!history.length ? (
              <div className="history-empty">
                <History size={22} />
                <p>从一个仓库开始</p>
                <span>学习记录会保存在这里</span>
              </div>
            ) : (
              history.map((item) => (
                <button
                  key={item.id}
                  className={`history-item ${session?.id === item.id ? "active" : ""}`}
                  disabled={busy}
                  onClick={() => openSession(item.id)}
                >
                  <FolderGit2 size={17} />
                  <span>
                    <strong>{item.full_name.split("/").pop()}</strong>
                    <small>
                      {item.full_name.split("/")[0]} · {item.file_count} 个文件
                    </small>
                    <time dateTime={item.updated_at}>
                      {new Date(item.updated_at).toLocaleDateString("zh-CN", {
                        month: "short",
                        day: "numeric",
                      })}
                    </time>
                  </span>
                  {session?.id === item.id && <span className="current-dot" />}
                </button>
              ))
            )}
          </div>
          <div className="sidebar-bottom">
            <span className="local-icon">
              <GitBranch size={17} />
            </span>
            <div>
              <strong>本机保存</strong>
            </div>
          </div>
        </aside>

        <main
          id="main-content"
          className={`workspace-panel ${mobilePanel === "workspace" ? "mobile-visible" : ""}`}
        >
          <div className="workspace-heading">
            <div>
              <h1>{repo ? "仓库工作区" : "从读懂一个项目开始"}</h1>
            </div>
            <BookOpen className="heading-icon" size={25} />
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
                    聊天模型尚未配置。现在可以载入仓库和选择文件；本地配置完成并重启服务后，刷新页面即可提问。
                  </span>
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
                      setPollError("");
                      setPollVersion((value) => value + 1);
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
                选择一个公开 Python 仓库，找到入口，
                <br className="desktop-break" />
                再带着问题深入代码。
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
                </button>
              </div>
              {!repo && (
                <div className="try-example">
                  <span>从小项目试起</span>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => setUrl("https://github.com/dbader/schedule")}
                  >
                    dbader/schedule <ArrowUp size={12} />
                  </button>
                </div>
              )}
            </form>
          )}

          {repo ? (
            <>
              <section className="repo-card" aria-label="仓库信息">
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
              </section>
              <div
                className="workspace-tabs"
                role="tablist"
                aria-label="仓库资料"
              >
                <button
                  role="tab"
                  aria-selected={workspaceTab === "files"}
                  aria-controls="files-panel"
                  id="files-tab"
                  onClick={() => setWorkspaceTab("files")}
                >
                  <FileCode2 size={16} />
                  文件<span>{session?.files.length ?? 0}</span>
                </button>
                <button
                  role="tab"
                  aria-selected={workspaceTab === "guide"}
                  aria-controls="guide-panel"
                  id="guide-tab"
                  onClick={() => setWorkspaceTab("guide")}
                >
                  <BookOpen size={16} />
                  阅读路径
                </button>
              </div>
              {workspaceTab === "files" ? (
                <section
                  id="files-panel"
                  role="tabpanel"
                  aria-labelledby="files-tab"
                  className="files-panel"
                >
                  <div className="section-description">
                    <p>
                      {session
                        ? "已读取文件保持不变，可继续补充同一版本的资料。"
                        : "已推荐入口与文档，你也可以自行选择。"}
                    </p>
                    <button
                      className="text-button"
                      onClick={recommend}
                      disabled={busy}
                    >
                      恢复推荐
                    </button>
                  </div>
                  <div className="file-search">
                    <Search size={15} />
                    <input
                      aria-label="筛选文件路径"
                      placeholder="筛选文件路径…"
                      value={filter}
                      onChange={(event) => {
                        setFilter(event.target.value);
                        setVisibleFiles(120);
                      }}
                    />
                    <span>{tree.length}</span>
                  </div>
                  <div className="file-list">
                    {tree.slice(0, visibleFiles).map((file) => {
                      const loaded = loadedPaths.has(file.path);
                      const disabled =
                        busy || loaded || !file.supported || file.size > 262144;
                      return (
                        <label
                          key={file.path}
                          className={`file-row ${loaded ? "loaded" : ""} ${!file.supported || file.size > 262144 ? "unsupported" : ""}`}
                          title={file.reason || file.path}
                        >
                          <input
                            type="checkbox"
                            checked={loaded || selected.includes(file.path)}
                            disabled={disabled}
                            onChange={(event) =>
                              setSelected((previous) =>
                                event.target.checked
                                  ? [...previous, file.path]
                                  : previous.filter(
                                      (path) => path !== file.path,
                                    ),
                              )
                            }
                          />
                          <span className="file-checkbox">
                            <Check size={11} />
                          </span>
                          {file.path.endsWith(".py") ? (
                            <FileCode2 size={16} />
                          ) : (
                            <FileText size={16} />
                          )}
                          <span className="file-name">
                            {file.path}
                            <small>
                              {loaded
                                ? "已读取"
                                : file.size > 262144
                                  ? "超过 256 KiB"
                                  : !file.supported
                                    ? "暂不支持"
                                    : file.recommended
                                      ? file.reason || "推荐阅读"
                                      : bytesLabel(file.size)}
                            </small>
                          </span>
                          {file.recommended && !loaded && (
                            <span
                              className="recommended-dot"
                              title="推荐文件"
                            />
                          )}
                        </label>
                      );
                    })}
                    {!tree.length && (
                      <div className="inline-empty">没有匹配的文件</div>
                    )}
                    {tree.length > visibleFiles && (
                      <button
                        className="show-more"
                        onClick={() => setVisibleFiles((value) => value + 120)}
                      >
                        继续显示文件（剩余 {tree.length - visibleFiles}）
                      </button>
                    )}
                  </div>
                  <div className="file-selection-footer">
                    <div className={limitExceeded ? "limit-exceeded" : ""}>
                      <strong>{totalCount} / 20 个文件</strong>
                      <span>{bytesLabel(totalBytes)} / 1 MiB</span>
                    </div>
                    <button
                      className="primary-button"
                      onClick={readFiles}
                      disabled={busy || !selectedFiles.length || limitExceeded}
                    >
                      {session ? "补充读取" : "开始学习"}
                      <ArrowRight size={16} />
                    </button>
                  </div>
                  {limitExceeded && (
                    <p className="field-error" role="alert">
                      已超出读取上限，请减少所选文件。
                    </p>
                  )}
                </section>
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
                            <h3>{step.title}</h3>
                            <div className="markdown guide-reason">
                              <Markdown text={step.reason} />
                            </div>
                            {step.citation && (
                              <Source citation={step.citation} />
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
              <h2>源码问答</h2>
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
              </a>
            )}
          </div>
          <div className="chat-context">
            <span className={session ? "status-dot" : "status-dot muted"} />
            <span>
              {session
                ? `${session.files.length} 个已读取文件 · ${session.repo.commit.slice(0, 8)}`
                : "载入仓库后开始对话"}
            </span>
            {session?.mode === "offline" && (
              <span className="offline-label">离线样例</span>
            )}
          </div>
          <div className="messages">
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
                <h3>不懂的地方，问下去。</h3>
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
                      {text}
                      <ChevronRight size={14} />
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              session.messages.map((message) => (
                <article
                  key={message.id}
                  className={`message ${message.role === "user" ? "user-message" : "assistant-message"}`}
                >
                  <div className="message-label">
                    {message.role === "user" ? (
                      <>
                        <span className="user-avatar">我</span>你
                      </>
                    ) : (
                      <>
                        <span className="assistant-avatar">
                          <Code2 size={14} />
                        </span>
                        阅码
                        {session.mode === "offline" && <small>离线样例</small>}
                      </>
                    )}
                  </div>
                  <div className="markdown">
                    <Markdown text={message.content} />
                  </div>
                  {message.citations?.length > 0 && (
                    <div className="message-sources">
                      <span className="sources-label">源码出处</span>
                      {message.citations.map((citation, index) => (
                        <Source
                          key={`${citation.path}-${citation.start_line}-${index}`}
                          citation={citation}
                        />
                      ))}
                    </div>
                  )}
                </article>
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
          <form className="composer" onSubmit={ask}>
            <label className="sr-only" htmlFor="question">
              向当前仓库提问
            </label>
            <textarea
              ref={questionInput}
              id="question"
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              placeholder={
                !session
                  ? "先载入一个仓库…"
                  : !modelAvailable
                    ? "配置聊天模型后开始提问…"
                    : "关于这段源码，你想了解什么？"
              }
              disabled={!session || busy || !modelAvailable}
              rows={3}
              maxLength={4000}
              onKeyDown={(event) => {
                if (
                  event.key === "Enter" &&
                  !event.shiftKey &&
                  !event.nativeEvent.isComposing
                ) {
                  event.preventDefault();
                  if (!busy && question.trim() && session && modelAvailable)
                    ask(event);
                }
              }}
            />
            <div className="composer-bottom">
              <span>
                <CornerHint />
                Enter 发送 · Shift + Enter 换行
              </span>
              <button
                className="send-button"
                type="submit"
                disabled={
                  !session || busy || !modelAvailable || !question.trim()
                }
                aria-label="发送问题"
              >
                {busy ? (
                  <LoaderCircle size={17} className="spin" />
                ) : (
                  <ArrowUp size={19} />
                )}
              </button>
            </div>
          </form>
          <div className="chat-footnote">
            <Clock3 size={11} />
            问答自动保存在本机
          </div>
        </section>
      </div>
    </div>
  );
}

function CornerHint() {
  return (
    <span aria-hidden="true" className="keyboard-hint">
      ↵
    </span>
  );
}
