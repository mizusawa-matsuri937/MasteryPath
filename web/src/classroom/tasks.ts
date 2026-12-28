import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, errorText, key, request } from '../api'
import type { Card, Feedback } from '../study/types'
import type { Question } from './common'

export interface Assignment {
  id: string
  scopeId: string
  title: string
  startsAt: string
  deadline: string
  hintMode: boolean
  status: 'UPCOMING' | 'OPEN' | 'CLOSED'
  canSubmit: boolean
  canExtend: boolean
  cardCount: number
  answeredCount: number
}
export interface TaskItem extends Omit<Question, 'correctAnswer'> {
  cardVersion: string
  pointName: string
  canExplain: boolean
  correctAnswer?: string
  card: Card | null
  feedback: Feedback | null
}
export interface TaskDetail extends Assignment {
  serverNow: string
  cards: TaskItem[]
  extensions: { previousDeadline: string; deadline: string; changedAt: string }[]
}
export type TaskList = { serverNow: string; items: Assignment[] }
export const taskPath = (id: string) => '/assignments/' + key(id)
export const taskStatus = { UPCOMING: '未开始', OPEN: '进行中', CLOSED: '已截止' }
export const fromBeijing = (local: string) => local + ':00+08:00'
export const beijingInput = (iso: string, days = 0) =>
  new Date(Date.parse(iso) + (days * 24 + 8) * 3600000).toISOString().slice(0, 16)

function rowsOf(data: TaskList | TaskDetail): Assignment[] {
  return 'items' in data ? data.items : [data]
}

// The browser only schedules a refresh. Opening submissions or revealing answers requires a new response.
export function useAssignments<T extends TaskList | TaskDetail>(url: string, scopeId: string) {
  const [value, setValue] = useState<T>()
  const [error, setError] = useState('')
  const [pending, setPending] = useState(true)
  const [generation, setGeneration] = useState(0)
  const requestRef = useRef<AbortController | null>(null)
  const refresh = useCallback(() => {
    requestRef.current?.abort()
    setPending(true)
    setError('')
    setGeneration(n => n + 1)
  }, [])
  const denied = useCallback(() => {
    requestRef.current?.abort()
    setValue(undefined)
    setError('当前课程不可访问，请确认班级身份。')
    setPending(false)
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    requestRef.current = controller
    let timer: number | undefined
    const handleFocus = () => { if (document.visibilityState !== 'hidden') refresh() }
    request<T>(url, { signal: controller.signal }).then(data => {
      if (controller.signal.aborted) return
      const rows = rowsOf(data)
      if (rows.some(task => task.scopeId !== scopeId) || ('id' in data && taskPath(data.id) !== url)) {
        denied()
        return
      }
      setValue(data)
      setPending(false)
      const now = Date.parse(data.serverNow)
      const boundaries = rows.flatMap(task => task.status === 'CLOSED' ? [] :
        [Date.parse(task.status === 'UPCOMING' ? task.startsAt : task.deadline) - now])
      // Recheck extensions, role changes and work completed on another device.
      timer = window.setTimeout(refresh, Math.max(250, Math.min(60000, ...boundaries)))
    }).catch(e => {
      if (controller.signal.aborted) return
      if (e instanceof ApiError && [401, 403].includes(e.status)) return denied()
      setError(errorText(e))
      setPending(false)
    })
    window.addEventListener('focus', handleFocus)
    document.addEventListener('visibilitychange', handleFocus)
    return () => {
      controller.abort()
      window.clearTimeout(timer)
      window.removeEventListener('focus', handleFocus)
      document.removeEventListener('visibilitychange', handleFocus)
    }
  }, [url, scopeId, generation, refresh, denied])
  return { value, error, pending, refresh, denied }
}
