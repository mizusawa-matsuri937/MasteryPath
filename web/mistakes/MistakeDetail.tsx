import { useCallback, useEffect, useRef, useState } from 'react'
import { History, LockKeyhole, Pencil, Trash2 } from 'lucide-react'
import { ApiError, errorText, request, send } from '../src/api'
import { Refresh, useCourseAction } from '../src/classroom/common'
import { Confirm, Loading, Problem } from '../src/components/ui'
import { taskHref, type Course } from '../src/courses/model'
import { MathText } from '../src/study/MathText'
import { formatTime, type Attempt } from '../src/study/types'
import { Editor } from './Editor'
import { SavedPhoto } from './Photo'
import { Practice } from './Practice'
import { mistakePath, originNames, shelf, type Detail, type Mistake } from './model'

function Record({ item }: { item: Detail }) {
  return <div className="mk-record">
    <div className="mk-summary">
      <div className="mk-meta">
        <span className="tag green">{item.pointName}</span>
        <span className="tag">{item.cause ?? '暂未归类'}</span>
        <span>{originNames[item.source]}</span>
        {item.assignmentId && <a className="link" href={taskHref(item.scopeId, item.assignmentId)}>查看原作业</a>}
      </div>
      <div className="mk-progress" aria-label="错题练习进度">
        <strong>第 {item.round} 轮</strong><span>会了 {item.understoodCount} 次</span>
      </div>
    </div>
    {item.restricted && <p className="mk-notice"><LockKeyhole aria-hidden />
      原作业的解析仍受限。交卷后可查看结果和解题方向。</p>}
    <div className={item.imageId ? 'mk-edit-grid' : ''}>
      <div className="mk-question">
        <h3>题干</h3><MathText text={item.stem} />
        <h3>我的作答</h3><MathText text={item.answer} />
      </div>
      {item.imageId && <SavedPhoto key={item.imageId} id={item.imageId} />}
    </div>
    <details className="mk-revisions">
      <summary><History aria-hidden />修订记录 <small>当前第 {item.revision} 版</small></summary>
      <ol>{item.history.map(change => <li key={change.revision}>
        <div className="mk-meta">
          <strong>第 {change.revision} 版</strong><span>{change.pointName}</span>
          <span>{change.cause ?? '暂未归类'}</span><small>{formatTime(change.changedAt)}</small>
        </div>
        <p>题干　<MathText text={change.stem} /></p>
        <p>作答　<MathText text={change.answer} /></p>
      </li>)}</ol>
      <small>首次确认于 {formatTime(item.confirmedAt)}</small>
    </details>
  </div>
}

export function MistakeDetail({ course, id }: { course: Course; id: string }) {
  const [item, setItem] = useState<Detail>()
  const [editing, setEditing] = useState<Mistake>()
  const [deleting, setDeleting] = useState(false)
  const [error, setError] = useState('')
  const pending = useRef<AbortController | null>(null)
  const path = mistakePath(id)
  const refresh = useCallback(() => {
    pending.current?.abort()
    const controller = new AbortController()
    pending.current = controller
    request<Detail>(path, { signal: controller.signal }).then(result => {
      if (controller.signal.aborted) return
      if (course.id !== result.scopeId || result.mistakeId !== id) {
        throw new ApiError(403, 'MISMATCH', '记录与当前课程不符，请从错题本重新进入。')
      }
      setError('')
      setItem(result)
    }).catch(reason => {
      if (controller.signal.aborted) return
      if (reason instanceof ApiError && [401, 403, 404, 410].includes(reason.status)) {
        setEditing(undefined)
        setItem(undefined)
      }
      setError(errorText(reason))
    })
  }, [path, id, course.id])
  useEffect(() => {
    const sync = () => { if (!document.hidden) refresh() }
    refresh()
    window.addEventListener('focus', sync)
    document.addEventListener('visibilitychange', sync)
    const timer = window.setInterval(sync, 12_000)
    return () => {
      pending.current?.abort()
      window.removeEventListener('focus', sync)
      document.removeEventListener('visibilitychange', sync)
      window.clearInterval(timer)
    }
  }, [refresh])

  function replaceAttempts(update: (attempts: Attempt[]) => Attempt[]) {
    pending.current?.abort()
    setItem(old => old && { ...old, attempts: update(old.attempts) })
  }

  const remove = useCourseAction(refresh)
  if (!item) return error ? <Problem message={error} retry={refresh} /> : <Loading>正在读取错题…</Loading>
  if (editing) return <>
    <div className="page-heading"><div><h1>更正错题</h1><p>{course.name} · 第 {editing.revision} 版</p></div></div>
    <Editor course={course} existing={editing} close={() => setEditing(undefined)}
      saved={() => { setEditing(undefined); setItem(undefined); refresh() }} />
  </>
  return <>
    <div className="page-heading">
      <div><h1>错题详情</h1><p>{course.name} · {course.term}</p></div>
      <div className="mk-actions">
        <Refresh label="刷新错题" onClick={refresh} />
        <button className="btn" onClick={() => setEditing(item)}><Pencil />更正错题</button>
        <button className="link red" onClick={() => { remove.setError(''); setDeleting(true) }}><Trash2 />删除</button>
      </div>
    </div>
    <Problem message={error} retry={refresh} />
    <Record item={item} />
    <Practice key={item.mistakeId + ':' + item.revision} item={item} refresh={refresh} update={replaceAttempts} />
    {deleting && <Confirm title="删除这道错题？" submit="确认删除" busy={remove.busy} error={remove.error}
      onClose={() => setDeleting(false)}
      onConfirm={() => void remove.run(() => send(path, undefined, 'DELETE'), () => { location.hash = shelf(course.id) })}>
      删除后撤销这道错题的练习。既有作答、统计记录和知识点复习排期会保留。
    </Confirm>}
  </>
}
