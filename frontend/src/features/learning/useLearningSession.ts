import { useCallback, useEffect, useRef, useState } from 'react';
import { api, apiDelete, errorMessage } from '../../api';
import type { ChatGPTSelection } from '../../chatgptConnection';
import { useModelConfiguration } from '../../modelConfiguration';
import { isPending } from '../../pollUntil';
import { store } from '../../sessionStorage';
import { useSessionRestore } from '../../hooks/useSessionRestore';
import { useTaskPolling } from '../../hooks/useTaskPolling';
import { replaceWorkbenchLocation } from '../../workbenchHost';
import type { Message, RepoPreview, ReviewReference, SessionDetail, SessionSummary, Task } from '../../types';
import { reviewApi } from '../review/api';

type Events = {
  onPreviewLoaded: (preview: RepoPreview) => void;
  onSessionChanged: (session: SessionDetail) => void;
  onSessionOpened: (session: SessionDetail) => void;
  onTaskCompleted: (kind: string) => void;
  onReset: () => void;
};

/** Own server data and the lifecycle of a repository-learning session. */
export function useLearningSession(events: Events) {
  const callbacks = useRef(events);
  callbacks.current = events;
  const {health, healthReady, healthError, model: modelSettings, modelChanging, modelError, modelAvailable,
    refreshHealth, selectModel: chooseModel, chatgpt} = useModelConfiguration();
  const [chosenChatGPT, setChatGPTSelection] = useState<ChatGPTSelection | null>(null);
  const chatgptAccount = health?.chatgpt_question_available && chatgpt.connected?.plan_enabled ? chatgpt.connected : undefined;
  const chatgptModels = chatgptAccount ? chatgpt.models : [];
  const chatgptLoading = !!chatgptAccount && chatgpt.loading;
  const chatgptSelection = chosenChatGPT ?? (!modelAvailable && chatgptAccount && chatgptModels[0]
    ? {profile_id: chatgptAccount.id, model: chatgptModels[0].id} : null);
  const questionModelAvailable = chatgptSelection
    ? chatgptSelection.profile_id === chatgptAccount?.id && chatgptModels.some(model => model.id === chatgptSelection.model)
    : modelAvailable;
  const questionModelError = (chatgptAccount && chatgpt.modelsError) ||
    (chatgptSelection && !questionModelAvailable && !chatgptLoading ? 'ChatGPT 连接或模型已变更，请重新选择。' : modelError);
  const restoreMode = healthReady ? health?.mode ?? 'live' : null;
  const [history, setHistory] = useState<SessionSummary[]>([]);
  const [showArchived, setShowArchived] = useState(false);
  const [session, setSession] = useState<SessionDetail | null>(null);
  const [preview, setPreview] = useState<RepoPreview | null>(null);
  const [previewId, setPreviewId] = useState<string | null>(null);
  const [task, setTask] = useState<Task | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const requestLock = useRef(false);
  const serviceMode = useRef('live');
  const archiveFilter = useRef(false);
  archiveFilter.current = showArchived;
  const historyRequest = useRef(0);
  const reviewRequest = useRef(0);
  const activeSessionId = useRef<string | null>(null);
  activeSessionId.current = session?.id ?? null;

  const refreshHistory = useCallback(async () => {
    const request = ++historyRequest.current;
    const response = await api<{ sessions: SessionSummary[] }>(`/sessions${archiveFilter.current ? '?archived=true' : ''}`);
    if (request === historyRequest.current) setHistory(response.sessions);
  }, []);
  const refreshReviews = useCallback(async (id: string) => {
    const request = ++reviewRequest.current;
    try {
      const {activity, ...history} = await reviewApi.projectHistory(id);
      // A newer project response may already contain a just-saved answer.
      if (request === reviewRequest.current) {
        setSession(current => current?.id === id
          ? {...current, project_reviews: history, activity: activity ?? current.activity}
          : current);
      }
      return history.reviews.some(isPending);
    } catch (cause) {
      if (request === reviewRequest.current) setError(errorMessage(cause));
      return false;
    }
  }, []);
  useEffect(() => {
    if (restoreMode) void refreshHistory().catch(cause => setError(errorMessage(cause)));
  }, [showArchived, refreshHistory, restoreMode]);

  function rememberSession(id: string | null) {
    store(`yuema.${serviceMode.current}.session`, id);
    replaceWorkbenchLocation({session: id});
  }
  const acceptSession = useCallback((next: SessionDetail) => {
    reviewRequest.current += 1;
    setSession(next);
    setPreview(null);
    setPreviewId(null);
    rememberSession(next.id);
    callbacks.current.onSessionChanged(next);
  }, []);
  const trackTask = useCallback((next: Task) => {
    setTask(next);
    setNotice('');
    if (isPending(next)) store(`yuema.${serviceMode.current}.pending-task`, next.id);
  }, []);
  const onRestored = useCallback((saved: SessionDetail) => callbacks.current.onSessionOpened(saved), []);

  const { pollError, syncing, retryPolling } = useTaskPolling(task, setTask, serviceMode, async (next, isCurrent) => {
    if (next.result?.tree && next.result.full_name) {
      const result = next.result as RepoPreview;
      if (!next.session_id) {
        setSession(null);
        rememberSession(null);
      }
      setPreview(result);
      setPreviewId(next.id);
      callbacks.current.onPreviewLoaded(result);
      setNotice('目录已载入。读取整个仓库后即可开始学习。');
    } else {
      const sessionId = next.result?.session_id ?? next.session_id;
      if (sessionId) {
        const detail = await api<SessionDetail>(`/sessions/${encodeURIComponent(sessionId)}`);
        if (!isCurrent()) return;
        acceptSession(detail);
        if (next.kind.includes('guide')) setNotice('阅读路径已生成并保存。');
        else if (next.kind === 'regenerate') setNotice('新回答已保存，旧版本仍可查看。');
        else if (!next.kind.includes('message') && !next.kind.includes('answer')) {
          setNotice(detail.repo?.import_summary ? `整仓读取完成：${detail.files.length.toLocaleString()} 个文件已保存到本地，问答按需检索相关片段。` : '已保存到本机会话。');
        }
        callbacks.current.onTaskCompleted(next.kind);
      }
      await refreshHistory();
    }
  });
  const restoring = useSessionRestore({ serviceMode, mode: restoreMode, setError, onRestored, acceptSession, trackTask });

  const busy = restoring || submitting || syncing || modelChanging || isPending(task);

  async function action(operation: () => Promise<void>) {
    if (requestLock.current || restoring || syncing || modelChanging || isPending(task)) return;
    requestLock.current = true;
    setSubmitting(true);
    setError(''); setNotice('');
    try { await operation(); }
    catch (cause) { setError(errorMessage(cause)); }
    finally { requestLock.current = false; setSubmitting(false); }
  }
  function resetWorkspace() {
    reviewRequest.current += 1;
    setSession(null); setPreview(null); setPreviewId(null); setTask(null);
    setError(''); setNotice(''); rememberSession(null);
    callbacks.current.onReset();
  }
  function newSession() { if (!busy) resetWorkspace(); }
  function openSession(id: string) {
    void action(async () => {
      const detail = await api<SessionDetail>(`/sessions/${encodeURIComponent(id)}`);
      acceptSession(detail);
      setTask(null);
      callbacks.current.onSessionOpened(detail);
      if (detail.active_task) trackTask(typeof detail.active_task === 'string'
        ? await api<Task>(`/tasks/${encodeURIComponent(detail.active_task)}`) : detail.active_task);
      else if (detail.last_task?.status === 'failed' || detail.last_task?.status === 'interrupted') trackTask(detail.last_task);
    });
  }
  function loadPreview(url: string) {
    if (url.trim()) void action(async () => trackTask(await api<Task>('/previews', {url: url.trim(), session_id: session?.id})));
  }
  function loadLocal(path: string) {
    if (path.trim()) void action(async () => trackTask(await api<Task>('/sessions/local', {repo_path: path.trim(), session_id: session?.id})));
  }
  function readFiles(scope: { all_files: true } | { paths: string[] }) {
    if (!session && !preview) return;
    void action(async () => trackTask(await api<Task>(session?.repo ? `/sessions/${session.id}/files` : '/sessions',
      session?.repo ? scope : {preview_id: previewId, session_id: session?.id, ...scope})));
  }
  function generateGuide() {
    if (session?.repo && modelAvailable) void action(async () => trackTask(await api<Task>(`/sessions/${session.id}/guide`, {})));
  }
  function ask(question: string, review?: ReviewReference) {
    if (!question.trim() || !questionModelAvailable) return;
    void action(async () => {
      const next = await api<Task>(session ? `/sessions/${session.id}/messages` : '/sessions/chat', {
        question: question.trim(), review, chatgpt: chatgptSelection ?? undefined,
      });
      if (!session && next.session_id) {
        rememberSession(next.session_id);
        try { acceptSession(await api<SessionDetail>(`/sessions/${next.session_id}`)); }
        finally { trackTask(next); }
        await refreshHistory();
      } else {
        trackTask(next);
      }
    });
  }
  function regenerateAnswer(message: Message) {
    if (session && questionModelAvailable) void action(async () => trackTask(await api<Task>(
      `/sessions/${session.id}/messages/${encodeURIComponent(message.id)}/regenerate`,
      { expected_version: message.version ?? 1, chatgpt: chatgptSelection ?? undefined })));
  }
  async function deleteSession(id: string) {
    await apiDelete(`/sessions/${encodeURIComponent(id)}`);
    if (activeSessionId.current === id) resetWorkspace();
    await refreshHistory();
  }
  async function selectModel(model: string) {
    if (busy || requestLock.current) return;
    setChatGPTSelection(null);
    await chooseModel(model);
  }
  function selectChatGPTModel(model: string) {
    if (!busy && !requestLock.current && chatgptAccount && chatgptModels.some(option => option.id === model)) {
      setChatGPTSelection({profile_id: chatgptAccount.id, model});
    }
  }

  return { health, healthError, modelSettings, refreshHealth,
    chatgptSelection, chatgptModels, chatgptLoading, selectChatGPTModel, questionModelAvailable, questionModelError,
    history, showArchived, setShowArchived, session, setSession, preview, task, error, setError, notice, submitting,
    busy, modelAvailable, pollError, retryPolling, refreshHistory, refreshReviews, action, trackTask,
    loadPreview, loadLocal, readFiles, generateGuide, ask, regenerateAnswer, deleteSession, selectModel, openSession, newSession };
}
