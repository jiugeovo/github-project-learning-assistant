import { useEffect, useRef, useState } from 'react';
import { errorMessage } from '../../api';
import { useModelConfiguration } from '../../modelConfiguration';
import type { ChatGPTSelection } from '../../chatgptConnection';
import { pollUntil } from '../../pollUntil';
import { reviewApi } from './api';
import { readStored, store } from '../../sessionStorage';
import { chatAddress, conversationView, defaultOptions, focusKey, historyAddress, previewAddress, restoreConversation, saveSetup, stepView } from './conversationNavigation';
import type { ChatView } from './conversationNavigation';
import { pending } from './types';
import type { ConversationStep, ConversationSummary, Decision, DismissReason, EvidenceSelection, EvidenceTab, Finding, Location, ManualFindingDraft, MemoryMatch, Outcome, ProjectMemory, ProjectReview, Recheck, RecheckRecord, Review, ReviewConversation, ReviewOptions, Snapshot } from './types';

function snapshotOptions(saved: Snapshot): ReviewOptions {
  return {repo_path: saved.repo_path, scope: saved.scope, base_ref: saved.options.base_ref, head_ref: saved.options.head_ref,
    include_untracked: saved.options.include_untracked, context_mode: saved.options.context_mode || 'direct'};
}

export function useReviewSession(project?: ProjectReview) {
  const [options, setOptions] = useState<ReviewOptions>(() => defaultOptions(project?.repoPath));
  const [conversation, setConversation] = useState<ReviewConversation | null>(null);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [initializing, setInitializing] = useState(true);
  const [purpose, setPurpose] = useState('');
  const [useProjectMemory, setUseProjectMemory] = useState(false);
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [batch, setBatch] = useState(0);
  const [review, setReview] = useState<Review | null>(null);
  const [inspection, setInspection] = useState<EvidenceSelection | null>(null);
  const {health, healthError, model, modelAvailable: compatibleModelAvailable, modelChanging, modelError, selectModel: chooseModel, chatgpt} = useModelConfiguration();
  const [chatgptSelection, setChatGPTSelection] = useState<ChatGPTSelection | null>(null);
  const modelAvailable = chatgptSelection ? chatgptSelection.profile_id === chatgpt.connected?.id &&
    chatgpt.models.some(option => option.id === chatgptSelection.model) : compatibleModelAvailable;
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [pollRevision, setPollRevision] = useState(0);
  const [pollError, setPollError] = useState('');
  const [stale, setStale] = useState(false);
  const requestLock = useRef(false);
  const listRequest = useRef(0);
  const busy = initializing || submitting || modelChanging || pending(review);

  async function refreshHistory() {
    if (project) return [];
    const request = ++listRequest.current;
    const list = (await reviewApi.conversations()).conversations;
    if (request === listRequest.current) setConversations(list);
    return list;
  }
  async function refreshConversation(id: string) {
    const [chat] = await Promise.all([reviewApi.conversation(id), refreshHistory()]);
    setConversation(current => current?.id === id ? chat : current);
  }
  function editFocus(text: string) {
    setPurpose(text);
    if (conversation) store(focusKey(conversation.id), text);
  }
  function acceptReview(detail: Review, findingId?: string, recheckId?: string) {
    const saved = detail.snapshot;
    const finding = detail.result?.findings.find(f => f.id === findingId);
    if (findingId && !finding) setError('这条审阅中找不到所选意见。');
    const target = project?.target?.reviewId === detail.id ? project.target : undefined;
    const location = target?.findingId === findingId ? target?.location : undefined;
    setInspection(finding && (recheckId || location) ? {tab: recheckId ? 'basis' : 'source',
      location: location ?? finding.location, origin: {reviewId: detail.id, findingId: finding.id, recheckId}} : null);
    setReview(detail);
    setSnapshot(saved);
    setOptions(snapshotOptions(saved));
    setBatch(detail.batch_index);
    setStale(false);
    if (!project) historyAddress(detail.id, findingId, recheckId);
    if (findingId && !recheckId && !location) requestAnimationFrame(() => document.getElementById(`finding-${findingId}`)?.focus());
  }
  function acceptPreview(saved: Snapshot, selected = 0) {
    const index = selected >= 0 && selected < saved.batch_count ? selected : 0;
    setSnapshot(saved);
    setOptions(snapshotOptions(saved));
    setReview(null);
    setInspection(null);
    setBatch(index);
    setStale(false);
    if (!project) previewAddress(saved.id, index);
  }
  function present(chat: ReviewConversation | null, view: ChatView) {
    setConversation(chat);
    setPollError('');
    setError('');
    setNotice('');
    setPurpose((chat && readStored(focusKey(chat.id))) ?? (view.kind === 'review' ? view.review.purpose : ''));
    if (view.kind === 'review') setUseProjectMemory(view.review.memory_context?.enabled ?? false);
    else if (chat?.id !== conversation?.id) setUseProjectMemory(false);
    if (view.kind === 'review') acceptReview(view.review, view.findingId, view.recheckId);
    else if (view.kind === 'preview') acceptPreview(view.snapshot, view.batch);
    else {
      setOptions(view.options);
      setSnapshot(null);
      setReview(null);
      setInspection(null);
      setBatch(0);
      setStale(false);
      if (!project) chatAddress(chat?.id);
    }
  }

  useEffect(() => {
    let cancelled = false;
    const address = location.hash;
    void (async () => {
      if (project) {
        const {conversationId, target} = project;
        if (!conversationId) return;
        const chat = await reviewApi.conversation(conversationId);
        const view: ChatView = target
          ? {kind:'review', review:await reviewApi.detail(target.reviewId), findingId:target.findingId}
          : await conversationView(chat);
        if (!cancelled) present(chat,view);
        return;
      }
      const list = await refreshHistory();
      if (cancelled) return;
      const selected = await restoreConversation(address,list);
      if (cancelled || location.hash !== address) return;
      if (selected) {
        present(selected.chat,selected.view);
        if (address === '#review' || address.startsWith('#review/chat/')) chatAddress(selected.chat.id);
      }
    })().catch(cause => {if (!cancelled) setError(errorMessage(cause));})
      .finally(() => {if (!cancelled) setInitializing(false);});
    return () => {cancelled = true;};
  }, []);

  useEffect(() => {
    if (!review || !pending(review)) return;
    const rid = review.id;
    return pollUntil(
      () => reviewApi.detail(rid),
      async next => {
        setReview(next); setPollError('');
        if (pending(next)) return true;
        if (next.status === 'succeeded') setNotice(next.result?.simulated ? '离线演练已保存，不代表真实缺陷判断。' : '当前批次审阅已保存，请逐条核对意见。');
        project?.onChange();
        await refreshConversation(next.conversation_id);
        return false;
      },
      cause => setPollError(errorMessage(cause)),
    );
  }, [review?.id, pollRevision]);

  async function action(operation: () => Promise<void>, allowNavigation = false) {
    if (initializing || requestLock.current || modelChanging || (pending(review) && !allowNavigation)) return;
    requestLock.current = true; setSubmitting(true); setError(''); setNotice('');
    try {await operation();} catch (cause) {setError(errorMessage(cause));}
    finally {requestLock.current = false; setSubmitting(false);}
  }
  function changeOptions(changes: Partial<ReviewOptions>) {
    const next = {...options, ...changes};
    setOptions(next);
    if (conversation) saveSetup(conversation.id, next);
    setSnapshot(null);
    setReview(null);
    setInspection(null);
    setStale(false);
    setNotice('');
    if (!project) chatAddress(conversation?.id);
  }
  function preview() {
    if (!conversation && !project) return;
    void action(async () => {
      const next = await reviewApi.preview(options,conversation?.id,purpose,project?.sessionId);
      project?.onChange();
      saveSetup(next.conversation_id,null);
      if (purpose) store(focusKey(next.conversation_id),purpose);
      const [chat] = await Promise.all([reviewApi.conversation(next.conversation_id), refreshHistory()]);
      present(chat,{kind:'preview',snapshot:next});
      setNotice(next.batch_count ? `快照已保存，共 ${next.batch_count} 批。预览未调用模型。` : '没有可审阅的文本修改，请查看改动范围及跳过原因。');
    });
  }
  function openConversation(id: string) {
    void action(async () => {
      const chat = await reviewApi.conversation(id);
      present(chat,await conversationView(chat));
      chatAddress(id);
    }, true);
  }
  function openStep(step: ConversationStep) {
    if (!conversation) return;
    void action(async () => present(conversation,await stepView(step)), true);
  }
  function newConversation() {
    void action(async () => {
      const chat = await reviewApi.newConversation();
      const clean = defaultOptions(options.repo_path);
      if (clean.repo_path) saveSetup(chat.id,clean);
      listRequest.current++;
      setConversations(previous => [chat,...previous]);
      present(chat,{kind:'setup',options:clean});
    }, true);
  }
  async function deleteConversation(id: string) {
    let deleted = false;
    await action(async () => {
      await reviewApi.deleteConversation(id);
      deleted = true;
      saveSetup(id, null);
      store(focusKey(id), null);
      listRequest.current++;
      setConversations(list => list.filter(chat => chat.id !== id));
      const deletingCurrent = conversation?.id === id;
      if (deletingCurrent) present(null, {kind:'setup', options:defaultOptions()});

      const [next] = await refreshHistory();
      if (deletingCurrent && next) {
        const chat = await reviewApi.conversation(next.id);
        present(chat, await conversationView(chat));
        chatAddress(chat.id);
      } else if (!deletingCurrent) await refreshPreviewMemories();
      setNotice('已删除审阅对话。');
    }, true);
    return deleted;
  }
  async function refreshPreviewMemories() {
    if (!snapshot || review || !snapshot.batches.some(item => item.memory_matches?.length)) return;
    const refreshed = await reviewApi.savedPreview(snapshot.id);
    setSnapshot(refreshed);
    setInspection(current => {
      const origin = current?.origin;
      if (!origin) return current;
      const source = refreshed.batches[batch]?.memory_matches?.some(memory =>
        memory.source_available && memory.review_id === origin.reviewId && memory.finding_id === origin.findingId
        && (memory.recheck_snapshot_id ?? undefined) === origin.recheckId);
      return source ? current : null;
    });
  }
  async function deleteProjectMemory(memory: ProjectMemory) {
    let deleted = false;
    await action(async () => {
      await reviewApi.deleteMemory(memory.id);
      deleted = true;
      if (review?.id === memory.review_id) setReview(await reviewApi.detail(review.id));
      if (snapshot?.batches.some(item => item.memory_matches?.some(match => match.id === memory.id))) {
        await refreshPreviewMemories();
      }
    }, true);
    return deleted;
  }
  function chooseBatch(index: number) {
    setBatch(index);
    setInspection(null);
    if (!project && snapshot && !review) previewAddress(snapshot.id, index);
    if (!project && review) historyAddress(review.id);
  }
  function start(snapshotId: string, batchIndex: number, reviewPurpose: string) {
    if (!modelAvailable) return;
    void action(async () => {
      const next = await reviewApi.start(snapshotId, batchIndex, reviewPurpose, useProjectMemory, chatgptSelection ?? undefined);
      project?.onChange();
      store(focusKey(next.conversation_id),null);
      const [chat] = await Promise.all([reviewApi.conversation(next.conversation_id), refreshHistory()]);
      present(chat,{kind:'review',review:next});
    });
  }
  function openReview(id: string, findingId?: string) {
    void action(async () => {
      const detail = await reviewApi.detail(id);
      const chat = conversation?.id === detail.conversation_id ? conversation : await reviewApi.conversation(detail.conversation_id);
      present(chat,{kind:'review',review:detail,findingId});
    }, true);
  }
  function checkFreshness() {
    if (!review) return;
    void action(async () => {
      const result = await reviewApi.check(review.id);
      setStale(result.stale); setNotice(result.stale ? '仓库已变化。旧结果仍对应已保存快照，请重新预览后复审。' : '审阅快照仍与所选 Git 改动一致。');
    });
  }
  function inspect(next: EvidenceSelection) {
    setInspection(next);
    if (!project && review) {
      const origin = next.origin;
      historyAddress(review.id, origin?.findingId, next.tab === 'basis' ? origin?.recheckId : undefined);
    }
  }
  function inspectFinding(f: Finding, tab: EvidenceTab = 'source', location = f.location, sid?: string) {
    if (!review) return;
    const newestFirst = [...(f.rechecks ?? [])].reverse();
    const saved = newestFirst.find(record => record.outcome !== 'pending') ?? newestFirst[0];
    inspect({tab, location, origin: {reviewId:review.id, findingId:f.id, recheckId:sid ?? saved?.snapshot_id}});
  }
  function inspectMemory(memory: MemoryMatch, tab: EvidenceTab, location: Location = memory.matches[0]) {
    const origin = memory.source_available
      ? {reviewId:memory.review_id, findingId:memory.finding_id, recheckId:memory.recheck_snapshot_id ?? undefined}
      : undefined;
    inspect({tab, location, origin});
  }
  function closeEvidence() {
    if (!project && review) historyAddress(review.id, inspection?.origin?.findingId);
    setInspection(null);
  }
  function feedback(fid: string, decision: Decision, note: string, reason?: DismissReason) {
    if (!review) return;
    void action(async () => {
      setReview(await reviewApi.feedback(review.id, fid, decision, note, reason));
      await refreshHistory();
    });
  }
  async function addManualFinding(draft: ManualFindingDraft) {
    if (review?.status !== 'succeeded') return null;
    let id: string | null = null;
    await action(async () => {
      const saved = await reviewApi.addManualFinding(review.id, draft);
      id = saved.finding_id;
      setReview(saved.review);
      project?.onChange();
      setNotice('人工意见已保存。');
    });
    return id;
  }
  function rememberRecheck(rid: string, fid: string, record: RecheckRecord) {
    setReview(current => {
      if (current?.id !== rid || !current.result) return current;
      const findings = current.result.findings.map(finding => {
        if (finding.id !== fid) return finding;
        const records = finding.rechecks ?? [];
        const exists = records.some(item => item.snapshot_id === record.snapshot_id);
        return {...finding, rechecks: exists ? records.map(item => item.snapshot_id === record.snapshot_id ? record : item) : [...records, record]};
      });
      return {...current, result: {...current.result, findings}};
    });
  }
  function setProjectMemory(fid: string, remember: boolean, sid?: string, reason?: string) {
    if (!review) return;
    const rid = review.id;
    void action(async () => {
      const sources = await reviewApi.projectMemory(rid, fid, remember, sid, reason);
      setReview(current => current?.id === rid ? {...current, remembered_sources: sources} : current);
    });
  }
  function createRecheck(finding: Finding) {
    if (!review) return;
    const rid = review.id;
    void action(async () => {
      const detail = await reviewApi.createRecheck(rid, finding.id);
      rememberRecheck(rid, finding.id, detail.record);
      inspect({tab:'basis', location:finding.location, savedRecheck:detail,
        origin:{reviewId:rid, findingId:finding.id, recheckId:detail.record.snapshot_id}});
      await refreshConversation(review.conversation_id);
    });
  }
  function saveRecheck(recheck: Recheck, outcome: Outcome, note: string) {
    if (review?.id !== recheck.origin.review_id) return;
    const {review_id: rid, finding_id: fid} = recheck.origin;
    void action(async () => {
      const record = await reviewApi.saveRecheck(rid, fid, recheck.record.snapshot_id, outcome, note);
      rememberRecheck(rid, fid, record);
      setInspection(current => current?.origin?.recheckId === record.snapshot_id ? {...current, savedRecheck:{...recheck, record}} : current);
      if (review.remembered_sources?.[fid]?.includes(record.snapshot_id)) setReview(await reviewApi.detail(rid));
      await refreshConversation(review.conversation_id);
    });
  }
  async function selectModel(name: string) {
    if (busy || requestLock.current) return;
    setChatGPTSelection(null);
    await chooseModel(name);
  }
  function selectChatGPTModel(name: string) {
    if (!busy && !requestLock.current && chatgpt.connected && chatgpt.models.some(option => option.id === name)) {
      setChatGPTSelection({profile_id: chatgpt.connected.id, model: name});
    }
  }
  return {
    options, changeOptions, purpose, setPurpose:editFocus, snapshot, batch, setBatch: chooseBatch, review, conversations, conversation, inspection, project,
    health, healthError, model, modelError, modelAvailable, chatgptSelection, selectChatGPTModel, chatgptModels: chatgpt.models,
    busy, initializing, navigationBusy: initializing || submitting || modelChanging, submitting, error, notice, stale, pollError, retryPoll: () => setPollRevision(n => n + 1),
    preview, openConversation, openStep, newConversation, deleteConversation, start, openReview, checkFreshness, inspect, inspectFinding, inspectMemory, closeEvidence,
    feedback, addManualFinding, setProjectMemory, useProjectMemory, setUseProjectMemory, deleteProjectMemory, createRecheck, saveRecheck, selectModel,
  };
}
export type ReviewSession = ReturnType<typeof useReviewSession>;
