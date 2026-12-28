import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { ApiError, bindSession, bootstrap, errorText, request, send } from '../api'
import { Loading, Problem } from '../components/ui'
import type { List } from '../model'
import type { WorkspaceData } from '../workspace'

export type Qualification = 'NONE' | 'PENDING' | 'APPROVED' | 'REJECTED'
export type TeacherApplication = {
  id: string; accountId: string; status: Qualification; statement: string; proofName: string
  submittedAt: string; decidedAt?: string; reason?: string
}
export type Identity = {
  learnerId: string
  account: { id: string; username: string; displayName: string; isAdmin: boolean } | null
  qualification: Qualification
  application: TeacherApplication | null
  canClaim: boolean
  claimConflict?: boolean
}
export type Message = { id: string; title: string; message: string; createdAt: string; readAt?: string }
export const qualifications = { NONE: '尚未申请', PENDING: '待审核', APPROVED: '已通过', REJECTED: '已驳回' }
const account = createContext<{
  me: Identity
  messages: Message[]
  refresh: () => Promise<Identity>
  changed: (href: string) => void
  setApplication: (item: TeacherApplication) => void
} | null>(null)

export function useAccount() {
  const value = useContext(account)
  if (!value) throw new Error('Missing account provider')
  return value
}

const storageKey = 'masterypath.session.change'
function announce() {
  // A change notice carries neither credentials nor the current account.
  try { localStorage.setItem(storageKey, String(Date.now()) + '-' + Math.random()) }
  catch { /* Private browsing may reject storage. Focus and requests revalidate as well. */ }
}

export function SessionBoundary({ children }: { children: (initial: WorkspaceData) => ReactNode }) {
  const [generation, setGeneration] = useState(0)
  const [reason, setReason] = useState('')
  const [disabled, setDisabled] = useState(false)
  const [busy, setBusy] = useState(false)
  const [workspace, setWorkspace] = useState<WorkspaceData>()
  const [me, setMe] = useState<Identity>()
  const [messages, setMessages] = useState<Message[]>([])
  const current = useRef<Identity | undefined>(undefined)
  const serial = useRef(0)

  const reset = useCallback((message = '') => {
    serial.current++
    current.current = undefined
    bindSession('')
    setWorkspace(undefined)
    setMe(undefined)
    setMessages([])
    setReason(message)
    if (!message) setDisabled(false)
    if (!message) setGeneration(value => value + 1)
  }, [])
  const changed = useCallback((href: string) => {
    reset()
    announce()
    location.hash = href
  }, [reset])

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    const token = ++serial.current
    async function load() {
      const initial = await bootstrap(signal)
      if (signal.aborted || token !== serial.current) return
      bindSession(initial.session.learnerId)
      const identity = await request<Identity>('/auth/me', { signal })
      if (signal.aborted || token !== serial.current) return
      if (identity.learnerId !== initial.session.learnerId) {
        reset('登录信息已变化，请重新载入当前空间。')
        return
      }
      current.current = identity
      setMe(identity)
      setWorkspace(initial)
    }
    void load().catch(error => {
      if (!signal.aborted && token === serial.current) reset(errorText(error))
    })
    return () => controller.abort()
  }, [generation, reset])

  const refresh = useCallback(async () => {
    const token = ++serial.current
    const identity = await request<Identity>('/auth/me')
    if (token !== serial.current) return identity
    const previous = current.current
    if (!previous || previous.learnerId !== identity.learnerId || previous.account?.id !== identity.account?.id
      || previous.account?.isAdmin !== identity.account?.isAdmin) {
      reset('当前账号或权限已变化，请重新载入空间。')
      return identity
    }
    current.current = identity
    setMe(identity)
    if (identity.account) {
      const list = await request<List<Message>>('/notifications')
      if (token === serial.current) setMessages(list.items)
    }
    return identity
  }, [reset])

  useEffect(() => {
    function sync() {
      if (current.current && document.visibilityState === 'visible') {
        void refresh().catch(error => {
          if (error instanceof ApiError && error.status === 401) reset(error.message)
        })
      }
    }
    const otherTab = (event: StorageEvent) => {
      if (event.key === storageKey || event.key === null) reset('其他标签页已切换账号，旧内容已清空。')
    }
    const lost = (event: Event) => {
      const { code, status, message, path } = (event as CustomEvent).detail
      // A rejected scanner is not the guest browser's account. Keep its password option available.
      if (path === '/wechat/qr/poll' && !current.current?.account && code === 'ACCOUNT_DISABLED') return
      if (code === 'SESSION_CHANGED' || code === 'ACCOUNT_DISABLED' || code === 'SESSION_REQUIRED' || status === 401) {
        setDisabled(code === 'ACCOUNT_DISABLED')
        reset(message || '登录已失效，请重新载入。')
      } else if (status === 403 && current.current?.account && (path.startsWith('/admin/') || path === '/auth/me')) {
        reset(message || '当前账号不可访问该页面。')
      }
    }
    const login = () => changed('#/account/login')
    const returned = (e: PageTransitionEvent) => { if (e.persisted) reset() }
    window.addEventListener('storage', otherTab)
    window.addEventListener('mp:access', lost)
    window.addEventListener('mp:login-required', login)
    window.addEventListener('focus', sync)
    window.addEventListener('pageshow', returned)
    document.addEventListener('visibilitychange', sync)
    const timer = window.setInterval(sync, 30_000)
    return () => {
      window.removeEventListener('storage', otherTab)
      window.removeEventListener('mp:access', lost)
      window.removeEventListener('mp:login-required', login)
      window.removeEventListener('focus', sync)
      window.removeEventListener('pageshow', returned)
      document.removeEventListener('visibilitychange', sync)
      clearInterval(timer)
    }
  }, [changed, refresh, reset])

  useEffect(() => {
    if (!me?.account?.id) return
    const controller = new AbortController()
    request<List<Message>>('/notifications', { signal: controller.signal }).then(
      list => { if (!controller.signal.aborted) setMessages(list.items) },
      () => { /* The notifications page offers an explicit retry. */ },
    )
    return () => controller.abort()
  }, [me?.account?.id])

  async function login() {
    setBusy(true)
    try {
      if (disabled) {
        await send('/auth/logout')
        announce()
      }
      location.hash = '#/account/login'
      reset()
    } catch (error) {
      setReason(errorText(error))
    } finally { setBusy(false) }
  }

  if (!me || !workspace || reason) return (
    <div className="startup">
      <div className="brand"><img src="/mark.svg" alt="" />MasteryPath</div>
      {reason ? <>
        <Problem message={reason} />
        <button className="btn primary" onClick={() => { location.hash = '#/'; reset() }}>重新载入空间</button>
        <button className="link" disabled={busy} onClick={login}>{disabled ? '退出已禁用账号' : '返回登录'}</button>
      </> : <Loading>正在打开学习空间…</Loading>}
    </div>
  )
  return <account.Provider key={generation} value={{
    me, messages, changed, refresh, setApplication: application => {
      serial.current++
      const updated = { ...me, application, qualification: application.status }
      current.current = updated
      setMe(updated)
    },
  }}>{children(workspace)}</account.Provider>
}
