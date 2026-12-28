import test from 'node:test'
import assert from 'node:assert/strict'
import { native, fixture, tap, input } from './study-harness.mjs'

const { question } = fixture('learning-origin')
const { scopeId, pointId, attemptId, assignmentId } = question
const frame = (name, value) => 'event: ' + name + '\r\ndata: ' + JSON.stringify(value) + '\r\n\r\n'
const start = frame('start', { questionId: 'q1', pointId })
const delta = frame('delta', { text: '不得使用未核验的内容' })
const done = frame('done', { status: 'COMPLETE', answerId: 'a1' })
function chat(response, prior = []) {
  let history = prior
  return native('chat', {
    query: { scopeId, pointId, attemptId, assignmentId, scopeType: 'course' },
    handle(method, path) {
      if (path.endsWith('/catalog')) return { chapters: [{ title: '进程', sections: [
        { title: '调度', points: [{ id: pointId, active: true, name: '先到先服务' }] },
      ] }] }
      if (path === '/tutor/history') return { items: history }
      if (path === '/tutor/ask') {
        history = [{ ...question, status: 'COMPLETE', citations: [], text: '只给方向', notice: '提示模式' }]
        return response
      }
      if (path.startsWith('/tutor/citations/')) return { citationId: 'citation', chunkId: 'c', versionId: 'other', text: '错版' }
      throw new Error('Unexpected request')
    },
  })
}
test('a successful stream displays only the newly authorized saved answer and preserves provenance', async () => {
  const { page, requests, urls } = chat(start + delta + done)
  await page.onShow()
  page.type(input('为什么？'))
  await page.ask(tap({}))
  assert.deepEqual(requests.find(r => r.method === 'POST').body, { scopeId, pointId, attemptId, assignmentId, question: '为什么？' })
  assert.equal(page.data.turns[0].text, '只给方向')
  assert.equal(page.data.text, '')
  page.mistake(tap({ id: question.questionId }))
  assert.match(urls[0], /questionId=question-a/)
  assert.doesNotMatch(urls[0], /RR|%E5/)
})
test('incomplete stream keeps the typed question and discards all partial text', async () => {
  const { page } = chat(start + delta)
  await page.onShow()
  page.type(input('为什么？'))
  await page.ask(tap({}))
  assert.match(page.data.error, /中断/)
  assert.equal(page.data.text, '为什么？')
  assert.deepEqual(page.data.turns, [])
})
test('revoked stream clears cached history instead of exposing prior results', async () => {
  const { page } = chat(start + delta + frame('error', { code: 'ANSWER_RESTRICTED' }),
    [{ ...question, status: 'COMPLETE', text: '不应保留', citations: [] }])
  await page.onShow()
  page.type(input('问题'))
  await page.ask(tap({}))
  assert.equal(page.data.blocked, true)
  assert.equal(page.data.turns.length, 0)
  assert.equal(page.draft.text, undefined)
})
test('mismatched citation version stays closed, interrupted resend uses original context', async () => {
  const { page, requests } = chat(start + done, [
    { ...question, status: 'INCOMPLETE' },
    { ...question, questionId: 'another', status: 'COMPLETE', citations: [
      { number: 1, citationId: 'citation', versionId: 'v1', chunkId: 'c', name: '讲义', versionNumber: 1, page: 8 },
    ] },
  ])
  await page.onShow()
  await page.cite(tap({ index: 0, number: 1 }))
  assert.equal(page.data.citation, null)
  assert.equal(page.data.error, '来源不可用。')
  await page.ask(tap({ retry: question.questionId }))
  assert.deepEqual(requests.find(r => r.method === 'POST').body,
    { scopeId, pointId, attemptId, assignmentId, question: question.question, retryOf: question.questionId })
})
