import type { Generation, ProjectActivity, TaskStatus } from '../../types';

export type DismissReason = 'false_positive' | 'deferred';
export type Decision = 'unreviewed' | 'accepted' | 'dismissed';
export const outcomeLabels = {pending: '待核对', still_present: '问题仍在', fixed: '已确认修复'};
export type Outcome = keyof typeof outcomeLabels;
export type RecheckRecord = {snapshot_id: string; fingerprint: string; created_at: string; outcome: Outcome; note: string};
export type RecheckOrigin = {review_id: string; finding_id: string; title: string; trigger: string; related_batches: number[]};
type Comparison = {
  path: string; current_path: string; state: 'changed' | 'added' | 'removed' | 'unchanged' | 'unavailable'; reason: string | null;
  reference: Location;
  excerpt_start: number; excerpt: string; diff: string;
};
export type Recheck = {
  record: RecheckRecord; origin: RecheckOrigin; purpose: string; scope: Scope;
  original_fingerprint: string; files: Comparison[]; context_mode?: ReviewMode;
  batches: {index: number; paths: string[]; context_paths: string[]}[]; reviews: {id: string; batch_index: number; status: string}[];
};

export type Scope = 'worktree' | 'staged' | 'branch';
export type ReviewMode = 'direct' | 'crossfile' | 'agent';
export const modeNames: Record<ReviewMode, string> = {
  direct: 'M1 · 改动及邻近代码', crossfile: 'M2 · 关联调用方与测试', agent: 'M3 · 按需补读快照',
};
export type Location = {path: string; side: 'old' | 'new'; start_line: number; end_line: number};
export type ReadStep =
  | {tool: 'search_code'; status: 'ok' | 'rejected'; side: Location['side']; matches: number}
  | ({tool: 'read_lines'; status: 'ok'; evidence_id: string} & Location)
  | {tool: 'read_lines'; status: 'rejected'; path?: string; side?: Location['side']};
export type ReadStop = 'round_limit' | 'model_finished';
export type SourceLocation = Pick<Location, 'path' | 'side'>;
export type ContextEvidence = Location & {id: string; kind: string};
export type ProjectMemory = {
  id: number; project: string; source_available: boolean;
  review_id: string; finding_id: string; recheck_snapshot_id: string | null;
  kind: 'false_positive' | 'fixed' | 'still_present'; title: string; trigger: string; reason: string;
};
export type MemoryMatch = ProjectMemory & {
  matches: (Location & {kind: string; symbol: string | null})[];
};
export type ReviewMemoryContext = {
  enabled: boolean;
  entries: (Pick<ProjectMemory, 'id' | 'kind' | 'title' | 'trigger' | 'reason'> & {label: string})[];
};
export type MemoryReviewCheck = {
  label: string; status: 'applies' | 'not_applicable' | 'insufficient' | 'unverified'; reason: string;
  evidence: (Location & {id: string})[];
};
export type MemoryAction = (remember: boolean, reason?: string) => void;
export type Finding = {id: string; title: string; severity: 'high' | 'medium' | 'low'; location: Location;
  evidence: (Location & {id: string})[]; trigger: string; impact: string; explanation: string; suggestion: string;
  decision: Decision; dismiss_reason?: DismissReason; note: string; rechecks?: RecheckRecord[]; source?: 'manual'};
export type ManualFindingDraft = Pick<Finding, 'location' | 'title' | 'trigger' | 'impact'>;
export type Snapshot = {id: string; conversation_id?: string; repo_path: string; scope: Scope; base_commit: string; target_commit: string | null;
  fingerprint: string; files: {path: string; old_path: string; status: string; diff: string; skipped: string | null}[];
  batches: {paths: string[]; unit_count: number; context?: ContextEvidence[]; symbols?: {qualified: string; name: string}[]; context_omitted?: number; memory_matches?: MemoryMatch[]}[];
  batch_count: number; uncovered: {path: string; reason: string}[];
  options: {base_ref: string; head_ref: string; include_untracked: boolean; context_mode?: ReviewMode};
  context_summary?: {indexed_files: number; skipped_count: number; build_ms: number} | null; untracked_paths?: string[]; recheck_of?: RecheckOrigin | null};
export type Review = {id: string; conversation_id: string; snapshot_id: string; purpose: string; batch_index: number; model: string;
  status: TaskStatus; snapshot: Snapshot; read_steps?: ReadStep[];
  error: {code: string; message: string} | null; remembered_sources?: Record<string, string[]>; memory_context?: ReviewMemoryContext;
  result: {summary: string; findings: Finding[]; simulated: boolean; calls: Generation['calls']; memory_checks?: MemoryReviewCheck[];
    exploration?: {stop_reason: ReadStop; actions: ReadStep[]};
    behavior_check?: {scenario: string; expected: string; actual: string; outcome: 'matches' | 'mismatch' | 'insufficient';
      steps: {operation: string; value: string; evidence: (Location & {id: string})[]}[]};
    coverage: {batch_index: number; batch_count: number; paths: string[]; unit_count: number; remaining_batches: number}} | null};
export type ConversationSummary = {id: string; title: string; repo_path: string; created_at: string; updated_at: string};
export type ConversationStep = {id: string; created_at: string} & (
  {kind: 'preview'} | {kind: 'review' | 'followup'; status: Review['status']; batch_index: number} |
  {kind: 'recheck'; review_id: string; finding_id: string; outcome: Outcome}
);
export type ReviewConversation = ConversationSummary & {steps: ConversationStep[]};
export type ProjectReviewEntry = Pick<Review, 'id' | 'status' | 'purpose' | 'error'> & {
  created_at: string; summary: string; simulated: boolean; check_outcome?: 'matches' | 'mismatch' | 'insufficient';
  findings: Pick<Finding, 'id' | 'title' | 'severity' | 'location' | 'source'>[];
};
export type ProjectReviewHistory = {conversation_id: string | null; reviews: ProjectReviewEntry[]; activity?: ProjectActivity[]};
export type ProjectReviewTarget = {reviewId: string; findingId?: string; location?: Location};
export type ProjectReview = {
  sessionId: string; repoPath?: string; conversationId?: string | null; target?: ProjectReviewTarget;
  onChange: () => void;
};
export type Source = Location & {content: string; line_count: number; fingerprint: string};
export const scopeNames = {worktree: '工作区改动', staged: '暂存区改动', branch: '分支改动'};
export const statuses = {queued: '等待审阅', running: '正在审阅', succeeded: '已完成', failed: '失败', interrupted: '已中断'};
export const severityNames = {high: '高', medium: '中', low: '低'};
export const contextLabels: Record<string, string> = {definition: '定义', dependency: '直接依赖', caller: '调用方', test: '关联测试', interface: '类型/接口', reference: '词法候选', test_reference: '测试候选'};
export {isPending as pending} from '../../pollUntil';

export type ReviewOptions = {
  repo_path: string;
  scope: Scope;
  base_ref: string;
  head_ref: string;
  include_untracked: boolean;
  context_mode: ReviewMode;
};
export type EvidenceTab = 'diff' | 'source' | 'basis';
export type EvidenceSelection = {
  tab: EvidenceTab; location?: Location;
  origin?: {reviewId: string; findingId: string; recheckId?: string};
  savedRecheck?: Recheck;
};
