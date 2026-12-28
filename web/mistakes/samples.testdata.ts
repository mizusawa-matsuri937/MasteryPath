import type { Course } from '../src/courses/model'
import type { Card } from '../src/study/types'
import type { Detail } from './model'

export const course: Course = {
  id: 'os', name: '操作系统', term: '春季', teacherName: '合成讲师', studentCount: 8, role: 'STUDENT',
}
export const catalog = { revision: 3, chapters: [{ title: '进程', sections: [{ title: '调度算法', points: [
  { id: 'p1', name: '时间片轮转', active: true },
  { id: 'p2', name: '先来先服务', active: true },
  { id: 'old', name: '下架知识点', active: false },
] }] }] }
export const time = '2026-12-30T11:00:00.000+00:00'
export const sample: Detail = {
  mistakeId: 'm1', scopeId: course.id, scopeName: course.name, pointId: 'p1', pointName: '时间片轮转',
  stem: '时间片轮转的英文缩写？', answer: 'FCFS', cause: '概念不清', source: 'MANUAL',
  confirmedAt: time, updatedAt: time, revision: 2, round: 1, understoodCount: 0,
  restricted: false, canPractice: true, attempts: [],
  history: [{ revision: 1, changedAt: time, pointId: 'p1', pointName: '时间片轮转', stem: '旧题干', answer: '未知', cause: null }],
}
export const card: Card = {
  attemptId: 't1', scopeId: 'os', pointId: 'p1', cardVersion: 'v1',
  kind: 'SHORT', source: 'SIMILAR', origin: 'TEACHER', status: 'ACTIVE', mistakeId: 'm1',
  stem: '先来先服务的缩写是？', options: [], createdAt: time,
}
