import { useState, type FormEvent } from 'react'
import { send } from '../api'
import { useLeaveGuard, useResource } from '../components/hooks'
import { Loading, Modal, Problem } from '../components/ui'
import type { List } from '../model'
import { kindLabels } from '../study/Card'
import { MathText } from '../study/MathText'
import { formatTime } from '../study/types'
import { courseHref, coursePath, useCourseAction, type BankCard } from './common'
import { beijingInput, fromBeijing, taskPath, type Assignment, type TaskDetail } from './tasks'

type Props = {
  close: () => void
  denied: () => void
  accept: (detail: TaskDetail) => void
}

export function Publish({ id, now, close, denied, accept }: Props & { id: string; now: string }) {
  const [title, setTitle] = useState('')
  const [start, setStart] = useState(() => beijingInput(now))
  const [end, setEnd] = useState(() => beijingInput(now, 7))
  const [hintMode, setHintMode] = useState(true)
  const [versions, setVersions] = useState<string[]>([])
  const [filter, setFilter] = useState('')
  const [confirm, setConfirm] = useState(false)
  const { error, setError, busy, run } = useCourseAction(denied)
  const bank = useResource<List<BankCard>>(coursePath(id) + '/bank')
  const usable = bank.value?.items.filter(item => item.active) ?? []
  const topics = new Map(usable.map(item => [item.pointId, item.pointName]))
  const rows = usable.filter(item => !filter || filter === item.pointId)
  useLeaveGuard(busy || !!title || versions.length > 0)
  function submit(e: FormEvent) {
    e.preventDefault()
    if (!title.trim() || !start || !end || !versions.length) return setError('请填写名称和起止时间，并选择至少一道题。')
    const startsAt = fromBeijing(start)
    const deadline = fromBeijing(end)
    if (!(Date.parse(deadline) > Math.max(Date.parse(now), Date.parse(startsAt)))) {
      return setError('截止时间须晚于开始时间及当前时间。')
    }
    if (!confirm) { setError(''); setConfirm(true); return }
    void run(() => send<TaskDetail>(coursePath(id) + '/assignments', {
      title: title.trim(), startsAt, deadline, hintMode, cardVersions: versions,
    }), accept)
  }
  return (
    <Modal title={confirm ? '确认作业安排' : '发布作业'} onClose={close} busy={busy} size="wide">
      <form onSubmit={submit}>
        <div className="modal-body">
          {confirm ? <>
            <h3>{title}</h3>
            <p className="cr-range">北京时间　{formatTime(fromBeijing(start))} 至 {formatTime(fromBeijing(end))}</p>
            <p className="cr-notice">{hintMode ? '提示模式开启。截止前只提供正误与方向。' : '提示模式关闭。每题提交后可按权限查看解析。'}</p>
            <ol className="cr-task-preview">
              {versions.map(v => {
                const item = usable.find(q => q.cardVersion === v)!
                return <li key={v}><small>{item.pointName} · {kindLabels[item.kind]}</small><p><MathText text={item.stem} /></p></li>
              })}
            </ol>
          </> : <fieldset className="form-stack" disabled={busy}>
            <label className="field"><span>作业名称</span>
              <input className="input" data-initial value={title} maxLength={120} onChange={e => setTitle(e.target.value)} />
            </label>
            <div className="cr-time-range">
              <label className="field"><span>开始时间（北京时间）</span>
                <input type="datetime-local" className="input" aria-label="开始时间" value={start} onChange={e => setStart(e.target.value)} />
              </label>
              <label className="field"><span>截止时间（北京时间）</span>
                <input type="datetime-local" className="input" aria-label="截止时间" value={end} onChange={e => setEnd(e.target.value)} />
              </label>
            </div>
            <div>
              <label className="cr-line"><input type="checkbox" checked={hintMode} onChange={e => setHintMode(e.target.checked)} />提示模式</label>
              <small>{hintMode ? '截止前仅显示正误和解题方向，截止后可按权限查看解析。' : '每题提交后即可按权限查看解析。'}</small>
            </div>
            <div>
              <div className="cr-heading">
                <h3>选择题卡</h3>
                <select className="input cr-task-filter" aria-label="按知识点选择题卡" value={filter} onChange={e => setFilter(e.target.value)}>
                  <option value="">全部知识点</option>
                  {[...topics].map(([value, name]) => <option key={value} value={value}>{name}</option>)}
                </select>
              </div>
              {bank.loading && <Loading />}
              <Problem message={bank.error} retry={bank.reload} />
              {bank.value && !usable.length && <p className="muted">
                暂无可发布的题目，请先到<a className="link" href={courseHref(id, 'bank')}>课程题库</a>添加。
              </p>}
              {rows.map(item => (
                <label key={item.cardVersion} className="cr-pick">
                  <input type="checkbox" checked={versions.includes(item.cardVersion)} onChange={e => {
                    setVersions(e.target.checked ? [...versions, item.cardVersion] : versions.filter(v => v !== item.cardVersion))
                  }} />
                  <span><small>{kindLabels[item.kind]} · {item.pointName}</small><MathText text={item.stem} /></span>
                </label>
              ))}
            </div>
          </fieldset>}
        </div>
        <Problem message={error} />
        <div className="modal-footer">
          <small>已选 {versions.length} 题</small>
          <button className="btn" type="button" disabled={busy} onClick={confirm ? () => { setConfirm(false); setError('') } : close}>
            {confirm ? '继续编辑' : '取消'}
          </button>
          <button className="btn primary" disabled={busy || bank.loading}>
            {busy ? '正在发布…' : confirm ? '确认发布' : '核对作业'}
          </button>
        </div>
      </form>
    </Modal>
  )
}

export function Extension({ task, close, accept, denied }: Props & { task: Assignment }) {
  const [end, setEnd] = useState(() => beijingInput(task.deadline, 1))
  const { busy, run, error, setError } = useCourseAction(denied)
  function extend(e: FormEvent) {
    e.preventDefault()
    const deadline = fromBeijing(end)
    if (!(Date.parse(deadline) > Date.parse(task.deadline))) return setError('新截止时间必须晚于当前截止时间。')
    void run(() => send<TaskDetail>(taskPath(task.id) + '/extend', { deadline }), accept)
  }
  return (
    <Modal title="作业延期" busy={busy} onClose={close}>
      <form onSubmit={extend}>
        <div className="modal-body form-stack">
          <div><h3>{task.title}</h3><p className="cr-range">当前截止　{formatTime(task.deadline)}</p></div>
          <label className="field"><span>新截止时间（北京时间）</span>
            <input data-initial type="datetime-local" className="input" aria-label="新截止时间" disabled={busy}
              value={end} onChange={e => setEnd(e.target.value)} />
            <small>原有作答会保留，提示模式按新期限生效。</small>
          </label>
          <Problem message={error} />
        </div>
        <div className="modal-footer">
          <button type="button" className="btn" disabled={busy} onClick={close}>取消</button>
          <button className="btn primary" disabled={busy || !task.canExtend}>{busy ? '正在保存…' : '确认延期'}</button>
        </div>
      </form>
    </Modal>
  )
}
