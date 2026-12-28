import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import { CourseCatalog } from '../src/classroom/Catalog'
import type { ClassroomCourse } from '../src/classroom/common'

const course: ClassroomCourse = { id: 'os', role: 'TEACHER', name: '操作系统', term: '2026 秋' }
const point = { id: 'scheduling', name: '进程调度', type: '流程', active: true }
const catalog = { revision: 2, chapters: [
  { id: 'c1', title: '进程管理', sections: [
    { id: 's1', title: '处理器调度', points: [{ ...point, mastery: 0, mastered: false, dueAt: null, roundId: null }] },
  ] },
] }
const handler = vi.fn()
const button = (name: string) => screen.getByRole('button', { name })
beforeEach(() => {
  handler.mockReset()
  vi.stubGlobal('fetch', handler)
})

it('gives a student only personal learning routes and preserves zero mastery', async () => {
  handler.mockResolvedValueOnce(Response.json(catalog))
  render(<CourseCatalog course={{ ...course, role: 'STUDENT' }} onProgress={vi.fn()} />)
  expect(await screen.findByRole('link', { name: '开始学习 进程调度' })).toHaveAttribute('href', '#/courses/os/learn/scheduling/tutor')
  expect(screen.getByText('0%')).toBeVisible()
  expect(screen.queryByText('编辑目录')).toBeNull()
  expect(screen.queryByText('从课件导入')).toBeNull()
})

it('previews imported chapters without saving until confirmed and drops computed fields', async () => {
  const user = userEvent.setup()
  const progress = vi.fn()
  handler.mockResolvedValueOnce(Response.json({ revision: 1, chapters: [] }))
    .mockResolvedValueOnce(Response.json(catalog)).mockResolvedValueOnce(Response.json(catalog))
    .mockResolvedValueOnce(Response.json(catalog))
  render(<CourseCatalog course={{ ...course, role: 'ASSISTANT' }} onProgress={progress} />)
  await user.click(await screen.findByRole('button', { name: '从课件导入' }))
  await user.type(screen.getByRole('textbox', { name: /课件目录/ }), '章 / 节 / 点')
  await user.click(button('预览草稿'))
  expect(handler.mock.calls[1][0]).toBe('/api/v1/courses/os/catalog/preview')
  expect(handler).toHaveBeenCalledTimes(2)
  const name = screen.getByLabelText('知识点 1.1.1 名称')
  await user.clear(name)
  await user.type(name, '轮转调度')
  await user.click(button('确认保存'))
  const [url, request] = handler.mock.calls[2]
  expect(url).toBe('/api/v1/courses/os/catalog')
  expect(request.method).toBe('PUT')
  expect(JSON.parse(request.body).chapters[0].sections[0].points[0]).toEqual({ ...point, name: '轮转调度' })
  expect(progress).toHaveBeenCalledTimes(1)
})

it('retains stable IDs, warns on deactivation and preserves edits after an active-assignment conflict', async () => {
  const user = userEvent.setup()
  handler.mockResolvedValueOnce(Response.json(catalog))
    .mockResolvedValueOnce(Response.json({ code: 'POINT_IN_USE', message: '有效作业正在引用。' }, { status: 409 }))
  render(<CourseCatalog course={course} onProgress={vi.fn()} />)
  await user.click(await screen.findByRole('button', { name: '编辑目录' }))
  await user.click(button('停用知识点 1.1.1'))
  const confirm = screen.getByRole('dialog', { name: /停用/ })
  expect(confirm).toHaveTextContent('撤销该点的当前复习排期')
  await user.click(within(confirm).getByRole('button', { name: '确认停用' }))
  await user.click(button('确认保存'))
  expect(screen.getByRole('alert')).toHaveTextContent('有效作业正在引用')
  expect(screen.getByLabelText('知识点 1.1.1 名称')).toBeDisabled()
  expect(JSON.parse(handler.mock.calls[1][1].body).chapters[0].sections[0].points[0])
    .toEqual({ ...point, active: false })
  await user.click(button('恢复知识点 1.1.1'))
  expect(screen.getByLabelText('知识点 1.1.1 名称')).toBeEnabled()
})
