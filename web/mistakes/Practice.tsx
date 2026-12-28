import { useLayoutEffect, useRef, useState } from 'react'
import { BookOpenCheck, ChevronRight, Flag } from 'lucide-react'
import { send } from '../src/api'
import { useCourseAction } from '../src/classroom/common'
import { useLeaveGuard } from '../src/components/hooks'
import { Problem } from '../src/components/ui'
import { courseHref } from '../src/courses/model'
import { resultLabels, StudyCard } from '../src/study/Card'
import { useFlag } from '../src/study/Flags'
import { MathText } from '../src/study/MathText'
import { formatTime, type Attempt, type Card, type Feedback } from '../src/study/types'
import { useWorkspace } from '../src/workspace'
import { mistakePath, type Detail } from './model'

type Props = {
  item: Detail
  refresh: () => void
  update: (change: (attempts: Attempt[]) => Attempt[]) => void
}

function belongs(item: Detail, card: Card) {
  return !!card.attemptId && card.mistakeId === item.mistakeId && card.scopeId === item.scopeId
    && (card.source === 'SIMILAR' || card.source === 'REVIEW')
}

function visible(feedback: Feedback | null, restricted: boolean) {
  if (!restricted || !feedback) return feedback
  const { correctAnswer: _answer, explanation: _explanation, ...allowed } = feedback
  return allowed
}

export function Practice({ item, refresh, update }: Props) {
  const { refreshStudy } = useWorkspace()
  const [count, setCount] = useState(1)
  const [selected, select] = useState<string>()
  const [batch, setBatch] = useState<string[]>([])
  const [notice, setNotice] = useState('')
  const [drafts] = useState(() => new Map<string, string>())
  const panel = useRef<HTMLDivElement>(null)
  const action = useCourseAction(refresh)
  const flag = useFlag(() => { refresh(); select(undefined) })
  const attempts = item.attempts.filter(record => belongs(item, record.card))
  const active = selected ? attempts.find(a => a.card.attemptId === selected)
    : attempts.find(a => !a.feedback && a.card.status === 'ACTIVE' && a.card.pointId === item.pointId)
  const inBatch = batch.flatMap(id => attempts.filter(a => a.card.attemptId === id))
  const disabled = !item.canPractice || active?.card.pointId !== item.pointId
  useLeaveGuard(!!active && !active.feedback && !disabled)
  useLayoutEffect(() => {
    if (selected && panel.current) {
      panel.current.focus({ preventScroll: true })
      panel.current.scrollIntoView?.({ block: 'nearest' })
    }
  }, [selected])

  function practice() {
    setNotice('')
    void action.run(() => send<{ items: Card[]; notice?: string }>(mistakePath(item.mistakeId) + '/similar', { count }),
      result => {
        const cards = result.items
        if (cards.length > count || cards.some(card => !belongs(item, card) || card.pointId !== item.pointId)) {
          action.setError('未能核实练习与这道错题的关联，请刷新后重试。')
          refresh()
          return
        }
        setNotice(result.notice || (!cards.length ? '暂时没有可用的同类题，请先回看课程资料。' : ''))
        if (!cards.length) return
        const ids = cards.map(card => card.attemptId)
        setBatch(ids)
        update(records => [
          ...cards.map(card => ({ card, feedback: null })),
          ...records.filter(row => !ids.includes(row.card.attemptId)),
        ])
        select(ids[0])
      })
  }

  function answered(feedback: Feedback) {
    update(records => records.map(row => row.card.attemptId === feedback.attemptId
      ? { ...row, feedback: visible(feedback, item.restricted) } : row))
    // Counts and round changes always come from the durable mistake snapshot, even on resubmission.
    refresh()
    refreshStudy(item.scopeId)
  }

  return <section className="mk-practice" aria-label="同类题练习">
    <div className="mk-split">
      <div><h2>同类题练习</h2>
        <p>优先使用教师题库。答对进入下一轮，答错回到第 1 轮，开放题不改变轮次。</p>
      </div>
      {item.canPractice && <div className="mk-actions">
        <select className="input" aria-label="练习题数" disabled={action.busy} value={count}
          onChange={e => setCount(Number(e.target.value))}>
          {[1, 2, 3].map(number => <option key={number} value={number}>{number} 题</option>)}
        </select>
        <button className="btn primary" disabled={action.busy} onClick={practice}>
          <BookOpenCheck />{action.busy ? '正在准备…' : '练同类题'}
        </button>
      </div>}
    </div>
    {!item.canPractice && <p className="mk-notice">当前只能回看已有记录，暂不能开始新的同类题练习。</p>}
    <Problem message={action.error} retry={refresh} />
    {notice && <p className="mk-notice" role="status">
      {notice} <a className="link" href={courseHref(item.scopeId, 'libraries')}>回看课程资料</a>
    </p>}
    {inBatch.length > 1 && <div className="mk-actions mk-batch" aria-label="本组题目">
      {inBatch.map(({ card, feedback }, i) => <button className="btn compact" key={card.attemptId}
        aria-pressed={active?.card.attemptId === card.attemptId} onClick={() => select(card.attemptId)}>
        第 {i + 1} 题{feedback && ' · ' + resultLabels[feedback.result]}
      </button>)}
    </div>}
    {active && <div tabIndex={-1} ref={panel} className="mk-active">
      <StudyCard key={active.card.attemptId + String(item.restricted)}
        card={active.card} feedback={visible(active.feedback, item.restricted)} readOnly={disabled}
        onAnswered={answered} drafts={drafts} onReport={flag.onReport} onDenied={refresh}
        footer={active.card.origin === 'TEACHER' && active.card.status === 'ACTIVE' ?
          <button className="link mk-report" onClick={() => flag.onReport(active.card.attemptId)}>
            <Flag />反馈教师题
          </button> : undefined} />
    </div>}
    {attempts.length > 0 && <div className="mk-attempts">
      <div className="mk-split"><h3>最近练习</h3><a className="link" href="#/flags">报错记录与复核</a></div>
      <ol>{attempts.map(({ card, feedback }) =>
        <li key={card.attemptId}>
          <button type="button" aria-pressed={active?.card.attemptId === card.attemptId}
            onClick={() => select(card.attemptId)}>
            <span className="mk-row-body">
              <MathText text={card.stem} />
              <small>{card.origin === 'TEACHER' ? '教师题库' : 'AI 生成，仅供参考'} · {formatTime(feedback?.savedAt ?? card.createdAt)}</small>
            </span>
            <span className="tag">{feedback ? resultLabels[feedback.result] :
              card.status === 'REPORTED' || card.status === 'RETIRED' ? '已停用' : '未作答'}</span>
            <ChevronRight aria-hidden />
          </button>
        </li>)}</ol>
    </div>}
    {flag.dialog}
  </section>
}
