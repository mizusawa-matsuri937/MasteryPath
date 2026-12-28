import { useCallback, useEffect, useRef, useState } from 'react'
import { errorText, request } from '../api'
import { Loading, Problem } from '../components/ui'
import type { Path, Point } from '../model'
import type { Route } from '../routes'
import { StudyPage } from '../study/StudyPage'
import { courseHref, coursePath, type Course } from './model'

type Catalog = { revision: number; chapters: {
  id: string; title: string; sections: { id: string; title: string; points: Point[] }[]
}[] }

export function CourseStudy({ course, screen }: { course: Course; screen: Route }) {
  const [path, setPath] = useState<Path>()
  const [error, setError] = useState('')
  const inflight = useRef<AbortController | null>(null)
  const reload = useCallback(() => {
    inflight.current?.abort()
    const controller = new AbortController()
    inflight.current = controller
    const { signal } = controller
    request<Catalog>(coursePath(course.id) + '/catalog', { signal }).then(data => {
      if (signal.aborted) return
      setError('')
      setPath({
        id: course.id, topic: course.name, goal: course.term, libraryIds: [], revision: data.revision,
        modules: data.chapters.flatMap(chapter => chapter.sections.map(section => ({
          ...section, title: chapter.title + ' / ' + section.title,
        }))),
      })
    }, reason => {
      if (!signal.aborted) setError(errorText(reason))
    })
  }, [course.id, course.name, course.term])
  useEffect(() => {
    reload()
    return () => inflight.current?.abort()
  }, [reload])
  const assignmentId = screen.query.get('assignmentId')
  const attemptId = screen.query.get('attemptId')
  if (!!assignmentId !== !!attemptId || (assignmentId && screen.tab === 'practice')) {
    return <div className="content"><Problem message="作业来源不完整，请从课程作业重新进入。" />
      <a className="link course-back" href={courseHref(course.id, 'assignments')}>返回课程作业</a></div>
  }
  if (!path && !error) return <Loading>正在读取课程目录…</Loading>
  return <>
    <Problem message={error} retry={reload} />
    {path && <StudyPage path={path} pointId={screen.item} tab={screen.tab} course
      source={assignmentId && attemptId ? { assignmentId, attemptId } : undefined} onProgress={reload} />}
  </>
}
