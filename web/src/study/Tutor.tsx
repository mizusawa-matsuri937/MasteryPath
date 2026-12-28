import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { ArrowUp, BookOpen, Flag, MessageSquareText, RefreshCw, Square } from 'lucide-react'
import { ApiError, apiUrl, errorText, key } from '../api'
import { useResource } from '../components/hooks'
import { MistakeLink } from '../features'
import { Loading, Modal, Problem } from '../components/ui'
import { position } from '../library/Sources'
import type { List, Point } from '../model'
import { StudyCard } from './Card'
import { MathText } from './MathText'
import { answerParts } from './answerParts'
import { askTutor, pendingTurn, redacted, type Ask, type Citation, type Turn } from './tutorStream'
import { formatTime, type CardCallbacks } from './types'

type TutorProps = CardCallbacks & {
  scopeId: string
  point: Point
  onAnswerReport: (answerId: string) => void
  source?: { assignmentId: string; attemptId?: string }
}

export function Tutor({ scopeId, courseId, point, onAnswerReport, onAnswered, onReport, source }: TutorProps) {
  const params = new URLSearchParams({ scopeId, pointId: point.id, ...source })
  const history = useResource<List<Turn>>('/tutor/history?' + params)
  const [extra, setExtra] = useState<Turn[]>([])
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [citation, setCitation] = useState<{ entry: Turn; value: Citation }>()
  const [hidden, setHidden] = useState<string[]>([])
  const messageList = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const running = useRef<AbortController | null>(null)
  const follow = useRef(true)
  const turns = [...(history.value?.items || []).filter(item => !source ||
    item.assignmentId === source.assignmentId && (!source.attemptId || item.attemptId === source.attemptId)), ...extra]
  const last = turns.at(-1)

  useEffect(() => () => {
    const controller = running.current
    running.current = null
    controller?.abort()
  }, [])
  useLayoutEffect(() => {
    const pane = messageList.current
    if (pane && follow.current) pane.scrollTop = pane.scrollHeight
  }, [last, history.value])
  function choose(text: string) {
    setDraft(text)
    input.current?.focus()
  }
  async function ask(question: string, retryOf?: string) {
    if (!point.active || running.current || !question.trim()) return
    const controller = new AbortController()
    const same = () => running.current === controller
    running.current = controller
    follow.current = true
    const ask: Ask = { scopeId, pointId: point.id, question: question.trim(), retryOf: retryOf || undefined, ...source }
    let current = pendingTurn(ask)
    setBusy(true)
    setError('')
    setDraft('')
    setExtra(turns => [...turns, current])
    function publish(turn: Turn) {
      if (!same()) return
      current = turn
      setExtra(turns => [...turns.slice(0, -1), turn])
    }
    try {
      await askTutor(ask, controller.signal, publish)
    } catch (error) {
      if (!same()) return
      const refused = error instanceof ApiError && (redacted(error.code) || [401,403].includes(error.status))
      const notice = controller.signal.aborted ? '已停止生成，原问题已保留。' : errorText(error)
      if (refused) {
        setCitation(undefined)
        setHidden(turns.map(t => t.questionId))
        setExtra([])
        setError(notice)
        history.reload()
      } else if (!current.questionId) {
        setExtra(turns => turns.slice(0, -1))
        setError(notice)
        setDraft(ask.question)
      } else {
        publish({ ...current, status: 'INCOMPLETE', notice, text: '', card: undefined, citations: [] })
      }
    } finally {
      if (same()) {
        running.current = null
        setBusy(false)
      }
    }
  }
  function submit(e: FormEvent) {
    e.preventDefault()
    void ask(draft)
  }

  return (
    <section className="tutor" aria-label="导师对话">
      <div className="tutor-scroll" ref={messageList} onScroll={e => {
        const pane = e.currentTarget
        follow.current = pane.scrollHeight - pane.scrollTop - pane.clientHeight < 64
      }}>
        {history.loading && <Loading>正在读取对话…</Loading>}
        <Problem message={history.error} retry={history.reload} />
        {!history.loading && !history.error && !turns.length && !point.active && <p className="muted">还没有问答记录。</p>}
        {point.active && !history.loading && !history.error && !turns.length &&
          <div className="tutor-empty">
            <span className="symbol"><MessageSquareText /></span>
            <h2>关于“{point.name}”，想从哪里开始？</h2>
            <p>提问时会先检索已关联的资料。点回答中的出处，可以回看对应版本的原文。</p>
            <div className="tutor-ideas">
              <button className="btn" onClick={() => choose('请举一个具体例子，解释' + point.name + '。')}>举例说明</button>
              <button className="btn" onClick={() => choose('学习' + point.name + '时，最常见的误区是什么？')}>常见误区</button>
              <button className="btn" onClick={() => choose('结合我的资料，' + point.name + '有哪些关键要点？')}>梳理资料</button>
            </div>
          </div>}
        {turns.map((turn, i) => {
          const streaming = turn.status === 'STREAMING'
          const incomplete = turn.status === 'INCOMPLETE'
          const unavailable = hidden.includes(turn.questionId)
          return (
            <article className="exchange" key={i} data-status={turn.status}
              data-method={turn.method} data-retrieval={turn.retrieval}>
              <div className="tutor-question"><MathText text={turn.question} /></div>
              <div className="tutor-answer">
                <div className="sender"><img src="/mark.svg" alt="" />AI 导师
                  {turn.createdAt && <small>{formatTime(turn.createdAt)}</small>}
                  {turn.method === 'KEYWORD' && <span className="tag orange">关键词检索</span>}
                </div>
                {unavailable ? <p className="muted">来源不可用，相关内容已隐藏。</p>
                  : <>
                    {turn.status === 'DEGRADED' && <TurnNotice turn={turn} />}
                    {turn.text && <p className="answer-body"><AnswerText turn={turn}
                      open={value => setCitation({ entry: turn, value })} /></p>}
                    {streaming && <div className="writing" role="status">{turn.text ? '正在回答…' : '正在查找资料…'}</div>}
                    {!streaming && turn.status !== 'DEGRADED' && <TurnNotice turn={turn} />}
                    {!incomplete && !streaming && !!turn.citations?.length &&
                      <div className="answer-sources">
                        {turn.citations.map(c => (
                          <button key={c.citationId} onClick={() => setCitation({ entry: turn, value: c })}>
                            <BookOpen /><span>[{c.number}] {c.name} · 版本 {c.versionNumber} · {position(c)}</span>
                          </button>
                        ))}
                      </div>}
                    {turn.card && !incomplete && !streaming &&
                      <StudyCard courseId={courseId} key={turn.card.attemptId} card={turn.card} readOnly={!point.active} feedback={turn.feedback} onAnswered={onAnswered} onReport={onReport} />}
                    {point.active && <div className="answer-tools">
                      {courseId === scopeId && !streaming && turn.scopeId === scopeId && turn.pointId === point.id &&
                        <MistakeLink courseId={courseId} source={{ questionId: turn.questionId }} />}
                      {incomplete && <button className="link" disabled={busy}
                        onClick={() => void ask(turn.question, turn.questionId)}><RefreshCw />重发问题</button>}
                      {!incomplete && !streaming && turn.answerId && <button className="link"
                        onClick={() => onAnswerReport(turn.answerId!)}><Flag />回答报错</button>}
                    </div>}
                  </>}
              </div>
            </article>
          )
        })}
      </div>
      <Problem message={error} />
      {point.active && <form className="composer" onSubmit={submit}>
        <textarea ref={input} aria-label="向导师提问" placeholder={'针对“' + point.name + '”提问…'}
          rows={2} maxLength={2000} value={draft} disabled={busy}
          onChange={e => setDraft(e.target.value)} onKeyDown={e => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              void ask(draft)
            }
          }} />
        <div className="compose-row">
          <small>Enter 发送 · Shift + Enter 换行</small>
          {busy
            ? <button key="stop" type="button" className="btn compact" onClick={() => running.current?.abort()}><Square />停止生成</button>
            : <button key="send" type="submit" className="btn primary compact" disabled={!draft.trim()}><ArrowUp />发送</button>}
        </div>
      </form>}
      {citation && <CitationDialog value={citation.value} onClose={() => setCitation(undefined)}
        onUnavailable={() => setHidden(ids => ids.includes(citation.entry.questionId)
          ? ids : [...ids, citation.entry.questionId])} />}
    </section>
  )
}

function TurnNotice({ turn }: { turn: Turn }) {
  if (turn.status === 'INCOMPLETE') return <p className="answer-notice warn">未完成 · {turn.notice || '连接中断。'}</p>
  const text = turn.notice || (turn.retrieval === 'EMPTY'
    ? '资料库中未找到相关内容。未引用资料。'
    : turn.retrieval === 'UNAVAILABLE' ? '检索暂不可用。未引用资料。'
      : !turn.citations?.length ? '未引用资料。' : '')
  return text ? <p className="answer-notice">{text}</p> : null
}

function AnswerText({ turn, open }: { turn: Turn; open: (value: Citation) => void }) {
  return <>{answerParts(turn.text).map((part, index) => {
    if (part.kind === 'text') return <MathText key={index} text={part.value} />
    if (part.kind === 'literal' || turn.status === 'STREAMING') return part.value
    const ref = turn.citations?.find(item => item.number === part.number)
    return ref ? <button key={index} className="citation" aria-label={'查阅出处 ' + ref.number}
      onClick={() => open(ref)}>{ref.number}</button> : null
  })}</>
}

type OriginalCitation = Citation & { text: string; historical: boolean }
function CitationDialog({ value, onClose, onUnavailable }: {
  value: Citation; onClose: () => void; onUnavailable: () => void
}) {
  const result = useResource<OriginalCitation>('/tutor/citations/' + key(value.citationId))
  const row = result.value
  const mismatch = !!row && (row.citationId !== value.citationId || row.versionId !== value.versionId
    || row.documentId !== value.documentId || row.chunkId !== value.chunkId || position(row) !== position(value))
  const unavailable = mismatch || !!result.error
  useEffect(() => { if (unavailable) onUnavailable() }, [unavailable, onUnavailable])
  return (
    <Modal title="回答依据" onClose={onClose} size="medium">
      <div className="modal-body">
        {unavailable ? <Problem message="来源不可用。请确认权限或重新提问。" />
          : !row ? <Loading>正在核对版本和访问权限…</Loading> : <>
            <h3 className="source-title">{row.libraryName} · {row.name}</h3>
            <p className="version-info">版本 {row.versionNumber} · {position(row)}
              {row.historical && ' · 历史版本'}</p>
            <div className="excerpt">{row.text}</div>
            <a href={apiUrl('/versions/' + key(row.versionId) + '/original') + (row.page ? '#page=' + row.page : '')}
              className="link" target="_blank" rel="noreferrer"><BookOpen />查看原件</a>
          </>}
      </div>
    </Modal>
  )
}
