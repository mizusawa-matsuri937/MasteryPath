import { BookOpenCheck, ChevronRight, Plus, RefreshCw, Sparkles } from 'lucide-react'
import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { ApiError, errorText, key, request, send } from '../api'
import { taskHref } from '../courses/model'
import { useAction, useLeaveGuard } from '../components/hooks'
import { IconButton, Loading, Modal, Problem } from '../components/ui'
import { StudyCard, kindLabels, resultLabels, sourceLabels } from './Card'
import { MathText } from './MathText'
import { formatTime, type Attempt, type Card, type CardKind, type PracticeProps } from './types'

// Only an unanswered original belongs to the coach's observation loop.
// A retry has its own attempt ID even when its source remains COACH.
function waitingForCoach({ card, feedback }: Attempt) {
  return card.source === 'COACH' && !card.parentAttemptId && !feedback
    && card.status !== 'RETIRED' && card.status !== 'REPORTED'
}

export function Practice(props: PracticeProps) {
  const identity = JSON.stringify([props.scopeId, props.pointId, props.canCreateSelf, props.readOnly])
  return <PointPractice key={identity} {...props} />
}

function PointPractice({ scopeId, courseId, pointId, pointName, canCreateSelf, readOnly, onAnswered, onReport }: PracticeProps) {
  const [kind, setKind] = useState<CardKind>('SINGLE')
  const [selfForm, setSelfForm] = useState(false)
  const [selected, setCurrent] = useState<Attempt>()
  const [expanded, setExpanded] = useState(false)
  const { run, busy, error, setError } = useAction()
  const live = useRef(false)
  const focus = useRef<HTMLDivElement>(null)
  const [items, setItems] = useState<Attempt[]>()
  const [historyError, setHistoryError] = useState('')
  const [generation, setGeneration] = useState(0)
  const historyRequest = useRef<AbortController | null>(null)
  const coach = !!selected && waitingForCoach(selected)
  const assignment = selected?.card.assignmentId
  function reload() {
    historyRequest.current?.abort()
    setHistoryError('')
    setItems(undefined)
    setGeneration(value => value + 1)
  }
  function clearRestricted() {
    historyRequest.current?.abort()
    setCurrent(undefined)
    setItems(undefined)
    setHistoryError('题卡当前不可访问，请确认账号和学习权限。')
  }
  // Replace even an already-open feedback panel with the latest authorized snapshot.
  useEffect(() => {
    const controller = new AbortController()
    historyRequest.current = controller
    const query = new URLSearchParams({ scopeId, pointId })
    request<{ items: Attempt[] }>('/attempts?' + query, { signal: controller.signal }).then(data => {
      if (controller.signal.aborted) return
      const records = data.items.filter(item => item.card.scopeId === scopeId && item.card.pointId === pointId)
      setItems(records)
      setCurrent(previous => previous && records.find(item => item.card.attemptId === previous.card.attemptId))
    }, e => {
      if (controller.signal.aborted) return
      if (e instanceof ApiError && [401, 403].includes(e.status)) clearRestricted()
      else setHistoryError(errorText(e))
    })
    return () => controller.abort()
  }, [scopeId, pointId, generation])

  useLayoutEffect(() => {
    live.current = true
    return () => { live.current = false }
  }, [])

  function open(item: Attempt) {
    if (!live.current) return
    setError('')
    setCurrent(item)
  }

  // Focus synchronously with the new attempt. A delayed frame can otherwise
  // interrupt someone who has already begun typing in the answer field.
  useLayoutEffect(() => {
    const pane = focus.current
    if (!pane || pane.contains(document.activeElement)) return
    pane.focus({ preventScroll: true })
    pane.scrollIntoView?.({ block: 'nearest' })
  }, [selected?.card.attemptId])

  function issued(card: Card) {
    if (!live.current) return
    if (card.scopeId !== scopeId || card.pointId !== pointId || !card.attemptId) {
      setError('题卡与当前知识点不符，请刷新后重试。')
      return
    }
    open({ card, feedback: null })
    setSelfForm(false)
    reload()
  }

  return (
    <section className="mp-practice">
      {!readOnly && <>
      <header>
        <h2>题卡练习</h2>
        {canCreateSelf && <button type="button" className="link" disabled={busy}
          onClick={() => { setError(''); setSelfForm(true) }}><Plus />自建自测卡</button>}
      </header>
      <div className="mp-practice-generate">
        <span>{pointName}</span>
        {selected && <small>下一题</small>}
        <select className="input" aria-label="题型" value={kind} disabled={busy}
          onChange={e => { setKind(e.target.value as CardKind); setError('') }}>
          {Object.entries(kindLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        <button className="btn primary" type="button" disabled={busy}
          onClick={() => run(async () => issued(await send<Card>('/practice', { scopeId, pointId, kind })))}>
          <Sparkles />{busy ? '正在出题…' : '生成题卡'}
        </button>
      </div>
      </>}
      <Problem message={error} />
      {selected && (
        <div ref={focus} tabIndex={-1} className="mp-practice-current">
          <StudyCard courseId={courseId} card={selected.card} feedback={selected.feedback} allowRetry={!readOnly && !coach && !assignment}
            readOnly={readOnly || coach || !!assignment} onIssued={issued} onDenied={clearRestricted}
            onAnswered={feedback => {
              setCurrent({ card: selected.card, feedback })
              reload()
              onAnswered(feedback)
            }}
            onReport={onReport}
            footer={assignment ? <p className="mp-card-status">
              这轮练习来自课程作业。<a href={taskHref(scopeId, assignment)} className="link">查看原作业</a>
            </p> : !readOnly && coach && (
              <p className="mp-card-status">请回到学习教练，查看这次练习并继续作答。</p>
            )}
          />
          {!assignment && !readOnly && selected.card.status === 'RETIRED' &&
            <div className="mp-practice-revised">
              <span>旧版记录已保留，可以使用复核通过的版本重新练习。</span>
              <button type="button" className="btn compact" disabled={busy}
                onClick={() => run(async () => {
                  const revised = await send<Card>('/attempts/' + key(selected.card.attemptId) + '/retry')
                  if (revised.cardVersion === selected.card.cardVersion || revised.status !== 'ACTIVE'
                    || revised.attemptId === selected.card.attemptId) {
                    throw new ApiError(409, 'INVALID_RETRY', '未取得修订版，请刷新记录后再试。')
                  }
                  issued(revised)
                })}><RefreshCw />练习修订版</button>
            </div>}
        </div>
      )}
      <div className="mp-history-heading">
        <h3>练习记录</h3>
        <IconButton label="刷新记录" disabled={!historyError && !items} onClick={reload}><RefreshCw /></IconButton>
      </div>
      {!historyError && !items && <Loading>正在读取记录…</Loading>}
      <Problem message={historyError} retry={reload} />
      {items && (items.length ? (
        <>
          <ol className="mp-attempts">
            {(expanded ? items : items.slice(0, 8)).map(item => {
              const { card, feedback } = item
              const paused = card.status === 'REPORTED' || card.status === 'RETIRED'
              const status = paused ? (card.status === 'REPORTED' ? '已报错' : '已停用')
                : feedback ? resultLabels[feedback.result] : readOnly ? '未作答' : waitingForCoach(item) ? '回到教练' : '待作答'
              return (
                <li key={card.attemptId}>
                  <button type="button" disabled={busy} aria-pressed={item.card.attemptId === selected?.card.attemptId}
                    onClick={() => open(item)}>
                    <span className="mp-attempt-summary">
                      <MathText text={card.stem} />
                      <small>{sourceLabels[card.source]} · {kindLabels[card.kind]}　{formatTime(feedback?.savedAt ?? card.createdAt)}</small>
                    </span>
                    <span className={'tag ' + (paused ? '' : feedback?.result === 'correct' ? 'green'
                      : feedback?.result === 'incorrect' ? 'orange' : '')}>{status}</span>
                    <ChevronRight aria-hidden />
                  </button>
                </li>
              )
            })}
          </ol>
          {items.length > 8 && <button type="button" className="link mp-history-more" onClick={() => setExpanded(!expanded)}>
            {expanded ? '收起记录' : '全部 ' + items.length + ' 条记录'}
          </button>}
        </>
      ) : (
        <div className="mp-history-empty">
          <BookOpenCheck aria-hidden />
          <p>还没有练习记录。{readOnly ? '' : canCreateSelf ? '可以选择题型让导师出题，或自建一张简答卡。' : '选择题型，让导师出一道练习题。'}</p>
        </div>
      ))}
      {!readOnly && canCreateSelf && selfForm && <SelfForm scopeId={scopeId} pointId={pointId}
        onClose={() => setSelfForm(false)} onIssued={issued} />}
    </section>
  )
}

function SelfForm({ scopeId, pointId, onClose, onIssued }: {
  scopeId: string; pointId: string; onClose: () => void; onIssued: (card: Card) => void
}) {
  const [stem, setStem] = useState('')
  const [correct, setCorrect] = useState('')
  const [explanation, setExplanation] = useState('')
  const { run, busy, error, setError } = useAction()
  useLeaveGuard(busy || !!(stem || correct || explanation))
  function create(e: FormEvent) {
    e.preventDefault()
    if (!stem.trim() || !correct.trim()) return setError('请填写题干和标准答案。')
    void run(async () => {
      const card = await send<Card>('/paths/' + key(scopeId) + '/cards', {
        pointId, kind: 'SHORT', stem: stem.trim(), correctAnswer: correct.trim(),
        explanation: explanation.trim() || undefined,
      })
      onIssued(card)
    })
  }
  return (
    <Modal title="自建自测卡" busy={busy} onClose={onClose}>
      <form onSubmit={create}>
        <div className="modal-body">
          <fieldset className="form-stack" disabled={busy}>
            <label className="field"><span>题干</span>
              <textarea className="input" data-initial maxLength={4000} value={stem}
                onChange={e => setStem(e.target.value)} placeholder="例如，先到先服务的英文缩写是什么？" />
            </label>
            <label className="field"><span>标准答案</span>
              <textarea className="input" aria-label="标准答案" maxLength={4000} value={correct} onChange={e => setCorrect(e.target.value)} />
              <small>简答题会去掉首尾空白、合并连续空白，再与标准答案逐字比对。</small>
            </label>
            <label className="field"><span>解析 <small>选填</small></span>
              <textarea className="input" aria-label="解析" maxLength={4000} value={explanation} onChange={e => setExplanation(e.target.value)} />
            </label>
          </fieldset>
          <Problem message={error} />
        </div>
        <div className="modal-footer">
          <button type="button" className="btn" disabled={busy} onClick={onClose}>取消</button>
          <button type="submit" className="btn primary" disabled={busy}>{busy ? '正在创建…' : '创建并练习'}</button>
        </div>
      </form>
    </Modal>
  )
}
