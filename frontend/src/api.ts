import type {
  AskResponse,
  DocumentOut,
  EvalRecord,
  EvalRunSummary,
  SearchResult,
  TokenPair,
  UserOut,
  UserRole,
} from "./types";

const BASE = "/api/v1";
const TOKEN_KEY = "ch_token";
const REFRESH_KEY = "ch_refresh";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  getRefresh: () => localStorage.getItem(REFRESH_KEY),
  set: (tokens: TokenPair) => {
    localStorage.setItem(TOKEN_KEY, tokens.access_token);
    localStorage.setItem(REFRESH_KEY, tokens.refresh_token);
  },
  clear: () => {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(REFRESH_KEY);
  },
};

// Here a 401 means bad credentials, not an expired access token
const NO_REFRESH = ["/auth/login", "/auth/register"];

// Shared, so parallel requests that all hit 401 trigger a single refresh
let refreshing: Promise<boolean> | null = null;

function refreshSession(): Promise<boolean> {
  refreshing ??= (async () => {
    const refreshToken = tokenStore.getRefresh();
    if (!refreshToken) return false;
    const response = await fetch(`${BASE}/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
    if (response.status === 401) return false;
    // A server hiccup is not a sign-out: surface it, keep the session
    if (!response.ok) throw new ApiError(response.status, "Could not renew the session");
    tokenStore.set(await response.json());
    return true;
  })().finally(() => {
    refreshing = null;
  });
  return refreshing;
}

async function request<T>(path: string, init: RequestInit = {}, retried = false): Promise<T> {
  const headers: Record<string, string> = { ...(init.headers as Record<string, string>) };
  if (!(init.body instanceof FormData) && init.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  const token = tokenStore.get();
  if (token) headers["Authorization"] = `Bearer ${token}`;

  const response = await fetch(BASE + path, { ...init, headers });

  if (response.status === 401 && !NO_REFRESH.includes(path)) {
    if (!retried && (await refreshSession())) return request<T>(path, init, true);
    tokenStore.clear();
    window.dispatchEvent(new Event("ch-unauthorized"));
  }
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      if (typeof body.detail === "string") {
        detail = body.detail;
      } else if (Array.isArray(body.detail)) {
        // FastAPI validation errors -> "field: message" lines, not raw JSON
        detail = body.detail
          .map((item: { loc?: (string | number)[]; msg?: string }) => {
            const field = item.loc?.filter((p) => p !== "body").join(".");
            return field ? `${field}: ${item.msg}` : item.msg;
          })
          .join("; ");
      } else {
        detail = JSON.stringify(body.detail);
      }
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(response.status, detail);
  }
  if (response.status === 204) return undefined as T;
  return response.json();
}

export const api = {
  register: (payload: {
    tenant_name: string;
    tenant_slug: string;
    admin_email: string;
    admin_password: string;
    admin_full_name: string;
  }) => request<{ id: string; slug: string }>("/auth/register", { method: "POST", body: JSON.stringify(payload) }),

  login: (payload: { tenant_slug: string; email: string; password: string }) =>
    request<TokenPair>("/auth/login", { method: "POST", body: JSON.stringify(payload) }),

  me: () => request<UserOut>("/auth/me"),

  changePassword: (currentPassword: string, newPassword: string) =>
    request<void>("/auth/password", {
      method: "POST",
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
    }),

  listUsers: () => request<UserOut[]>("/users"),

  createUser: (payload: { email: string; full_name: string; password: string; role: UserRole }) =>
    request<UserOut>("/users", { method: "POST", body: JSON.stringify(payload) }),

  updateUserRole: (id: string, role: UserRole) =>
    request<UserOut>(`/users/${id}`, { method: "PATCH", body: JSON.stringify({ role }) }),

  deleteUser: (id: string) => request<void>(`/users/${id}`, { method: "DELETE" }),

  listDocuments: () => request<DocumentOut[]>("/documents"),

  uploadDocument: (file: File, docType: string) => {
    const form = new FormData();
    form.append("file", file);
    form.append("doc_type", docType);
    return request<DocumentOut>("/documents", { method: "POST", body: form });
  },

  importUrl: (url: string, docType: string) =>
    request<DocumentOut>("/documents/import", {
      method: "POST",
      body: JSON.stringify({ url, doc_type: docType }),
    }),

  documentStatus: (id: string) =>
    request<{ id: string; status: string; chunk_count: number; error: string | null }>(
      `/documents/${id}/status`,
    ),

  deleteDocument: (id: string) => request<void>(`/documents/${id}`, { method: "DELETE" }),

  search: (query: string, topK: number) =>
    request<{ query: string; results: SearchResult[] }>("/search", {
      method: "POST",
      body: JSON.stringify({ query, top_k: topK }),
    }),

  ask: (question: string) =>
    request<AskResponse>("/ask", { method: "POST", body: JSON.stringify({ question }) }),

  evalRuns: () => request<EvalRunSummary[]>("/evaluation/runs"),

  startEvalRun: () =>
    request<{ run_id: string; items: number }>("/evaluation/runs", {
      method: "POST",
      body: JSON.stringify({}),
    }),

  evalRunDetails: (runId: string) => request<EvalRecord[]>(`/evaluation/runs/${runId}`),
};
