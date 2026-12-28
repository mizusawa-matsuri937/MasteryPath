import test from 'node:test'
import assert from 'node:assert/strict'
import { native, fixture, tap, input, httpError } from './study-harness.mjs'

const { course, card } = fixture('web')
test('scan invitations as data only, preserving leading zeroes', () => {
  const { invitation } = native().lib('learning')
  assert.equal(invitation('012345'), '012345')
  assert.equal(invitation('https://example.org/#/courses/join?code=012345'), '012345')
  assert.equal(invitation('https://example.org/#/courses/join?code=123456&code=234567'), '')
  assert.equal(invitation('https://example.org/?code=012345'), '')
  assert.equal(invitation('javascript:alert(1)'), '')
})
test('a preview is not a join and an expired invite cannot create a member', async () => {
  const { page, requests } = native('course', { handle(method, path) {
    if (path === '/courses') return { items: [] }
    if (path === '/courses/preview') return course
    throw httpError(409, 'INVALID_INVITE')
  } })
  await page.onShow()
  page.input(input('012345'))
  await page.inspect()
  assert.equal(page.data.preview.name, course.name)
  assert.deepEqual(requests.map(r => r.path), ['/courses', '/courses/preview'])
  await page.join()
  assert.deepEqual(requests.at(-1).body, { code: '012345', courseId: course.id })
  assert.equal(page.data.error, 'INVALID_INVITE')
  assert.equal(page.data.list.length, 0)
})
test('weakest unmastered point wins ties in directory order, inactive points excluded', () => {
  const { recommend } = native().lib('learning')
  const rows = [{ id: 'off', active: false }, { id: 'a', active: true, mastery: null },
    { id: 'b', active: true, mastery: 0 }, { id: 'c', active: true, mastery: .9, mastered: true }]
  assert.equal(recommend(rows).id, 'a')
  assert.equal(recommend(rows.slice(3)), null)
})
test('selecting a course point looks up its own attempts, not another learner or point', async () => {
  const { page, requests, urls } = native('study', {
    query: { scopeId: course.id, pointId: card.pointId, scopeType: 'course' },
    handle(method, path) {
      if (path.endsWith('/catalog')) return { chapters: [{ title: '序章', sections: [
        { title: '调度', points: [{ name: '算法', id: card.pointId, active: true, mastery: 0 }] },
      ] }] }
      if (path === '/attempts') return { items: [{ card }, { card: { ...card, scopeId: 'outside' } }] }
      return course
    },
  })
  await page.onShow()
  assert.equal(page.data.selected.score, '0%')
  assert.deepEqual(requests.at(-1).body, { scopeId: course.id, pointId: card.pointId })
  assert.equal(page.data.attempts.length, 1)
  page.openAttempt(tap({ id: card.attemptId }))
  assert.match(urls[0], /attemptId=student-attempt-1/)
})
test('leaving or changing identity discards late responses and user drafts', async () => {
  let resolve
  const { page, user, urls } = native('course', { handle: () => new Promise(r => { resolve = r }) })
  const wait = page.onShow()
  page.draft.code = '012345'
  page.onHide()
  user('s2')
  resolve({ items: [course] })
  await wait
  await page.onShow()
  assert.equal(page.data.list.length, 0)
  assert.equal(page.draft.code, undefined)
  assert.deepEqual(urls, ['/pages/home/index'])
})
