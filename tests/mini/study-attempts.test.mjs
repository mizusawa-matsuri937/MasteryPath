import test from 'node:test'
import assert from 'node:assert/strict'
import { native, fixture, tap, input, httpError } from './study-harness.mjs'

const { course, card: basic, miniSubmit, restrictedFeedback } = fixture('web')
const card = { ...basic, status: 'ACTIVE' }
const assignment = {
  id: card.assignmentId, scopeId: course.id, title: '调度方式', status: 'OPEN', hintMode: true, canSubmit: true,
  deadline: '2026-12-31T20:00:00+08:00', serverNow: '2026-12-30T20:00:00+08:00', extensions: [],
  cards: [{ ...card, card: null, canExplain: false, pointName: '调度' }],
}
function attempt(overrides = {}) {
  const state = { task: assignment, card, feedback: null, reviews: [], ...overrides }
  const instance = native('attempt', {
    query: { attemptId: card.attemptId },
    handle(method, path, data) {
      if (path === '/courses') return { items: [course] }
      if (path === '/attempts/' + card.attemptId) {
        if (state.denied) throw httpError(403, 'ACCESS_DENIED')
        return { card: state.card, feedback: state.feedback }
      }
      if (path === '/assignments/' + card.assignmentId) return state.task
      if (path === '/attempts/submit') return state.submit(data)
      if (path.endsWith('/retry')) return { ...card, attemptId: 'new' }
      if (path === '/reviews') return { items: state.reviews }
      throw new Error('Unexpected endpoint ' + path)
    },
  })
  return { ...instance, state }
}

test('lost response locks input, exact replay and active retraining use different IDs', async () => {
  let count = 0
  const { page, requests, urls } = attempt({ submit() {
    if (!count++) throw httpError(0, 'NETWORK_ERROR')
    return restrictedFeedback
  } })
  await page.onShow()
  page.input(input('RR'))
  await Promise.all([page.submit(), page.submit()])
  assert.equal(page.data.recovery, 'unknown')
  page.input(input('changed'))
  assert.equal(page.data.answer, 'RR')
  await page.submit()
  assert.deepEqual(requests.filter(r => r.path === '/attempts/submit').map(r => r.body), [miniSubmit, miniSubmit])
  assert.equal(page.data.result.score, '0%')
  assert.equal(page.data.result.direction, restrictedFeedback.direction)
  assert.equal(page.data.dueCount, 0)
  await page.retry()
  assert.match(urls[0], /attemptId=new/)
})
test('web submitted a different answer, recover server feedback without overwriting it', async () => {
  const { page, state, requests } = attempt({ submit() { throw httpError(409, 'ATTEMPT_CONFLICT') } })
  await page.onShow()
  page.input(input('draft'))
  await page.submit()
  await page.submit()
  assert.equal(page.data.recovery, 'conflict')
  assert.equal(requests.filter(r => r.method === 'POST').length, 1)
  state.feedback = restrictedFeedback
  await page.refresh()
  assert.equal(page.data.answer, 'RR')
  assert.equal(page.data.result.result, 'incorrect')
})
test('an extension keeps hints, closed tasks are read-only, revoked access wipes data', async () => {
  const { page, state, requests } = attempt({ feedback: { ...restrictedFeedback, correctAnswer: 'FCFS', explanation: 'full solution' } })
  await page.onShow()
  assert.equal(page.data.result.correct, '')
  assert.equal(page.data.result.explanation, '')
  page.onHide()
  assert.equal(page.data.card, null)
  state.task = { ...assignment, status: 'CLOSED', canSubmit: false }
  await page.onShow()
  assert.equal(page.data.result.correct, 'FCFS')
  await page.retry()
  assert.equal(requests.filter(r => r.method === 'POST').length, 0)
  state.denied = true
  await page.refresh()
  assert.equal(page.data.result, null)
  assert.equal(page.data.blocked, true)
})
test('review linked to a closed assignment remains an independent review; open answer not graded', async () => {
  const { page, requests } = attempt({
    card: { ...card, source: 'REVIEW', kind: 'OPEN' },
    submit: () => ({ ...restrictedFeedback, mastery: null, dueAt: null, result: 'ungraded' }),
  })
  await page.onShow()
  page.input(input('RR'))
  await page.submit()
  assert.equal(page.data.result.label, '未判分')
  assert.equal(page.data.result.due, '')
  assert.equal(requests.some(r => r.path.startsWith('/assignments/')), false)
})
test('assignment refresh uses server time, checks scope and requests only the selected card version', async () => {
  const { page, scheduled, requests, urls } = native('assignments', {
    query: { courseId: course.id, assignmentId: assignment.id },
    handle(method, path) {
      if (path === '/courses') return { items: [course] }
      if (path.endsWith('/attempts')) return { card }
      return { ...assignment, serverNow: '2026-12-31T19:59:59+08:00' }
    },
  })
  await page.onShow()
  assert.equal(scheduled[0].delay, 1300)
  await page.enter(tap({ index: 0 }))
  assert.deepEqual(requests.at(-1).body, { cardVersion: card.cardVersion })
  assert.match(urls.at(-1), /attemptId=student-attempt-1/)
  page.onHide()
  assert.equal(scheduled[0].cancelled, true)
})
