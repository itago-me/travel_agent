/**
 * 所有 HTTP 请求的唯一出口。
 *
 * 集中处理 docs/API.md §1 的三条约定:
 * - 认证靠同源 cookie,这里不加任何认证头;
 * - 写操作必须带 X-Requested-With,否则后端 CSRF 防护返回 403;
 * - 401 交给上层统一跳登录(见 main.tsx 的 QueryClient 配置)。
 */

export class ApiError extends Error {
  readonly status: number;
  readonly retryAfter?: number;

  constructor(status: number, message: string, retryAfter?: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

export const CSRF_HEADERS = { "X-Requested-With": "XMLHttpRequest" } as const;

type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

interface RequestOptions {
  method?: Method;
  body?: unknown;
  query?: Record<string, string | number | undefined | null>;
  signal?: AbortSignal;
}

/** 拼查询串,丢掉空值:URLSearchParams 会把 undefined 编码成字面量 "undefined"。 */
function withQuery(path: string, query?: RequestOptions["query"]): string {
  if (!query) return path;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  }
  const text = params.toString();
  return text ? `${path}?${text}` : path;
}

/** 把非 2xx 响应转成 ApiError,detail 是后端给的中文说明。 */
export async function toApiError(res: Response): Promise<ApiError> {
  const data = (await res.json().catch(() => ({}))) as { detail?: unknown };
  const detail = typeof data.detail === "string" ? data.detail : res.statusText || `请求失败 (${res.status})`;
  const retryAfter = Number(res.headers.get("Retry-After")) || undefined;
  return new ApiError(res.status, detail, retryAfter);
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = {};
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET") Object.assign(headers, CSRF_HEADERS);

  const res = await fetch(withQuery(path, options.query), {
    method,
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    signal: options.signal,
  });

  if (!res.ok) throw await toApiError(res);
  if (res.status === 204) return null as T;
  return (await res.json()) as T;
}

/** 路径片段转义:偏好 key、客户 id 可能是中文或含 ":"、"/"。 */
export const seg = (value: string) => encodeURIComponent(value);
