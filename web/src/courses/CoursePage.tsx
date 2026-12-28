import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Folder, ListTree, LogOut, NotebookPen, ScrollText, UsersRound } from 'lucide-react'
import { errorText, request, send } from '../api'
import { Classroom } from '../classroom'
import { CourseShortcuts } from '../features'
import { useAction } from '../components/hooks'
import { Confirm, Loading, Problem } from '../components/ui'
import type { List } from '../model'
import type { Route } from '../routes'
import { useWorkspace } from '../workspace'
import { CourseLibraries } from './CourseLibraries'
import { CourseList, CourseSelector } from './CourseList'
import { CourseStudy } from './CourseStudy'
import { Members } from './Members'
import { courseHref, coursePath, roles, type Course } from './model'
import './courses.css'

const tabs = {
  catalog: { label: '课程目录', Icon: ListTree },
  assignments: { label: '课程作业', Icon: NotebookPen },
  libraries: { label: '课程资料', Icon: Folder },
  bank: { label: '课程题库', Icon: ScrollText },
  members: { label: '班级成员', Icon: UsersRound },
}
type Tab = keyof typeof tabs
function visible(role: Course['role'], tab: string) {
  if (tab === 'catalog' || tab === 'libraries') return true
  if (tab === 'members') return role === 'TEACHER'
  if (tab === 'assignments') return role !== 'ASSISTANT'
  if (tab === 'bank') return role !== 'STUDENT'
  return tab === 'learn' && role === 'STUDENT'
}

export function CoursePage({ screen }: { screen: Route }) {
  if (!screen.id || screen.id === 'join') return <CourseList join={screen.id === 'join'} code={screen.query.get('code') ?? ''} />
  return <CourseAccess screen={screen} />
}

function CourseAccess({ screen }: { screen: Route }) {
  const [list, setList] = useState<Course[]>()
  const [error, setError] = useState('')
  const [generation, setGeneration] = useState(0)
  const version = useRef(0)
  const course = list?.find(c => c.id === screen.id)
  const tab = screen.section || 'catalog'
  // A membership refresh must close any open document, answer or editing
  // dialog when a role is withdrawn. Valid, unchanged roles keep their drafts.
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    async function read() {
      const id = ++version.current
      try {
        const result = await request<List<Course>>('/courses', { signal })
        if (signal.aborted || id !== version.current) return
        setList(result.items)
        setError('')
      } catch (e) {
        if (signal.aborted || id !== version.current) return
        setError(errorText(e))
        setList(undefined)
      }
    }
    const check = () => { if (!document.hidden) void read() }
    const revoked = (event: Event) => {
      const { code, status, path, message } = (event as CustomEvent).detail
      if (status !== 403 || code === 'ANSWER_RESTRICTED' || path.startsWith('/auth/')) return
      version.current++
      setList(undefined)
      setError(message || '当前课程权限已变化，请再次确认。')
    }
    void read()
    const timer = window.setInterval(check, 12_000)
    window.addEventListener('focus', check)
    document.addEventListener('visibilitychange', check)
    window.addEventListener('mp:access', revoked)
    return () => {
      controller.abort()
      window.clearInterval(timer)
      window.removeEventListener('focus', check)
      document.removeEventListener('visibilitychange', check)
      window.removeEventListener('mp:access', revoked)
    }
  }, [screen.id, generation])
  if (!list && !error) return <Loading>正在核对课程身份…</Loading>
  if (!course || !visible(course.role, tab)) return (
    <section className="content">
      <h1>暂时无法进入</h1>
      <Problem message={error || '你没有本班此项权限。请检查课程和当前身份。'}
        retry={() => { setError(''); setList(undefined); setGeneration(n => n + 1) }} />
      <p className="course-back"><a className="link" href={course ? courseHref(course.id) : '#/courses'}>
        <ArrowLeft />{course ? '查看课程目录' : '返回我的课程'}
      </a></p>
    </section>
  )
  if (tab === 'learn') return <CourseStudy course={course} screen={screen} />
  return <CourseWorkspace key={course.id + course.role} course={course} courses={list!}
    tab={tab as Tab} detailId={screen.item} update={next => {
      version.current++
      setList(items => items?.map(c => c.id === next.id ? next : c))
    }} />
}

function CourseWorkspace({ course, courses, tab, detailId, update }: {
  course: Course; courses: Course[]; tab: Tab; detailId: string; update: (next: Course) => void
}) {
  const [leave, setLeave] = useState(false)
  const { refreshStudy, notify } = useWorkspace()
  const { run, busy, error } = useAction()
  const alive = useRef(true)
  useEffect(() => () => { alive.current = false }, [])
  const progress = () => refreshStudy(course.id)
  return (
    <div className="content course-page">
      <header className="course-header">
        <div>
          <div className="course-name"><h1>{course.name}</h1><span className="tag green">{roles[course.role]}</span></div>
          <p>{course.term} · 任课教师 {course.teacherName} · {course.studentCount} 名学生</p>
        </div>
        <div className="course-switch">
          {courses.length > 1 && <CourseSelector courses={courses} id={course.id} onChange={id => { location.hash = courseHref(id) }} />}
          {course.role === 'STUDENT' && <button className="link" onClick={() => setLeave(true)}><LogOut />退出课程</button>}
        </div>
      </header>
      <nav className="course-tabs" aria-label="课程功能">
        {(Object.keys(tabs) as Tab[]).filter(t => visible(course.role, t)).map(t => {
          const { label, Icon } = tabs[t]
          return <a href={courseHref(course.id, t)} aria-current={t === tab ? 'page' : undefined} key={t}><Icon />{label}</a>
        })}
        <CourseShortcuts course={course} />
      </nav>
      {tab === 'members' ? <Members course={course} update={update} />
        : tab === 'libraries' ? <CourseLibraries course={course} id={detailId} />
          : <Classroom course={course} tab={tab} detailId={detailId || undefined} onProgress={progress} />}
      {leave && <Confirm title="确认退出课程？" submit="确认退出课程" onClose={() => setLeave(false)}
        error={error} busy={busy} onConfirm={() => run(async () => {
          await send(coursePath(course.id) + '/leave', { confirm: true })
          if (!alive.current) return
          progress()
          location.hash = '#/courses'
          notify('已退出课程')
        })}>
        退出“{course.name}”后，将无法查看本班资料与作业。个人作答历史会保留。
      </Confirm>}
    </div>
  )
}
