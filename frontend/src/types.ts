import type { ProjectReviewHistory } from './features/review/types';

export type ReviewReference = {review_id: string; finding_id: string};
export type ReviewQuestion = ReviewReference & {title: string};

export type Citation = {
  id?: string;
  path: string;
  start_line: number;
  end_line: number;
  url: string;
  review_id?: string;
  finding_id?: string;
  side?: 'old' | 'new';
};
export type RepoFile = {
  path: string;
  size: number;
  supported: boolean;
  recommended: boolean;
  reason?: string;
};
export type RepoPreview = {
  source?: 'local';
  local_path?: string;
  full_name: string;
  url: string;
  description: string | null;
  default_branch: string;
  commit: string;
  tree: RepoFile[];
  recommended_paths: string[];
  import_summary?: {
    loaded_files: number;
    loaded_bytes: number;
    skipped: {path: string; reason: string}[];
    skipped_count?: number;
  };
};
export type TaskStatus = "queued" | "running" | "succeeded" | "failed" | "interrupted";
export type ProjectActivity = {kind: 'message' | 'review'; id: string};

export type Task = {
  id: string;
  kind: string;
  session_id: string | null;
  status: TaskStatus;
  result: (Partial<RepoPreview> & { session_id?: string }) | null;
  error: { code: string; message: string } | null;
};
export type Guide = {
  steps: { title: string; path: string; reason: string; citation: Citation }[];
  insufficient?: string | boolean;
  generation?: Generation | null;
};
export type Generation = {
  review?: ReviewQuestion;
  strategy: string;
  context_chars: number;
  chunk_count: number;
  warnings: string[];
  calls: {
    purpose: string;
    status: string;
    duration_ms: number;
    input_tokens: number | null;
    output_tokens: number | null;
    cache_read_tokens: number | null;
    mode: string;
  }[];
};
export type AnswerVersion = {
  version: number;
  content: string;
  citations: Citation[];
  created_at: string;
  generation?: Generation | null;
};
export type Message = {
  id: string;
  role: string;
  content: string;
  citations: Citation[];
  created_at: string;
  version?: number;
  versions?: AnswerVersion[];
  generation?: Generation | null;
};
export type SessionSummary = {
  id: string;
  full_name: string;
  commit: string;
  file_count: number;
  created_at: string;
  updated_at: string;
  title?: string;
  archived?: boolean;
};
export type SessionDetail = {
  id: string;
  repo: RepoPreview | null;
  files: { path: string; size: number; line_count: number }[];
  guide: Guide | null;
  messages: Message[];
  created_at: string;
  updated_at: string;
  active_task: Task | string | null;
  last_task?: Task | null;
  mode: string;
  learning?: LearningState;
  project_reviews?: ProjectReviewHistory;
  activity?: ProjectActivity[];
};
export type Health = {
  status: string;
  mode: string;
  model_configured: boolean;
  chatgpt_available?: boolean;
  chatgpt_question_available?: boolean;
  review_source_tools?: boolean;
};
export type ModelSettings = {
  mode: "live" | "offline";
  base_url: string;
  model: string;
  timeout: number;
  max_output_tokens?: number | null;
  thinking_mode?: 'default' | 'off';
  api_key_configured: boolean;
  config_error?: string | null;
  last_request?: 'not_run' | 'succeeded' | 'failed';
  source_name?: string;
  models?: string[];
};
export type LearningState = {
  title: string;
  archived: boolean;
  current_path: string;
  current_line: number;
  completed: number[];
  notes: {text: string; path: string}[];
};
export type SourceFile = {path: string; content: string; size: number; sha: string; commit: string; line_count: number};
export type ModelSettingsUpdate = Pick<ModelSettings, "base_url" | "model" | "timeout"> & {
  max_output_tokens?: number | null;
  thinking_mode?: 'default' | 'off';
  api_key?: string;
  clear_api_key?: boolean;
  source_name?: string;
  models?: string[];
};
