import test, { afterEach } from 'node:test'
import assert from 'node:assert/strict'
import api from '../../miniprogram/common/api.js'
import { readFileSync } from 'node:fs'

const config = JSON.parse(readFileSync(new URL('../../miniprogram/app.json', import.meta.url)))
afterEach(() => {
  api.clear()
  delete globalThis.wx
})
function mock() {
  const queue = []
  const launches = []
  function enqueue(options) {
    const operation = { ...options, aborted: false }
    queue.push(operation)
    return { abort() { operation.aborted = true; options.fail() } }
  }
  globalThis.wx = { request: enqueue, uploadFile: enqueue, downloadFile: enqueue, reLaunch: options => launches.push(options) }
  return { queue, launches }
}
const signedIn = { learnerId: 'student-1', account: { id: 'a', displayName: '合成同学' } }

async function login() {
  const output = mock()
  const [first, second] = [api.start(), api.start()]
  assert.equal(output.queue.length, 1)
  const initial = output.queue.shift()
  assert.equal(initial.header['X-MP-Client'], 'miniprogram')
  assert.equal(initial.header.Cookie, undefined)
  initial.success({ statusCode: 200, data: { learnerId: 'visitor' }, cookies: ['mp_session=visitor; Path=/'] })
  await Promise.all([first, second])
  const auth = api.authorize('/wechat/login', { code: 'synthetic' })
  await Promise.resolve()
  const submitted = output.queue.shift()
  assert.equal(submitted.header['X-MP-Client'], 'miniprogram')
  assert.equal(submitted.header.Cookie, 'mp_session=visitor')
  assert.equal(submitted.header['X-MP-Learner'], 'visitor')
  submitted.success({ statusCode: 200, data: signedIn, header: { 'Set-Cookie': 'mp_session=example; HttpOnly; Secure' } })
  await auth
  assert.equal(api.learnerId(), 'student-1')
  return output
}

test('notification opens live reviews, dates use Beijing time and zero is a real mastery value', () => {
  const { launches } = mock()
  assert.ok(config.tabBar.list.some(item => item.pagePath === 'pages/reviews/index'))
  assert.equal(api.requireLogin('reviews'), false)
  assert.equal(launches[0].url, '/pages/login/index?next=reviews')
  assert.equal(api.url('study', { scopeId: 'a/b', pointId: 'a & b' }), '/pages/study/index?scopeId=a%2Fb&pointId=a%20%26%20b')
  assert.equal(api.stamp('2026-12-29T16:03:00.000+00:00'), '2026/12/30 00:03')
  assert.equal(api.percent(0), '0%')
  assert.equal(api.percent(null), '未练习')
})

test('rotates a guest cookie, guards all transfer types and preserves complete SSE text', async () => {
  const { queue } = await login()
  const picture = api.download('/mistakes/abc/image')
  const upload = api.upload('/mistakes/ocr', 'synthetic.jpg', { scopeId: 'a' })
  const answer = api.send('/tutor/ask', { question: '合成提问' })
  for (const item of queue) {
    assert.equal(item.header['X-MP-Client'], 'miniprogram')
    assert.equal(item.header.Cookie, 'mp_session=example')
    assert.equal(item.header['X-MP-Learner'], 'student-1')
  }
  assert.equal(queue[1].header['Content-Type'], undefined)
  assert.equal(queue[1].name, 'file')
  assert.equal(queue[2].header.Accept, 'text/event-stream')
  const stream = 'event: delta\ndata: {"text":"提示"}\n\n'
  queue[0].success({ statusCode: 200, tempFilePath: 'local-image' })
  queue[1].success({ statusCode: 201, data: '{"text":"测试"}' })
  queue[2].success({ statusCode: 200, data: stream })
  assert.deepEqual(await Promise.all([picture, upload, answer]), ['local-image', { text: '测试' }, stream])
  await assert.rejects(api.request('https://invalid.example'), { code: 'INVALID_ADDRESS' })
  await assert.rejects(api.request('/foo/../bar'), { code: 'INVALID_ADDRESS' })
  assert.equal(queue.length, 3)
})

test('session changes abort in-flight work and reject even a late success', async () => {
  const { queue, launches } = await login()
  const results = [api.request('/paths'), api.send('/attempts/submit', { attemptId: 'round' })]
    .map(p => assert.rejects(p, { code: 'SESSION_CHANGED' }))
  queue[0].success({ statusCode: 409, data: { code: 'SESSION_CHANGED', message: '旧会话' } })
  assert.equal(queue[1].aborted, true)
  queue[1].success({ statusCode: 200, data: { attemptId: 'round' } })
  await Promise.all(results)
  assert.equal(api.account(), null)
  assert.equal(launches.length, 1)
  await assert.rejects(api.send('/attempts/submit', {}), { code: 'SESSION_CHANGED' })
  assert.equal(queue.length, 2)
})

test('course denial keeps the session, network interruption never repeats a write, logout clears locally', async () => {
  const { queue } = await login()
  const read = api.request('/courses/other')
  queue.shift().success({ statusCode: 403, data: { code: 'ACCESS_DENIED', message: '越权' } })
  await assert.rejects(read, { code: 'ACCESS_DENIED' })
  assert.equal(api.requireLogin(), true)
  const write = api.send('/attempts/submit', { attemptId: 'round' })
  queue.shift().fail()
  await assert.rejects(write, { code: 'NETWORK_ERROR' })
  assert.equal(queue.length, 0)
  const out = api.logout()
  queue.shift().fail()
  await assert.rejects(out, { code: 'NETWORK_ERROR' })
  assert.equal(api.learnerId(), '')
})
