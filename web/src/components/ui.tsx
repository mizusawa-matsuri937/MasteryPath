import { useId, useLayoutEffect, useRef, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { AlertCircle, LoaderCircle, X } from 'lucide-react'

export function IconButton({ label, className = '', ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & {
  label: string
}) {
  return <button type="button" aria-label={label} title={label} className={'icon-btn ' + className} {...rest} />
}

export function Loading({ children = '正在加载…' }: { children?: ReactNode }) {
  return <div role="status" className="loading"><LoaderCircle className="spin" />{children}</div>
}

export function Problem({ message, retry, children }: {
  message?: string; retry?: () => void; children?: ReactNode
}) {
  if (!message) return null
  return (
    <div className="problem" role="alert">
      <AlertCircle />
      <div>{message}{children}</div>
      {retry && <button type="button" className="link" onClick={retry}>重试</button>}
    </div>
  )
}

export function Modal({ title, onClose, busy = false, size = '', children }: {
  title: string; onClose: () => void; busy?: boolean; size?: 'wide' | 'medium' | ''; children: ReactNode
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const id = useId()
  useLayoutEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    dialog.querySelector<HTMLElement>('[data-initial]')?.focus()
    return () => dialog.close()
  }, [])
  return (
    <dialog aria-labelledby={id} ref={ref} className={'modal ' + size}
      onCancel={e => { e.preventDefault(); e.stopPropagation(); if (!busy) onClose() }}>
      <div className="modal-title">
        <h2 id={id}>{title}</h2>
        <IconButton label="关闭" disabled={busy} onClick={onClose}><X /></IconButton>
      </div>
      {children}
    </dialog>
  )
}

export function Confirm({ title, children, submit, onConfirm, onClose, busy, error, danger = true }: {
  title: string; children: ReactNode; submit: string; onConfirm: () => void; onClose: () => void
  busy?: boolean; error?: string; danger?: boolean
}) {
  return (
    <Modal title={title} onClose={onClose} busy={busy}>
      <div className="modal-body">
        <div className="explain">{children}</div>
        <Problem message={error} />
      </div>
      <div className="modal-footer">
        <button className="btn" type="button" data-initial disabled={busy} onClick={onClose}>取消</button>
        <button className={'btn ' + (danger ? 'danger' : 'primary')} type="button"
          disabled={busy} onClick={onConfirm}>{busy ? '处理中…' : submit}</button>
      </div>
    </Modal>
  )
}
