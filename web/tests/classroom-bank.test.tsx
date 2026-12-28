import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import { Bank } from '../src/classroom/Bank'

const catalog = { revision: 4, chapters: [
  { id: 'c1', title: '进程', sections: [
    { id: 's1', title: '调度', points: [{ id: 'p1', name: '轮转', active: true }] },
  ] },
] }
const sample = {
  kind: 'SHORT', stem: '时间片轮转的英文缩写？', correctAnswer: 'RR',
  options: [], explanation: null, direction: null, pointId: 'p1',
}
const card = { ...sample, cardVersion: 'v1', pointName: '轮转', active: true }
const handler = vi.fn()
const button = (name: string) => screen.getByRole('button', { name })
const file = () => new File(['synthetic'], '题库.xlsx', { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' })
const preview = { items: [{ ...card, row: 2 }], valid: true, errors: [], previewId: 'preview-ok' }

beforeEach(() => {
  handler.mockReset()
  vi.stubGlobal('fetch', handler)
  handler.mockResolvedValueOnce(Response.json({ items: [card] })).mockResolvedValueOnce(Response.json(catalog))
})

it('shows all row errors, clears a stale preview on file change and sends only a validated preview ID', async () => {
  const user = userEvent.setup()
  handler.mockResolvedValueOnce(Response.json({
    valid: false, items: [], errors: [{ row: 3, message: '选项重复' }, { row: 18, message: '知识点无效' }], previewId: null,
  })).mockResolvedValueOnce(Response.json(preview)).mockResolvedValueOnce(Response.json(preview))
    .mockResolvedValueOnce(Response.json({ items: [card] })).mockResolvedValueOnce(Response.json({ items: [card] }))
    .mockResolvedValueOnce(Response.json(catalog))
  render(<Bank id="os" />)
  await user.click(await screen.findByRole('button', { name: '导入 Excel' }))
  await user.click(screen.getByText('查询本班知识点标识'))
  expect(screen.getByLabelText('知识点标识')).toHaveValue('p1')
  const input = screen.getByLabelText('Excel 文件')
  await user.upload(input, file())
  await user.click(button('校验并预览'))
  expect(screen.getByRole('alert')).toHaveTextContent('第 3 行 选项重复')
  expect(screen.getByRole('alert')).toHaveTextContent('第 18 行 知识点无效')
  expect(screen.queryByText('确认导入')).toBeNull()
  expect(handler.mock.calls[2][0]).toBe('/api/v1/courses/os/bank/preview')
  expect(handler.mock.calls[2][1].body.get('file').name).toBe('题库.xlsx')
  await user.upload(input, file())
  await user.click(button('校验并预览'))
  expect(button('确认导入')).toBeEnabled()
  await user.upload(input, file())
  expect(screen.queryByText('确认导入')).toBeNull()
  await user.click(button('校验并预览'))
  await user.click(button('确认导入'))
  expect(handler.mock.calls[5][0]).toBe('/api/v1/courses/os/bank/confirm')
  expect(JSON.parse(handler.mock.calls[5][1].body)).toEqual({ previewId: 'preview-ok' })
  expect(await screen.findByText('已导入 1 道题。')).toBeVisible()
})

it('previews a revision and writes a new version referencing the old ID', async () => {
  const user = userEvent.setup()
  handler.mockResolvedValueOnce(Response.json({ ...card, cardVersion: 'v2' }))
    .mockResolvedValueOnce(Response.json({ items: [card] })).mockResolvedValueOnce(Response.json(catalog))
  render(<Bank id="os" />)
  await user.click(await screen.findByText(card.stem))
  await user.click(button('修订题目'))
  await user.type(screen.getByLabelText('解析'), 'Round Robin')
  await user.click(button('预览题目'))
  expect(handler).toHaveBeenCalledTimes(2)
  await user.click(button('确认保存'))
  expect(handler.mock.calls[2][0]).toBe('/api/v1/courses/os/bank/v1')
  expect(handler.mock.calls[2][1].method).toBe('PUT')
  expect(JSON.parse(handler.mock.calls[2][1].body)).toEqual({ ...sample, explanation: 'Round Robin' })
})

it('requires a unique valid choice before showing the preview', async () => {
  const user = userEvent.setup()
  render(<Bank id="os" />)
  await user.click(await screen.findByRole('button', { name: '新建题目' }))
  await user.type(screen.getByLabelText('题干'), '哪一项描述进程？')
  for (const label of ['A', 'B']) await user.type(screen.getByLabelText('选项 ' + label), '运行')
  await user.selectOptions(screen.getByRole('combobox', { name: '正确答案' }), 'A')
  await user.click(button('预览题目'))
  expect(screen.getByRole('alert')).toHaveTextContent('至少两个不同选项')
  expect(handler).toHaveBeenCalledTimes(2)
})
