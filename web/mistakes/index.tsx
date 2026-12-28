import { useEffect, useState } from 'react'
import { ArrowLeft, BookOpen } from 'lucide-react'
import { errorText, request } from '../src/api'
import { Loading, Problem } from '../src/components/ui'
import type { Course } from '../src/courses/model'
import type { List } from '../src/model'
import type { Route } from '../src/routes'
import { Book } from './Book'
import { Editor } from './Editor'
import { MistakeDetail } from './MistakeDetail'
import { parseSource, shelf } from './model'
import './mistakes.css'

export function MistakesPage({ route }: { route: Route }) {
  return <section className="content mk-page"><Authorized key={route.hash} route={route} /></section>
}

function Authorized({ route }: { route: Route }) {
  const [courses, setCourses] = useState<Course[]>()
  const [blocked, setBlocked] = useState('')
  const [generation, refresh] = useState(0)
  // Revalidate the learner's current role even when the open editor makes no requests.
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    let version = 0
    function revoked(event: Event) {
      const { status, code, message } = (event as CustomEvent).detail
      if (status === 401 || status === 403 || code === 'SESSION_CHANGED') {
        controller.abort()
        setCourses(undefined)
        setBlocked(message || '当前账号或课程权限已变化。')
      }
    }
    async function check() {
      if (signal.aborted || document.hidden) return
      const turn = ++version
      try {
        const result = await request<List<Course>>('/courses', { signal })
        if (signal.aborted || turn !== version) return
        setCourses(result.items.filter(c => c.role === 'STUDENT'))
        setBlocked('')
      } catch (error) {
        if (!signal.aborted && turn === version) setBlocked(errorText(error))
      }
    }
    window.addEventListener('mp:access', revoked)
    window.addEventListener('focus', check)
    document.addEventListener('visibilitychange', check)
    const timer = window.setInterval(check, 12_000)
    void check()
    return () => {
      controller.abort()
      window.clearInterval(timer)
      window.removeEventListener('mp:access', revoked)
      window.removeEventListener('focus', check)
      document.removeEventListener('visibilitychange', check)
    }
  }, [generation])
  const course = courses?.find(item => item.id === route.id)
  const source = parseSource(route.query)
  const back = <a className="link mk-back" href={shelf(course?.id)}><ArrowLeft />返回错题本</a>
  if (!courses && !blocked) return <Loading>正在核对学生身份…</Loading>
  if (!courses || (route.id && !course)) return <>
    <h1>暂时无法进入错题本</h1>
    <Problem message={blocked || '请使用本班学生身份访问，或重新确认所在课程。'}
      retry={() => { setCourses(undefined); setBlocked(''); refresh(n => n + 1) }} />
    <a href="#/courses" className="link"><ArrowLeft />我的课程</a>
  </>
  if (!courses.length) return <>
    <h1>错题本</h1>
    <div className="mk-empty">
      <BookOpen aria-hidden /><h2>先加入一门课程</h2>
      <p>错题会归到你在该课程学习的知识点下。</p>
      <a className="btn primary" href="#/courses/join">加入课程</a>
    </div>
  </>
  if (!route.section) return <Book courses={courses} course={course} />
  if (!course || !source || route.item || !/^[\w-]{1,128}$/.test(route.section)) {
    return <>{back}<Problem message="错题链接不完整，请从原记录重新进入。" /></>
  }
  if (route.section === 'new') return <>
    {back}
    <div className="page-heading"><div><h1>录入错题</h1><p>{course.name} · {course.term}</p></div></div>
    <Editor source={source} course={course} />
  </>
  return <>{back}<MistakeDetail course={course} id={route.section} /></>
}
