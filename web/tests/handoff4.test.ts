import { expect, test } from 'vitest'
import data from '../../fixtures/m4/web.json'
import source from '../../fixtures/m3/assessment.json'
import { inviteNumber, taskHref } from '../src/courses/model'
import { route } from '../src/routes'

test('M4 handoff keeps leading zeros and preserves binding across the original course and assignment routes', () => {
  expect(inviteNumber('https://example.invalid/' + data.links.join)).toEqual('012345')
  expect(data.links.assignment).toBe(taskHref(data.course.id, data.card.assignmentId))
  const lesson = route(data.links.question)
  expect(lesson).toMatchObject({ id: data.card.scopeId, section: 'learn', item: data.card.pointId, tab: 'tutor' })
  expect(lesson.query.get('assignmentId')).toBe(source.lesson.assignmentId)
  expect(lesson.query.get('attemptId')).toBe(source.attempts[0].attemptId)
})

test('M4 replay shares the original result and omits protected answers until the updated deadline', () => {
  expect(data.webReplay).toEqual(data.miniSubmit)
  expect(data.restrictedFeedback).toMatchObject({ ...data.miniSubmit, result: 'incorrect', mastery: 0 })
  expect(data.restrictedFeedback).not.toHaveProperty('correctAnswer')
  expect(data.restrictedFeedback).not.toHaveProperty('explanation')
  expect(data.afterExtension).toEqual({ at: source.lesson.originalDeadline, canSubmit: true, canExplain: false })
  expect(data.closed).toEqual({ at: source.lesson.extendedDeadline, canSubmit: false, canExplain: true })
  expect(data.notification.liveDueCount).toBeLessThan(data.notification.count)
})
