import { expect, test } from 'vitest'
import web from '../../fixtures/m3/web.json'

test('同一教师换到其他班级后按学生显示，助教和管理员不附带发布或学情权限', () => {
  const one = web.memberships.filter(row => row.subject === 'one')
  expect(one.map(row => [row.scopeId, row.role, row.publish])).toEqual([
    ['course-a', 'TEACHER', true], ['course-b', 'STUDENT', false],
  ])
  expect(web.memberships.filter(row => row.role !== 'TEACHER').every(row => !row.report && !row.publish)).toBe(true)
  expect(web.memberships.find(row => row.role === 'ASSISTANT')?.edit).toBe(true)
  expect(web.memberships.find(row => row.qualification === 'PENDING')?.edit).toBe(false)
})

test('延期后在原截止时刻仍只显示提示，失权清空相关界面，个人同名点无作业来源', () => {
  const { assignment, states, denied } = web
  expect(states[0].mode).toBe('READ_ONLY')
  expect(states[1]).toMatchObject({ at: assignment.originalDeadline, mode: 'HINT' })
  expect(states[1].feedback).not.toHaveProperty('correctAnswer')
  expect(states[1].feedback).not.toHaveProperty('explanation')
  expect(states[2]).toMatchObject({ at: assignment.extendedDeadline, mode: 'READ_ONLY', feedback: { correctAnswer: 'B' } })
  expect(denied.status).toBe(403)
  expect(denied.clear).toEqual(expect.arrayContaining(['thread', 'citation', 'card', 'feedback', 'history']))
  expect(web.private.assignmentId).toBeNull()
  expect(web.private.pointId).not.toEqual(assignment.pointId)
})
