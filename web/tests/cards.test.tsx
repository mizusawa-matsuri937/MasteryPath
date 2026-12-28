import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import fixture from '../../fixtures/m2/assessment.json'
import { StudyCard } from '../src/study/Card'
import { Practice } from '../src/study/Practice'
import type { Card, Feedback } from '../src/study/types'

const single: Card = { ...fixture.publicCard, source: 'TUTOR', kind: 'SINGLE', runId: undefined }
const short: Card = { ...single, kind: 'SHORT', stem: '先到先服务的英文缩写', options: [] }
const saved: Feedback = { ...fixture.feedback, result: 'incorrect', savedAt: fixture.clock.savedAt }
const callbacks = { onAnswered: vi.fn(), onReport: vi.fn() }
const practice = { ...callbacks, scopeId: 'path-a', pointId: 'point-a', pointName: '调度', canCreateSelf: true }
const fetchMock = vi.fn()
const response = (value: unknown, status = 200) => Response.json(value, { status })
const button = (name: string | RegExp) => screen.getByRole('button', { name })
const field = (name: string) => screen.getByRole('textbox', { name })
const body = (index: number) => JSON.parse(fetchMock.mock.calls[index][1].body)

beforeEach(() => {
  vi.clearAllMocks()
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => vi.unstubAllGlobals())

it('requires a choice, submits only its label, and renders the original Beijing snapshot', async () => {
  const user = userEvent.setup()
  fetchMock.mockResolvedValueOnce(response(saved))
  render(<StudyCard card={single} {...callbacks} />)
  expect(screen.queryByText('正确答案')).not.toBeInTheDocument()
  await user.click(button('提交答案'))
  expect(screen.getByRole('alert')).toHaveTextContent('请选择一个选项')
  expect(fetchMock).not.toHaveBeenCalled()
  await user.click(screen.getByRole('radio', { name: /阻塞/ }))
  await user.click(button('提交答案'))
  expect(await screen.findByText('回答错误')).toBeVisible()
  expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/attempts/submit')
  expect(body(0)).toEqual(fixture.submit)
  expect(callbacks.onAnswered).toHaveBeenCalledExactlyOnceWith(saved)
  expect(screen.getByText('60%')).toBeVisible()
  expect(screen.getByText(/19:10/)).toBeVisible()
  expect(screen.getByText(saved.explanation!)).toBeVisible()
  expect(screen.queryByRole('button', { name: '再练一次' })).not.toBeInTheDocument()
})

it('does not send blank input or repeat a post while the first write is pending', async () => {
  let finish!: (value: Response) => void
  fetchMock.mockReturnValueOnce(new Promise(r => { finish = r }))
  const user = userEvent.setup()
  render(<StudyCard card={short} {...callbacks} />)
  await user.type(field('我的答案'), '   ')
  await user.click(button('提交答案'))
  expect(fetchMock).not.toHaveBeenCalled()
  await user.type(field('我的答案'), 'FCFS')
  const form = button('提交答案').closest('form')!
  fireEvent.submit(form)
  fireEvent.submit(form)
  expect(button('正在提交…')).toBeDisabled()
  expect(field('我的答案')).toBeDisabled()
  expect(fetchMock).toHaveBeenCalledTimes(1)
  await act(async () => finish(response({ ...saved, answer: 'FCFS', result: 'correct', mastery: 0.8 })))
  expect(screen.getByText('回答正确')).toBeVisible()
  expect(screen.getByText('80%')).toBeVisible()
})

it('recovers a lost response by GET without submitting a second answer', async () => {
  const user = userEvent.setup()
  fetchMock.mockRejectedValueOnce(new TypeError('offline')).mockResolvedValueOnce(response({ card: short, feedback: saved }))
  render(<StudyCard card={short} {...callbacks} />)
  await user.type(field('我的答案'), 'B')
  await user.click(button('提交答案'))
  expect(field('我的答案')).toHaveValue('B')
  await user.click(button('取回结果'))
  expect(fetchMock.mock.calls[1][0]).toBe('/api/v1/attempts/attempt-1')
  expect(fetchMock.mock.calls[1][1].body).toBeUndefined()
  expect(callbacks.onAnswered).toHaveBeenCalledExactlyOnceWith(saved)
  expect(fetchMock).toHaveBeenCalledTimes(2)
})

it('replays exactly the same ID and answer after an unavailable write', async () => {
  const user = userEvent.setup()
  fetchMock.mockResolvedValueOnce(response({ code: 'STORAGE_UNAVAILABLE' }, 503)).mockResolvedValueOnce(response(saved))
  render(<StudyCard card={short} {...callbacks} />)
  await user.type(field('我的答案'), 'B')
  await user.click(button('提交答案'))
  expect(field('我的答案')).toBeDisabled()
  await user.click(button('重新提交'))
  expect(body(1)).toEqual(body(0))
  expect(callbacks.onAnswered).toHaveBeenCalledExactlyOnceWith(saved)
})

it('locks conflicting submissions and opens a fresh attempt only when requested', async () => {
  const user = userEvent.setup()
  const retry = { ...short, attemptId: 'new' }
  fetchMock.mockResolvedValueOnce(response({ code: 'ATTEMPT_CONFLICT' }, 409))
    .mockResolvedValueOnce(response({ card: short, feedback: saved }))
    .mockResolvedValueOnce(response(retry, 201))
    .mockResolvedValueOnce(response({ ...saved, attemptId: 'new', answer: 'A' }))
  render(<StudyCard card={short} allowRetry {...callbacks} />)
  await user.type(field('我的答案'), 'A')
  await user.click(button('提交答案'))
  expect(screen.getByRole('alert')).toHaveTextContent('已有其他答案')
  expect(screen.queryByRole('button', { name: '提交答案' })).not.toBeInTheDocument()
  await user.click(button('取回结果'))
  expect(screen.getByText('B')).toBeVisible()
  await user.click(button('再练一次'))
  expect(fetchMock.mock.calls[2][0]).toBe('/api/v1/attempts/attempt-1/retry')
  expect(field('我的答案')).toHaveValue('')
  await user.type(field('我的答案'), 'A')
  await user.click(button('提交答案'))
  expect(body(3)).toEqual({ attemptId: 'new', answer: 'A' })
})

it('displays ungraded answers with an authorized reference but no grade or reschedule', () => {
  render(<StudyCard card={{ ...short, kind: 'OPEN' }} feedback={{ ...saved, result: 'ungraded' }} {...callbacks} />)
  expect(screen.getByRole('status')).toHaveTextContent('未判分')
  expect(screen.getByRole('status')).toHaveTextContent('本次未更新掌握度和复习时间')
  expect(screen.getByText('参考答案')).toBeVisible()
  expect(screen.queryByText('60%')).not.toBeInTheDocument()
  expect(screen.queryByText(/19:10/)).not.toBeInTheDocument()
  expect(callbacks.onAnswered).not.toHaveBeenCalled()
})

it('distinguishes zero mastery and absent explanations, without filling in a restricted answer', () => {
  const masked = { ...saved, correctAnswer: undefined, explanation: undefined, mastery: 0 }
  render(<StudyCard card={short} feedback={masked} allowRetry readOnly {...callbacks} />)
  expect(screen.getByText('0%')).toBeVisible()
  expect(screen.queryByText('正确答案')).not.toBeInTheDocument()
  expect(screen.queryByText('解析')).not.toBeInTheDocument()
  expect(screen.getByText(saved.direction!)).toBeVisible()
  expect(screen.queryByRole('button', { name: '再练一次' })).not.toBeInTheDocument()
})

it('keeps reported and retired cards out of play and identifies reports by attempt', async () => {
  const user = userEvent.setup()
  const view = render(<StudyCard card={single} allowRetry {...callbacks} />)
  await user.click(button('题目报错'))
  expect(callbacks.onReport).toHaveBeenCalledExactlyOnceWith(single.attemptId)
  for (const status of ['REPORTED', 'RETIRED'] as const) {
    view.rerender(<StudyCard card={{ ...single, status }} feedback={saved} allowRetry {...callbacks} />)
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
    expect(screen.getAllByRole('radio').every(radio => radio.hasAttribute('disabled') || radio.matches(':disabled'))).toBe(true)
  }
})

it('discards a late response after the selected attempt changes', async () => {
  let finish!: (value: Response) => void
  fetchMock.mockReturnValueOnce(new Promise(r => { finish = r }))
  const user = userEvent.setup()
  const view = render(<StudyCard card={short} {...callbacks} />)
  await user.type(field('我的答案'), 'B')
  await user.click(button('提交答案'))
  view.rerender(<StudyCard card={{ ...short, attemptId: 'different' }} {...callbacks} />)
  await act(async () => finish(response(saved)))
  expect(callbacks.onAnswered).not.toHaveBeenCalled()
  expect(field('我的答案')).toHaveValue('')
  expect(screen.queryByText('回答错误')).not.toBeInTheDocument()
})

it('renders formula text without interpreting markup in a prompt or answer', () => {
  const { container } = render(<StudyCard card={{ ...short, stem: '求 $x^2$ <img src=x>' }}
    feedback={{ ...saved, correctAnswer: '$x^2$', answer: '<script>q()</script>' }} {...callbacks} />)
  expect(container.querySelectorAll('.katex')).toHaveLength(2)
  expect(container.querySelector('script, img')).toBeNull()
  expect(screen.getByText('<script>q()</script>')).toBeVisible()
})

it('reads attempts once, preserves completed results, and routes pending coach cards back to the coach', async () => {
  const user = userEvent.setup()
  const pending = { ...single, source: 'COACH', attemptId: 'coach' }
  fetchMock.mockResolvedValueOnce(response({ items: [
    { card: short, feedback: saved }, { card: pending, feedback: null },
  ] }))
  render(<Practice {...practice} />)
  await user.click(await screen.findByRole('button', { name: /先到先服务/ }))
  expect(screen.getByText('正确答案')).toBeVisible()
  expect(button('再练一次')).toBeVisible()
  await user.click(button(/调度器从/))
  expect(screen.getByText(/请回到学习教练/)).toBeVisible()
  expect(screen.queryByRole('button', { name: '提交答案' })).not.toBeInTheDocument()
  expect(fetchMock).toHaveBeenCalledTimes(1)
  expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/attempts?scopeId=path-a&pointId=point-a')
})

it('creates a private self-test from the M1 example after generation fails and hides its answer until saved', async () => {
  const user = userEvent.setup()
  const { request: fields } = fixture.selfCard
  const card = { ...short, source: 'SELF', stem: fields.stem }
  fetchMock.mockResolvedValueOnce(response({ items: [] }))
    .mockResolvedValueOnce(response({ code: 'MODEL_UNAVAILABLE', message: '模型暂不可用。' }, 503))
    .mockResolvedValueOnce(response(card, 201))
    .mockResolvedValueOnce(response({ items: [{ card, feedback: null }] }))
  render(<Practice {...practice} />)
  await user.selectOptions(screen.getByRole('combobox', { name: '题型' }), 'SHORT')
  await user.click(button('生成题卡'))
  expect(body(1)).toEqual({ scopeId: 'path-a', pointId: 'point-a', kind: 'SHORT' })
  expect(screen.getByRole('alert')).toHaveTextContent('模型暂不可用')
  await user.click(button('自建自测卡'))
  const dialog = within(screen.getByRole('dialog'))
  await user.type(dialog.getByRole('textbox', { name: '题干' }), fields.stem)
  await user.type(field('标准答案'), fields.correctAnswer)
  await user.type(field('解析'), fields.explanation)
  await user.click(button('创建并练习'))
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  expect(fetchMock.mock.calls[2][0]).toBe('/api/v1/paths/path-a/cards')
  expect(body(2)).toEqual(fields)
  expect(screen.queryByText('FCFS')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '题目报错' })).not.toBeInTheDocument()
  expect(field('我的答案')).toHaveValue('')
})

it('never shows private self-tests in other scopes and ignores stale generated cards after navigation', async () => {
  let finish!: (value: Response) => void
  const user = userEvent.setup()
  fetchMock.mockResolvedValueOnce(response({ items: [] }))
    .mockReturnValueOnce(new Promise(r => { finish = r }))
    .mockResolvedValueOnce(response({ items: [] }))
  const view = render(<Practice {...practice} canCreateSelf={false} />)
  expect(screen.queryByRole('button', { name: '自建自测卡' })).toBeNull()
  await user.click(button('生成题卡'))
  expect(button('正在出题…')).toBeDisabled()
  view.rerender(<Practice {...practice} pointId="different" pointName="内存" />)
  await act(async () => finish(response(single, 201)))
  expect(screen.queryByText(single.stem)).not.toBeInTheDocument()
  expect(screen.getByText('内存')).toBeVisible()
  expect(fetchMock).toHaveBeenCalledTimes(3)
})

it('forbids resubmitting or showing content once the server denies access', async () => {
  const user = userEvent.setup()
  fetchMock.mockResolvedValueOnce(response({ code: 'ACCESS_DENIED', message: '拒绝访问' }, 403))
  render(<StudyCard card={short} {...callbacks} />)
  await user.type(field('我的答案'), 'B')
  await user.click(button('提交答案'))
  expect(screen.queryByText(short.stem)).not.toBeInTheDocument()
  expect(screen.queryByRole('button')).not.toBeInTheDocument()
  expect(screen.getByRole('alert')).toHaveTextContent('题卡当前不可访问')
})

it('refreshes the selected result and clears every old detail on revoked access', async () => {
  const user = userEvent.setup()
  const original = { card: short, feedback: saved }
  const partial = { ...saved, correctAnswer: undefined, explanation: undefined }
  fetchMock.mockResolvedValueOnce(response({ items: [original] }))
    .mockResolvedValueOnce(response({ items: [{ card: short, feedback: partial }] }))
    .mockResolvedValueOnce(response({ code: 'ACCESS_DENIED' }, 403))
  render(<Practice {...practice} canCreateSelf={false} />)
  await user.click(await screen.findByRole('button', { name: /先到先服务/ }))
  expect(screen.getByText(saved.explanation!)).toBeVisible()
  await user.click(button('刷新记录'))
  expect(screen.queryByText(saved.explanation!)).toBeNull()
  expect(screen.getByText(saved.direction!)).toBeVisible()
  await user.click(button('刷新记录'))
  expect(screen.getByRole('alert')).toHaveTextContent('题卡当前不可访问')
  expect(screen.queryByText(saved.direction!)).toBeNull()
  expect(screen.queryByText(short.stem)).toBeNull()
})

it('marks a teacher source without offering the AI suspension action', () => {
  const card: Card = { ...single, origin: 'TEACHER' }
  render(<StudyCard card={card} {...callbacks} />)
  expect(screen.getByText('教师题库')).toBeVisible()
  expect(screen.queryByText(/AI 生成/)).toBeNull()
  expect(screen.queryByRole('button', { name: '题目报错' })).toBeNull()
})

it('preserves the saved result if the follow-up progress refresh fails', async () => {
  const user = userEvent.setup()
  fetchMock.mockResolvedValueOnce(response(saved))
  render(<StudyCard card={short} {...callbacks} onAnswered={() => { throw new Error('offline') }} />)
  await user.type(field('我的答案'), 'B')
  await user.click(button('提交答案'))
  expect(screen.getByText('回答错误')).toBeVisible()
  expect(screen.getByText(/同步失败/)).toBeVisible()
  expect(screen.queryByRole('button', { name: '重新提交' })).toBeNull()
})

it('keeps the retired original locked while offering only the newly verified version', async () => {
  const user = userEvent.setup()
  const old = { card: { ...short, status: 'RETIRED' }, feedback: saved }
  const fresh = { ...short, status: 'ACTIVE', cardVersion: 'corrected-version', attemptId: 'new-attempt', stem: '已修订的题干' }
  fetchMock.mockResolvedValueOnce(response({ items: [old] }))
    .mockResolvedValueOnce(response(fresh, 201))
    .mockResolvedValueOnce(response({ items: [{ card: fresh, feedback: null }, old] }))
  render(<Practice {...practice} />)
  await user.click(await screen.findByRole('button', { name: /先到先服务/ }))
  expect(screen.getByText('本轮保存时')).toBeVisible()
  expect(screen.queryByRole('button', { name: '提交答案' })).toBeNull()
  await user.click(button('练习修订版'))
  await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3))
  expect(fetchMock.mock.calls[1][0]).toBe('/api/v1/attempts/attempt-1/retry')
  expect(screen.getByRole('textbox', { name: '我的答案' })).toHaveValue('')
  expect(screen.queryByText('本轮保存时')).toBeNull()
  expect(screen.queryByText('练习修订版')).toBeNull()
})

it.each(['ACTIVE', 'RETIRED'] as const)('allows %s coach history to issue a separate graded retry without advancing the old run', async status => {
  const user = userEvent.setup()
  const original: Card = { ...short, source: 'COACH', runId: 'old-run', status }
  const old = { card: original, feedback: status === 'ACTIVE' ? saved : null }
  const fresh: Card = { ...original, status: 'ACTIVE', attemptId: 'separate', parentAttemptId: original.attemptId,
    cardVersion: status === 'ACTIVE' ? original.cardVersion : 'fixed-v2' }
  const feedback: Feedback = { ...saved, attemptId: fresh.attemptId, answer: 'FCFS', result: 'correct' }
  fetchMock.mockResolvedValueOnce(response({ items: [old] }))
    .mockResolvedValueOnce(response(fresh, 201))
    .mockResolvedValueOnce(response({ items: [{ card: fresh, feedback: null }, old] }))
    .mockResolvedValueOnce(response(feedback))
    .mockResolvedValueOnce(response({ items: [{ card: fresh, feedback }, old] }))
  render(<Practice {...practice} />)
  await user.click(await screen.findByRole('button', { name: /先到先服务/ }))
  expect(screen.queryByRole('button', { name: '提交答案' })).toBeNull()
  await user.click(button(status === 'ACTIVE' ? '再练一次' : '练习修订版'))
  await user.type(field('我的答案'), 'FCFS')
  await user.click(button('提交答案'))
  expect(callbacks.onAnswered).toHaveBeenCalledExactlyOnceWith(feedback)
  expect(body(3)).toEqual({ attemptId: 'separate', answer: 'FCFS' })
  expect(fetchMock.mock.calls.map(call => call[0])).toEqual([
    '/api/v1/attempts?scopeId=path-a&pointId=point-a', '/api/v1/attempts/attempt-1/retry',
    '/api/v1/attempts?scopeId=path-a&pointId=point-a', '/api/v1/attempts/submit',
    '/api/v1/attempts?scopeId=path-a&pointId=point-a',
  ])
})

it('keeps assignment drafts separate until submission and clears the map on access loss', async () => {
  const user = userEvent.setup()
  const drafts = new Map<string,string>()
  const other = { ...single, attemptId: 'other' }
  const view = render(<StudyCard card={short} drafts={drafts} {...callbacks} />)
  await user.type(field('我的答案'), 'FCFS')
  view.rerender(<StudyCard card={other} drafts={drafts} {...callbacks} />)
  await user.click(screen.getByRole('radio', { name: /阻塞/ }))
  view.rerender(<StudyCard card={short} drafts={drafts} {...callbacks} />)
  expect(field('我的答案')).toHaveValue('FCFS')
  fetchMock.mockResolvedValueOnce(response(saved))
  await user.click(button('提交答案'))
  expect(drafts.has(short.attemptId)).toBe(false)
  view.rerender(<StudyCard card={other} drafts={drafts} {...callbacks} />)
  expect(screen.getByRole('radio', { name: /阻塞/ })).toBeChecked()
  fetchMock.mockResolvedValueOnce(response({ code:'ACCESS_DENIED' },403))
  await user.click(button('提交答案'))
  expect(drafts.size).toBe(0)
})
