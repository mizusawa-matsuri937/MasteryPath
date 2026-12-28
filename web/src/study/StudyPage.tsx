import { ArrowLeft, BookOpenCheck, CheckCircle2, ChevronDown, MessageSquareText, Route } from 'lucide-react'
import { pathHref, studyHref, studyTabs, type Path, type Point, type StudyTab } from '../model'
import { useWorkspace } from '../workspace'
import { Coach } from './Coach'
import { useFlag } from './Flags'
import { Practice } from './Practice'
import { Tutor } from './Tutor'
import { formatTime, percentage } from './types'

const icons = { tutor: MessageSquareText, coach: Route, practice: BookOpenCheck }

export function StudyPage({ path, pointId, tab }: { path: Path; pointId: string; tab: StudyTab }) {
  const point = path.modules.flatMap(m => m.points).find(p => p.id === pointId)
  const { refreshStudy } = useWorkspace()
  const flag = useFlag()
  const callbacks = { onReport: flag.onReport, onAnswered: () => refreshStudy(path.id) }
  if (!point) return (
    <section className="content">
      <h2>找不到这个知识点。</h2>
      <a href={pathHref(path.id)} className="link"><ArrowLeft />回到知识地图</a>
    </section>
  )
  return (
    <div className="study">
      <aside className="study-navigation">
        <a href={pathHref(path.id)} className="link"><ArrowLeft />知识地图</a>
        <h2>{path.topic}</h2>
        <nav aria-label="本路径知识点">
          {path.modules.filter(m => m.points.length).map(m => (
            <details key={m.id} open>
              <summary>{m.title}<ChevronDown /></summary>
              {m.points.map(p => (
                <a key={p.id} href={studyHref(path.id, p.id, tab)} aria-current={pointId === p.id ? 'page' : undefined}>
                  <span>{p.name}</span>{!p.active ? <small>停用</small> : p.mastered ? <CheckCircle2 aria-label="已掌握" /> : <small>{p.mastery == null ? '' : percentage(p.mastery)}</small>}
                </a>
              ))}
            </details>
          ))}
        </nav>
      </aside>
      <section className="study-pane">
        <header className="study-head">
          <h1>{point.name}</h1>
          {point.active ? <StudyProgress point={point} /> : <span className="tag orange">已停用 · 仅查看历史</span>}
        </header>
        <select aria-label="切换知识点" className="input study-mobile" value={point.id}
          onChange={event => { location.hash = studyHref(path.id, event.target.value, tab) }}>
          {path.modules.map(m => <optgroup label={m.title} key={m.id}>
            {m.points.map(p => <option key={p.id} value={p.id}>{p.name}{!p.active && ' · 已停用'}</option>)}
          </optgroup>)}
        </select>
        <nav className="study-tabs" aria-label="切换学习方式">
          {(Object.keys(studyTabs) as StudyTab[]).map(item => {
            const Icon = icons[item]
            return <a href={studyHref(path.id, point.id, item)} key={item} aria-current={tab === item ? 'page' : undefined}>
              <Icon />{point.active ? studyTabs[item] : { tutor: '问答历史', coach: '教练历史', practice: '作答历史' }[item]}
            </a>
          })}
        </nav>
        <div key={point.active + ':' + flag.revision} className={'study-content study-' + tab}>
          {tab === 'tutor' && <Tutor {...callbacks} scopeId={path.id} point={point} onAnswerReport={flag.onAnswerReport} />}
          {tab === 'coach' && <Coach {...callbacks} scopeId={path.id} point={point} />}
          {tab === 'practice' && <Practice {...callbacks} scopeId={path.id} pointId={point.id} pointName={point.name} canCreateSelf={point.active} readOnly={!point.active} />}
        </div>
      </section>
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
