import { useState, type FormEvent } from 'react'
import { ArrowRight, CalendarClock, CheckCircle2, Clock3, RefreshCw } from 'lucide-react'
import { key, send } from '../api'
import { useAction } from '../components/hooks'
import { Loading, Modal, Problem } from '../components/ui'
import { courseHref } from '../courses/model'
import { pathHref } from '../model'
import { useWorkspace } from '../workspace'
import { StudyCard } from './Card'
import { useFlag } from './Flags'
import { formatTime, percentage, type Card, type Review } from './types'

export function ReviewPage({ signedIn = false }: { signedIn?: boolean }) {
  const { reviews, refreshStudy } = useWorkspace()
  const { value, error, loading, reload } = reviews
  const [target, setTarget] = useState<Review>()
  const [card, setCard] = useState<{ card: Card; item: Review }>()
  const [selected, setSelected] = useState('')
  const { error: practiceError, run, busy } = useAction()
  const flag = useFlag(() => { setCard(undefined); reload() })
  function practice(item: Review) {
    setSelected(item.roundId)
    void run(async () => {
      const fresh = await send<Card>('/reviews/' + key(item.roundId) + '/practice')
      if (fresh.scopeId === item.scopeId && fresh.pointId === item.pointId) setCard({ card: fresh, item })
    })
  }
  return (
    <section className="content review-page">
      <div className="page-heading">
        <div><h1>待复习</h1><p>按到期时间排序，以北京时间为准。完成一次可判分练习后更新排期。
          {signedIn && <a className="link" href="#/account/wechat">管理微信提醒</a>}
        </p></div>
        <button className="btn" disabled={loading || busy} onClick={reload}><RefreshCw />刷新清单</button>
      </div>
      <Problem message={error} retry={reload} />
      {loading && <Loading>正在查询到期任务…</Loading>}
      {value?.items.length === 0 && <section className="map-start">
        <span className="symbol"><CheckCircle2 /></span>
        <h2>暂无到期任务</h2><p>需要提前调整计划时，可以从知识地图选择已排期的知识点改期。</p>
        <a className="link" href="#/">返回学习空间<ArrowRight /></a>
      </section>}
      {!!value?.items.length && <>
        <h2>{value.items.length} 个知识点到期</h2>
        <ol className="review-list">
          {value.items.map(item => <li key={item.roundId}>
            <div className="review-item">
              <span className="symbol"><CalendarClock /></span>
              <div className="review-name">
                <h3>{item.pointName}{item.overdue && <span className="tag orange">已逾期</span>}</h3>
                {item.scopeKind === 'PATH' ? <a href={pathHref(item.scopeId)} className="link">{item.scopeName}</a> : <a href={courseHref(item.scopeId)} className="link">{item.scopeName}</a>}
              </div>
              <div className="review-date"><Clock3 />{formatTime(item.dueAt)}
                <small>掌握度 {percentage(item.mastery)}</small>
              </div>
              <div className="tools">
                <button className="btn compact" disabled={busy} onClick={() => setTarget(item)}>改期</button>
                <button className="btn primary compact" disabled={busy} onClick={() => practice(item)}>
                  {busy && selected === item.roundId ? '正在出题…' : '开始复习'}<ArrowRight />
                </button>
              </div>
            </div>
            {selected === item.roundId && <Problem message={practiceError} />}
          </li>)}
        </ol>
      </>}
      {target && <Reschedule item={target} onClose={() => setTarget(undefined)} />}
      {card && <Modal title={'到期复习 · ' + card.item.pointName} onClose={() => setCard(undefined)} size="medium">
        <div className="modal-body">
          {card.card.source === 'REVIEW' && card.card.assignmentId &&
            <p className="course-source">本次计入个人复习，已交作业保持不变。</p>}
          <StudyCard card={card.card} courseId={card.item.scopeKind === 'COURSE' ? card.item.scopeId : undefined}
            onAnswered={() => refreshStudy(card.item.scopeId)}
            onReport={flag.onReport} />
        </div>
        <div className="modal-footer">
          <button className="btn primary" onClick={() => setCard(undefined)}>返回清单</button>
        </div>
      </Modal>}
      {flag.dialog}
    </section>
  )
}

type Schedule = Pick<Review, 'scopeId' | 'pointName' | 'dueAt' | 'roundId'>
export function Reschedule({ item, onClose }: { item: Schedule; onClose: () => void }) {
  const { refreshStudy, notify } = useWorkspace()
  const { busy, error, setError, run } = useAction()
  const [when, setWhen] = useState('')
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!when) return setError('请选择未来的复习时间。')
    void run(async () => {
      const result = await send<Review>('/reviews/' + key(item.roundId) + '/reschedule', { dueAt: when + ':00+08:00' })
      refreshStudy(item.scopeId)
      onClose()
      notify('已改至 ' + formatTime(result.dueAt))
    })
  }
  return (
    <Modal title="调整复习时间" onClose={onClose} busy={busy}>
      <form onSubmit={submit}>
        <div className="modal-body form-stack">
          <div><h3>{item.pointName}</h3><p className="muted">原计划　{formatTime(item.dueAt)}</p></div>
          <label className="field">
            <span>新的复习时间（北京）</span>
            <input className="input" type="datetime-local" aria-label="新的复习时间" data-initial
              disabled={busy} value={when} onChange={e => setWhen(e.target.value)} />
            <small>请选择未来时间。已到期的复习记录仍会保留。</small>
          </label>
          <Problem message={error} />
        </div>
        <div className="modal-footer">
          <button type="button" className="btn" disabled={busy} onClick={onClose}>取消</button>
          <button type="submit" className="btn primary" disabled={busy}>确认改期</button>
        </div>
      </form>
    </Modal>
  )
}
