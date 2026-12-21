export type Emotion = { name: string; tags: string };

export type Job = {
  id: string;
  status: "queued" | "running" | "done" | "error";
  text: string;
  emotion: string;
  voice: string;
  speed: number;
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
  me: () => request<{ user: string }>("/api/me"),
  login: (username: string, password: string) =>
    request<{ user: string }>("/api/login", { method: "POST", body: JSON.stringify({ username, password }) }),
  logout: () => request<{ ok: boolean }>("/api/logout", { method: "POST" }),
  health: () => request<{ ok: boolean; device: string | null }>("/health"),
  emotions: () => request<Emotion[]>("/api/emotions"),
  voices: () => request<string[]>("/api/voices"),
  jobs: () => request<Job[]>("/api/jobs"),
  job: (id: string) => request<Job>(`/api/jobs/${id}`),
  createJob: (body: { text: string; emotion: string; voice: string; speed: number }) =>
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
  token?: string;
};

export const tokensApi = {
  list: () => request<ApiToken[]>("/api/tokens"),
  create: (name: string) => request<ApiToken>("/api/tokens", { method: "POST", body: JSON.stringify({ name }) }),
  remove: (id: string) => request<{ ok: boolean }>(`/api/tokens/${id}`, { method: "DELETE" }),
};
