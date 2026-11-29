export const apiOrigin = (import.meta.env?.VITE_API_BASE_URL ?? '').replace(/\/$/, '');
export const apiUrl = (path: string) => `${apiOrigin}/api/v1${path}`;
let csrfToken: string | undefined;
let onUnauthorized = () => {};
export const setCsrf = (token?: string) => { csrfToken = token; };
export const setUnauthorizedHandler = (handler: () => void) => { onUnauthorized = handler; };
export class ApiError extends Error {
  constructor(public code: string, message: string, public status = 0, public requestId?: string, public details?: unknown, public retryAfter?: number) { super(message); }
}
export interface RequestOptions { method?: string; body?: unknown; key?: string; signal?: AbortSignal; timeout?: number; blob?: boolean }
export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const controller = new AbortController();
  const abort = () => controller.abort();
  options.signal?.addEventListener('abort', abort, { once: true });
  if (options.signal?.aborted) controller.abort();
  const timer = setTimeout(abort, options.timeout ?? 30000);
  try {
    const response = await fetch(apiUrl(path), {
      method: options.method ?? 'GET', credentials: 'include', signal: controller.signal,
      headers: { ...(options.body === undefined ? {} : { 'Content-Type': 'application/json' }), ...(csrfToken ? { 'X-CSRF-Token': csrfToken } : {}), ...(options.key ? { 'Idempotency-Key': options.key } : {}) },
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    });
    if (!response.ok) {
      const payload = await response.json().catch(() => null);
      const error = payload?.error;
      if (response.status === 401 && !['/auth/login', '/auth/register'].includes(path)) onUnauthorized();
      const retry = response.headers.get('Retry-After');
      const seconds = retry ? (/^\d+$/.test(retry) ? Number(retry) : Math.max(0, (Date.parse(retry) - Date.now()) / 1000)) : undefined;
      throw new ApiError(error?.code ?? 'HTTP_ERROR', error?.message ?? `Request failed (${response.status}).`, response.status, error?.requestId ?? response.headers.get('X-Request-ID') ?? undefined, error?.details, seconds);
    }
    if (options.blob) return { blob: await response.blob(), disposition: response.headers.get('Content-Disposition') } as T;
    if (response.status === 204) return undefined as T;
    try { return await response.json() as T; } catch { throw new ApiError('MALFORMED_RESPONSE', 'The server returned an unreadable response.'); }
  } catch (error) {
    if (error instanceof ApiError || options.signal?.aborted) throw error;
    throw new ApiError(controller.signal.aborted ? 'TIMEOUT' : 'NETWORK_ERROR', controller.signal.aborted ? 'Request timed out. Its outcome may be unknown; retry the same action.' : 'Cannot reach the backend. Check your connection and retry.');
  } finally { clearTimeout(timer); options.signal?.removeEventListener('abort', abort); }
}
// Keys are scoped to the exact logical action and body, retained after transport failures.
export class MutationKeys {
  private keys = new Map<string, string>();
  key(path: string, body: unknown) { const id = JSON.stringify([path, body]); let key = this.keys.get(id); if (!key) { key = crypto.randomUUID(); this.keys.set(id, key); } return key; }
  done(path: string, body: unknown) { this.keys.delete(JSON.stringify([path, body])); }
}
export async function download(path: string, fallback: string) {
  const { blob, disposition } = await request<{ blob: Blob; disposition: string | null }>(path, { blob: true });
  const name = disposition?.match(/filename="?([^";]+)"?/)?.[1]?.replace(/[^a-zA-Z0-9._-]/g, '_') || fallback;
  const url = URL.createObjectURL(blob); const link = document.createElement('a'); link.href = url; link.download = name; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
