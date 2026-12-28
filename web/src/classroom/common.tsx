import { useLayoutEffect, useRef } from 'react'
import { RefreshCw } from 'lucide-react'
import { ApiError, key } from '../api'
import { useAction } from '../components/hooks'
import { IconButton } from '../components/ui'
import type { Point } from '../model'
import type { CardKind } from '../study/types'

export type ClassroomCourse = {
  id: string
  name: string
  term: string
  role: 'TEACHER' | 'ASSISTANT' | 'STUDENT'
}
export type Topic = Omit<Point, 'id'> & { id?: string }
export type Section = { id?: string; title: string; points: Topic[] }
export type Chapter = { id?: string; title: string; sections: Section[] }
export type Catalog = { revision: number; chapters: Chapter[] }
export type Question = {
  pointId: string
  kind: CardKind
  stem: string
  options: { label: string; text: string }[]
  correctAnswer: string | null
  explanation?: string | null
  direction?: string | null
}
export type BankCard = Question & { cardVersion: string; pointName: string; active: boolean }
export const coursePath = (id: string) => '/courses/' + key(id)
export const courseHref = (id: string, route: string) => '#' + coursePath(id) + '/' + route
export const studyLink = (id: string, pointId: string, tab = 'tutor') =>
  courseHref(id, 'learn/' + key(pointId) + '/' + tab)
export const activeTopics = (catalog: Catalog) => catalog.chapters.flatMap(chapter =>
  chapter.sections.flatMap(section => section.points.flatMap(point => point.active && point.id
    ? [{ id: point.id, title: chapter.title + ' / ' + section.title + ' / ' + point.name }] : [])))

export function Refresh({ onClick, label }: { onClick: () => void; label: string }) {
  return <IconButton label={label} onClick={onClick}><RefreshCw /></IconButton>
}

// Do not navigate or update another course if an issued request finishes after leaving a page.
export function useCourseAction(unauthorized: () => void) {
  const action = useAction()
  const live = useRef(false)
  useLayoutEffect(() => {
    live.current = true
    return () => { live.current = false }
  }, [])
  function run<T>(task: () => Promise<T>, accept: (value: T) => void) {
    return action.run(async () => {
      try {
        const value = await task()
        if (live.current) accept(value)
      } catch (e) {
        if (live.current && e instanceof ApiError && [401, 403].includes(e.status)) unauthorized()
        throw e
      }
    })
  }
  return { ...action, run }
}
