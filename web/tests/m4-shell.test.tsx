import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import sample from '../../fixtures/m4/web.json'
import origin from '../../fixtures/m4/learning-origin.json'
import { features, route } from '../src/routes'
import { CourseShortcuts, MistakeLink } from '../src/features'
import { StudyCard } from '../src/study/Card'
import { FlagPage } from '../src/study/Flags'
import { Tutor } from '../src/study/Tutor'
import type { Card, Feedback } from '../src/study/types'
import { WorkspaceContext } from '../src/workspace'

const card = sample.card as Card
const feedback = sample.restrictedFeedback as Feedback
const callbacks = { onAnswered: vi.fn(), onReport: vi.fn() }
const workspace = {
  reviews: { value: { items: [] }, loading: false, reload: vi.fn(), error: undefined },
  paths: [], libraries: [], session: { learnerId: 'learner' }, refreshStudy: vi.fn(),
  updatePath: vi.fn(), updateLibrary: vi.fn(), removeLibrary: vi.fn(),
  newPath: vi.fn(), newLibrary: vi.fn(), notify: vi.fn(),
}

test('报告和错题必须登录，授课教师和学生只显示对应的本班入口', () => {
  expect(features.map(f => [f.page, f.requiresAccount])).toEqual([['mistakes', true], ['reports', true]])
  const view = render(<CourseShortcuts course={{ role: 'TEACHER', id: 'A+B' }} />)
  expect(screen.getByRole('link', { name: '班级报告' })).toHaveAttribute('href', '#/reports/A%2BB')
  expect(screen.queryByText('本班错题')).not.toBeInTheDocument()
  view.rerender(<CourseShortcuts course={{ role: 'ASSISTANT', id: 'other' }} />)
  expect(screen.queryAllByRole('link')).toHaveLength(0)
  view.rerender(<CourseShortcuts course={{ role: 'STUDENT', id: 'A+B' }} />)
  expect(screen.queryByText('班级报告')).not.toBeInTheDocument()
  expect(screen.getByText('本班错题')).toHaveAttribute('href', '#/mistakes/A%2BB')
  const report = route(screen.getByText('我的报告').getAttribute('href')!)
  expect(report.query.get('scopeId')).toBe('A+B')
})

test('受限作业交卷后或截止重访可记录错题，只携带本轮作答标识', () => {
  const view = render(<StudyCard {...callbacks} courseId={card.scopeId} card={card} />)
  expect(screen.queryByText('记入错题本')).not.toBeInTheDocument()
  view.rerender(<StudyCard {...callbacks} courseId={card.scopeId} card={card} feedback={feedback} readOnly />)
  expect(screen.getByText(feedback.direction!)).toBeVisible()
  expect(screen.queryByText('正确答案')).not.toBeInTheDocument()
  expect(screen.getByText('记入错题本')).toHaveAttribute('href',
    '#/mistakes/course-a/new?attemptId=student-attempt-1')
  for (const scope of [undefined, 'course-b']) {
    view.rerender(<StudyCard {...callbacks} courseId={scope} card={card} feedback={feedback} />)
    expect(screen.queryByText('记入错题本')).not.toBeInTheDocument()
  }
  view.rerender(<StudyCard {...callbacks} courseId={card.scopeId} card={{ ...card, source: 'SIMILAR' }} feedback={feedback} />)
  expect(screen.queryByText('记入错题本')).not.toBeInTheDocument()
})

test('导师带入只给本班问题编号，不透传题干、回答、作业参数或其他问题标识', async () => {
  const question = { ...origin.question, method: 'NONE', retrieval: 'UNAVAILABLE', citations: [], text: '仅显示提示', status: 'COMPLETE' }
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ items: [
    question, { ...question, questionId: 'other', assignmentId: 'unrelated' },
  ] })))
  const props = {
    ...callbacks, onAnswerReport: vi.fn(), scopeId: card.scopeId,
    point: { id: card.pointId, name: '测试知识点', type: '概念' as const, active: true },
    source: { assignmentId: origin.origin.assignmentId, attemptId: card.attemptId },
  }
  const view = render(<Tutor {...props} courseId={card.scopeId} />)
  const link = await screen.findByRole('link', { name: '把问题记入错题本' })
  expect(link).toHaveAttribute('href', '#/mistakes/course-a/new?questionId=question-a')
  expect(link.closest('article')?.dataset).toMatchObject({
    status: 'COMPLETE', method: 'NONE', retrieval: 'UNAVAILABLE',
  })
  view.rerender(<Tutor {...props} />)
  expect(screen.queryByRole('link', { name: '把问题记入错题本' })).not.toBeInTheDocument()
})

test('来源路径和参数分别编码，恶意分隔符不能追加请求参数', () => {
  render(<MistakeLink courseId="甲/乙" source={{ questionId: 'a+&attemptId=other?#' }} />)
  const target = route(screen.getByRole('link').getAttribute('href')!)
  expect(target).toMatchObject({ page: 'mistakes', id: '甲/乙', section: 'new' })
  expect(Array.from(target.query)).toEqual([['questionId', 'a+&attemptId=other?#']])
})

test('课程同类题可以按服务端授权修订，失权会关闭编辑并清除旧题面', async () => {
  const item = {
    id: 'flag', scopeId: card.scopeId, pointId: card.pointId, scopeName: '测试班', pointName: '调度',
    card: { ...card, source: 'SIMILAR' }, attemptId: card.attemptId, status: 'OPEN', mistakeId: 'm1',
    version: 'v1', reason: '题干有误', createdAt: '2026-12-30T11:00:00Z', quarantined: true, canCorrect: true,
  }
  const user = userEvent.setup()
  const request = vi.fn().mockResolvedValueOnce(Response.json({ items: [item] }))
    .mockResolvedValueOnce(Response.json({ code: 'ANSWER_RESTRICTED', message: '当前暂不可修订。' }, { status: 403 }))
    .mockResolvedValueOnce(Response.json({ items: [{ ...item, card: undefined, canCorrect: false, reason: '暂时隐藏' }] }))
  vi.stubGlobal('fetch', request)
  render(<WorkspaceContext.Provider value={workspace}><FlagPage /></WorkspaceContext.Provider>)
  await user.click(await screen.findByRole('button', { name: '修订题目' }))
  await user.type(screen.getByLabelText('标准答案'), '测试答案')
  await user.type(screen.getByLabelText('解析'), '合成说明')
  await user.click(screen.getByText('保存修订稿'))
  expect(await screen.findByText('当前暂不可修订。')).toBeVisible()
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  expect(screen.queryByText(card.stem)).not.toBeInTheDocument()
  expect(screen.queryByText('修订题目')).not.toBeInTheDocument()
  expect(request.mock.calls[1][0]).toBe('/api/v1/feedback/reports/flag/correct')
})
