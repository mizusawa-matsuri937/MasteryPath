import { useEffect, useRef, useState } from 'react'
import { ArrowRight, BookOpenCheck, CircleStop, History, RefreshCw, Route } from 'lucide-react'
import { ApiError, errorText, key, request, send } from '../api'
import { Loading, Problem } from '../components/ui'
import type { List, Point } from '../model'
import { StudyCard } from './Card'
import { MathText } from './MathText'
import { formatTime, percentage, type Card, type CardCallbacks, type Feedback } from './types'

const actions = { EXPLAIN: '讲解', QUIZ: '练习', SEARCH: '检索资料', REVIEW: '回顾错题', HINT: '提示', END: '总结' }
const reasons: Record<string, string> = {
  USER_STOPPED: '你已停止本次练习，学习记录已保留。',
  THREE_WRONG: '连续三次答错，练习已停止。建议回顾资料后再试。',
  MASTERED: '已达到本次掌握目标，可以继续学习下一个知识点。',
  STEP_LIMIT: '本次引导步数已用完。知识点是否掌握以判分结果为准。',
  MODEL_END: '教练已结束本次引导，掌握度以判分结果为准。',
  ACCESS_DENIED: '当前无权继续这次练习。',
  POINT_INACTIVE: '知识点已停用，本次练习已结束。',
  MODEL_UNAVAILABLE: '教练服务暂不可用。可以先从题卡练习中自测。',
  INVALID_ACTION: '教练返回的步骤无效，本次练习已停止。',
  INVALID_CARD: '题卡未通过校验，本次练习已停止。',
  CARD_UNAVAILABLE: '题卡已停用，本次练习已停止。',
  CARD_REPORTED: '题目已报错，暂停练习。',
}
type Step = {
  number: number; action: keyof typeof actions; text: string; createdAt: string
  card?: Card; feedback?: Feedback | null
}
type Run = {
  runId: string; scopeId: string; pointId: string; assignmentId?: string; attemptId?: string
  status: 'RUNNING' | 'WAITING_ANSWER' | 'COMPLETED' | 'STOPPED' | 'FAILED'
  stepCount: number; maxSteps: number; consecutiveWrong: number; target: number
  reason?: string; steps: Step[]; pendingCard?: Card; createdAt?: string
}
type CoachProps = CardCallbacks & {
  scopeId: string; point: Point; source?: { assignmentId: string; attemptId?: string }
}
const historyPath = (scopeId: string, pointId: string) => '/coach/runs?' + new URLSearchParams({ scopeId, pointId })
const runPath = (run: Run) => '/coach/runs/' + key(run.runId)
const active = (run: Run) => run.status === 'RUNNING' || run.status === 'WAITING_ANSWER'

export function Coach({ scopeId, courseId, point, onReport, onAnswered, source }: CoachProps) {
  const [runs, setRuns] = useState<Run[]>([])
  const [pending, setPending] = useState('正在读取练习记录…')
  const [error, setError] = useState('')
  const [denied, setDenied] = useState(false)
  const [syncedAnswer, setSyncedAnswer] = useState<Feedback>()
  const serial = useRef(0)
  const latest = useRef<HTMLElement>(null)
  const current = runs[0]
  const isActive = !!current && active(current)
  const waiting = current?.status === 'WAITING_ANSWER'
  const starting = !isActive && !point.mastered && !denied

  function put(run: Run) {
    if (run.scopeId !== scopeId || run.pointId !== point.id) {
      throw new ApiError(403, 'ACCESS_DENIED', '练习范围已变化，请重新进入。')
    }
    setRuns(items => [run, ...items.filter(item => item.runId !== run.runId)])
  }

  async function perform(message: string, action: (alive: () => boolean) => Promise<void>) {
    const token = ++serial.current
    const alive = () => serial.current === token
    setPending(message)
    setError('')
    try {
      await action(alive)
    } catch (reason) {
      if (!alive()) return
      if (reason instanceof ApiError && [401,403].includes(reason.status)) {
        setRuns([])
        setDenied(true)
      }
      setError(errorText(reason))
    } finally {
      if (alive()) setPending('')
    }
  }

  function read() {
    return perform('正在读取练习记录…', async alive => {
      const list = await request<List<Run>>(historyPath(scopeId, point.id))
      if (!alive()) return
      const safe = list.items.filter(run => run.scopeId === scopeId && run.pointId === point.id
        && (!source || run.assignmentId === source.assignmentId && (!source.attemptId || run.attemptId === source.attemptId)))
      const open = safe.find(active)
      if (open && point.active) {
        // A saved answer may still need observation after a dropped response.
        const restored = await request<Run>(runPath(open))
        if (!alive()) return
        setRuns(safe.filter(run => run.runId !== open.runId))
        put(restored)
      } else setRuns(safe)
      setDenied(false)
    })
  }
  useEffect(() => {
    void read()
    return () => { serial.current++ }
    // Parent remounts on scope / point changes.
  }, [scopeId, point.id])

  useEffect(() => {
    if (current?.stepCount) latest.current?.scrollIntoView?.({ block: 'nearest' })
  }, [current?.runId, current?.stepCount, current?.status])

  function advance(run?: Run) {
    if (pending || !point.active) return
    void perform('教练正在准备下一步…', async alive => {
      let item = run
      if (!item) {
        item = await send<Run>('/coach/runs', { scopeId, pointId: point.id, ...source })
        if (!alive()) return
        put(item)
        if (item.stepCount !== 0 || item.status !== 'RUNNING') return
      }
      const next = await send<Run>(runPath(item) + '/step', { expectedStep: item.stepCount })
      if (alive()) put(next)
    })
  }

  function synchronize(value: Feedback) {
    setSyncedAnswer(value)
    onAnswered(value)
    void perform('正在同步已保存的作答…', async alive => {
      const run = await request<Run>(runPath(current))
      if (alive()) put(run)
    })
  }
  function stop() {
    void perform('正在停止…', async alive => {
      const ended = await send<Run>(runPath(current) + '/stop')
      if (alive()) put(ended)
    })
  }
  const callbacks = { courseId, onReport, onAnswered: synchronize }
  return (
    <section className="coach">
      <div className="coach-top">
        <div>
          <h2>{current ? '教练练习' : '和教练一起练习'}</h2>
          {current && <p className="muted">
            第 {current.stepCount} / {current.maxSteps} 步 · 目标 {percentage(current.target)}
            {current.consecutiveWrong > 0 && ' · 连错 ' + current.consecutiveWrong + ' 次'}
          </p>}
        </div>
        <div className="tools">
          {point.active && isActive && <button className="link" disabled={pending === '正在停止…'} onClick={stop}>
            <CircleStop />停止练习
          </button>}
          <button className="link" disabled={!!pending} onClick={read}><RefreshCw />同步记录</button>
        </div>
      </div>
      {current && <div className="coach-progress" aria-hidden>
        {Array.from({ length: current.maxSteps }, (_, i) =>
          <span key={i} className={i < current.stepCount ? 'complete' : ''} />)}
      </div>}
      {!current && !pending && !error && <div className="coach-empty">
        <span className="symbol"><Route /></span>
        <h3>{point.name}</h3>
        <p>{point.active ? '教练会结合当前掌握度讲解、查资料或出题。回答后再决定下一步，返回这里可以接着练。' : '还没有教练练习记录。'}</p>
      </div>}
      {current && <div className="coach-steps">
        {current.steps.slice(0,-1).map(step => (
          <details key={step.number}>
            <summary>第 {step.number} 步 · {actions[step.action]} <small>{formatTime(step.createdAt)}</small></summary>
            <StepBody step={step} callbacks={callbacks} />
          </details>
        ))}
        <article ref={latest} className="coach-latest">
          {current.steps.at(-1) && <div className="step-heading">
            第 {current.stepCount} 步 · {actions[current.steps.at(-1)!.action]}
            {point.active && waiting && <span className="tag orange">等待作答</span>}
          </div>}
          <StepBody step={current.steps.at(-1)} callbacks={callbacks}
            pending={point.active && waiting ? current.pendingCard : undefined} submitted={syncedAnswer} />
        </article>
        {!isActive && <div className="coach-ending" role="status" data-status={current.status}>
          <BookOpenCheck />
          <div><strong>{current.status === 'COMPLETED' ? '本次练习已完成' : current.status === 'FAILED' ? '本次练习未完成' : '本次练习已停止'}</strong>
            <p>{reasons[current.reason || ''] || '请查看上方记录或重新开始。'}</p></div>
        </div>}
      </div>}
      {!!pending && <Loading>{pending}</Loading>}
      <Problem message={error} />
      {point.active && !pending && <div className="coach-actions">
        {starting && <button className="btn primary" onClick={() => advance()}>{current ? '重新开始' : '开始练习'}<ArrowRight /></button>}
        {!isActive && point.mastered && !denied && <p className="muted">已掌握这个知识点，可以在题卡练习中继续巩固。</p>}
        {current?.status === 'RUNNING' && <button className="btn primary" onClick={() => advance(current)}>下一步<ArrowRight /></button>}
        {waiting && <small>等待作答时不会消耗额外步数。</small>}
      </div>}
      {runs.length > 1 && <details className="coach-archive">
        <summary><History />以往练习 · {runs.length - 1} 次</summary>
        {runs.slice(1).map(run => <details key={run.runId}>
          <summary>{formatTime(run.createdAt ?? run.steps[0]?.createdAt)} · {run.stepCount} 步 · {reasons[run.reason || ''] || '已结束'}</summary>
          {run.steps.map(step => <div key={step.number}>
            <h4>第 {step.number} 步 · {actions[step.action]}</h4>
            <StepBody step={step} callbacks={callbacks} />
          </div>)}
        </details>)}
      </details>}
    </section>
  )
}

function StepBody({ step, pending, submitted, callbacks }: {
  step?: Step; pending?: Card; submitted?: Feedback; callbacks: CardCallbacks
}) {
  const card = pending || step?.card
  const feedback = step?.feedback ?? (card && submitted?.attemptId === card.attemptId ? submitted : null)
  return (
    <>
      {step?.text && <p className="step-text"><MathText text={step.text} /></p>}
      {card && <StudyCard card={card} feedback={feedback} readOnly={!pending} {...callbacks} />}
    </>
  )
}
