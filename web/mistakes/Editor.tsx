import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ArrowLeft, ArrowRight, Check, PencilLine, Sparkles } from 'lucide-react'
import { ApiError, errorText, request } from '../src/api'
import { activeTopics, type Catalog } from '../src/classroom/common'
import { useLeaveGuard, useResource } from '../src/components/hooks'
import { Loading, Problem } from '../src/components/ui'
import { courseHref, coursePath, type Course } from '../src/courses/model'
import { MathText } from '../src/study/MathText'
import { PhotoInput, SavedPhoto, usePhoto } from './Photo'
import { causes, entry, matchesSource, mistakePath, originNames, shelf,
  type Cause, type Imported, type Mistake, type Source, type Suggestion } from './model'

type Props = {
  course: Course
  source?: Source
  existing?: Mistake
  close?: () => void
  saved?: () => void
}

export function Editor(props: Props) {
  const { course, source = {}, existing, close } = props
  const catalog = useResource<Catalog>(coursePath(course.id) + '/catalog')
  const linked = !!(source.questionId || source.attemptId)
  const original = useResource<Imported>(linked
    ? '/mistakes/source?' + new URLSearchParams({ scopeId: course.id, ...source }) : null)
  if (catalog.error || original.error) return <Problem message={catalog.error || original.error}
    retry={() => { catalog.reload(); original.reload() }} />
  if (!catalog.value || (linked && !original.value)) return <Loading>正在读取课程目录和来源…</Loading>
  if (original.value && !matchesSource(source, original.value, course.id)) {
    return <Problem message="来源与当前课程或题目不一致，请从原记录重新进入。" />
  }
  const topics = activeTopics(catalog.value)
  // A historical record can retain its inactive point. Never offer that point for a new entry.
  if (existing && !existing.canPractice && !topics.some(t => t.id === existing.pointId)) {
    topics.push({ id: existing.pointId, title: existing.pointName + '（已停用，保留原分类）' })
  }
  if (!topics.length) return <div className="mk-empty">
    <h2>当前课程暂无可选知识点</h2>
    <p>请联系任课教师完善课程目录后再录入。</p>
    {existing ? <button type="button" className="link" onClick={close}>返回错题详情</button>
      : <a className="link" href={courseHref(course.id)}>查看课程目录</a>}
  </div>
  return <Form {...props} topics={topics} initial={existing ?? original.value} />
}

function Form({ course, topics, initial, source = {}, existing, close, saved }: Props & {
  topics: ReturnType<typeof activeTopics>; initial?: Imported
}) {
  const [stem, setStem] = useState(initial?.stem ?? '')
  const [answer, setAnswer] = useState(initial?.answer ?? '')
  const [point, setPoint] = useState(topics.find(p => p.id === initial?.pointId)?.id ?? '')
  const [cause, setCause] = useState<Cause>(existing?.cause ?? null)
  const [classifying, classify] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [working, setWorking] = useState<'suggest' | 'save'>()
  const [conflict, setConflict] = useState(false)
  const [clientId] = useState(() => crypto.randomUUID())
  const inFlight = useRef<AbortController | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const photo = usePhoto(course.id, text => setStem(value => value.trim() ? value : text))
  useLeaveGuard(!!(stem || answer || photo.original))
  useEffect(() => () => inFlight.current?.abort(), [])
  useEffect(() => { heading.current?.focus({ preventScroll: true }) }, [classifying])

  function back() {
    inFlight.current?.abort()
    inFlight.current = null
    setWorking(undefined)
    setError('')
    setNotice('')
    classify(false)
  }

  async function check(recommend: boolean) {
    if (inFlight.current || photo.busy) return
    if (!stem.trim() || !answer.trim()) return setError('请填写题干和你的作答，再核对分类。')
    if (photo.original && !photo.imageId) return setError('题图尚未保存。请先识别题图，或移除题图后仅保存文字。')
    setError('')
    classify(true)
    if (!recommend) return
    const controller = new AbortController()
    inFlight.current = controller
    setWorking('suggest')
    const origin = existing?.questionId ? { questionId: existing.questionId } :
      existing?.attemptId ? { attemptId: existing.attemptId } : source
    const pointId = existing && !existing.canPractice && point === existing.pointId ? undefined : point || undefined
    const timer = window.setTimeout(() => controller.abort(), 20_000)
    try {
      const suggestion = await request<Suggestion>('/mistakes/suggest', {
        method: 'POST', signal: controller.signal, headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ scopeId: course.id, stem, answer, ...origin, pointId }),
      })
      if (controller.signal.aborted) return
      const match = topics.find(item => item.id === suggestion.pointId)
      if (match) setPoint(match.id)
      if (suggestion.cause && causes.includes(suggestion.cause)) setCause(suggestion.cause)
      setNotice(suggestion.notice || (match || suggestion.cause
        ? '已填入推荐分类，请核对后再保存。' : '暂无推荐，请手动选择。'))
    } catch {
      if (inFlight.current === controller) setNotice('暂时无法推荐，请手动选择知识点。错因可以稍后再补。')
    } finally {
      window.clearTimeout(timer)
      if (inFlight.current === controller) {
        inFlight.current = null
        setWorking(undefined)
      }
    }
  }

  function skipSuggestion() {
    inFlight.current?.abort()
    inFlight.current = null
    setWorking(undefined)
    setNotice('请手动选择知识点和错因。')
  }

  async function confirm(event: FormEvent) {
    event.preventDefault()
    if (inFlight.current || !classifying) return
    if (!topics.some(t => t.id === point)) return setError('请选择本课程的知识点。')
    const controller = new AbortController()
    inFlight.current = controller
    setWorking('save')
    setError('')
    const fields = { stem, answer, pointId: point, cause }
    try {
      const item = await request<Mistake>(existing ? mistakePath(existing.mistakeId) : '/mistakes', {
        method: existing ? 'PUT' : 'POST', signal: controller.signal,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(existing ? { ...fields, revision: existing.revision } :
          { ...fields, ...source, scopeId: course.id, imageId: photo.imageId, clientId }),
      })
      if (controller.signal.aborted) return
      if (item.scopeId !== course.id || !item.mistakeId || (existing && item.mistakeId !== existing.mistakeId)) {
        return setError('保存结果与当前记录不符，请返回错题本核对。')
      }
      if (existing) saved?.()
      else location.hash = entry(course.id, item.mistakeId)
    } catch (reason) {
      if (controller.signal.aborted) return
      setConflict(reason instanceof ApiError && reason.code === 'REVISION_CONFLICT')
      setError(errorText(reason))
    } finally {
      if (inFlight.current === controller) {
        inFlight.current = null
        setWorking(undefined)
      }
    }
  }

  const name = existing ? originNames[existing.source] : source.attemptId ? '题卡作答' : '导师提问'
  const busy = !!working
  return <form className="mk-form" onSubmit={confirm}>
    <header className="mk-split mk-step">
      <h2 tabIndex={-1} ref={heading}>{classifying ? '核对分类' : '校对题目'}</h2>
      <span>第 {classifying ? 2 : 1} 步，共 2 步</span>
    </header>
    {initial?.restricted && <p className="mk-notice">原作业仍限制解析，录入错题后继续沿用原作业的查看权限。</p>}
    {!classifying ? <div className="mk-edit-grid">
      <div className="form-stack">
        <label className="field"><span>题干</span>
          <textarea className="input" rows={6} maxLength={4000} aria-label="题干" data-testid="mistake-stem"
            placeholder="输入原题，或识别题图后对照校正" value={stem}
            onChange={e => { setStem(e.target.value); setError('') }} />
        </label>
        <label className="field"><span>我的作答</span>
          <textarea className="input" rows={4} maxLength={4000} aria-label="我的作答" data-testid="mistake-answer"
            placeholder="记录当时的答案或解题过程" value={answer}
            onChange={e => { setAnswer(e.target.value); setError('') }} />
        </label>
      </div>
      {!initial ? <PhotoInput photo={photo} /> : <aside className="mk-origin">
        <h3><PencilLine />{name}</h3>
        <p>{course.name} · {course.term}</p>
        {existing?.imageId && <SavedPhoto id={existing.imageId} />}
        <p>{existing ? '更正会留下修订记录，保留原始来源。' : '已带入原记录。可以改写题干、补全作答，原始记录不受影响。'}</p>
      </aside>}
    </div> : <div className="mk-edit-grid">
      <div className="mk-question">
        <h3>题干</h3><MathText text={stem} />
        <h3>我的作答</h3><MathText text={answer} />
      </div>
      <div className="form-stack">
        {working === 'suggest' && <div>
          <Loading>正在推荐知识点与错因…</Loading>
          <button className="link" type="button" onClick={skipSuggestion}>跳过推荐，手动选择</button>
        </div>}
        {notice && <p className="mk-notice" role="status">{notice}</p>}
        <label className="field"><span>知识点</span>
          <select className="input" aria-label="知识点" value={point} disabled={busy}
            onChange={event => { setPoint(event.target.value); setError('') }}>
            <option value="">请选择知识点</option>
            {topics.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
          </select>
        </label>
        <fieldset disabled={busy} className="mk-causes">
          <legend>错因</legend>
          <div className="choices">
            {([null, ...causes] as const).map(option =>
              <label key={option ?? 'none'} className={'choice' + (cause === option ? ' chosen' : '')}>
                <input type="radio" name="mistake-cause" checked={cause === option} onChange={() => setCause(option)} />
                {cause === option && <Check />}{option ?? '暂不归类'}
              </label>)}
          </div>
        </fieldset>
        {!existing && <small>确认后建立第 1 轮练习，答对同类题可进入下一轮。</small>}
      </div>
    </div>}
    <Problem message={error}>
      {conflict && <button type="button" className="link" onClick={saved}>放弃本次修改，读取最新版本</button>}
    </Problem>
    {/* Keep the clicked classification control distinct from the next step's native submit button. */}
    <div className="mk-actions mk-submit" key={classifying ? 'classification' : 'proofreading'}>
      {classifying ? <>
        <button type="button" className="btn" disabled={working === 'save'} onClick={back}><ArrowLeft />返回校对</button>
        <button type="submit" className="btn primary" disabled={busy || conflict}><Check />
          {working === 'save' ? '正在保存…' : existing ? '保存更正' : '确认保存'}
        </button>
      </> : <>
        {existing ? <button type="button" className="link mk-cancel" onClick={close}>取消更正</button>
          : <a className="link mk-cancel" href={shelf(course.id)}>取消</a>}
        <button type="button" className="btn" disabled={!!photo.busy} onClick={() => void check(false)}>手动分类<ArrowRight /></button>
        <button type="button" className="btn primary" disabled={!!photo.busy} onClick={() => void check(true)}>
          <Sparkles />已校对，推荐分类
        </button>
      </>}
    </div>
  </form>
}
