import { key } from '../api'

export type CourseRole = 'TEACHER' | 'ASSISTANT' | 'STUDENT'
export type Course = {
  id: string; name: string; term: string; role: CourseRole; teacherName: string; studentCount: number
  inviteCode?: string; inviteExpiresAt?: string | null
}
export type Preview = Pick<Course, 'id' | 'name' | 'term' | 'teacherName'> & { joined: boolean }
export type Member = {
  accountId: string; username: string; displayName: string; role: CourseRole; joinedAt: string
}
export const roles: Record<CourseRole, string> = { TEACHER: '任课教师', ASSISTANT: '助教', STUDENT: '学生' }
export const coursePath = (id: string) => '/courses/' + key(id)
export const courseHref = (id: string, tab = 'catalog') => '#' + coursePath(id) + '/' + tab
export const inviteUrl = (code: string) => location.origin + location.pathname + '#/courses/join?code=' + encodeURIComponent(code)
export const localTime = (value: string) => value ? value + ':00+08:00' : null

// Decode only the invitation. Never navigate to a location supplied by a QR image.
export function inviteNumber(raw: string) {
  const normalized = raw.trim()
  if (/^[0-9]{6}$/.test(normalized)) return normalized
  try {
    const url = new URL(normalized)
    if (!['http:', 'https:'].includes(url.protocol) || !url.hash.startsWith('#/courses/join?')) return ''
    const params = new URLSearchParams(url.hash.split('?')[1])
    const text = params.get('code') ?? ''
    return params.getAll('code').length === 1 && /^[0-9]{6}$/.test(text) ? text : ''
  } catch { return '' }
}
export const taskHref = (scopeId: string, assignmentId: string) => courseHref(scopeId, 'assignments') + '/' + key(assignmentId)
