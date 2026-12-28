import { key } from '../src/api'
import type { Attempt } from '../src/study/types'

export const causes = ['概念不清', '公式记错', '计算失误', '审题不清', '方法不会'] as const
export const originNames = { MANUAL: '手动录入', PHOTO: '照片录入', QUESTION: '导师提问', ATTEMPT: '题卡作答' }
export type Cause = typeof causes[number] | null
export type Fields = { pointId: string; stem: string; answer: string; cause: Cause }
export type Source = { questionId?: string; attemptId?: string }
export type Imported = Source & Omit<Fields, 'cause'> & {
  scopeId: string; assignmentId?: string; restricted: boolean
}
export type Suggestion = { pointId: string | null; cause: Cause; notice: string | null }
export type Revision = Fields & { revision: number; pointName: string; changedAt: string }
export type Mistake = Fields & Imported & {
  mistakeId: string; scopeName: string; pointName: string; source: keyof typeof originNames
  imageId?: string; round: number; understoodCount: number; revision: number
  confirmedAt: string; updatedAt: string; canPractice: boolean
}
export type Detail = Mistake & { history: Revision[]; attempts: Attempt[] }
export const mistakePath = (id: string) => '/mistakes/' + key(id)
export const shelf = (courseId?: string) => '#/mistakes' + (courseId ? '/' + key(courseId) : '')
export const entry = (courseId: string, id: string) => shelf(courseId) + '/' + key(id)

// The server resolves the actual source. Never turn URL text or a caller-supplied assignment into a draft.
export function parseSource(query: URLSearchParams): Source | null {
  const ids = ['attemptId', 'questionId'].flatMap(name => query.getAll(name).map(value => [name, value]))
  if (!ids.length) return {}
  if (ids.length !== 1 || !/^[\w-]{1,128}$/.test(ids[0][1])) return null
  return { [ids[0][0]]: ids[0][1] }
}

export function matchesSource(source: Source, resolved: Imported, course: string) {
  return resolved.scopeId === course && (!source.questionId || resolved.questionId === source.questionId)
    && (!source.attemptId || resolved.attemptId === source.attemptId)
}
