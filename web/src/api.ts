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

// The cookie is the credential. This header only binds a request to the
// learner shown on screen, so another tab cannot redirect a stale write.
let session = { learnerId: '', revision: 0 }
const pending = new Set<AbortController>()
export function bindSession(learnerId: string) {
  session = { learnerId, revision: session.revision + 1 }
  for (const controller of pending) controller.abort()
  pending.clear()
}

export function accessError(status: number, code: string, message: string, path: string) {
  const error = new ApiError(status, code, message)
  if (!['/auth/register', '/auth/login'].includes(path) && (status === 401 || status === 403
    || ['ACCOUNT_DISABLED', 'SESSION_REQUIRED', 'SESSION_CHANGED'].includes(code))) {
    window.dispatchEvent(new CustomEvent('mp:access', { detail: { path, status, code, message } }))
  }
  return error
}

export async function transport<T>(path: string, init: RequestInit, read: (res: Response) => Promise<T>): Promise<T> {
  const bound = session
  const headers = new Headers(init.headers)
  if (bound.learnerId && path !== '/session') headers.set('X-MP-Learner', bound.learnerId)
  const controller = new AbortController()
  const abort = () => controller.abort()
  if (init.signal?.aborted) abort()
  init.signal?.addEventListener('abort', abort, { once: true })
  pending.add(controller)
  function check() {
    if (controller.signal.aborted || session !== bound) throw new DOMException('请求已取消', 'AbortError')
  }
  try {
    check()
    const res = await fetch(apiUrl(path), {
      credentials: 'same-origin', cache: 'no-store', ...init, signal: controller.signal,
      ...(headers.keys().next().done ? {} : { headers }),
    })
    check()
    if (!res.ok) {
      const data = await res.json().catch(() => null)
      check()
      throw accessError(res.status, data?.code ?? 'INVALID_RESPONSE',
        data?.message || (res.status === 403 ? '当前范围不可访问。' : '服务暂时不可用，请稍后重试。'), path)
    }
    const value = await read(res)
    check()
    return value
  } finally {
    pending.delete(controller)
    init.signal?.removeEventListener('abort', abort)
  }
}

export function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  return transport<T>(path, init, async res => {
    if (res.status === 204) return undefined as T
    const data = await res.json().catch(() => null)
    if (data == null) throw new ApiError(res.status, 'INVALID_RESPONSE', '服务返回了无效内容，请稍后重试。')
    return data as T
  })
}

export async function download(path: string, name: string) {
  const blob = await transport(path, {}, response => response.blob())
  const link = document.createElement('a')
  const url = URL.createObjectURL(blob)
  link.href = url
  link.download = name
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 30_000)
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
  return { session, ...await directory(signal, session.learnerId) }
}

export async function directory(signal: AbortSignal, learnerId?: string) {
  const headers = learnerId ? { 'X-MP-Learner': learnerId } : undefined
  const [paths, libraries] = await Promise.all([
    request<List<Path>>('/paths', { signal, headers }),
    request<List<Library>>('/libraries', { signal, headers }),
  ])
  return { paths: paths.items, libraries: libraries.items }
}
