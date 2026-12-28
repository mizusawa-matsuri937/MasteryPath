import { expect, test } from 'vitest'
import assessment from '../../fixtures/m3/assessment.json'
import policy from '../../fixtures/m3/learning-policy.json'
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

test('同一份延期作业的单选与简答标识分离，简答提示、提问和反馈使用同一绑定', () => {
  const { assignment, shortAnswer, states } = web
  const { lesson, versionData, attempts, bindings } = assessment
  const s1 = attempts.find(item => item.actor === shortAnswer.actor)!
  expect(s1).toMatchObject({ answer: 'RR', result: 'incorrect', attemptId: shortAnswer.attemptId })
  expect(policy.lesson).toMatchObject({ ...lesson, attemptId: s1.attemptId })
  expect(policy.boundQuestion.attemptId).toBe(s1.attemptId)
  expect(bindings.find(item => item.source === 'REVIEW')?.parentAttemptId).toBe(s1.attemptId)
  expect(shortAnswer.cardVersion).toBe(lesson.cardVersion)
  expect(assignment).toMatchObject({
    scopeId: lesson.scopeId, assignmentId: lesson.assignmentId, pointId: lesson.pointId,
    hintMode: lesson.hintMode, originalDeadline: lesson.originalDeadline, extendedAt: lesson.extendedAt,
    extendedDeadline: lesson.extendedDeadline,
  })
  expect(assignment.cardVersion).not.toBe(shortAnswer.cardVersion)
  expect(assignment.attemptId).not.toBe(shortAnswer.attemptId)
  expect(states.slice(1).every(state => state.feedback?.attemptId === assignment.attemptId)).toBe(true)
  expect(versionData.correctAnswer).toBe('FCFS')
  expect(shortAnswer.atOriginalDeadline).toEqual({
    attemptId: s1.attemptId, answer: s1.answer, result: s1.result, direction: versionData.direction,
  })
  expect(shortAnswer.atExtendedDeadline).toEqual({
    ...shortAnswer.atOriginalDeadline, correctAnswer: versionData.correctAnswer, explanation: versionData.explanation,
  })
  expect(policy.evaluation.find(row => row.at === assignment.originalDeadline)?.canExplain).toBe(false)
  expect(policy.evaluation.find(row => row.at === assignment.extendedDeadline)?.canExplain).toBe(true)
})
