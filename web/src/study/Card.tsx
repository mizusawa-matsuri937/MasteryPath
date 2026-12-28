import { useId, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { CheckCircle2, CircleAlert, CircleMinus, Flag, RefreshCw, RotateCcw } from 'lucide-react'
import { ApiError, key, request, send } from '../api'
import { useAction } from '../components/hooks'
import { MistakeLink } from '../features'
import { Problem } from '../components/ui'
import { MathText } from './MathText'
import { formatTime, percentage, type Attempt, type Card, type CardProps, type Feedback } from './types'
import './card.css'

export const kindLabels = { SINGLE: '单选题', SHORT: '简答题', OPEN: '开放题' }
export const sourceLabels = {
  TUTOR: '学习导师', COACH: '学习教练', ASSIGNMENT: '课程作业',
  REVIEW: '到期复习', SIMILAR: '同类题', SELF: '自建自测卡',
}
export const resultLabels = { correct: '回答正确', incorrect: '回答错误', ungraded: '未判分' }
const resultIcons = { correct: CheckCircle2, incorrect: CircleAlert, ungraded: CircleMinus }

function FeedbackPanel({ value }: { value: Feedback }) {
  const { result, answer, correctAnswer, explanation, direction, mastery, dueAt, savedAt } = value
  const Icon = resultIcons[result]
  const open = result === 'ungraded'
  return (
    <div className="mp-feedback" data-result={result}>
      <div className="mp-feedback-title" role="status">
        <Icon aria-hidden />
        <strong>{resultLabels[result]}</strong>
        {open && <span>本次未更新掌握度和复习时间。</span>}
        {savedAt && <small>{formatTime(savedAt)} 已保存</small>}
      </div>
      <dl>
        <dt>我的答案</dt><dd><MathText text={answer} /></dd>
        {correctAnswer && <><dt>{open ? '参考答案' : '正确答案'}</dt><dd><MathText text={correctAnswer} /></dd></>}
        {direction && <><dt>解题方向</dt><dd><MathText text={direction} /></dd></>}
        {explanation && <><dt>解析</dt><dd><MathText text={explanation} /></dd></>}
      </dl>
      {!open && <div className="mp-feedback-snapshot">
        <small>本轮保存时</small>
        <span>掌握度 <strong>{percentage(mastery)}</strong>{value.mastered && ' · 已掌握'}</span>
        {dueAt && <span>下次复习 <strong>{formatTime(dueAt)}</strong></span>}
      </div>}
    </div>
  )
}

type Props = CardProps & { onIssued?: (card: Card) => void; onDenied?: () => void }

// A new binding discards local edits, pending recoveries and any earlier retry.
export function StudyCard(props: Props) {
  return <AttemptChain key={JSON.stringify([props.card.scopeId, props.card.pointId, props.card.attemptId])} {...props} />
}

function AttemptChain(props: Props) {
  const [retry, setRetry] = useState<Card>()
  const card = retry ?? props.card
  const status = props.card.status && props.card.status !== 'ACTIVE' ? props.card.status : card.status
  return <CardRound key={card.attemptId} {...props} card={{ ...card, status }}
    feedback={props.feedback?.attemptId === card.attemptId ? props.feedback : null}
    onIssued={props.onIssued ?? setRetry} />
}

function CardRound({ card, courseId, drafts, feedback, readOnly, allowRetry, footer, onAnswered, onReport, onIssued, onDenied }: Props) {
  const { kind, source, attemptId } = card
  const origin = card.origin
  const ai = origin ? origin === 'AI' : source === 'TUTOR' || source === 'COACH'
  const [answer, setAnswer] = useState(() => feedback ? '' : drafts?.get(attemptId) || '')
  function updateAnswer(value: string) {
    setAnswer(value)
    setError('')
    if (value) drafts?.set(attemptId, value)
    else drafts?.delete(attemptId)
  }
  useLayoutEffect(() => {
    if (feedback) drafts?.delete(attemptId)
  }, [attemptId, feedback, drafts])
  const [submitted, setSubmitted] = useState<Feedback>()
  const [recovery, setRecovery] = useState<'unknown' | 'conflict'>()
  const [denied, setDenied] = useState(false)
  const [blocked, setBlocked] = useState(false)
  const [notice, setNotice] = useState('')
  const [operation, setOperation] = useState<'submit' | 'read' | 'retry'>()
  const { run, error, setError, busy } = useAction()
  const name = useId()
  const live = useRef(false)
  useLayoutEffect(() => {
    live.current = true
    return () => { live.current = false }
  }, [])
  const result = feedback ?? submitted
  const inactive = blocked || card.status === 'REPORTED' || card.status === 'RETIRED'
  const locked = readOnly || inactive
  const canRetry = allowRetry && !locked && (result || recovery === 'conflict')
  const shownAnswer = result?.answer ?? answer

  function saved(value: Feedback) {
    if (!live.current) return
    if (value.attemptId !== attemptId) throw new ApiError(502, 'RESULT_MISMATCH', '反馈与当前题卡不符，请重新取回。')
    drafts?.delete(attemptId)
    setSubmitted(value)
    setRecovery(undefined)
    // A parent refresh can fail independently. The saved answer must still remain final.
    try { onAnswered(value) }
    catch { setNotice('作答已保存。进度同步失败，请刷新查看。') }
  }

  function action(type: 'submit' | 'read' | 'retry', task: () => Promise<void>) {
    if (busy || locked) return
    setOperation(type)
    setNotice('')
    void run(async () => {
      try {
        await task()
      } catch (e) {
        if (!live.current) return
        if (e instanceof ApiError && [401, 403].includes(e.status)) {
          drafts?.clear()
          setDenied(true)
          onDenied?.()
        } else if (e instanceof ApiError && e.code === 'CARD_UNAVAILABLE') {
          setBlocked(true)
        } else if (type === 'submit') {
          if (e instanceof ApiError && e.code === 'ATTEMPT_CONFLICT') {
            setRecovery('conflict')
            return setError('这轮作答已有其他答案。请取回原结果，修改答案需要另开一轮。')
          }
          if (!(e instanceof ApiError) || e.status >= 500 || e.code === 'INVALID_RESPONSE') {
            setRecovery('unknown')
            return setError('未收到保存确认。已保留本轮答案，可先取回结果，或用相同答案重新提交。')
          }
        }
        throw e
      }
    })
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (result || recovery === 'conflict') return
    if (!answer.trim()) return setError(kind === 'SINGLE' ? '请选择一个选项。' : '请填写答案。')
    action('submit', async () => {
      saved(await send<Feedback>('/attempts/submit', { attemptId, answer }))
    })
  }

  function recover() {
    action('read', async () => {
      const retrieved = await request<Attempt>('/attempts/' + key(attemptId))
      if (!live.current) return
      if (retrieved.card.attemptId !== attemptId) throw new ApiError(502, 'RESULT_MISMATCH', '未取回当前题卡。')
      setBlocked(!!retrieved.card.status && retrieved.card.status !== 'ACTIVE')
      if (retrieved.feedback) saved(retrieved.feedback)
      else {
        setRecovery(undefined)
        setNotice('尚未查到本轮结果。已保留答案，请核对后提交。')
      }
    })
  }

  function retry() {
    action('retry', async () => {
      const next = await send<Card>('/attempts/' + key(attemptId) + '/retry')
      if (!next.attemptId || next.attemptId === attemptId ||
        next.scopeId !== card.scopeId || next.pointId !== card.pointId) {
        throw new ApiError(502, 'INVALID_RETRY', '未取得新的作答，请刷新练习记录。')
      }
      if (live.current) onIssued?.(next)
    })
  }

  if (denied) return <Problem message="题卡当前不可访问，请刷新后确认账号和学习权限。" />
  return (
    <section className="mp-study-card" aria-label={kindLabels[kind]} aria-busy={busy}>
      <header>
        <span className="tag green">{kindLabels[kind]}</span>
        <span>{sourceLabels[source]}</span>
        {ai && <span>AI 生成，仅供参考</span>}
        {origin === 'TEACHER' && <span>教师题库</span>}
        {origin === 'SELF' && source !== 'SELF' && <span>自建题</span>}
        {!locked && ai && <button type="button" className="link mp-card-report"
          disabled={busy} onClick={() => onReport(attemptId)}><Flag />题目报错</button>}
      </header>
      <div className="mp-card-stem"><MathText text={card.stem} /></div>
      {inactive && <p className="mp-card-status" role="status">
        {card.status === 'RETIRED' ? '该题已停用。' : '题目已报错，暂停练习。'}
      </p>}
      <form onSubmit={submit}>
        <fieldset disabled={busy || locked || !!result || !!recovery}>
          {kind === 'SINGLE' ? (
            <div className="mp-card-options" role="radiogroup" aria-label="我的答案">
              {card.options.map(o => (
                <label key={o.label} data-chosen={o.label === shownAnswer || !!result && o.text === shownAnswer}>
                  <input type="radio" name={name} value={o.label}
                    checked={o.label === shownAnswer || !!result && o.text === shownAnswer}
                    onChange={() => updateAnswer(o.label)} />
                  <b>{o.label}</b><MathText text={o.text} />
                </label>
              ))}
            </div>
          ) : !result && !locked && (
            <label className="field">
              <span>我的答案</span>
              <textarea className="input" maxLength={4000} value={answer} rows={kind === 'OPEN' ? 4 : 2}
                onChange={e => updateAnswer(e.target.value)}
                placeholder={kind === 'OPEN' ? '写下思考过程，本题不自动判分' : '输入简答内容'} />
            </label>
          )}
        </fieldset>
        {result && <FeedbackPanel value={result} />}
        {result && courseId === card.scopeId && !inactive && !card.mistakeId && source !== 'SIMILAR' &&
          <div className="mp-card-entry"><MistakeLink courseId={courseId} source={{ attemptId }} /></div>}
        <Problem message={error} />
        {notice && !inactive && <p className="mp-card-status" role="status">{notice}</p>}
        {!locked && (!result || canRetry) && <div className="mp-card-actions">
          {recovery && <button type="button" className="btn" disabled={busy} onClick={recover}>
            <RefreshCw />{busy && operation === 'read' ? '取回中…' : '取回结果'}
          </button>}
          {!result && recovery !== 'conflict' && <button type="submit" className="btn primary" disabled={busy}>
            {busy && operation === 'submit' ? '正在提交…' : recovery ? '重新提交' : '提交答案'}
          </button>}
          {canRetry && <button type="button" className="btn" disabled={busy} onClick={retry}>
            <RotateCcw />{busy && operation === 'retry' ? '正在准备…' : '再练一次'}
          </button>}
        </div>}
      </form>
      {footer}
    </section>
  )
}
