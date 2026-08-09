/**
 * HTTP-клиент к API R-Accelerator.
 *
 * Особенности:
 *  * `credentials: "include"` — токены живут в httpOnly-куках, а не в
 *    localStorage: XSS не позволяет их украсть;
 *  * при 401 выполняется один прозрачный refresh, после чего запрос
 *    повторяется — пользователь не видит разлогинивания каждые 15 минут;
 *  * ошибки приходят в едином формате `{error: {code, message, details}}`
 *    и превращаются в `ApiError` с человекочитаемым сообщением.
 */

import type {
  AdminAgent,
  AdminDocument,
  AdminKnowledgeBase,
  AdminModel,
  AdminRole,
  AdminTool,
  AdminUser,
  AdminUserBalance,
  AdminUserPage,
  AgentProfile,
  AuditEntry,
  Balance,
  BalanceEntry,
  CatalogModel,
  Company,
  CompanyDeleted,
  CompanyRole,
  CompanyWithRole,
  Member,
  Message,
  Payment,
  Permission,
  PermissionInfo,
  PersonalBalance,
  Project,
  ProjectCreated,
  ProjectStatus,
  ProjectSummary,
  ReusableFile,
  Run,
  RunEvent,
  RunStep,
  StoredFile,
  TransferResult,
  UsageBreakdown,
  UsagePage,
  UsageSummary,
  User,
} from "./types";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const API_PREFIX = "/api/v1";

/**
 * Абсолютный адрес ресурса, который отдаёт сам API.
 *
 * Аватарки агентов лежат в приватном хранилище и выдаются маршрутом API,
 * поэтому backend присылает путь, а не полный адрес: он не знает, по какому
 * домену его видит браузер. Внешние ссылки возвращаются как есть.
 */
export function resolveAssetUrl(url: string | null | undefined): string | undefined {
  if (!url) return undefined;
  return url.startsWith("/") ? `${API_URL}${url}` : url;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
  }

  get isAuthError(): boolean {
    return this.status === 401;
  }

  get isQuotaError(): boolean {
    return this.status === 402;
  }
}

interface RequestOptions extends Omit<RequestInit, "body"> {
  body?: unknown;
  /** Внутренний флаг: запрос уже повторялся после refresh. */
  _retried?: boolean;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { body, _retried, headers, ...rest } = options;
  const isFormData = body instanceof FormData;

  const response = await fetch(`${API_URL}${API_PREFIX}${path}`, {
    ...rest,
    credentials: "include",
    headers: {
      ...(isFormData ? {} : { "Content-Type": "application/json" }),
      ...(headers ?? {}),
    },
    body: isFormData ? body : body !== undefined ? JSON.stringify(body) : undefined,
  });

  // Истёк access-токен — обновляем сессию и повторяем запрос один раз.
  if (response.status === 401 && !_retried && !path.startsWith("/auth/")) {
    const refreshed = await tryRefresh();
    if (refreshed) {
      return request<T>(path, { ...options, _retried: true });
    }
  }

  if (!response.ok) {
    throw await toApiError(response);
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

async function toApiError(response: Response): Promise<ApiError> {
  let code = "http_error";
  let message = `Ошибка запроса (${response.status})`;
  let details: Record<string, unknown> = {};

  try {
    const payload = (await response.json()) as {
      error?: { code?: string; message?: string; details?: Record<string, unknown> };
    };
    if (payload.error) {
      code = payload.error.code ?? code;
      message = payload.error.message ?? message;
      details = payload.error.details ?? {};
    }
  } catch {
    // Тело не JSON — оставляем сообщение по умолчанию.
  }
  return new ApiError(response.status, code, message, details);
}

let refreshPromise: Promise<boolean> | null = null;

/** Обновление сессии. Параллельные вызовы делят один запрос. */
async function tryRefresh(): Promise<boolean> {
  if (!refreshPromise) {
    refreshPromise = fetch(`${API_URL}${API_PREFIX}/auth/refresh`, {
      method: "POST",
      credentials: "include",
    })
      .then((response) => response.ok)
      .catch(() => false)
      .finally(() => {
        refreshPromise = null;
      });
  }
  return refreshPromise;
}

// --- Публичный интерфейс ----------------------------------------------------

export const api = {
  auth: {
    requestCode: (email: string) =>
      request<{ ok: boolean; message: string }>("/auth/request-code", {
        method: "POST",
        body: { email },
      }),
    verifyCode: (email: string, code: string) =>
      request<{ user: User; is_new_user: boolean }>("/auth/verify-code", {
        method: "POST",
        body: { email, code },
      }),
    me: () => request<User>("/auth/me"),
    updateProfile: (payload: { full_name?: string; about?: string; locale?: string }) =>
      request<User>("/auth/me", { method: "PATCH", body: payload }),
    completeOnboarding: () =>
      request<User>("/auth/me/complete-onboarding", { method: "POST" }),
    logout: () => request<{ ok: boolean }>("/auth/logout", { method: "POST" }),
  },

  companies: {
    list: () => request<CompanyWithRole[]>("/companies"),
    create: (payload: {
      name: string;
      industry?: string;
      website?: string;
      size?: string;
      stage?: string;
      description?: string;
      my_position?: string;
    }) => request<Company>("/companies", { method: "POST", body: payload }),
    get: (companyId: string) => request<Company>(`/companies/${companyId}`),
    update: (companyId: string, payload: Partial<Company>) =>
      request<Company>(`/companies/${companyId}`, { method: "PATCH", body: payload }),
    members: (companyId: string) => request<Member[]>(`/companies/${companyId}/members`),
    invite: (companyId: string, payload: { email: string; role: CompanyRole; position?: string }) =>
      request<Member>(`/companies/${companyId}/members`, { method: "POST", body: payload }),
    changeRole: (companyId: string, memberId: string, role: CompanyRole) =>
      request<{ ok: boolean }>(`/companies/${companyId}/members/${memberId}`, {
        method: "PATCH",
        body: { role },
      }),
    removeMember: (companyId: string, memberId: string) =>
      request<{ ok: boolean }>(`/companies/${companyId}/members/${memberId}`, {
        method: "DELETE",
      }),
    /** Удаляет компанию; остаток баланса уходит на личный баланс владельца. */
    remove: (companyId: string) =>
      request<CompanyDeleted>(`/companies/${companyId}`, { method: "DELETE" }),
  },

  /**
   * Биллинг компании: баланс, журнал вызовов моделей и пополнение.
   * Тарифов нет — расходы ограничивает только баланс.
   */
  billing: {
    balance: (companyId: string) =>
      request<Balance>(`/companies/${companyId}/billing/balance`),
    usage: (companyId: string, params: { limit?: number; offset?: number } = {}) => {
      const query = new URLSearchParams();
      query.set("limit", String(params.limit ?? 50));
      query.set("offset", String(params.offset ?? 0));
      return request<UsagePage>(`/companies/${companyId}/billing/usage?${query}`);
    },
    summary: (companyId: string, days = 30) =>
      request<UsageSummary>(`/companies/${companyId}/billing/summary?days=${days}`),
    breakdown: (companyId: string, by: "agent" | "model", days = 30) =>
      request<UsageBreakdown[]>(
        `/companies/${companyId}/billing/breakdown?by=${by}&days=${days}`,
      ),
    entries: (companyId: string, limit = 50) =>
      request<BalanceEntry[]>(`/companies/${companyId}/billing/entries?limit=${limit}`),
    topUp: (companyId: string, amountRub: number, returnUrl?: string) =>
      request<Payment>(`/companies/${companyId}/billing/topup`, {
        method: "POST",
        body: { amount_rub: amountRub, ...(returnUrl ? { return_url: returnUrl } : {}) },
      }),
    payments: (companyId: string) =>
      request<Payment[]>(`/companies/${companyId}/billing/payments`),
    /** Личный баланс пользователя: остатки удалённых компаний. */
    personal: () => request<PersonalBalance>("/billing/personal"),
    /** Переводит деньги с личного баланса на баланс компании. */
    transfer: (companyId: string, amountRub: number) =>
      request<TransferResult>(`/companies/${companyId}/billing/transfer`, {
        method: "POST",
        body: { amount_rub: amountRub },
      }),
    /** Перечитывает платёж у провайдера — после возврата со страницы оплаты. */
    refreshPayment: (companyId: string, paymentId: string) =>
      request<Payment>(`/companies/${companyId}/billing/payments/${paymentId}/refresh`, {
        method: "POST",
      }),
  },

  projects: {
    /** Проекты компании: активные или архивные — двумя разными списками. */
    list: (companyId: string, status: ProjectStatus = "active") =>
      request<ProjectSummary[]>(`/companies/${companyId}/projects?status=${status}`),
    create: (
      companyId: string,
      payload: { name: string; description?: string; goal?: string; first_message?: string },
    ) =>
      request<ProjectCreated>(`/companies/${companyId}/projects`, {
        method: "POST",
        body: payload,
      }),
    get: (projectId: string) => request<Project>(`/projects/${projectId}`),
    update: (projectId: string, payload: Partial<Project>) =>
      request<Project>(`/projects/${projectId}`, { method: "PATCH", body: payload }),
    archive: (projectId: string) =>
      request<Project>(`/projects/${projectId}/archive`, { method: "POST" }),
    restore: (projectId: string) =>
      request<Project>(`/projects/${projectId}/restore`, { method: "POST" }),
    /** Удаляет проект вместе с перепиской; файлы остаются файлами компании. */
    remove: (projectId: string) =>
      request<{ ok: boolean }>(`/projects/${projectId}`, { method: "DELETE" }),
    stats: (projectId: string) =>
      request<{ messages: number; runs: number; cost_usd: number }>(
        `/projects/${projectId}/stats`,
      ),
    files: (projectId: string) => request<StoredFile[]>(`/projects/${projectId}/files`),
    activeRun: (projectId: string) =>
      request<{ run_id: string | null; status: string | null }>(
        `/projects/${projectId}/active-run`,
      ),
  },

  chat: {
    messages: (projectId: string, params?: { limit?: number; before_position?: number }) => {
      const query = new URLSearchParams();
      if (params?.limit) query.set("limit", String(params.limit));
      if (params?.before_position) query.set("before_position", String(params.before_position));
      const suffix = query.toString() ? `?${query}` : "";
      return request<Message[]>(`/projects/${projectId}/messages${suffix}`);
    },
    send: (projectId: string, content: string, attachmentIds: string[] = []) =>
      request<{ message: Message; run_id: string }>(`/projects/${projectId}/messages`, {
        method: "POST",
        body: { content, attachment_ids: attachmentIds },
      }),
  },

  runs: {
    get: (runId: string) => request<{ run: Run; steps: RunStep[] }>(`/runs/${runId}`),
    events: (runId: string, afterSeq = 0) =>
      request<RunEvent[]>(`/runs/${runId}/events?after_seq=${afterSeq}`),
    messages: (runId: string) => request<Message[]>(`/runs/${runId}/messages`),
    cancel: (runId: string) =>
      request<{ ok: boolean }>(`/runs/${runId}/cancel`, { method: "POST" }),
    streamUrl: (runId: string, afterSeq = 0) =>
      `${API_URL}${API_PREFIX}/runs/${runId}/stream?after_seq=${afterSeq}`,
  },

  files: {
    upload: async (companyId: string, file: File, projectId?: string) => {
      const form = new FormData();
      form.append("upload", file);
      if (projectId) form.append("project_id", projectId);
      return request<StoredFile>(`/companies/${companyId}/files`, {
        method: "POST",
        body: form,
      });
    },
    downloadUrl: (fileId: string) =>
      request<{ url: string; filename: string; expires_in: number }>(
        `/files/${fileId}/download`,
      ),
    remove: (fileId: string) =>
      request<{ ok: boolean }>(`/files/${fileId}`, { method: "DELETE" }),
    listForCompany: (companyId: string) =>
      request<StoredFile[]>(`/companies/${companyId}/files`),
  },

  agents: {
    list: () => request<AgentProfile[]>("/agents"),
  },

  admin: {
    agents: () => request<AdminAgent[]>("/admin/agents"),
    createAgent: (payload: Record<string, unknown>) =>
      request<AdminAgent>("/admin/agents", { method: "POST", body: payload }),
    updateAgent: (agentId: string, payload: Record<string, unknown>) =>
      request<AdminAgent>(`/admin/agents/${agentId}`, { method: "PATCH", body: payload }),
    deleteAgent: (agentId: string) =>
      request<{ ok: boolean }>(`/admin/agents/${agentId}`, { method: "DELETE" }),
    /** Загружает аватарку агента: `default` — анфас, `thinking` — за работой. */
    setAgentAvatar: (agentId: string, variant: "default" | "thinking", file: File) => {
      const form = new FormData();
      form.append("upload", file);
      return request<AdminAgent>(`/admin/agents/${agentId}/avatar/${variant}`, {
        method: "POST",
        body: form,
      });
    },
    clearAgentAvatar: (agentId: string, variant: "default" | "thinking") =>
      request<AdminAgent>(`/admin/agents/${agentId}/avatar/${variant}`, { method: "DELETE" }),
    setAgentTools: (agentId: string, toolIds: string[]) =>
      request<AdminAgent>(`/admin/agents/${agentId}/tools`, {
        method: "PUT",
        body: { tool_ids: toolIds },
      }),
    setAgentKnowledge: (agentId: string, baseIds: string[]) =>
      request<AdminAgent>(`/admin/agents/${agentId}/knowledge`, {
        method: "PUT",
        body: { knowledge_base_ids: baseIds },
      }),
    // Инструменты не заводят из интерфейса: инструмент — это код, а не
    // запись в таблице. В админке их только включают и выключают.
    tools: () => request<AdminTool[]>("/admin/tools"),
    updateTool: (toolId: string, payload: Record<string, unknown>) =>
      request<AdminTool>(`/admin/tools/${toolId}`, { method: "PATCH", body: payload }),
    models: () => request<AdminModel[]>("/admin/models"),
    /** Каталог OpenRouter, отфильтрованный до моделей, пригодных для агентов. */
    modelCatalog: (params: { query?: string; refresh?: boolean } = {}) => {
      const search = new URLSearchParams();
      if (params.query) search.set("query", params.query);
      if (params.refresh) search.set("refresh", "true");
      const suffix = search.toString() ? `?${search}` : "";
      return request<CatalogModel[]>(`/admin/models/catalog${suffix}`);
    },
    /** Подключает модель каталога: цены и лимиты приезжают вместе с ней. */
    importModel: (modelKey: string) =>
      request<AdminModel>("/admin/models", { method: "POST", body: { model_key: modelKey } }),
    syncModelPrices: () =>
      request<{ updated: number; message: string }>("/admin/models/sync", { method: "POST" }),
    /** Частичное обновление: можно прислать только изменённые поля. */
    updateModel: (modelId: string, payload: Record<string, unknown>) =>
      request<AdminModel>(`/admin/models/${modelId}`, { method: "PATCH", body: payload }),
    deleteModel: (modelId: string) =>
      request<{ ok: boolean }>(`/admin/models/${modelId}`, { method: "DELETE" }),
    knowledgeBases: () => request<AdminKnowledgeBase[]>("/admin/knowledge-bases"),
    /** Идентификатор базы строит сервер из названия — клиент его не задаёт. */
    createKnowledgeBase: (payload: { name: string; description?: string }) =>
      request<AdminKnowledgeBase>("/admin/knowledge-bases", { method: "POST", body: payload }),
    deleteKnowledgeBase: (baseId: string) =>
      request<{ ok: boolean }>(`/admin/knowledge-bases/${baseId}`, { method: "DELETE" }),
    documents: (baseId: string) =>
      request<AdminDocument[]>(`/admin/knowledge-bases/${baseId}/documents`),
    uploadDocument: (baseId: string, file: File, title?: string) => {
      const form = new FormData();
      form.append("upload", file);
      if (title) form.append("title", title);
      return request<AdminDocument>(`/admin/knowledge-bases/${baseId}/documents`, {
        method: "POST",
        body: form,
      });
    },
    /** Ранее загруженные файлы, доступные для подключения к этой базе знаний. */
    availableFiles: (baseId: string) =>
      request<ReusableFile[]>(`/admin/knowledge-bases/${baseId}/available-files`),
    /** Подключает уже загруженный файл — без повторной загрузки. */
    attachFile: (baseId: string, fileId: string, title?: string) =>
      request<AdminDocument>(`/admin/knowledge-bases/${baseId}/documents/from-file`, {
        method: "POST",
        body: { file_id: fileId, ...(title ? { title } : {}) },
      }),
    deleteDocument: (documentId: string) =>
      request<{ ok: boolean }>(`/admin/documents/${documentId}`, { method: "DELETE" }),
    reindexDocument: (documentId: string) =>
      request<{ ok: boolean }>(`/admin/documents/${documentId}/reindex`, { method: "POST" }),
    // Доступ к администрированию: роли собираются из прав, права выдаются
    // пользователям ролями. Список прав приходит с сервера вместе с
    // подписями — форма роли не может разойтись с тем, что проверяет API.
    permissions: () => request<PermissionInfo[]>("/admin/permissions"),
    roles: () => request<AdminRole[]>("/admin/roles"),
    createRole: (payload: {
      name: string;
      description?: string;
      permissions: Permission[];
    }) => request<AdminRole>("/admin/roles", { method: "POST", body: payload }),
    updateRole: (
      roleId: string,
      payload: { name?: string; description?: string; permissions?: Permission[] },
    ) => request<AdminRole>(`/admin/roles/${roleId}`, { method: "PATCH", body: payload }),
    deleteRole: (roleId: string) =>
      request<{ ok: boolean }>(`/admin/roles/${roleId}`, { method: "DELETE" }),

    users: (params: { query?: string; limit?: number; offset?: number } = {}) => {
      const search = new URLSearchParams();
      search.set("limit", String(params.limit ?? 50));
      search.set("offset", String(params.offset ?? 0));
      if (params.query) search.set("query", params.query);
      return request<AdminUserPage>(`/admin/users?${search}`);
    },
    /** Заменяет набор ролей пользователя целиком. */
    setUserRoles: (userId: string, roleIds: string[]) =>
      request<AdminUser>(`/admin/users/${userId}/roles`, {
        method: "PUT",
        body: { role_ids: roleIds },
      }),
    setUserActive: (userId: string, isActive: boolean) =>
      request<AdminUser>(`/admin/users/${userId}/active`, {
        method: "PATCH",
        body: { is_active: isActive },
      }),
    userBalance: (userId: string) =>
      request<AdminUserBalance>(`/admin/users/${userId}/balance`),
    topUpUserBalance: (userId: string, amountRub: number, description?: string) =>
      request<AdminUserBalance>(`/admin/users/${userId}/balance/topup`, {
        method: "POST",
        body: { amount_rub: amountRub, ...(description ? { description } : {}) },
      }),

    stats: () =>
      request<{
        users: number;
        companies: number;
        projects: number;
        runs_last_30d: number;
        cost_last_30d_usd: number;
        active_agents: number;
        active_tools: number;
      }>("/admin/stats"),
    audit: (params: { limit?: number; offset?: number; action?: string } = {}) => {
      const query = new URLSearchParams();
      query.set("limit", String(params.limit ?? 50));
      query.set("offset", String(params.offset ?? 0));
      if (params.action) query.set("action", params.action);
      return request<{ items: AuditEntry[]; total: number; has_more: boolean }>(
        `/admin/audit?${query}`,
      );
    },
  },
};
