// Typed client for the KIO backend. The browser never holds GitHub or LLM credentials -
// the only credential sent is the Clerk session token, as a Bearer header.

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly details?: Record<string, unknown>,
  ) {
    super(message);
    this.name = "ApiError";
  }

  get isUnavailable(): boolean {
    return this.status === 503;
  }
}

interface ErrorEnvelope {
  error?: { code?: string; message?: string; details?: Record<string, unknown> };
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  token?: string | null;
  body?: unknown;
  signal?: AbortSignal;
  cache?: RequestCache;
  /** Return the response body as text instead of parsing JSON. */
  raw?: boolean;
  /** Return the response body as a Blob (binary downloads such as PDF). */
  blob?: boolean;
}

export async function parseError(response: Response): Promise<ApiError> {
  let payload: ErrorEnvelope = {};
  try {
    payload = (await response.json()) as ErrorEnvelope;
  } catch {
    // non-JSON body (proxy error page, etc.)
  }
  const err = payload.error ?? {};
  return new ApiError(
    response.status,
    err.code ?? (response.status === 503 ? "dependency_unavailable" : "http_error"),
    err.message ?? `Request failed with status ${response.status}`,
    err.details,
  );
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.token) headers.Authorization = `Bearer ${options.token}`;
  if (options.body !== undefined) headers["Content-Type"] = "application/json";

  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      method: options.method ?? "GET",
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal ?? AbortSignal.timeout(30_000),
      cache: options.cache ?? "no-store",
    });
  } catch (cause) {
    throw new ApiError(0, "network_error", "Could not reach the KIO backend", {
      cause: cause instanceof Error ? cause.message : String(cause),
    });
  }

  if (!response.ok) throw await parseError(response);
  if (response.status === 204) return undefined as T;
  if (options.blob) return (await response.blob()) as T;
  if (options.raw) return (await response.text()) as T;
  return (await response.json()) as T;
}
