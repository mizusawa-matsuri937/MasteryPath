import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import { Classroom, type ClassroomCourse } from '../src/classroom'
import type { TaskDetail } from '../src/classroom/tasks'
import type { Card, Feedback } from '../src/study/types'

const teacher: ClassroomCourse = { id: 'course-a', name: '操作系统', role: 'TEACHER', term: '秋' }
const student: ClassroomCourse = { ...teacher, role: 'STUDENT' }
const props = { tab: 'assignments' as const, onProgress: vi.fn() }
const card: Card = {
  source: 'ASSIGNMENT', origin: 'TEACHER', scopeId: 'course-a', pointId: 'p1', cardVersion: 'v1',
  kind: 'SHORT', stem: '先到先服务的缩写？', options: [], attemptId: 'round-a', assignmentId: 'a',
}
const feedback: Feedback = {
  attemptId: 'round-a', answer: 'RR', direction: '从算法英文单词考虑。', result: 'incorrect', mastery: 0,
  dueAt: '2026-12-30T20:10:00+08:00',
}
const now = '2026-12-30T20:00:00+08:00'
const later = '2026-12-31T20:00:00+08:00'
const task: TaskDetail = {
  id: 'a', title: '调度练习', scopeId: 'course-a', status: 'OPEN', hintMode: true, cardCount: 1,
  answeredCount: 1, canExtend: false, canSubmit: true, startsAt: '2026-12-30T18:00:00+08:00',
  serverNow: now, deadline: later,
  extensions: [{ previousDeadline: now, deadline: later, changedAt: '2026-12-30T19:50:00+08:00' }],
  cards: [{ ...card, card, feedback, pointName: '调度', canExplain: false }],
}
const mock = vi.fn()
const button = (name: string) => screen.getByRole('button', { name })
beforeEach(() => {
  mock.mockReset()
  vi.stubGlobal('fetch', mock)
})

it('checks the course role before any attempt to read assignments or the question bank', () => {
  const view = render(<Classroom {...props} course={{ ...teacher, role: 'ASSISTANT' }} />)
  expect(screen.getByRole('alert')).toHaveTextContent('无权访问')
  view.rerender(<Classroom {...props} course={student} tab="bank" />)
  expect(screen.getByRole('alert')).toHaveTextContent('无权访问')
  expect(mock).not.toHaveBeenCalled()
})

it('reads the latest deadline before showing explanations and never submits a closed assignment', async () => {
  const user = userEvent.setup()
  mock.mockResolvedValueOnce(Response.json(task))
    .mockResolvedValueOnce(Response.json({ ...task, serverNow: later, status: 'CLOSED', canSubmit: false,
      cards: [{ ...task.cards[0], canExplain: true, feedback: { ...feedback, correctAnswer: 'FCFS' } }] }))
  render(<Classroom {...props} course={student} detailId="a" />)
  expect(await screen.findByText('已延期 1 次')).toBeVisible()
  expect(screen.getByText(feedback.direction!)).toBeVisible()
  expect(screen.queryByText('FCFS')).toBeNull()
  expect(button('再练一次')).toBeEnabled()
  expect(screen.getByRole('link', { name: '向导师提问' }))
    .toHaveAttribute('href', '#/courses/course-a/learn/p1/tutor?assignmentId=a&attemptId=round-a')
  await user.click(button('刷新作业详情'))
  expect(await screen.findByText('FCFS')).toBeVisible()
  expect(screen.queryByText('再练一次')).toBeNull()
  expect(screen.queryByText('提交答案')).toBeNull()
  expect(mock).toHaveBeenCalledTimes(2)
})

it('never shows an attempt from another assignment even when its version and point match', async () => {
  mock.mockResolvedValueOnce(Response.json({ ...task, cards: [
    { ...task.cards[0], card: { ...card, assignmentId: 'other' } },
  ] }))
  render(<Classroom {...props} course={student} detailId="a" />)
  expect(await screen.findByRole('alert')).toHaveTextContent('无法核验题卡归属')
  expect(screen.queryByText(feedback.answer)).toBeNull()
})

it('publishes only after confirmation and expresses both dates in Beijing time', async () => {
  const user = userEvent.setup()
  mock.mockResolvedValueOnce(Response.json({ items: [], serverNow: now }))
    .mockResolvedValueOnce(Response.json({ items: [{ ...task.cards[0], active: true }] }))
    .mockResolvedValueOnce(Response.json(task, { status: 201 }))
    .mockResolvedValueOnce(Response.json({ items: [task], serverNow: now }))
  render(<Classroom {...props} course={teacher} />)
  await screen.findByText('本班暂未发布作业。')
  await user.click(button('发布作业'))
  const dialog = within(screen.getByRole('dialog'))
  expect(dialog.getByLabelText('提示模式')).toBeChecked()
  await user.type(dialog.getByLabelText('作业名称'), '调度练习')
  await user.click(dialog.getByText(card.stem))
  await user.click(button('核对作业'))
  expect(mock).toHaveBeenCalledTimes(2)
  await user.click(button('确认发布'))
  expect(mock.mock.calls[2][0]).toBe('/api/v1/courses/course-a/assignments')
  expect(JSON.parse(mock.mock.calls[2][1].body)).toEqual({
    title: '调度练习', startsAt: now, deadline: '2027-01-06T20:00:00+08:00', hintMode: true, cardVersions: ['v1'],
  })
})

it('keeps the previous deadline and the edited value when an extension fails', async () => {
  const user = userEvent.setup()
  mock.mockResolvedValueOnce(Response.json({ ...task, canExtend: true, canSubmit: false }))
    .mockResolvedValueOnce(Response.json({ code: 'STORAGE_UNAVAILABLE', message: '保存失败' }, { status: 503 }))
  render(<Classroom {...props} course={teacher} detailId="a" />)
  await user.click(await screen.findByRole('button', { name: '延期' }))
  await user.click(button('确认延期'))
  expect(screen.getByRole('alert')).toHaveTextContent('保存失败')
  expect(screen.getByText(/当前截止/)).toHaveTextContent('2026/12/31 20:00')
  expect(screen.getByLabelText('新截止时间')).toHaveValue('2027-01-01T20:00')
  expect(JSON.parse(mock.mock.calls[1][1].body)).toEqual({ deadline: '2027-01-01T20:00:00+08:00' })
})

it('discards a late response after leaving the authorized course', async () => {
  let finish!: (r: Response) => void
  mock.mockReturnValueOnce(new Promise(r => { finish = r }))
    .mockResolvedValueOnce(Response.json({ message: '身份失效' }, { status: 403 }))
  const view = render(<Classroom {...props} course={student} detailId="a" />)
  view.rerender(<Classroom {...props} course={{ ...student, id: 'other' }} detailId="b" />)
  await act(async () => finish(Response.json(task)))
  expect(await screen.findByRole('alert')).toHaveTextContent('当前课程不可访问')
  expect(screen.queryByText(task.title)).toBeNull()
  expect(screen.queryByText(feedback.answer)).toBeNull()
})

it('keeps separate unsent answers while switching questions and drops them after losing permission', async () => {
  const user = userEvent.setup()
  const second = { ...card, attemptId: 'round-b', cardVersion: 'v2', stem: '轮转调度的缩写？' }
  const draftTask = { ...task, answeredCount: 0, cardCount: 2, cards: [card, second].map((item, index) => ({
    ...item, card: item, feedback: null, pointName: '调度' + index, canExplain: false,
  })) }
  mock.mockImplementation(async () => Response.json(draftTask))
  const view = render(<Classroom {...props} course={student} detailId="a" />)
  const answer = () => screen.findByRole('textbox', { name: '我的答案' })
  const navigation = () => within(screen.getByRole('navigation', { name: '作业题目' })).getAllByRole('button')
  await user.type(await answer(), 'FCFS')
  await user.click(navigation()[1])
  expect(await answer()).toHaveValue('')
  await user.type(await answer(), 'RR')
  await user.click(navigation()[0])
  expect(await answer()).toHaveValue('FCFS')
  await user.click(navigation()[1])
  expect(await answer()).toHaveValue('RR')
  mock.mockResolvedValueOnce(Response.json({ message: '身份失效' }, { status: 403 }))
  await user.click(button('刷新作业详情'))
  expect(await screen.findByRole('alert')).toHaveTextContent('当前课程不可访问')
  expect(screen.queryByRole('textbox')).toBeNull()
  await act(async () => { window.dispatchEvent(new Event('focus')) })
  expect(await answer()).toHaveValue('')
  await user.click(navigation()[0])
  expect(await answer()).toHaveValue('')
  await user.type(await answer(), '新草稿')
  view.rerender(<Classroom {...props} course={{ ...student, role: 'ASSISTANT' }} detailId="a" />)
  view.rerender(<Classroom {...props} course={student} detailId="a" />)
  expect(await answer()).toHaveValue('')
})
