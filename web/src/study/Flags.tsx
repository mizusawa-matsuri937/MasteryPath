import { useEffect, useState, type FormEvent } from 'react'
import { Check, Flag, Pencil, RefreshCw } from 'lucide-react'
import { key, send } from '../api'
import { useAction, useResource } from '../components/hooks'
import { Loading, Modal, Problem } from '../components/ui'
import type { List } from '../model'
import { useWorkspace } from '../workspace'
import { MathText } from './MathText'
import { formatTime, type Card } from './types'

type Target = { attemptId: string } | { answerId: string }
type Correction = Pick<Card, 'kind' | 'stem' | 'options'> & {
  correctAnswer: string; explanation: string; direction?: string
}
type Ticket = {
  id: string; reason: string; scopeId: string; pointId: string; card?: Card
  attemptId?: string; answerId?: string; version: string; status: 'OPEN' | 'CORRECTED' | 'RESOLVED'
  createdAt: string; quarantined: boolean; correction?: Correction
  scopeName?: string; pointName?: string; canCorrect?: boolean; mistakeId?: string
}
const status = { OPEN: '已登记', CORRECTED: '待复核', RESOLVED: '已解决' }

export function useFlag(onQuarantine?: () => void) {
  const [target, setTarget] = useState<Target>()
  const [revision, setRevision] = useState(0)
  const { notify } = useWorkspace()
  return {
    onReport: (attemptId: string) => setTarget({ attemptId }),
    onAnswerReport: (answerId: string) => setTarget({ answerId }),
    revision,
    dialog: target && <ReportDialog target={target} onClose={() => setTarget(undefined)}
      onReported={ticket => {
        if (ticket.quarantined) {
          setRevision(n => n + 1)
          onQuarantine?.()
        }
        setTarget(undefined)
        notify(ticket.quarantined && ticket.canCorrect !== false
          ? '已暂停推送该题，请在报错记录里修订' : '已登记，可在报错记录中查看')
      }} />,
  }
}

function ReportDialog({ target, onClose, onReported }: {
  target: Target; onClose: () => void; onReported: (ticket: Ticket) => void
}) {
  const [reason, setReason] = useState('')
  const { run, error, busy, setError } = useAction()
  const card = 'attemptId' in target
  function submit(e: FormEvent) {
    e.preventDefault()
    if (!reason.trim()) return setError('请说明出错的地方。')
    void run(async () => onReported(await send<Ticket>('/feedback/report', { ...target, reason: reason.trim() })))
  }
  return (
    <Modal title={card ? '题目报错' : '回答报错'} busy={busy} onClose={onClose}>
      <form onSubmit={submit}>
        <div className="modal-body">
          <label className="field">
            <span>报错原因</span>
            <textarea className="input" aria-label="报错原因" rows={4} maxLength={1000}
              placeholder="请说明具体问题，例如引用不支持这段结论。"
              data-initial disabled={busy} value={reason} onChange={e => setReason(e.target.value)} />
            <small>{card ? '生成题报错后会立即停推，修订并复核通过后才恢复。' : '记录这条回答的版本和问题，保留原对话。'}</small>
          </label>
          <Problem message={error} />
        </div>
        <div className="modal-footer">
          <button className="btn" type="button" disabled={busy} onClick={onClose}>取消</button>
          <button className="btn primary" type="submit" disabled={busy}><Flag />提交报错</button>
        </div>
      </form>
    </Modal>
  )
}

export function FlagPage() {
  const { paths, notify } = useWorkspace()
  const { value, loading, error, reload } = useResource<List<Ticket>>('/feedback/reports')
  const [editing, setEditing] = useState<Ticket>()
  const [reviewing, setReviewing] = useState<string>()
  const review = useAction()
  const [accessError, setAccessError] = useState('')
  useEffect(() => {
    const revoke = (event: Event) => {
      const { path, message } = (event as CustomEvent).detail
      if (!path.startsWith('/feedback/reports/')) return
      setEditing(undefined)
      setReviewing(undefined)
      setAccessError(message || '当前无权修订该题。')
      reload()
    }
    window.addEventListener('mp:access', revoke)
    return () => window.removeEventListener('mp:access', revoke)
  }, [reload])
  return (
    <div className="content issue-page">
      <div className="page-heading">
        <div><h1>报错记录</h1><p>核对生成题的问题，修改后再提交独立复核。</p></div>
        <button className="btn" onClick={() => { setAccessError(''); reload() }} disabled={loading || review.busy}><RefreshCw />刷新</button>
      </div>
      {loading && <Loading />}
      <Problem message={accessError} />
      <Problem message={error} retry={reload} />
      {value?.items.length === 0 && <div className="map-start">
        <h2>暂无报错记录</h2><p>如果导师回答或生成的题目有误，可在对应内容旁提交报错。</p>
      </div>}
      {value?.items.map(item => {
        const path = paths.find(p => p.id === item.scopeId)
        const point = path?.modules.flatMap(m => m.points).find(p => p.id === item.pointId)
        const canCorrect = item.quarantined && !!item.card && item.status !== 'RESOLVED'
          && (item.canCorrect ?? !!path)
        return (
          <article key={item.id} className="issue-item">
            <div className="section-heading">
              <h3>{item.attemptId ? '题目报错' : '回答报错'} · {item.pointName || point?.name || path?.topic || '学习记录'}</h3>
              <span className={'tag ' + (item.status === 'RESOLVED' ? 'green' : item.quarantined ? 'orange' : '')}>
                {item.status === 'OPEN' && item.quarantined ? '已停推' : status[item.status]}
              </span>
            </div>
            <small>{formatTime(item.createdAt)} · {item.scopeName || path?.topic || '课程学习'} · <span title={item.version}>版本 {item.version.slice(0, 8)}</span></small>
            {item.card && <p><MathText text={item.card.stem} /></p>}
            <p>报错原因　{item.reason}</p>
            {item.correction && (canCorrect || item.status === 'RESOLVED') && <details>
              <summary>查看修订稿</summary>
              <p><MathText text={item.correction.stem} /></p>
              {item.correction.options.map(option => <p key={option.label}>{option.label}　<MathText text={option.text} /></p>)}
              <p>答案　<MathText text={item.correction.correctAnswer} /></p>
              <p>解析　<MathText text={item.correction.explanation} /></p>
            </details>}
            {item.mistakeId && item.card && <a className="link"
              href={'#/mistakes/' + key(item.scopeId) + '/' + key(item.mistakeId)}>查看关联错题</a>}
            {canCorrect && <div className="issue-actions">
              <button className="btn compact" onClick={() => setEditing(item)} disabled={review.busy}><Pencil />修订题目</button>
              {item.status === 'CORRECTED' && <button className="btn primary compact" disabled={review.busy}
                onClick={() => {
                  setReviewing(item.id)
                  void review.run(async () => {
                    await send('/feedback/reports/' + key(item.id) + '/review', {})
                    notify('复核通过，新版本已生效')
                    reload()
                  })
                }}><Check />{review.busy && reviewing === item.id ? '正在独立复核…' : '提交复核'}</button>}
            </div>}
            {reviewing === item.id && <Problem message={review.error} />}
          </article>
        )
      })}
      {editing && <CorrectionDialog item={editing} onClose={() => setEditing(undefined)}
        onSaved={() => { setEditing(undefined); setReviewing(undefined); notify('修订稿已保存，请继续复核'); reload() }} />}
    </div>
  )
}

function CorrectionDialog({ item, onClose, onSaved }: { item: Ticket; onClose: () => void; onSaved: () => void }) {
  const card = item.card!
  const [draft, setDraft] = useState<Correction>(() => item.correction ?? {
    kind: card.kind, stem: card.stem, options: card.options, correctAnswer: '', explanation: '',
  })
  const { busy, run, error, setError } = useAction()
  function submit(e: FormEvent) {
    e.preventDefault()
    if (!draft.stem.trim() || !draft.correctAnswer.trim() || !draft.explanation.trim()) return setError('请填写题干、答案和解析。')
    void run(async () => {
      await send('/feedback/reports/' + key(item.id) + '/correct', draft)
      onSaved()
    })
  }
  return (
    <Modal title="修订题目" onClose={onClose} busy={busy} size="medium">
      <form onSubmit={submit}>
        <div className="modal-body">
          <fieldset className="form-stack" disabled={busy}>
            <label className="field">题干<textarea className="input" value={draft.stem} maxLength={4000} data-initial
              onChange={e => setDraft({ ...draft, stem: e.target.value })} /></label>
            {draft.options.map((o,i) => <label className="field" key={o.label}>选项 {o.label}
              <input className="input" value={o.text} maxLength={1000} onChange={e =>
                setDraft({ ...draft, options: draft.options.map((v,j) => j === i ? { ...v, text: e.target.value } : v) })} />
            </label>)}
            <label className="field">{draft.kind === 'OPEN' ? '参考答案' : '标准答案'}
              {draft.kind === 'SINGLE'
                ? <select className="input" value={draft.correctAnswer} onChange={e => setDraft({ ...draft, correctAnswer: e.target.value })}>
                    <option value="">请选择唯一正确选项</option>
                    {draft.options.map(o => <option key={o.label}>{o.label}</option>)}
                  </select>
                : <textarea className="input" maxLength={4000} value={draft.correctAnswer}
                    onChange={e => setDraft({ ...draft, correctAnswer: e.target.value })} />}
            </label>
            <label className="field">解析<textarea className="input" maxLength={4000} value={draft.explanation}
              onChange={e => setDraft({ ...draft, explanation: e.target.value })} /></label>
          </fieldset>
          <Problem message={error} />
        </div>
        <div className="modal-footer">
          <button className="btn" type="button" disabled={busy} onClick={onClose}>取消</button>
          <button className="btn primary" type="submit" disabled={busy}>保存修订稿</button>
        </div>
      </form>
    </Modal>
  )
}
