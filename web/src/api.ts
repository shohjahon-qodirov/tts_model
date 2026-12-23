export type Me = { user: string; role: "admin" | "user"; id?: number };

export type Voice = { name: string; label: string; gender: "female" | "male" | "other"; builtin: boolean; created?: number; added_by?: string };

export type Emotion = { name: string; tags: string };

export type ModelInfo = { name: string; label: string; note: string; status: "active" | "loading" | "ready" | "installing"; emotions: boolean };

export type Job = {
  id: string;
  status: "queued" | "running" | "done" | "error";
  text: string;
  emotion: string;
  voice: string;
  speed: number;
  model?: string;
  created: number;
  started: number | null;
  finished: number | null;
  audio_seconds: number | null;
  synth_seconds: number | null;
  error: string | null;
  cached: boolean;
  queue_position: number | null;
};

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(path, {
    credentials: "same-origin",
    ...init,
    headers: { "content-type": "application/json", ...(init.headers || {}) },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  me: () => request<Me>("/api/me"),
  login: (username: string, password: string) =>
    request<Me>("/api/login", { method: "POST", body: JSON.stringify({ username, password }) }),
  logout: () => request<{ ok: boolean }>("/api/logout", { method: "POST" }),
  health: () => request<{ ok: boolean; device: string | null; active_model?: string | null }>("/health"),
  emotions: () => request<Emotion[]>("/api/emotions"),
  voices: () => request<Voice[]>("/api/voices"),
  models: () => request<ModelInfo[]>("/api/models"),
  voiceSample: (name: string) => `/api/voices/${name}/sample`,
  jobs: () => request<Job[]>("/api/jobs"),
  job: (id: string) => request<Job>(`/api/jobs/${id}`),
  createJob: (body: { text: string; emotion: string; voice: string; speed: number; model: string }) =>
    request<Job>("/api/jobs", { method: "POST", body: JSON.stringify(body) }),
  audioUrl: (id: string) => `/api/jobs/${id}/audio`,
};

export type ApiToken = {
  id: string;
  name: string;
  prefix: string;
  created: number;
  last_used: number | null;
  uses: number;
  owner?: string;
  token?: string;
};

export const tokensApi = {
  list: () => request<ApiToken[]>("/api/tokens"),
  create: (name: string) => request<ApiToken>("/api/tokens", { method: "POST", body: JSON.stringify({ name }) }),
  remove: (id: string) => request<{ ok: boolean }>(`/api/tokens/${id}`, { method: "DELETE" }),
};

async function send<T>(path: string, method: string, body?: unknown): Promise<T> {
  return request<T>(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });
}

export type User = {
  id: number;
  username: string;
  role: "admin" | "user";
  active: number;
  created: number;
  last_login: number | null;
  requests: number;
  audio_seconds: number;
  tokens: number;
};

export type RequestLog = {
  model?: string | null;
  id: number;
  ts: number;
  username: string | null;
  source: "panel" | "api";
  token_name: string | null;
  ip: string | null;
  chars: number;
  text: string | null;
  emotion: string | null;
  voice: string | null;
  speed: number | null;
  cached: number;
  status: "ok" | "error";
  error: string | null;
  audio_seconds: number | null;
  synth_seconds: number | null;
};

export type AuditLog = { id: number; ts: number; username: string | null; action: string; detail: string | null; ip: string | null };
export type Page<T> = { items: T[]; next: number | null };

export type Stats = {
  days: number;
  scope: string;
  totals: {
    requests: number;
    chars: number;
    audio_seconds: number;
    cached: number;
    errors: number;
    avg_synth: number | null;
    avg_rtf: number | null;
    users: number;
  };
  daily: { day: string; requests: number; audio_seconds: number; errors: number }[];
  by_emotion: { emotion: string | null; requests: number }[];
  by_source: { source: string; requests: number }[];
  by_user: { username: string; requests: number; chars: number; audio_seconds: number; errors: number; last: number }[];
};

const qs = (o: Record<string, string | number | undefined | null>) => {
  const u = new URLSearchParams();
  Object.entries(o).forEach(([k, v]) => v !== undefined && v !== null && v !== "" && u.set(k, String(v)));
  const s = u.toString();
  return s ? `?${s}` : "";
};

export type Quality = "fast" | "balanced" | "high";
export type Settings = {
  quality: Quality;
  threads: number;
  active_threads: number;
  default_threads: number;
  qualities: Record<Quality, number>;
  cpu: { model: string; cores: number; avx512: boolean; amx: boolean };
};

export const adminApi = {
  settings: () => request<Settings>("/api/settings"),
  updateSettings: (b: { quality?: Quality; threads?: number }) => send<Settings>("/api/settings", "PUT", b),
  users: () => request<User[]>("/api/users"),
  createUser: (b: { username: string; password: string; role: string }) => send<{ id: number }>("/api/users", "POST", b),
  updateUser: (id: number, b: { role?: string; active?: boolean; password?: string }) => send<{ ok: boolean }>(`/api/users/${id}`, "PATCH", b),
  deleteUser: (id: number) => send<{ ok: boolean }>(`/api/users/${id}`, "DELETE"),
  requests: (f: { user?: string; status?: string; source?: string; q?: string; before?: number | null }) =>
    request<Page<RequestLog>>(`/api/logs/requests${qs({ ...f, limit: 50 })}`),
  audit: (f: { before?: number | null; action?: string }) => request<Page<AuditLog>>(`/api/logs/audit${qs({ ...f, limit: 50 })}`),
  stats: (days: number, user?: string) => request<Stats>(`/api/stats${qs({ days, user })}`),
  uploadVoice: (b: { name: string; label: string; gender: string; audio_base64: string; consent: boolean }) =>
    send<{ ok: boolean; seconds: number }>("/api/voices", "POST", b),
  deleteVoice: (name: string) => send<{ ok: boolean }>(`/api/voices/${name}`, "DELETE"),
  changePassword: (current: string, next: string) => send<{ ok: boolean }>("/api/me/password", "POST", { current, new: next }),
};
