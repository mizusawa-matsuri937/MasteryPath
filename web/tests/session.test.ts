import { afterEach, expect, test, vi } from 'vitest'
import { bindSession, request, send, transport } from '../src/api'
import { route } from '../src/routes'

afterEach(() => {
  bindSession('')
  vi.unstubAllGlobals()
})

test('a session switch rejects a response already in flight, even when transport ignores abort', async () => {
  let finish!: (response: Response) => void
  const fetcher = vi.fn().mockReturnValueOnce(new Promise<Response>(resolve => { finish = resolve }))
  vi.stubGlobal('fetch', fetcher)
  bindSession('old')
  const pending = send('/courses', { name: '计算机网络' })
  const init = fetcher.mock.calls[0][1]
  expect(init.headers.get('X-MP-Learner')).toBe('old')
  expect(init.headers.get('Content-Type')).toBe('application/json')
  bindSession('new')
  expect(init.signal.aborted).toBe(true)
  finish(Response.json({ id: 'legacy-course' }))
  await expect(pending).rejects.toMatchObject({ name: 'AbortError' })
})

test('form and streaming routes both bind the displayed learner, without creating a multipart boundary', async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json({})).mockResolvedValueOnce(new Response('notice'))
  vi.stubGlobal('fetch', fetcher)
  bindSession('current')
  await send('/teacher-applications', new FormData())
  expect(fetcher.mock.calls[0][1].headers.has('Content-Type')).toBe(false)
  await transport('/tutor/ask', { method: 'POST', headers: { 'X-MP-Learner': 'wrong' } }, res => res.text())
  for (const [, init] of fetcher.mock.calls) expect(init.headers.get('X-MP-Learner')).toBe('current')
})

test('a failed password stays local while a session conflict triggers the revocation handler', async () => {
  const lost = vi.fn()
  window.addEventListener('mp:access', lost)
  vi.stubGlobal('fetch', vi.fn()
    .mockResolvedValueOnce(Response.json({ code: 'INVALID_CREDENTIALS' }, { status: 401 }))
    .mockResolvedValueOnce(Response.json({ code: 'SESSION_CHANGED' }, { status: 409 })))
  try {
    await expect(send('/auth/login')).rejects.toMatchObject({ code: 'INVALID_CREDENTIALS' })
    expect(lost).not.toHaveBeenCalled()
    await expect(request('/auth/me')).rejects.toMatchObject({ code: 'SESSION_CHANGED' })
    expect(lost).toHaveBeenCalledTimes(1)
  } finally { window.removeEventListener('mp:access', lost) }
})

test('route holds the original assignment and distinguishes the course tab from the learner tab', () => {
  const course = route('#/courses/math/learn/point%201/coach?assignmentId=unit2&attemptId=first')
  expect(course).toMatchObject({ page: 'courses', id: 'math', section: 'learn', item: 'point 1', tab: 'coach' })
  expect(course.query.get('assignmentId')).toBe('unit2')
  expect(course.query.get('attemptId')).toBe('first')
  expect(route('#/learn/private/point/practice').tab).toBe('practice')
  expect(route('#/courses/%FA').page).toBe('invalid')
})
