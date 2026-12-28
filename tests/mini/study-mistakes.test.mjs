import test from 'node:test'
import assert from 'node:assert/strict'
import { native, fixture, tap, input, httpError } from './study-harness.mjs'

const { course } = fixture('web')
const { confirmation, question, similar } = fixture('learning-origin')
const { scopeId, pointId, questionId } = question
const { mistakeId } = confirmation
const detail = {
  ...confirmation, scopeId, revision: 1, pointName: '调度算法', canPractice: true,
  restricted: true, history: [], attempts: [], imageId: 'existing',
}
const tree = { chapters: [{ title: '第一章', sections: [
  { title: '调度', points: [{ name: '算法', id: pointId, active: true }] },
] }] }
const catalog = (path, otherwise) => {
  if (path === '/courses') return { items: [course] }
  if (path.endsWith('/catalog')) return tree
  return otherwise()
}
const fileSystem = stat => ({ getFileInfo: p => p.success({ size: stat(p.filePath) }) })
const resolveTicks = () => new Promise(resolve => setImmediate(resolve))

test('denying camera leaves the manual flow and protected question provenance intact; save retries reuse clientId', async () => {
  let saves = 0
  const { page, requests, urls } = native('mistakes', {
    query: { courseId: scopeId, questionId },
    platform: { chooseMedia: options => options.fail({ errMsg: 'denied' }) },
    handle(method, path) {
      return catalog(path, () => {
        if (path === '/mistakes/source') return { ...question, stem: question.question, answer: '', restricted: true }
        if (path === '/mistakes/suggest') return { pointId, cause: '概念不清' }
        if (path === '/mistakes' && !saves++) throw httpError(0, 'NETWORK_ERROR')
        return detail
      })
    },
  })
  await page.onShow()
  assert.equal(page.data.form.stem, question.question)
  page.pick(tap({ source: 'camera' }))
  assert.match(page.data.error, /手动录入/)
  await page.suggest()
  assert.equal(requests.some(r => r.path === '/mistakes/suggest'), false)
  page.field(input('RR', 'answer'))
  page.checked()
  await page.suggest()
  assert.equal(page.data.form.cause, null)
  page.apply()
  assert.equal(page.data.form.cause, '概念不清')
  await page.save()
  await page.save()
  const payloads = requests.filter(r => r.path === '/mistakes').map(r => r.body)
  assert.equal(payloads.length, 2)
  assert.ok(payloads[0].clientId)
  assert.deepEqual(payloads[0], payloads[1])
  assert.equal(payloads[0].questionId, questionId)
  assert.equal(payloads[0].assignmentId, undefined)
  assert.match(urls.at(-1), /mistakeId=mistake-1/)
})

test('size is checked before upload, JPEG re-encoded until at most two million bytes', async () => {
  const { pageLib, requests } = native(null, { platform: {
    getFileSystemManager: () => fileSystem(path => path === '48' ? 2000000 : 2000001),
    getImageInfo: p => p.success({ type: 'jpeg' }),
    compressImage: p => p.success({ tempFilePath: String(p.quality) }),
  } })
  const photos = pageLib('mistakes', 'photo')
  assert.equal(await photos.prepare({}, 'original'), '48')
  await assert.rejects(photos.recognize(scopeId, 'original'), /2 MB/)
  assert.deepEqual(requests, [])
})
test('oversized PNG takes the canvas path for iOS and scales without distortion', async () => {
  const draw = []
  const canvas = {
    createImage: () => ({ set src(_) { this.onload() } }),
    getContext: () => ({ fillRect() {}, drawImage: (img, x, y, w, h) => draw.push([w, h]) }),
  }
  const { pageLib } = native(null, { platform: {
    getImageInfo: p => p.success({ type: 'png', width: 4096, height: 2048 }),
    getFileSystemManager: () => fileSystem(path => path === 's.jpg' ? 999000 : 5555555),
    createSelectorQuery: () => ({
      in() { return this }, select() { return this }, fields() { return this }, exec(fn) { fn([{ node: canvas }]) },
    }),
    canvasToTempFilePath: p => p.success({ tempFilePath: 's.jpg' }),
  } })
  assert.equal(await pageLib('mistakes', 'photo').prepare({}, 'large.png'), 's.jpg')
  assert.deepEqual(draw, [[2048, 1024]])
})
test('OCR timeout keeps photo, manual answer and edits; late result can attach image only', async () => {
  let resolve
  const { page, scheduled, requests } = native('mistakes', {
    query: { courseId: scopeId, mode: 'new', pointId },
    platform: {
      getFileSystemManager: () => fileSystem(() => 500),
      getImageInfo: p => p.success({ type: 'png' }),
      chooseMedia: p => p.success({ tempFiles: [{ tempFilePath: 'camera.png' }] }),
    },
    handle: (method, path) => catalog(path, () => new Promise(r => { resolve = r })),
  })
  await page.onShow()
  page.field(input('题干', 'stem'))
  page.field(input('原答', 'answer'))
  page.pick(tap({ source: 'album' }))
  await resolveTicks()
  assert.equal(requests.some(r => r.method === 'UPLOAD'), false)
  const saving = page.ocr()
  await resolveTicks()
  assert.equal(requests.at(-1).method, 'UPLOAD')
  assert.equal(scheduled[0].delay, 5000)
  scheduled[0].fn()
  await saving
  assert.equal(page.data.form.photo, 'camera.png')
  assert.equal(page.data.form.answer, '原答')
  assert.match(page.data.form.notice, /手动/)
  page.field(input('人工更正', 'stem'))
  resolve({ code: 'OK', text: '迟到的文字', imageId: 'stored' })
  await resolveTicks()
  assert.equal(page.data.form.stem, '人工更正')
  assert.equal(page.data.form.imageId, 'stored')
})
test('editing keeps revision and prior source on the server; cross-client conflict keeps draft, never re-runs OCR', async () => {
  const { page, requests } = native('mistakes', {
    query: { courseId: scopeId, mistakeId, mode: 'edit' },
    handle: (method, path) => catalog(path, () => {
      if (method === 'PUT') throw httpError(409, 'REVISION_CONFLICT')
      return detail
    }),
  })
  await page.onShow()
  page.field(input('修订内容', 'stem'))
  page.checked()
  page.cause(input(4))
  await page.save()
  assert.equal(page.data.conflict, true)
  assert.equal(page.data.form.stem, '修订内容')
  assert.deepEqual(requests.at(-1).body, {
    pointId, stem: '修订内容', answer: 'RR', cause: '审题不清', revision: 1,
  })
  assert.equal(requests.some(r => r.method === 'UPLOAD'), false)
})
test('similar cards use the same attempts after navigating back; notices preserve teacher priority and AI origin', async () => {
  const teacher = { ...similar, origin: 'TEACHER', kind: 'SHORT', stem: '教师题', status: 'ACTIVE' }
  const ai = { ...teacher, origin: 'AI', stem: '生成题', attemptId: 'ai-2' }
  const state = { ...detail }
  const { page, requests } = native('similar', { query: { mistakeId }, handle(method) {
    if (method === 'GET') return state
    state.attempts = [{ card: ai }, { card: teacher }]
    return { items: [teacher, ai], notice: '共两道' }
  } })
  await page.onShow()
  page.choose(tap({ count: 3 }))
  await page.start()
  assert.deepEqual(requests.find(r => r.method === 'POST').body, { count: 3 })
  assert.deepEqual(page.data.items.map(row => row.origin), ['教师题库', 'AI 生成，仅供参考'])
  page.onHide()
  state.round = 2
  state.attempts[1].feedback = { result: 'correct' }
  await page.onShow()
  assert.equal(page.data.round, 2)
  assert.equal(page.data.items[0].status, '回答正确')
  assert.equal(requests.filter(r => r.method === 'POST').length, 1)
})

for (const leave of ['hide', 'change']) {
  test('a pending file check cannot bind the old photo to another session: ' + leave, async () => {
    let finish
    const { page, requests, user } = native('mistakes', {
      query: { courseId: scopeId, mode: 'new' },
      platform: { getFileSystemManager: () => ({ getFileInfo: ({ success }) => { finish = success } }) },
      handle: (method, path) => catalog(path, () => { throw new Error('unexpected upload') }),
    })
    await page.onShow()
    page.update({ photo: 'private.jpg', canUpload: true })
    const pending = page.ocr()
    if (leave === 'hide') page.onHide()
    else user('s2')
    finish({ size: 1600 })
    await pending
    assert.equal(requests.some(r => r.method === 'UPLOAD'), false)
  })
}

test('the five-second OCR budget includes file metadata latency and prohibits starting a late upload', async () => {
  let finish
  const { pageLib, scheduled, requests } = native(null, {
    platform: { getFileSystemManager: () => ({ getFileInfo: ({ success }) => { finish = success } }) },
  })
  const waiting = pageLib('mistakes', 'photo').recognize(scopeId, 'pending.jpg', () => true, () => {})
  assert.equal(scheduled[0].delay, 5000)
  scheduled[0].fn()
  assert.equal((await waiting).code, 'OCR_TIMEOUT')
  finish({ size: 135 })
  await resolveTicks()
  assert.deepEqual(requests, [])
})
