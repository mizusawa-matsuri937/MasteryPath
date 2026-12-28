import { ApiError, key, request, transport } from '../src/api'

export type Scope = {
  id: string
  name: string
  kind: 'PATH' | 'COURSE'
  role: 'OWNER' | 'STUDENT' | 'TEACHER'
}
export type Directory = { items: Scope[]; today: string }
export type Period = { start: string; end: string }
export type Query = Period & { scopeId: string }
export type Count = { name: string; count: number }
export type Point = { pointId: string; name: string; mastery: number }
type Base = Period & { scope: Scope; causes: Count[] }
export type Personal = Base & {
  status: 'READY' | 'EMPTY'
  points: (Point & { mastered: boolean })[]
  reviews: { due: number; completed: number; rate: number | null }
  streakDays: number
  gradedCount: number
}
export type Classroom = Base & {
  status: 'READY' | 'EMPTY' | 'HIDDEN'
  points: Point[]
  topics: Count[]
  hidden: { points: boolean; causes: boolean; topics: boolean }
  minimum: number
}
export type Report = Personal | Classroom
export type Advice = { status: 'READY' | 'UNAVAILABLE' | 'EMPTY'; text: string | null }

export const isPersonal = (scope: Scope) =>
  (scope.kind === 'PATH' && scope.role === 'OWNER') || (scope.kind === 'COURSE' && scope.role === 'STUDENT')
export const isTeaching = (scope: Scope) => scope.kind === 'COURSE' && scope.role === 'TEACHER'
export const earliest = '1970-01-01'

// Dates are Beijing calendar labels supplied by the server. UTC arithmetic keeps
// the selected days unchanged even on a device that observes daylight saving.
export function recent(today: string, days: number): Period {
  const first = new Date(today + 'T00:00:00Z')
  first.setUTCDate(first.getUTCDate() - days + 1)
  const start = first.toISOString().slice(0, 10)
  return { start: start < earliest ? earliest : start, end: today }
}

function validDate(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false
  const date = new Date(value + 'T00:00:00Z')
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value
}

export function periodError({ start, end }: Period, today: string) {
  if (!validDate(start) || !validDate(end)) return '请选择完整的开始和结束日期。'
  if (start < earliest) return '开始日期不能早于 1970 年 1 月 1 日。'
  if (start > end) return '开始日期不能晚于结束日期。'
  if (end > today) return '结束日期不能晚于今天（北京时间）。'
  return ''
}

export const reportHref = (scope: Scope, period: Period) => {
  const params = new URLSearchParams({ start: period.start, end: period.end })
  if (isPersonal(scope)) params.set('scopeId', scope.id)
  return '#/reports' + (isTeaching(scope) ? '/' + key(scope.id) : '') + '?' + params
}

export const reportPath = (scope: Scope) => isTeaching(scope) ? '/reports/classroom' : '/reports/personal'
export const queryString = ({ scopeId, start, end }: Query) => '?' + new URLSearchParams({ scopeId, start, end })

export function getAdvice(scope: Scope, query: Query, signal: AbortSignal) {
  return request<Advice>(reportPath(scope) + '/advice', {
    method: 'POST', signal, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(query),
  })
}

// Reauthorize on every export through the same bound session as the report.
// Don't leave a long-lived file URL or start a download after navigating away.
export async function savePdf(query: Query, signal: AbortSignal) {
  const file = await transport('/reports/personal.pdf' + queryString(query), { signal }, async response => {
    const media = response.headers.get('Content-Type')?.split(';')[0].trim().toLowerCase()
    const bytes = await response.arrayBuffer()
    if (media !== 'application/pdf' || new TextDecoder().decode(bytes.slice(0, 5)) !== '%PDF-') {
      throw new ApiError(502, 'INVALID_PDF', '导出文件无效，请稍后重试。')
    }
    return new Blob([bytes], { type: media })
  })
  if (signal.aborted) return
  const link = document.createElement('a')
  const url = URL.createObjectURL(file)
  try {
    link.href = url
    link.download = '个人学习报告-' + query.start + '_' + query.end + '.pdf'
    link.click()
  } finally {
    window.setTimeout(URL.revokeObjectURL.bind(URL, url), 1000)
  }
}
