import { useEffect, useRef } from 'react';
import type { Dispatch, FormEvent, ReactNode, RefObject, SetStateAction } from 'react';
import { ArrowDownToLine, ChevronRight, CircleAlert, Clock3, Code2, FolderGit2, GitPullRequest, LoaderCircle, MessageSquare, X } from 'lucide-react';
import { Composer } from '../../components/Composer';
import { ExportLink } from '../../components/HostActions';
import { ModelSelector } from '../../components/ModelSelector';
import { MessageCard } from '../../components/Messages';
import { inEditor } from '../../workbenchHost';
import { api } from '../../api';
import type { Citation, RepoPreview, ReviewQuestion, Task } from '../../types';
import type { ProjectReviewTarget } from '../review/types';
import type { useLearningSession } from './useLearningSession';
import { ReviewEntry } from './ReviewEntry';

type Props = {
  learning: ReturnType<typeof useLearningSession>;
  repo: RepoPreview | null;
  mobilePanel: 'history' | 'workspace' | 'chat';
  setMobilePanel: Dispatch<SetStateAction<'history' | 'workspace' | 'chat'>>;
  question: string;
  setQuestion: Dispatch<SetStateAction<string>>;
  questionInput: RefObject<HTMLTextAreaElement | null>;
  ask: (event: FormEvent) => void;
  openSource: (citation: Citation) => void;
  onManage: () => void;
  reviewQuestion: ReviewQuestion | null;
  clearReviewQuestion: () => void;
  openReview: (target?: ProjectReviewTarget) => void;
  askAboutReview: (question: ReviewQuestion) => void;
  history?: ReactNode;
  onOpenProject: () => void;
  onDiscussCode: (code: string) => void;
};
export function LearningConversation({learning, repo, mobilePanel, question, setQuestion, questionInput, ask,
  openSource, onManage, reviewQuestion, clearReviewQuestion, openReview, askAboutReview, history, onOpenProject,
  onDiscussCode}: Props) {
  const {session, task, busy, questionModelAvailable: modelAvailable, modelSettings, questionModelError,
    chatgptSelection, chatgptModels, chatgptLoading, selectChatGPTModel,
    selectModel, regenerateAnswer, pollError, error, setError} = learning;
  const failedTask = task?.status === 'failed' || task?.status === 'interrupted';
  const messagesContainer = useRef<HTMLDivElement>(null);
  const messages = session?.messages ?? [];
  const reviews = session?.project_reviews?.reviews ?? [];
  const entries = [...messages, ...reviews];
  const byId = new Map(entries.map(entry => [entry.id, entry]));
  const timeline = session?.activity
    ? session.activity.flatMap(({id}) => {
        const entry = byId.get(id);
        return entry ? [entry] : [];
      })
    : entries;
  const previousConversation = useRef<{id?: string; count: number}>({count: 0});
  useEffect(() => {
    // Restore a saved conversation at its beginning; scroll only after a new
    // answer in the current conversation, never while reading an old one.
    const count = timeline.length;
    const pane = messagesContainer.current;
    if (previousConversation.current.id !== session?.id) {
      pane?.scrollTo({ top: 0, behavior: "instant" });
    } else if (pane && count > previousConversation.current.count) {
      pane.scrollTo({
        top: pane.scrollHeight,
        behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
      });
    }
    previousConversation.current = { id: session?.id, count };
  }, [session?.id, timeline.length]);

  return (
        <section
          className={`chat-panel ${mobilePanel === "chat" || history ? "mobile-visible" : ""}`}
          aria-label={session?.repo ? '项目对话' : '开发对话'}
        >
          {(!inEditor || (session && !history)) && <div className="chat-heading">
            {inEditor ? <h2 className="editor-project-name" title={repo?.full_name}>{session?.learning?.title || repo?.full_name}</h2> : <div>
              <span className="chat-heading-icon">
                <MessageSquare size={18} />
              </span>
              <div className="chat-title-copy"><h2>{session?.repo ? '项目对话' : session?.learning?.title || '新对话'}</h2>{session?.repo && <small>{repo?.full_name}</small>}</div>
              {session && (
                <span className="chat-count">
                  {Math.floor(session.messages.length / 2)} 轮
                </span>
              )}
            </div>}
            {session && (
              <ExportLink
                className="icon-button export-button"
                path={`/sessions/${encodeURIComponent(session.id)}/export`}
                filename="鉴微-对话记录.md"
                title="导出 Markdown"
                aria-label="导出 Markdown 对话记录"
              >
                <ArrowDownToLine size={17} />
                {!inEditor && <span>导出</span>}
              </ExportLink>
            )}
          </div>}
          {!inEditor && session?.repo && <div className="chat-context">
            <span className={session ? "status-dot" : "status-dot muted"} />
            <span className="context-pill">
              {`${session.files.length} 个已读取文件 · ${session.repo.commit.slice(0, 8)}`}
            </span>
            {session?.mode === "offline" && (
              <span className="offline-label">离线样例</span>
            )}
          </div>}
          {history && <div className="editor-history">{history}</div>}
          <div className="messages" ref={messagesContainer} hidden={!!history}>
            {!timeline.length ? !inEditor && (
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
                <h3>这次想解决什么开发问题？</h3>
                <div className="question-suggestions">
                  {(!session?.repo ? ['帮我理解一段报错', '一起讨论实现方案', '把开发记录整理成组会发言'] : [
                    "这个项目应该从哪里开始读？",
                    "核心模块之间是怎样协作的？",
                    "测试覆盖了哪些使用场景？",
                  ]).map((text) => (
                    <button
                      key={text}
                      disabled={busy}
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
              timeline.map(message => 'role' in message ? (
                <MessageCard
                  key={message.id}
                  message={message}
                  offline={session?.mode === "offline"}
                  canRegenerate={message.role === "assistant" && message.id === messages.at(-1)?.id && modelAvailable}
                  busy={busy}
                  regenerating={busy && task?.kind === "regenerate" && message.id === messages.at(-1)?.id}
                  onRegenerate={() => regenerateAnswer(message)}
                  onSource={openSource}
                  onDiscussCode={onDiscussCode}
                />
              ) : <ReviewEntry key={message.id} entry={message} onOpen={openReview} onAsk={askAboutReview}/>)
            )}
            {!inEditor && busy && session && (
              <div className="chat-thinking" role="status">
                <LoaderCircle size={15} className="spin" />
                正在处理当前任务…
              </div>
            )}
            {!inEditor && (failedTask || pollError) && mobilePanel === "chat" && (
              <div className="chat-task-error" role="alert">
                <CircleAlert size={16} />
                <p>{pollError || task?.error?.message || "任务已中断。"}</p>
                <button
                  className="text-button"
                  onClick={() => {
                    if (pollError) learning.retryPolling();
                    else if (task) void learning.action(async () => learning.trackTask(await api<Task>(`/tasks/${task.id}/retry`, {})));
                  }}
                >
                  {pollError ? '恢复查询' : '重试'}
                </button>
              </div>
            )}
          </div>
          {!inEditor && error && mobilePanel === "chat" && (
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
          {(!history || !session) && <Composer {...{ question, setQuestion, questionInput, busy, modelAvailable, ask }}
            providerNotice={chatgptSelection && modelAvailable
              ? (session?.repo ? '消息、近期对话及用到的源码将发给 OpenAI，使用 ChatGPT 套餐额度。' : '消息和近期对话将发给 OpenAI，使用 ChatGPT 套餐额度。') : undefined}
            context={reviewQuestion ? <span className="review-question-context"><GitPullRequest size={14}/>
              <span title={reviewQuestion.title}>追问 · {reviewQuestion.title}</span>
              <button type="button" aria-label="清除审阅话题" onClick={clearReviewQuestion}><X size={14}/></button></span> : undefined}
            projectAction={session?.repo ? <button type="button" className="composer-review" aria-haspopup="dialog"
              onClick={() => openReview()}><GitPullRequest size={15}/>审阅改动</button> :
              <button type="button" className="composer-review" onClick={onOpenProject}><FolderGit2 size={15}/>选择仓库</button>}
            modelSelector={<ModelSelector settings={modelSettings} busy={busy} error={questionModelError}
              onSelect={selectModel} onManage={onManage}
              chatgpt={{models: chatgptModels, selected: chatgptSelection?.model, onSelect: selectChatGPTModel, loading: chatgptLoading}} />} />}
          {!inEditor && <div className="chat-footnote">
            <Clock3 size={11} />
            对话自动保存在本机
          </div>}
        </section>
  );
}
