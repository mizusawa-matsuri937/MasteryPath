import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import { route } from '../src/routes'
import { MistakesPage } from './index'
import { card, course, sample, time } from './samples.testdata'

const state = vi.hoisted(() => ({ refreshStudy: vi.fn(), notify: vi.fn() }))
vi.mock('../src/workspace', () => ({ useWorkspace: () => state }))
const api = vi.fn()
const courses = [{ ...course, role: 'TEACHER', id: 'other' }, course]
const page = (path: string) => <MistakesPage route={route('#/mistakes' + path)} />
const button = (name: string) => screen.getByRole('button', { name })
const ok = (body: unknown) => Response.json(body)
const blocked = () => Response.json({ code: 'ACCESS_DENIED', message: '本班权限已撤销。' }, { status: 403 })

beforeEach(() => {
  vi.stubGlobal('fetch', api.mockReset())
  state.refreshStudy.mockReset()
  state.notify.mockReset()
  api.mockResolvedValueOnce(ok({ items: courses }))
  location.hash = '#/mistakes/os/m1'
})

it('lists only student entries and combines keyword, point and unclassified filters', async () => {
  const user = userEvent.setup()
  api.mockResolvedValueOnce(ok({ items: [
    sample,
    { ...sample, mistakeId: 'm2', pointId: 'p2', pointName: '内存管理', stem: '什么是分页？', cause: null },
    { ...sample, scopeId: 'other', mistakeId: 'hidden', stem: '教师不应看见学生作答' },
  ] }))
  render(page(''))
  await screen.findByText('什么是分页？')
  expect(api.mock.calls[1][0]).toBe('/api/v1/mistakes')
  expect(screen.queryByText('教师不应看见学生作答')).toBeNull()
  expect(screen.getByRole('link', { name: '录入错题' })).toHaveAttribute('href', '#/mistakes/os/new')
  await user.selectOptions(screen.getByLabelText('筛选知识点'), 'p2')
  await user.selectOptions(screen.getByLabelText('筛选错因'), 'NONE')
  expect(screen.queryByText(sample.stem)).toBeNull()
  expect(screen.getByText('什么是分页？').closest('a')).toHaveAttribute('href', '#/mistakes/os/m2')
  await user.type(screen.getByLabelText('搜索错题'), '无匹配')
  expect(screen.getByText('没有符合条件的错题')).toBeVisible()
  await user.click(button('清空筛选'))
  expect(screen.getByText(sample.stem)).toBeVisible()
})

it('rejects a teacher-only route without requesting private records', async () => {
  render(page('/other/m1'))
  expect(await screen.findByRole('alert')).toHaveTextContent('学生身份')
  expect(api).toHaveBeenCalledOnce()
})

it('drops a stale response on route change and clears the record on revoked access', async () => {
  let release!: (r: Response) => void
  api.mockImplementationOnce(() => new Promise<Response>(resolve => { release = resolve }))
    .mockResolvedValueOnce(ok({ items: courses })).mockResolvedValueOnce(ok(sample))
    .mockResolvedValueOnce(blocked())
  const view = render(page('/os/old'))
  await waitFor(() => expect(api).toHaveBeenCalledTimes(2))
  view.rerender(page('/os/m1'))
  await screen.findByText(sample.stem)
  await act(async () => release(ok({ ...sample, mistakeId: 'old', stem: '旧记录' })))
  expect(screen.queryByText('旧记录')).toBeNull()
  await userEvent.setup().click(button('刷新错题'))
  expect(await screen.findByRole('alert')).toHaveTextContent('本班权限已撤销')
  expect(screen.queryByText(sample.stem)).toBeNull()
  expect(screen.queryByText(sample.answer)).toBeNull()
})

it('shows revision snapshots without OCR and requires explicit confirmation before deletion', async () => {
  const user = userEvent.setup()
  api.mockResolvedValueOnce(ok(sample)).mockResolvedValueOnce(new Response(null, { status: 204 }))
  render(page('/os/m1'))
  await user.click(await screen.findByText('修订记录'))
  expect(screen.getByText('旧题干')).toBeVisible()
  await user.click(button('删除'))
  expect(screen.getByRole('dialog')).toHaveTextContent('复习排期会保留')
  await user.click(button('取消'))
  expect(api).toHaveBeenCalledTimes(2)
  await user.click(button('删除'))
  await user.click(button('确认删除'))
  expect(api.mock.calls[2][1].method).toBe('DELETE')
  expect(api.mock.calls[2][0]).toBe('/api/v1/mistakes/m1')
  expect(location.hash).toBe('#/mistakes/os')
})

it('submits the actual attempt once, retains drafts between cards and reloads authoritative counts', async () => {
  const user = userEvent.setup()
  const ai = { ...card, origin: 'AI', attemptId: 't2', cardVersion: 'v2', stem: '另一道练习题' }
  const feedback = { attemptId: card.attemptId, savedAt: time, answer: 'FCFS',
    result: 'correct', mastery: .2, dueAt: null, correctAnswer: 'FCFS', explanation: '调度规则的英文首字母。' }
  api.mockResolvedValueOnce(ok(sample)).mockResolvedValueOnce(ok({ items: [card, ai] }))
    .mockResolvedValueOnce(ok(feedback))
    .mockResolvedValueOnce(ok({ ...sample, round: 4, understoodCount: 3, attempts: [{ card, feedback }, { card: ai, feedback: null }] }))
  render(page('/os/m1'))
  await user.selectOptions(await screen.findByLabelText('练习题数'), '2')
  await user.click(button('练同类题'))
  expect(api.mock.calls[2][0]).toBe('/api/v1/mistakes/m1/similar')
  expect(JSON.parse(api.mock.calls[2][1].body)).toEqual({ count: 2 })
  await user.type(screen.getByLabelText('我的答案'), 'FCFS')
  await user.click(button('第 2 题'))
  expect(within(screen.getByRole('region', { name: '简答题' })).getByText('AI 生成，仅供参考')).toBeVisible()
  expect(screen.getByLabelText('我的答案')).toHaveValue('')
  await user.click(button('第 1 题'))
  expect(screen.getByLabelText('我的答案')).toHaveValue('FCFS')
  await user.click(button('提交答案'))
  expect(JSON.parse(api.mock.calls[3][1].body)).toEqual({ attemptId: 't1', answer: 'FCFS' })
  expect(api.mock.calls[4][0]).toBe('/api/v1/mistakes/m1')
  expect(await screen.findByText('第 4 轮')).toBeVisible()
  expect(screen.getByText('会了 3 次')).toBeVisible()
  expect(screen.getByText(feedback.explanation)).toBeVisible()
  expect(state.refreshStudy).toHaveBeenCalledWith('os')
})

it('retains the source link while filtering restricted attempt feedback on re-entry', async () => {
  const user = userEvent.setup()
  const feedback = { attemptId: card.attemptId, savedAt: time, answer: 'AA',
    result: 'incorrect', mastery: 0, direction: '先比较两种队列。', dueAt: null,
    correctAnswer: '保护答案', explanation: '保护解析' }
  api.mockResolvedValueOnce(ok({ ...sample, restricted: true, assignmentId: 'assignment1',
    attempts: [{ card: { ...card, assignmentId: 'assignment1' }, feedback }] }))
  render(page('/os/m1'))
  expect(await screen.findByRole('link', { name: '查看原作业' })).toHaveAttribute('href', '#/courses/os/assignments/assignment1')
  await user.click(screen.getByRole('button', { name: /先来先服务的缩写/ }))
  expect(screen.getByText(feedback.direction)).toBeVisible()
  expect(screen.queryByText('保护答案')).toBeNull()
  expect(screen.queryByText('保护解析')).toBeNull()
  expect(api).toHaveBeenCalledTimes(2)
})

it('rejects an unrelated batch even when the point is the same and links to materials when empty', async () => {
  const user = userEvent.setup()
  api.mockResolvedValueOnce(ok(sample))
    .mockResolvedValueOnce(ok({ items: [{ ...card, mistakeId: 'other' }] }))
    .mockResolvedValueOnce(ok(sample)).mockResolvedValueOnce(ok({ items: [] }))
  render(page('/os/m1'))
  await user.click(await screen.findByRole('button', { name: '练同类题' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('关联')
  expect(screen.queryByText(card.stem)).toBeNull()
  await user.click(button('练同类题'))
  expect(await screen.findByRole('link', { name: '回看课程资料' })).toHaveAttribute('href', '#/courses/os/libraries')
})

it('reports AI questions and refreshes their live status instead of leaving the old submit button active', async () => {
  const user = userEvent.setup()
  const ai = { ...card, origin: 'AI' }
  api.mockResolvedValueOnce(ok({ ...sample, attempts: [{ card: ai, feedback: null }] }))
    .mockResolvedValueOnce(ok({ quarantined: true }))
    .mockResolvedValueOnce(ok({ ...sample, attempts: [{ card: { ...ai, status: 'REPORTED' }, feedback: null }] }))
  render(page('/os/m1'))
  await user.click(await screen.findByRole('button', { name: '题目报错' }))
  await user.type(screen.getByLabelText('报错原因'), '题干不完整')
  await user.click(button('提交报错'))
  expect(JSON.parse(api.mock.calls[2][1].body)).toEqual({ attemptId: 't1', reason: '题干不完整' })
  expect(api.mock.calls[2][0]).toBe('/api/v1/feedback/report')
  expect(screen.queryByRole('button', { name: '提交答案' })).toBeNull()
  expect(screen.getByRole('link', { name: '报错记录与复核' })).toHaveAttribute('href', '#/flags')
})
