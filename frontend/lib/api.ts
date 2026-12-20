export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8103";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly body: unknown,
  ) {
    super(message);
  }
}

let currentToken: string | null = null;
export function setToken(token: string | null) {
  currentToken = token;
}
export function getToken(): string | null {
  return currentToken;
}

function errorMessage(body: unknown, fallback: string): string {
  const b = (body ?? {}) as { detail?: unknown; message?: string };
  if (typeof b.detail === "string") return b.detail;
  if (Array.isArray(b.detail) && b.detail.length > 0) {
    const first = b.detail[0] as { msg?: string };
    if (first.msg) return first.msg;
  }
  return b.message ?? fallback;
}

export async function api<T>(
  path: string,
  init: { method?: string; body?: unknown; form?: FormData; signal?: AbortSignal; token?: string | null } = {},
): Promise<T> {
  const headers: Record<string, string> = {};
  const token = init.token === undefined ? currentToken : init.token;
  if (token) headers.Authorization = `Bearer ${token}`;
  let body: BodyInit | undefined;
  if (init.form) body = init.form;
  else if (init.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(init.body);
  }
  const res = await fetch(`${API_URL}${path}`, {
    method: init.method ?? (body === undefined ? "GET" : "POST"),
    headers,
    body,
    signal: init.signal,
  });
  const text = await res.text();
  const parsed: unknown = text ? JSON.parse(text) : null;
  if (!res.ok) throw new ApiError(res.status, errorMessage(parsed, res.statusText), parsed);
  return parsed as T;
}
