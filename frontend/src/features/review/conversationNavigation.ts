import { readStored, store } from '../../sessionStorage';
import { replaceWorkbenchLocation } from '../../workbenchHost';
import { reviewApi } from './api';
import type { ConversationStep, ConversationSummary, Review, ReviewConversation, ReviewOptions, Snapshot } from './types';

export type ChatView =
  | {kind:'setup'; options: ReviewOptions}
  | {kind:'preview'; snapshot: Snapshot; batch?:number}
  | {kind:'review'; review: Review; findingId?:string; recheckId?:string};

export const defaultOptions = (repo = ''): ReviewOptions => ({
  repo_path:repo, scope:'worktree', base_ref:'main', head_ref:'HEAD', include_untracked:false, context_mode:'crossfile',
});
const setupKey = (id: string) => 'review-conversation-setup-' + id;
export function saveSetup(id: string, options: ReviewOptions | null) {
  store(setupKey(id), options ? JSON.stringify(options) : null);
}
function setupDraft(id: string): ReviewOptions | null {
  const raw = readStored(setupKey(id));
  if (!raw) return null;
  try {return JSON.parse(raw) as ReviewOptions;} catch {return null;}
}
export const focusKey = (id: string) => 'review-conversation-focus-' + id;
export function chatAddress(id?: string) {
  replaceWorkbenchLocation({hash: id ? '#review/chat/' + id : '#review'});
}

export function historyAddress(id: string, findingId?: string, recheckId?: string) {
  const parts = ['review', id];
  if (findingId) parts.push('findings', findingId);
  if (recheckId) parts.push('rechecks', recheckId);
  replaceWorkbenchLocation({hash: `#${parts.join('/')}`});
}

export function previewAddress(id: string, batch: number) {
  const suffix = batch ? `/batches/${batch + 1}` : '';
  replaceWorkbenchLocation({hash: `#review/preview/${id}${suffix}`});
}

export async function stepView(step: ConversationStep): Promise<ChatView> {
  if (step.kind === 'preview') return {kind:'preview',snapshot:await reviewApi.savedPreview(step.id)};
  if (step.kind === 'recheck') return {kind:'review',review:await reviewApi.detail(step.review_id),findingId:step.finding_id,recheckId:step.id};
  return {kind:'review',review:await reviewApi.detail(step.id)};
}
export async function conversationView(chat: ReviewConversation): Promise<ChatView> {
  const draft = setupDraft(chat.id);
  const last = chat.steps.at(-1);
  if (draft || !last) return {kind:'setup',options:draft ?? defaultOptions(chat.repo_path)};
  return stepView(last);
}

export async function restoreConversation(hash: string, list: ConversationSummary[]): Promise<{chat: ReviewConversation; view: ChatView} | null> {
  const preview = hash.match(/^#review\/preview\/([a-f0-9]{32})(?:\/batches\/(\d+))?$/);
  if (preview) {
    const snapshot = await reviewApi.savedPreview(preview[1]);
    return {chat:await reviewApi.conversation(snapshot.conversation_id), view:{kind:'preview',snapshot,batch:Number(preview[2] || 1)-1}};
  }
  const review = hash.match(/^#review\/([a-f0-9]{32})(?:\/findings\/(F\d+)(?:\/rechecks\/([a-f0-9]{32}))?)?$/);
  if (review) {
    const detail = await reviewApi.detail(review[1]);
    return {chat:await reviewApi.conversation(detail.conversation_id),view:{kind:'review',review:detail,findingId:review[2],recheckId:review[3]}};
  }
  const cid = hash.match(/^#review\/chat\/([a-f0-9]{32})$/)?.[1] ?? list[0]?.id;
  if (!cid) return null;
  const chat = await reviewApi.conversation(cid);
  return {chat,view:await conversationView(chat)};
}
