import { lazy } from 'react'
import { ChartNoAxesCombined, NotebookTabs, NotebookPen } from 'lucide-react'
import { key } from './api'
import type { Course } from './courses/model'
import type { FeatureRoute } from './routes'

// DEV-011 and DEV-012 are independent bundles. A missing or outdated bundle must
// never route a learner into an unrelated page or leave the app without a way back.
const pages = import.meta.glob<Record<string, FeatureRoute['View']>>('../{reports,mistakes}/index.tsx')
export function featureView(folder: 'reports' | 'mistakes', name: 'ReportsPage' | 'MistakesPage') {
  const load = pages['../' + folder + '/index.tsx']
  return lazy(async () => {
    const entry = load && await load().catch(() => null)
    return { default: entry?.[name] ?? MissingPage }
  })
}

function MissingPage() {
  return <section className="content">
    <h1>暂时无法打开此页</h1>
    <p className="muted">请检查网络后重新载入，或返回学习空间继续学习。</p>
    <div className="choices course-back">
      <button className="btn" onClick={() => location.reload()}>重新载入</button>
      <a className="link" href="#/">返回学习空间</a>
    </div>
  </section>
}

export function CourseShortcuts({ course }: { course: Pick<Course, 'id' | 'role'> }) {
  if (course.role === 'TEACHER') return <a href={'#/reports/' + key(course.id)}><ChartNoAxesCombined />班级报告</a>
  if (course.role !== 'STUDENT') return null
  return <>
    <a href={'#/mistakes/' + key(course.id)}><NotebookTabs />本班错题</a>
    <a href={'#/reports?scopeId=' + key(course.id)}><ChartNoAxesCombined />我的报告</a>
  </>
}

// The receiving page re-reads the authorized source. Never put question text,
// answers, grading details, assignment policy or a copy of a card in the URL.
export function MistakeLink({ courseId, source }: {
  courseId: string; source: { questionId: string } | { attemptId: string }
}) {
  const question = 'questionId' in source
  const id = question ? source.questionId : source.attemptId
  if (!courseId || !id) return null
  const href = '#/mistakes/' + key(courseId) + '/new?' + (question ? 'questionId=' : 'attemptId=') + key(id)
  return <a className="link" href={href}><NotebookPen />{question ? '把问题记入错题本' : '记入错题本'}</a>
}
