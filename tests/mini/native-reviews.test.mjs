import test from 'node:test'
import assert from 'node:assert/strict'
import { setup, signIn, page, tap, form } from './native-helper.mjs'

const due = {
  scopeKind: 'COURSE', pointName: '进程调度', pointId: 'point-a', roundId: 'round-a',
  scopeId: 'course-a', scopeName: '操作系统', dueAt: '2026-12-30T11:10:00.000+00:00', mastery: 0, overdue: true,
}
const choose = tap({ id: due.roundId })

test('notification entry fetches the current list without trusting old counts or subscription state', async () => {
  const { calls, routes, navigation, badges } = setup({ '/reviews': () => ({ items: [due] }) })
  const review = page('reviews')
  await review.onShow()
  assert.deepEqual(navigation, ['/pages/login/index?next=reviews'])
  await signIn()
  await review.onShow()
  assert.equal(review.data.rows[0].displayDue, '2026/12/30 19:10')
  assert.equal(review.data.rows[0].displayMastery, '0%')
  assert.equal(review.data.overdue, 1)
  assert.equal(badges.at(-1).text, '1')
  review.onHide()
  assert.deepEqual(review.data.rows, [])
  routes['/reviews'] = () => ({ items: [] })
  await review.onShow()
  assert.equal(review.data.rows.length, 0)
  assert.equal(badges.at(-1), null)
  assert.deepEqual(calls.map(item => item.path), ['/session', '/auth/login', '/reviews', '/reviews'])
})

test('practice checks the signed card before navigation, guards double taps and leaves grading to the shared page', async () => {
  const { calls, navigation, routes } = setup({ '/reviews': () => ({ items: [due] }) })
  await signIn()
  const review = page('reviews')
  await review.onShow()
  const path = '/reviews/round-a/practice'
  const card = { scopeId: due.scopeId, pointId: due.pointId, source: 'REVIEW', attemptId: 'new-round' }
  routes[path] = () => ({ ...card, scopeId: 'other' })
  await review.practice(choose)
  assert.match(review.data.feedback, /不符/)
  assert.equal(navigation.length, 0)
  routes[path] = () => card
  await Promise.all([review.practice(choose), review.practice(choose)])
  assert.equal(calls.filter(item => item.path === path).length, 2)
  assert.deepEqual(navigation, ['/pages/attempt/index?attemptId=new-round'])
  assert.equal(review.data.rows.length, 1)
  assert.equal(calls.some(item => item.path.endsWith('submit')), false)
})

test('reschedule retains the original due time after failure, then rechecks the server list on success', async () => {
  const path = '/reviews/round-a/reschedule'
  const { calls, routes } = setup({
    '/reviews': () => ({ items: [due] }),
    [path]: () => ({ statusCode: 422, data: { code: 'INVALID_DUE_AT', message: '请选择未来时间。' } }),
  })
  await signIn()
  const review = page('reviews')
  await review.onShow()
  review.edit(choose)
  review.date(form('2026-12-31'))
  review.time(form('19:20'))
  await review.reschedule(choose)
  assert.equal(review.data.rows[0].dueAt, due.dueAt)
  assert.equal(review.data.editing, due.roundId)
  assert.match(review.data.feedback, /未来/)
  assert.deepEqual(calls.at(-1).data, { dueAt: '2026-12-31T19:20:00+08:00' })
  routes[path] = () => ({ ...due, dueAt: '2026-12-31T11:20:00.000+00:00' })
  routes['/reviews'] = () => ({ items: [] })
  await review.reschedule(choose)
  assert.equal(calls.at(-1).path, '/reviews')
  assert.equal(review.data.rows.length, 0)
  assert.match(review.data.notice, /2026\/12\/31 19:20/)
})

test('revoked access clears the list; a late response after navigating away does not restore it', async () => {
  const { routes } = setup({
    '/reviews': () => ({ items: [due] }),
    '/reviews/round-a/practice': () => ({ statusCode: 403, data: { code: 'ACCESS_DENIED', message: '身份失效' } }),
  })
  await signIn()
  const review = page('reviews')
  await review.onShow()
  await review.practice(choose)
  assert.deepEqual(review.data.rows, [])
  assert.match(review.data.error, /不可访问/)
  let release
  routes['/reviews'] = () => new Promise(resolve => { release = resolve })
  const pending = review.refresh()
  review.onHide()
  release({ statusCode: 200, data: { items: [due] } })
  await pending
  assert.deepEqual(review.data.rows, [])
})

test('home can recommend an active point even if reviews fail, without inventing review counts', async () => {
  const { routes } = setup({
    '/reviews': () => null,
    '/paths': () => ({ items: [{ id: 'path', topic: '进程', modules: [{ title: '调度', points: [
      { id: 'mastered', name: '进程', active: true, mastered: true, mastery: .8 },
      { id: 'off', name: '停用', active: false, mastered: false },
      { id: 'schedule', name: '进程调度', active: true, mastered: false, mastery: .5 },
    ] }] }] }),
  })
  await signIn()
  const home = page('home')
  await home.onShow()
  assert.equal(home.data.due, null)
  assert.match(home.data.reviewError, /连接/)
  assert.equal(home.data.next.name, '进程调度')
  assert.equal(home.data.paths[0].ratio, 50)
  assert.match(home.data.next.href, /pointId=schedule/)
  routes['/paths'] = () => null
  routes['/reviews'] = () => ({ items: [due] })
  await home.refresh()
  assert.equal(home.data.due, 1)
  assert.equal(home.data.overdue, 1)
  assert.equal(home.data.next, null)
  assert.equal(home.data.paths.length, 0)
})

test('large lists paginate the view while preserving the full count, scope and live permissions', async () => {
  const items = Array.from({ length: 104 }, (_, i) => ({
    ...due, roundId: 'r-' + i, pointId: 'pt-' + i, overdue: i < 40,
  }))
  const { badges } = setup({
    '/reviews': () => ({ items }),
    '/reviews/r-20/practice': () => ({ statusCode: 403, data: { code: 'ACCESS_DENIED', message: '已退班' } }),
  })
  await signIn()
  wx.pageScrollTo = () => {}
  const review = page('reviews')
  await review.onShow()
  assert.equal(review.data.total, 104)
  assert.equal(review.data.overdue, 40)
  assert.equal(review.data.rows.length, 20)
  assert.equal(badges.at(-1).text, '99+')
  review.turn(tap({ step: '1' }))
  assert.equal(review.data.rows[0].roundId, 'r-20')
  await review.practice(tap({ id: 'r-20' }))
  review.turn(tap({ step: '-1' }))
  assert.equal(review.data.total, 0)
  assert.equal(review.data.rows.length, 0)
})
