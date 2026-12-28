import { ArrowLeft, BookOpenCheck, CheckCircle2, ChevronDown, MessageSquareText, Route } from 'lucide-react'
import { pathHref, studyHref, studyTabs, type Path, type Point, type StudyTab } from '../model'
import { useState } from 'react'
import { courseHref, taskHref } from '../courses/model'
import { studyLink } from '../classroom/common'
import { Reschedule } from './Reviews'
import { useWorkspace } from '../workspace'
import { Coach } from './Coach'
import { useFlag } from './Flags'
import { Practice } from './Practice'
import { Tutor } from './Tutor'
import { formatTime, percentage } from './types'

const icons = { tutor: MessageSquareText, coach: Route, practice: BookOpenCheck }

export function StudyPage({ path, pointId, tab, course = false, source, onProgress }: {
  path: Path; pointId: string; tab: StudyTab; course?: boolean
  source?: { assignmentId: string; attemptId: string }; onProgress?: () => void
}) {
  const [reschedule, setReschedule] = useState(false)
  const home = course ? courseHref(path.id) : pathHref(path.id)
  const subjectHref = (id: string, mode: StudyTab) => {
    if (!course) return studyHref(path.id, id, mode)
    const query = id === pointId && source ? '?' + new URLSearchParams(source) : ''
    return studyLink(path.id, id, mode) + query
  }
  const point = path.modules.flatMap(m => m.points).find(p => p.id === pointId)
  const { refreshStudy } = useWorkspace()
  const flag = useFlag()
  const callbacks = { courseId: course && point?.active ? path.id : undefined, onReport: flag.onReport, onAnswered: () => { refreshStudy(path.id); onProgress?.() } }
  if (!point) return (
    <section className="content">
      <h2>找不到这个知识点。</h2>
      <a href={home} className="link"><ArrowLeft />{course ? '回到课程目录' : '回到知识地图'}</a>
    </section>
  )
  return (
    <div className="study">
      <aside className="study-navigation">
        <a href={home} className="link"><ArrowLeft />{course ? '课程目录' : '知识地图'}</a>
        <h2>{path.topic}</h2>
        <nav aria-label={course ? '本班知识点' : '本路径知识点'}>
          {path.modules.filter(m => m.points.length).map(m => (
            <details key={m.id} open>
              <summary>{m.title}<ChevronDown /></summary>
              {m.points.map(p => (
                <a key={p.id} href={subjectHref(p.id, tab)} aria-current={pointId === p.id ? 'page' : undefined}>
                  <span>{p.name}</span>{!p.active ? <small>停用</small> : p.mastered ? <CheckCircle2 aria-label="已掌握" /> : <small>{p.mastery == null ? '' : percentage(p.mastery)}</small>}
                </a>
              ))}
            </details>
          ))}
        </nav>
      </aside>
      <section className={tab === 'tutor' ? 'study-pane study-chat' : 'study-pane'}>
        {source && <div className="course-source"><a className="link" href={taskHref(path.id, source.assignmentId)}><ArrowLeft />返回作业</a>
          <span>本次辅导沿用原作业的提示与期限规则。</span></div>}
        <header className="study-head">
          <h1>{point.name}</h1>
          {point.active ? <div className="study-progress-wrap"><StudyProgress point={point} />
            {course && point.dueAt && point.roundId && <button className="link" onClick={() => setReschedule(true)}>改期</button>}</div> : <span className="tag orange">已停用 · 仅查看历史</span>}
        </header>
        <select aria-label="切换知识点" className="input study-mobile" value={point.id}
          onChange={event => { location.hash = subjectHref(event.target.value, tab) }}>
          {path.modules.map(m => <optgroup label={m.title} key={m.id}>
            {m.points.map(p => <option key={p.id} value={p.id}>{p.name}{!p.active && ' · 已停用'}</option>)}
          </optgroup>)}
        </select>
        <nav className="study-tabs" aria-label="切换学习方式">
          {(Object.keys(studyTabs) as StudyTab[]).filter(item => !source || item !== 'practice').map(item => {
            const Icon = icons[item]
            return <a href={subjectHref(point.id, item)} key={item} aria-current={tab === item ? 'page' : undefined}>
              <Icon />{point.active ? studyTabs[item] : { tutor: '问答历史', coach: '教练历史', practice: '作答历史' }[item]}
            </a>
          })}
        </nav>
        <div key={point.active + ':' + flag.revision} className={'study-content study-' + tab}>
          {tab === 'tutor' && <Tutor {...callbacks} source={source} scopeId={path.id} point={point} onAnswerReport={flag.onAnswerReport} />}
          {tab === 'coach' && <Coach {...callbacks} source={source} scopeId={path.id} point={point} />}
          {tab === 'practice' && <Practice {...callbacks} scopeId={path.id} pointId={point.id} pointName={point.name} canCreateSelf={point.active && !course} readOnly={!point.active} />}
        </div>
      </section>
      {reschedule && point.roundId && point.dueAt && <Reschedule
        item={{ roundId: point.roundId, pointName: point.name, scopeId: path.id, dueAt: point.dueAt }}
        onClose={() => { setReschedule(false); onProgress?.() }} />}
      {flag.dialog}
    </div>
  )
}

export function StudyProgress({ point }: { point: Point }) {
  return (
    <div className="study-progress">
      <span>{point.type}</span>
      <span>掌握度 {percentage(point.mastery)}</span>
      {point.mastered && <span className="tag green">已掌握</span>}
      {point.dueAt && <span>复习 {formatTime(point.dueAt)}</span>}
    </div>
  )
}
