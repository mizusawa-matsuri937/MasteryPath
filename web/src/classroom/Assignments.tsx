import { useLayoutEffect, useRef, useState } from 'react'
import { ArrowLeft, BookOpen, CalendarClock, ChevronRight, CircleCheck, ClipboardList, MessageCircle, Plus } from 'lucide-react'
import { key, send } from '../api'
import { Loading, Problem } from '../components/ui'
import { kindLabels, StudyCard } from '../study/Card'
import { MathText } from '../study/MathText'
import { formatTime, type Attempt, type Card } from '../study/types'
import { courseHref, coursePath, Refresh, studyLink, useCourseAction, type ClassroomCourse } from './common'
import { Extension, Publish } from './Publish'
import { taskPath, taskStatus, useAssignments, type Assignment, type TaskDetail, type TaskItem, type TaskList } from './tasks'
import './assignments.css'

function Status({ task }: { task: Assignment }) {
  return <span className={'tag ' + (task.status === 'OPEN' ? 'green' : task.status === 'UPCOMING' ? 'orange' : '')}>
    {taskStatus[task.status]}
  </span>
}

function Range({ task }: { task: Assignment }) {
  return <p className="cr-range">{formatTime(task.startsAt)} 至 {formatTime(task.deadline)}（北京）</p>
}

export function Assignments({ course }: { course: ClassroomCourse }) {
  const { value, pending, error, refresh, denied } = useAssignments<TaskList>(coursePath(course.id) + '/assignments', course.id)
  const [publishing, setPublishing] = useState(false)
  const [extensionId, setExtensionId] = useState('')
  const teacher = course.role === 'TEACHER'
  const href = (id: string) => courseHref(course.id, 'assignments/' + key(id))
  const open = (task: TaskDetail) => {
    setPublishing(false)
    setExtensionId('')
    if (task.scopeId === course.id) location.hash = href(task.id)
    refresh()
  }
  const extending = value?.items.find(task => task.id === extensionId)
  return (
    <>
      <header className="cr-heading">
        <div>
          <h2>课程作业</h2>
          <p>{teacher ? '选择本班题卡发布作业，截止前可延长作答时间。' : '按最新截止时间查看作业，提交后可随时回来核对。'}</p>
        </div>
        <div className="cr-actions">
          <Refresh onClick={refresh} label="刷新作业列表" />
          {teacher && <button className="btn primary" disabled={pending || !value || !!error} onClick={() => setPublishing(true)}>
            <Plus />发布作业
          </button>}
        </div>
      </header>
      <Problem message={error} retry={refresh} />
      {pending && !value && <Loading />}
      {value && !value.items.length && <div className="cr-empty"><ClipboardList />本班暂未发布作业。</div>}
      {value?.items.map(task => (
        <div className="cr-assignment" key={task.id}>
          <a href={href(task.id)}>
            <div>
              <div className="cr-line"><h3>{task.title}</h3><Status task={task} /></div>
              <Range task={task} />
            </div>
            <div className="cr-task-count">
              {teacher ? task.cardCount + ' 题' : '已答 ' + task.answeredCount + ' / ' + task.cardCount}
              <small>{task.hintMode ? '提示模式' : '提交后查看解析'}</small>
            </div>
            <ChevronRight />
          </a>
          {teacher && task.canExtend && <button className="btn compact" disabled={!!error}
            onClick={() => setExtensionId(task.id)}>延期</button>}
        </div>
      ))}
      {teacher && publishing && value && <Publish id={course.id} now={value.serverNow} denied={denied}
        close={() => setPublishing(false)} accept={open} />}
      {teacher && extending && <Extension task={extending} close={() => setExtensionId('')} denied={denied} accept={open} />}
    </>
  )
}

type DetailProps = { course: ClassroomCourse; detailId: string; onProgress: () => void }
export function AssignmentDetail({ course, detailId, onProgress }: DetailProps) {
  const { value: task, error, pending, refresh, denied } = useAssignments<TaskDetail>(taskPath(detailId), course.id)
  // Keep drafts only while this learner is allowed to submit on this assignment.
  const drafts = useRef(new Map<string, string>())
  useLayoutEffect(() => {
    const answers = drafts.current
    if (!task?.canSubmit || task.status !== 'OPEN') answers.clear()
    return () => answers.clear()
  }, [course.id, course.role, detailId, task?.canSubmit, task?.status])
  const [extending, setExtending] = useState(false)
  const [selected, setSelected] = useState('')
  const [notice, setNotice] = useState('')
  const teacher = course.role === 'TEACHER'
  const item = task?.cards.find(item => item.cardVersion === selected) ?? task?.cards[0]
  const closed = task?.status === 'CLOSED'
  return (
    <>
      <a className="link cr-back" href={courseHref(course.id, 'assignments')}><ArrowLeft />全部作业</a>
      <Problem message={error} retry={refresh} />
      {pending && !task && <Loading />}
      {task && <>
        <header className="cr-heading">
          <div>
            <div className="cr-line"><h2>{task.title}</h2><Status task={task} /></div>
            <Range task={task} />
          </div>
          <div className="cr-actions">
            <Refresh label="刷新作业详情" onClick={() => { setNotice(''); refresh() }} />
            {teacher && task.canExtend && <button className="btn" disabled={!!error} onClick={() => setExtending(true)}>
              <CalendarClock />延期
            </button>}
          </div>
        </header>
        {notice && <p role="status" className="cr-notice">{notice}</p>}
        <div className="cr-task-policy">
          <span className="tag">{task.hintMode ? '提示模式开启' : '提示模式关闭'}</span>
          <span>{closed ? '已截止，仅可回看题目、历史作答与获准解析。'
            : task.hintMode ? '截止前学生提交后只看正误和解题方向。'
            : '学生提交每题后可按权限查看解析。'}</span>
          {task.extensions.length > 0 && <details>
            <summary>已延期 {task.extensions.length} 次</summary>
            {task.extensions.map(entry => <p key={entry.deadline}>
              {formatTime(entry.changedAt)}　截止时间从 {formatTime(entry.previousDeadline)} 改至 {formatTime(entry.deadline)}
            </p>)}
          </details>}
        </div>
        {!teacher && task.status === 'UPCOMING' ? <div className="cr-empty"><CalendarClock />作业尚未开始，请在开始后进入。</div>
          : item && <div className="cr-task-layout">
            <nav className="cr-task-nav" aria-label="作业题目">
              <h3>{teacher ? '共 ' + task.cardCount + ' 题' : '已答 ' + task.answeredCount + ' / ' + task.cardCount}</h3>
              <div className="cr-task-buttons">
                {task.cards.map((entry, n) => (
                  <button key={entry.cardVersion} type="button" aria-pressed={entry === item}
                    onClick={() => setSelected(entry.cardVersion)}>
                    <span>{n + 1}</span><span>{entry.pointName}</span>
                    {entry.feedback && <CircleCheck aria-label="已作答" />}
                  </button>
                ))}
              </div>
            </nav>
            <div className="cr-task-current">
              <h3>第 {task.cards.indexOf(item) + 1} 题 · {item.pointName}</h3>
              {teacher ? <Prompt item={item} /> :
                <StudentQuestion key={item.cardVersion} item={item} task={task} drafts={drafts.current} paused={!!error}
                  denied={denied} refresh={refresh} onProgress={onProgress} />}
            </div>
          </div>}
        {teacher && extending && <Extension task={task} close={() => setExtending(false)} denied={denied}
          accept={value => { setExtending(false); setNotice('已延期至 ' + formatTime(value.deadline)); refresh() }} />}
      </>}
    </>
  )
}

function Prompt({ item }: { item: TaskItem }) {
  return (
    <section className="cr-prompt">
      <span className="tag green">{kindLabels[item.kind]}</span>
      <p><MathText text={item.stem} /></p>
      {item.options.map(o => <p key={o.label}>{o.label}　<MathText text={o.text} /></p>)}
      {item.direction && <p><b>解题方向　</b><MathText text={item.direction} /></p>}
      {item.canExplain && item.correctAnswer && <p><b>{item.kind === 'OPEN' ? '参考答案' : '正确答案'}　</b><MathText text={item.correctAnswer} /></p>}
      {item.canExplain && item.explanation && <p><b>解析　</b><MathText text={item.explanation} /></p>}
    </section>
  )
}

function StudentQuestion({ task, item, refresh, denied, onProgress, paused, drafts }: {
  task: TaskDetail; item: TaskItem; drafts: Map<string, string>; paused: boolean
  refresh: () => void; denied: () => void; onProgress: () => void
}) {
  const { busy, run, error, setError } = useCourseAction(denied)
  // On every fresh assignment response prefer the server's current binding and visibility rules.
  const [opened, setOpened] = useState<{ item: TaskItem; attempt: Attempt }>()
  const { card, feedback } = opened?.item === item ? opened.attempt : item
  const canSubmit = !paused && task.canSubmit && task.status === 'OPEN'
  const belongs = (c: Card) => c.source === 'ASSIGNMENT' && c.scopeId === task.scopeId && c.pointId === item.pointId
    && c.assignmentId === task.id && c.cardVersion === item.cardVersion
  function accept(attempt: Attempt) {
    if (!belongs(attempt.card)) return setError('题卡来源不匹配，请刷新作业。')
    setOpened({ item, attempt })
    refresh()
  }
  if (card && !belongs(card)) return <Problem message="无法核验题卡归属，请重新读取作业。" retry={refresh} />
  const canExplain = item.canExplain && (task.status === 'CLOSED' || (!task.hintMode && !!feedback))
  if (!card || (!feedback && !canSubmit && task.status === 'CLOSED')) return (
    <>
      <Prompt item={{ ...item, canExplain }} />
      {canSubmit ? <button className="btn primary" disabled={busy} onClick={() => run(
        () => send<Attempt>(taskPath(task.id) + '/attempts', { cardVersion: item.cardVersion }), accept)}>
        {busy ? '读取中…' : '开始作答'}
      </button> : task.status === 'CLOSED' && <p className="muted">本题未作答。</p>}
      <Problem message={error} retry={refresh} />
    </>
  )
  const query = new URLSearchParams({ assignmentId: task.id, attemptId: card.attemptId })
  const allowed = feedback && !canExplain
    ? { ...feedback, explanation: undefined, correctAnswer: undefined } : feedback
  return (
    <>
      <StudyCard courseId={task.scopeId} card={card} drafts={drafts} feedback={allowed} readOnly={!canSubmit} allowRetry={canSubmit}
        onIssued={next => accept({ card: next, feedback: null })} onDenied={denied}
        onAnswered={() => { refresh(); onProgress() }} onReport={refresh} />
      <Problem message={error} retry={refresh} />
      <div className="cr-actions cr-task-links">
        <a className="link" href={studyLink(task.scopeId, item.pointId) + '?' + query}><MessageCircle />向导师提问</a>
        <a className="link" href={studyLink(task.scopeId, item.pointId, 'coach') + '?' + query}><BookOpen />学习教练</a>
      </div>
    </>
  )
}
