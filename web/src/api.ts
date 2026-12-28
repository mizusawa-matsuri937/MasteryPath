import type { Library, List, Path } from './model'

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, message: string) {
    super(message)
    this.name = 'ApiError'
  }
}

export const errorText = (error: unknown) =>
  error instanceof ApiError ? error.message : '连接中断，请检查网络后重试。'

export const apiUrl = (path: string) => '/api/v1' + path
export const key = encodeURIComponent

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(apiUrl(path), { credentials: 'same-origin', cache: 'no-store', ...init })
  if (res.status === 204) return undefined as T
  const data = await res.json().catch(() => null)
  if (!res.ok || data == null) {
    throw new ApiError(res.status, data?.code ?? 'INVALID_RESPONSE',
      data?.message || (res.status === 403 ? '当前范围不可访问。' : '服务暂时不可用，请稍后重试。'))
  }
  return data as T
}

export function send<T>(path: string, value?: unknown, method = 'POST') {
  if (value instanceof FormData || value === undefined) {
    return request<T>(path, { method, body: value })
  }
  return request<T>(path, {
    method,
    body: JSON.stringify(value),
    headers: { 'Content-Type': 'application/json' },
  })
}

// First visits from different tabs must agree on which HttpOnly session owns the workspace.
export async function bootstrap(signal: AbortSignal) {
  const start = () => request<{ learnerId: string }>('/session', { signal })
  const session = navigator.locks
    ? await navigator.locks.request('masterypath.session', { signal }, start)
    : await start()
  return { session, ...await directory(signal) }
}

export async function directory(signal: AbortSignal) {
  const [paths, libraries] = await Promise.all([
    request<List<Path>>('/paths', { signal }),
    request<List<Library>>('/libraries', { signal }),
  ])
  return { paths: paths.items, libraries: libraries.items }
}
