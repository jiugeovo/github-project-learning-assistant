export type Citation = {
  id?: string;
  path: string;
  start_line: number;
  end_line: number;
  url: string;
};
export type RepoFile = {
  path: string;
  size: number;
  supported: boolean;
  recommended: boolean;
  reason?: string;
};
export type RepoPreview = {
  full_name: string;
  url: string;
  description: string | null;
  default_branch: string;
  commit: string;
  tree: RepoFile[];
  recommended_paths: string[];
};
export type Task = {
  id: string;
  kind: string;
  session_id: string | null;
  status: "queued" | "running" | "succeeded" | "failed" | "interrupted";
  result: (Partial<RepoPreview> & { session_id?: string }) | null;
  error: { code: string; message: string } | null;
};
export type Guide = {
  steps: { title: string; path: string; reason: string; citation: Citation }[];
  insufficient?: string | boolean;
};
export type Message = {
  id: string;
  role: string;
  content: string;
  citations: Citation[];
  created_at: string;
};
export type SessionSummary = {
  id: string;
  full_name: string;
  commit: string;
  file_count: number;
  created_at: string;
  updated_at: string;
};
export type SessionDetail = {
  id: string;
  repo: RepoPreview;
  files: { path: string; size: number; line_count: number }[];
  guide: Guide | null;
  messages: Message[];
  created_at: string;
  updated_at: string;
  active_task: Task | string | null;
  last_task?: Task | null;
  mode: string;
};
export type Health = {
  status: string;
  mode: string;
  model_configured: boolean;
};
