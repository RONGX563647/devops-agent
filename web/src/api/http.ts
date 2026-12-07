/** 观测 API 的传输层：fetch + JSON 解析 + 错误形状，不含任何业务语义。 */

/** 带状态码与结构化 detail 的错误：400 要能定位到具体字段，409 要能带回当前版本。 */
export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;

  constructor(message: string, status: number, detail: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

/** 统一读请求：非 2xx 直接抛错，调用方不需要自己判 status。 */
export async function getJson<T>(path: string): Promise<T> {
  const resp = await fetch(path);
  if (!resp.ok) {
    const contentType = resp.headers?.get?.('content-type') ?? '';
    const detail = contentType.includes('json') ? null : { upstream: 'gateway' };
    throw new ApiError(`请求失败 ${resp.status}: ${path}`, resp.status, detail);
  }
  return (await resp.json()) as T;
}

async function failure(resp: Response): Promise<ApiError> {
  const payload = (await resp.json().catch(() => null)) as { detail?: unknown } | null;
  return new ApiError(`请求失败 ${resp.status}`, resp.status, payload?.detail ?? null);
}

/** 统一写请求：非 2xx 时把 FastAPI 的 detail 原样抛出来，交给调用方解读。 */
export async function sendJson<T>(
  path: string,
  method: string,
  body?: unknown,
): Promise<T> {
  const resp = await fetch(path, {
    method,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!resp.ok) throw await failure(resp);
  return (await resp.json()) as T;
}

/** multipart 上传：Content-Type 必须交给浏览器带 boundary，不能手写。 */
export async function sendForm<T>(path: string, form: FormData): Promise<T> {
  const resp = await fetch(path, { method: 'POST', body: form });
  if (!resp.ok) throw await failure(resp);
  return (await resp.json()) as T;
}

/** 无响应体的写请求（204）：只要没抛错就算成功。 */
export async function sendVoid(path: string, method: string, body?: unknown): Promise<void> {
  const resp = await fetch(path, {
    method,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!resp.ok) throw await failure(resp);
}
