/**
 * Типы предметной области, отражающие контракт backend.
 *
 * Держатся в одном файле намеренно: это граница между системами, и любое
 * расхождение с API должно быть заметно в одном месте.
 */

export type CompanyRole = "owner" | "admin" | "member" | "viewer";

/**
 * Право доступа к разделу администрирования.
 *
 * Список закрытый и повторяет `app/core/permissions.py`: за каждым правом
 * стоят конкретные маршруты API. Подписи приходят с сервера
 * (`api.admin.permissions`), здесь только значения — по ним фронтенд решает,
 * какие разделы показывать.
 */
export type Permission =
  | "agents.manage"
  | "tools.manage"
  | "models.manage"
  | "knowledge.manage"
  | "roles.manage"
  | "users.manage"
  | "billing.manage"
  | "audit.view";

export interface User {
  id: string;
  email: string;
  full_name: string | null;
  about: string | null;
  avatar_url: string | null;
  locale: string;
  /** Держит системную роль — полный доступ к администрированию. */
  is_platform_admin: boolean;
  /** Права, выданные ролями. Пустой список = админ-панель недоступна. */
  permissions: Permission[];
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
  /** Владелец компании — только он может её удалить. */
  is_owner: boolean;
}

export interface Member {
  id: string;
  role: CompanyRole;
  position: string | null;
  user: User;
}

/** Проект либо в работе, либо в архиве — третьего состояния нет. */
export type ProjectStatus = "active" | "archived";

export interface Project {
  id: string;
  company_id: string;
  name: string;
  description: string | null;
  goal: string | null;
  status: ProjectStatus;
  created_at: string;
  updated_at: string;
}

/**
 * Только что созданный проект и судьба его первого сообщения.
 *
 * Проект создаётся даже при пустом балансе: иначе новый пользователь не мог
 * бы завершить онбординг. Ход при этом не стартует, и `first_message_error`
 * объясняет почему.
 */
export interface ProjectCreated extends Project {
  run_id: string | null;
  first_message_error: string | null;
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

// --- Биллинг ----------------------------------------------------------------
//
// Тарифов нет: у компании есть рублёвый баланс, с которого списывается
// стоимость каждого вызова модели.

export interface Balance {
  amount_rub: number;
  total_topped_up_rub: number;
  total_spent_rub: number;
  /** Курс, по которому стоимость моделей переводится в рубли. */
  usd_rub_rate: number;
}

/** Один вызов: какой агент работал, сколько токенов и по какой цене. */
export interface UsageRecord {
  id: string;
  kind: "llm" | "embedding" | "tool";
  resource_key: string;
  agent_key: string | null;
  /** Название агента для интерфейса — вместо системного ключа. */
  agent_name: string | null;
  run_id: string | null;
  project_id: string | null;
  input_tokens: number;
  output_tokens: number;
  input_price_per_1m: number;
  output_price_per_1m: number;
  cost_usd: number;
  cost_rub: number;
  usd_rub_rate: number;
  created_at: string;
}

export interface UsagePage {
  items: UsageRecord[];
  total: number;
  has_more: boolean;
}

export interface UsageSummary {
  days: number;
  calls: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  cost_rub: number;
  runs: number;
  messages: number;
}

export interface UsageBreakdown {
  key: string;
  /** Человекочитаемое имя: название агента или идентификатор модели. */
  label: string;
  calls: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  cost_rub: number;
}

export type BalanceEntryKind =
  | "topup"
  | "charge"
  | "refund"
  | "adjustment"
  | "welcome"
  | "transfer_in"
  | "transfer_out";

export interface BalanceEntry {
  id: string;
  kind: BalanceEntryKind;
  amount_rub: number;
  balance_after_rub: number;
  description: string;
  run_id: string | null;
  payment_id: string | null;
  created_at: string;
}

/**
 * Личный баланс пользователя.
 *
 * На него попадают остатки удалённых компаний; работу агентов он не
 * оплачивает — деньги переводятся на баланс конкретной компании.
 */
export interface PersonalBalanceEntry {
  id: string;
  kind: BalanceEntryKind;
  amount_rub: number;
  balance_after_rub: number;
  description: string;
  created_at: string;
}

export interface PersonalBalance {
  amount_rub: number;
  entries: PersonalBalanceEntry[];
}

export interface TransferResult {
  amount_rub: number;
  personal_balance_rub: number;
  company_balance_rub: number;
}

export interface CompanyDeleted {
  transferred_rub: number;
  message: string;
}

export type PaymentStatus = "pending" | "waiting_for_capture" | "succeeded" | "canceled";

export interface Payment {
  id: string;
  amount_rub: number;
  status: PaymentStatus;
  description: string;
  confirmation_url: string | null;
  credited_at: string | null;
  created_at: string;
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
  /** Аватарка анфас; путь к маршруту API или внешний адрес. */
  avatar_url: string | null;
  /** Аватарка для состояния работы агента. */
  avatar_thinking_url: string | null;
  accent_color: string | null;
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

/** Подключённая модель в админ-панели. */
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

/**
 * Модель каталога OpenRouter. Форма добавления моделей убрана: список и цены
 * приходят от провайдера, администратор только подключает нужные.
 */
export interface CatalogModel {
  model_key: string;
  display_name: string;
  description: string;
  input_price_per_1m: number;
  output_price_per_1m: number;
  context_window: number;
  max_output_tokens: number;
  supports_tools: boolean;
  supports_json_mode: boolean;
  is_connected: boolean;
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

/** Документ базы знаний. */
export interface AdminDocument {
  id: string;
  knowledge_base_id: string;
  title: string;
  source_type: string;
  status: "pending" | "processing" | "indexed" | "failed";
  error_message: string | null;
  chunk_count: number;
  token_count: number;
  created_at: string;
}

/** Ранее загруженный файл, доступный для переиспользования. */
export interface ReusableFile {
  id: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  created_at: string;
  is_attached: boolean;
}

// --- Доступ к администрированию ---------------------------------------------

/** Право вместе с подписью для формы роли. Список приходит с сервера. */
export interface PermissionInfo {
  key: Permission;
  label: string;
  description: string;
}

/** Роль администрирования — именованный набор прав. */
export interface AdminRole {
  id: string;
  key: string;
  name: string;
  description: string | null;
  permissions: Permission[];
  /** Системная роль: полный доступ, изменять и удалять нельзя. */
  is_system: boolean;
  user_count: number;
  created_at: string;
}

/** Короткая ссылка на роль в карточке пользователя. */
export interface AdminRoleRef {
  id: string;
  key: string;
  name: string;
  is_system: boolean;
}

/** Пользователь в административном списке. */
export interface AdminUser {
  id: string;
  email: string;
  full_name: string | null;
  is_active: boolean;
  is_platform_admin: boolean;
  roles: AdminRoleRef[];
  /** Остаток личного баланса в рублях. */
  balance_rub: number;
  last_login_at: string | null;
  created_at: string;
}

export interface AdminUserPage {
  items: AdminUser[];
  total: number;
  has_more: boolean;
}

/** Личный баланс пользователя и движения по нему — для админ-панели. */
export interface AdminUserBalance {
  user_id: string;
  email: string;
  amount_rub: number;
  entries: PersonalBalanceEntry[];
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
