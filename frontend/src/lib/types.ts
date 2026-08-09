/**
 * Типы предметной области, отражающие контракт backend.
 *
 * Держатся в одном файле намеренно: это граница между системами, и любое
 * расхождение с API должно быть заметно в одном месте.
 */

export type CompanyRole = "owner" | "admin" | "member" | "viewer";

export interface User {
  id: string;
  email: string;
  full_name: string | null;
  about: string | null;
  avatar_url: string | null;
  locale: string;
  is_platform_admin: boolean;
  onboarding_completed: boolean;
  created_at: string;
}

export interface Company {
  id: string;
  name: string;
  slug: string;
  industry: string | null;
  website: string | null;
  size: string | null;
  stage: string | null;
  description: string | null;
  created_at: string;
}

export interface CompanyWithRole {
  company: Company;
  role: CompanyRole;
}

export interface Member {
  id: string;
  role: CompanyRole;
  position: string | null;
  user: User;
}

export interface Project {
  id: string;
  company_id: string;
  name: string;
  description: string | null;
  goal: string | null;
  status: "active" | "archived";
  created_at: string;
  updated_at: string;
}

export interface ProjectSummary {
  project: Project;
  message_count: number;
  last_activity: string;
}

export type MessageRole = "user" | "assistant" | "system";
export type MessageStatus = "pending" | "streaming" | "completed" | "failed" | "cancelled";

export interface Attachment {
  file_id: string;
  filename: string;
  content_type: string;
  size_bytes?: string;
}

export interface Artifact {
  artifact_id: string;
  kind: string;
  title: string;
  download_url?: string;
  size_bytes?: number;
}

export interface Message {
  id: string;
  role: MessageRole;
  content: string;
  status: MessageStatus;
  position: number;
  attachments: Attachment[];
  artifacts: Artifact[];
  /** Пайплайн хода: текст, вызовы инструментов и работа агентов по порядку. */
  timeline: TimelineNode[];
  meta: {
    agents_used?: string[];
    cost_usd?: number;
    iterations?: number;
  };
  run_id: string | null;
  created_at: string;
}

export type RunStatus =
  | "queued"
  | "planning"
  | "running"
  | "synthesizing"
  | "completed"
  | "failed"
  | "cancelled"
  | "timed_out";

export interface Run {
  id: string;
  project_id: string;
  title: string;
  status: RunStatus;
  plan: { items?: PlanItem[] };
  cost_usd: number;
  error_message: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface PlanItem {
  id: string;
  title: string;
  status: "pending" | "in_progress" | "done" | "skipped";
}

export interface RunStep {
  id: string;
  step_key: string;
  agent_key: string;
  objective: string;
  status: "pending" | "running" | "completed" | "failed" | "skipped";
  summary: string | null;
  wave: number;
  cost_usd: number;
  started_at: string | null;
  finished_at: string | null;
}

export interface AgentProfile {
  key: string;
  name: string;
  description: string;
  category: string;
  capabilities: string[];
  avatar_url: string | null;
  avatar_thinking_url: string | null;
  accent_color: string | null;
  is_active: boolean;
}

export interface StoredFile {
  id: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  project_id: string | null;
  is_generated: boolean;
  scan_status: string;
  created_at: string;
}

export interface Usage {
  plan: string;
  limits: {
    max_projects: number;
    max_members: number;
    max_runs_per_month: number;
    max_cost_usd_per_month: number;
    max_cost_usd_per_run: number;
    max_storage_mb: number;
    max_parallel_runs: number;
  };
  runs_this_month: number;
  runs_left: number;
  cost_this_month_usd: number;
  budget_left_usd: number;
  projects: number;
  storage_mb: number;
}

// --- События процесса работы агентов ---------------------------------------

export type RunEventType =
  | "run_started"
  | "run_finished"
  | "run_failed"
  | "run_cancelled"
  | "message_started"
  | "message_delta"
  | "message_completed"
  | "thinking_started"
  | "planning"
  | "plan_ready"
  | "plan_updated"
  | "delegation_started"
  | "delegation_finished"
  | "agent_started"
  | "progress"
  | "result"
  | "agent_finished"
  | "tool_started"
  | "tool_finished"
  | "knowledge_searched"
  | "artifact_ready"
  | "budget_warning"
  | "error"
  | "heartbeat";

export interface RunEvent {
  seq: number;
  type: RunEventType;
  run_id: string;
  step_key: string | null;
  agent_key: string | null;
  payload: Record<string, unknown>;
  ts: string;
}

// --- Пайплайн хода ----------------------------------------------------------
//
// Узлы строятся свёрткой событий (`lib/timeline.ts`) во время работы Alex и
// приходят в том же виде с сервера для завершённых ходов. Поля именуются
// как в JSON бэкенда (`snake_case`), чтобы обе стороны описывали одну
// структуру без слоя перевода.

export type ToolNodeStatus = "running" | "ok" | "failed" | "timeout" | "interrupted";
export type AgentNodeStatus =
  | "running"
  | "completed"
  | "failed"
  | "skipped"
  | "interrupted";

export interface TextNode {
  kind: "text";
  id: string;
  text: string;
}

export interface ToolNode {
  kind: "tool";
  id: string;
  call_id: string;
  tool_key: string;
  tool_name: string;
  status: ToolNodeStatus;
  /** Безопасная для показа часть аргументов вызова. */
  input: Record<string, string | undefined>;
  summary: string;
  sources: { title: string; url: string }[];
  duration_seconds: number | null;
}

export interface AgentNode {
  kind: "agent";
  id: string;
  step_key: string;
  agent_key: string;
  agent_name: string;
  objective: string;
  status: AgentNodeStatus;
  summary: string;
  highlights: string[];
  progress: string;
  duration_seconds: number | null;
  avatar_url: string | null;
  children: ToolNode[];
}

export interface PlanNode {
  kind: "plan";
  id: string;
  items: PlanItem[];
  note: string;
}

export interface ArtifactNode {
  kind: "artifact";
  id: string;
  artifact: Artifact;
}

export interface ErrorNode {
  kind: "error";
  id: string;
  message: string;
}

export type TimelineNode =
  | TextNode
  | ToolNode
  | AgentNode
  | PlanNode
  | ArtifactNode
  | ErrorNode;

/** Агент в админ-панели: полная конфигурация вместе со связями. */
export interface AdminAgent {
  id: string;
  key: string;
  name: string;
  description: string;
  category: string;
  system_prompt: string;
  capabilities: string[];
  model_id: string | null;
  temperature: number;
  max_output_tokens: number;
  max_tool_iterations: number;
  timeout_seconds: number;
  is_system: boolean;
  is_active: boolean;
  sort_order: number;
  tool_ids: string[];
  knowledge_base_ids: string[];
}

/** Модель в админ-панели. */
export interface AdminModel {
  id: string;
  provider: string;
  model_key: string;
  display_name: string;
  description: string | null;
  input_price_per_1m: number;
  output_price_per_1m: number;
  context_window: number;
  max_output_tokens: number;
  supports_tools: boolean;
  is_active: boolean;
  is_default: boolean;
}

/** Инструмент в админ-панели. */
export interface AdminTool {
  id: string;
  key: string;
  name: string;
  description: string;
  implementation: string;
  is_active: boolean;
  timeout_seconds: number;
  max_calls_per_run: number;
  cost_per_call_usd: number;
}

/** База знаний в админ-панели. */
export interface AdminKnowledgeBase {
  id: string;
  company_id: string | null;
  slug: string;
  name: string;
  description: string | null;
  is_active: boolean;
  document_count: number;
}

/** Запись журнала аудита. */
export interface AuditEntry {
  id: string;
  action: string;
  actor_user_id: string | null;
  company_id: string | null;
  target_type: string | null;
  target_id: string | null;
  ip_address: string | null;
  payload: Record<string, unknown>;
  created_at: string;
}
