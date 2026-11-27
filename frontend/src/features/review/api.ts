import { api, apiDelete, apiPatch, apiPut } from '../../api';
import type { ChatGPTSelection } from '../../chatgptConnection';
import type { ConversationSummary, Decision, DismissReason, ManualFindingDraft, Outcome, ProjectMemory, ProjectReviewHistory, Recheck, RecheckRecord, Review, ReviewConversation, ReviewOptions, Snapshot, Source, SourceLocation } from './types';

const findingPath = (reviewId: string, findingId: string) => `/reviews/${reviewId}/findings/${findingId}`;

export function reviewSourcePath(snapshotId: string, reviewId: string | undefined, location: SourceLocation) {
  const base = reviewId ? `/reviews/${reviewId}` : `/review-snapshots/${snapshotId}`;
  return `${base}/source?path=${encodeURIComponent(location.path)}&side=${location.side}`;
}

export const reviewApi = {
  conversations: () => api<{conversations: ConversationSummary[]}>('/review-conversations'),
  newConversation: () => api<ReviewConversation>('/review-conversations', {}),
  conversation: (id: string) => api<ReviewConversation>(`/review-conversations/${id}`),
  deleteConversation: (id: string) => apiDelete(`/review-conversations/${encodeURIComponent(id)}`),
  memories: () => api<{memories: ProjectMemory[]}>('/review-memories'),
  deleteMemory: (id: number) => apiDelete(`/review-memories/${id}`),
  detail: (id: string) => api<Review>(`/reviews/${id}`),
  projectHistory: (id: string) => api<ProjectReviewHistory>(`/sessions/${encodeURIComponent(id)}/reviews`),
  preview: (options: ReviewOptions, conversationId: string | undefined, focus: string, projectSessionId?: string) =>
    api<Snapshot & {conversation_id: string}>('/reviews/preview', {...options, repo_path: options.repo_path.trim(),
      conversation_id: conversationId, focus, project_session_id: projectSessionId}),
  savedPreview: (id: string) => api<Snapshot & {conversation_id: string}>(`/review-snapshots/${id}/preview`),
  projectMemory: (rid: string, fid: string, remember: boolean, sid?: string, reason?: string) =>
    apiPut<Record<string, string[]>>(findingPath(rid, fid) + '/project-memory', {remember, recheck_snapshot_id: sid, reason}),
  start: (snapshotId: string, batch: number, purpose: string, useProjectMemory: boolean, chatgpt?: ChatGPTSelection) =>
    api<Review>('/reviews', {snapshot_id: snapshotId, batch_index: batch, purpose, use_project_memory: useProjectMemory, chatgpt}),
  check: (id: string) => api<{stale: boolean}>(`/reviews/${id}/check`, {}),
  source(snapshotId: string, reviewId: string | undefined, location: SourceLocation) {
    return api<Omit<Source, 'start_line' | 'end_line'>>(reviewSourcePath(snapshotId, reviewId, location));
  },
  sourceOptions: (rid: string) => api<{sources: SourceLocation[]}>(`/reviews/${rid}/sources`),
  addManualFinding: (rid: string, draft: ManualFindingDraft) =>
    api<{finding_id: string; review: Review}>(`/reviews/${rid}/findings`, draft),
  feedback: (rid: string, fid: string, decision: Decision, note: string, reason?: DismissReason) =>
    apiPatch<Review>(findingPath(rid, fid), {decision, note, dismiss_reason: reason}),
  createRecheck: (rid: string, fid: string) => api<Recheck>(findingPath(rid, fid) + '/rechecks', {}),
  recheck: (rid: string, fid: string, sid: string) => api<Recheck>(`${findingPath(rid, fid)}/rechecks/${sid}`),
  saveRecheck: (rid: string, fid: string, sid: string, outcome: Outcome, note: string) =>
    apiPut<RecheckRecord>(`${findingPath(rid, fid)}/rechecks/${sid}`, {outcome, note}),
};
