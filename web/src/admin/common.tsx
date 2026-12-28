import { useState, type FormEvent, type ReactNode } from 'react'
import { CheckCircle2, ChevronLeft, ChevronRight, Inbox, RefreshCw } from 'lucide-react'
import { useAction, type useResource } from '../components/hooks'
import { Loading, Modal, Problem } from '../components/ui'
import type { List } from '../model'

export { qualifications } from '../identity/session'

export function Identity({ person }: { person: { displayName: string; username: string } }) {
  return <div className="admin-identity">
    <strong>{person.displayName}</strong><span className="muted">@{person.username}</span>
  </div>
}

export function Result({ message }: { message: string }) {
  return message && <div className="admin-result" role="status"><CheckCircle2 />{message}</div>
}

export function Refresh({ onClick, disabled }: { onClick: () => void; disabled: boolean }) {
  return <button className="btn compact" type="button" onClick={onClick} disabled={disabled}><RefreshCw />刷新</button>
}

const pageSize = 12

export function Records<T extends { id: string }>({ resource, empty, children }: {
  resource: ReturnType<typeof useResource<List<T>>>
  empty: string
  children: (item: T) => ReactNode
}) {
  const { loading, error, value, reload } = resource
  const [page, setPage] = useState(0)
  if (loading) return <Loading />
  if (!value) return <Problem message={error} retry={reload} />
  if (!value.items.length) return <div className="admin-empty" role="status"><Inbox />{empty}</div>
  const count = value.items.length
  const pages = Math.ceil(count / pageSize)
  const current = Math.min(page, pages - 1)
  const start = current * pageSize
  return <>
    <div className="admin-count"><span>共 {count} 条</span>
      {pages > 1 && <div className="tools">
        <button className="link" disabled={!current} onClick={() => setPage(current - 1)}><ChevronLeft />上一页</button>
        <span aria-live="polite">{current + 1} / {pages}</span>
        <button className="link" disabled={current + 1 === pages} onClick={() => setPage(current + 1)}>下一页<ChevronRight /></button>
      </div>}
    </div>
    <ul className="admin-records">
      {value.items.slice(start, start + pageSize).map(item => <li key={item.id}>{children(item)}</li>)}
    </ul>
  </>
}

export function DecisionDialog({ title, confirm, reasonLabel, hint, optional, danger, validate, onSubmit, onClose, children }: {
  title: string; confirm: string; reasonLabel: string; hint?: string; optional?: boolean; danger?: boolean
  validate?: () => string; onSubmit: (reason: string) => Promise<void>; onClose: () => void; children: ReactNode
}) {
  const [reason, setReason] = useState('')
  const { run, busy, error, setError } = useAction()
  function submit(e: FormEvent) {
    e.preventDefault()
    const problem = validate?.()
    if (problem) return setError(problem)
    if (!optional && !reason.trim()) return setError('请填写' + reasonLabel + '。')
    void run(() => onSubmit(reason.trim()))
  }
  return <Modal title={title} onClose={onClose} busy={busy}>
    <form onSubmit={submit} autoComplete="off">
      <div className="modal-body">
        <fieldset disabled={busy} className="form-stack admin-confirm">
          {children}
          <label className="field">
            <span>{reasonLabel}<small>{optional ? '选填' : '必填'} · 最多 500 字</small></span>
            <textarea data-initial className="input" rows={3} aria-label={reasonLabel} value={reason}
              aria-required={!optional} maxLength={500} onChange={e => setReason(e.target.value)} />
            <small>{hint || '依据将写入审计日志，请勿填写密码或证明材料。'}</small>
          </label>
        </fieldset>
      </div>
      <Problem message={error} />
      <div className="modal-footer">
        <button className="btn" type="button" disabled={busy} onClick={onClose}>取消</button>
        <button className={'btn ' + (danger ? 'danger' : 'primary')} type="submit" disabled={busy}>
          {busy ? '正在提交…' : confirm}
        </button>
      </div>
    </form>
  </Modal>
}
