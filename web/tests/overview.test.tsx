import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import { MapOverview } from '../src/paths/MapOverview'
import type { Path } from '../src/model'

const path: Path = {
  id: 'operating-systems', topic: '操作系统', revision: 1, goal: '', libraryIds: [],
  modules: [
    { id: 'process', title: '进程', points: [
      { id: 'p1', name: '调度', type: '概念', active: true },
      { id: 'p2', name: '原理', type: '记忆', active: false },
    ] },
    { id: 'queue', title: '队列', points: [] },
    { id: 'file', title: '存储', points: [
      { id: 'p3', name: '索引', type: '设计', active: true },
    ] },
  ]
}

it('keeps the module hierarchy and inactive points visible without activating them', async () => {
  const user = userEvent.setup()
  const onSelect = vi.fn()
  const { rerender } = render(<MapOverview path={path} selectedId="p1" onSelect={onSelect} />)
  expect(screen.getByText('操作系统')).toBeInTheDocument()
  expect(screen.getByRole('list', { name: '队列' })).toHaveTextContent('暂无知识点')
  const disabled = screen.getByRole('button', { name: /原理.*已停用/ })
  expect(disabled).toBeDisabled()
  await user.click(disabled)
  expect(onSelect).not.toHaveBeenCalled()
  const last = screen.getByRole('button', { name: /索引/ })
  await user.click(last)
  expect(onSelect).toHaveBeenLastCalledWith(path.modules[2].points[0])
  rerender(<MapOverview path={path} selectedId="p3" onSelect={onSelect} />)
  expect(last).toHaveAttribute('aria-pressed', 'true')
  expect(screen.getByRole('button', { name: /调度/ })).toHaveAttribute('aria-pressed', 'false')
})

it('operates as one tab stop and skips inactive and empty branches', async () => {
  const user = userEvent.setup()
  const onSelect = vi.fn()
  render(<MapOverview path={path} selectedId="p1" onSelect={onSelect} />)
  const first = screen.getByRole('button', { name: /调度/ })
  const last = screen.getByRole('button', { name: /索引/ })
  expect(first.tabIndex).toBe(0)
  expect(last.tabIndex).toBe(-1)
  await user.click(screen.getByRole('button', { name: '定位当前点' }))
  expect(first).toHaveFocus()
  await user.keyboard('{ArrowDown}')
  expect(last).toHaveFocus()
  await user.keyboard('{Home}')
  expect(first).toHaveFocus()
  await user.keyboard('{End}')
  expect(last).toHaveFocus()
  expect(onSelect.mock.calls.map(([p]) => p.id)).toEqual(['p3', 'p1', 'p3'])
})

it('bounds zoom and preserves the entire path title for an empty map', async () => {
  const user = userEvent.setup()
  const topic = '知识与应用'.repeat(24)
  render(<MapOverview path={{ ...path, topic, modules: [] }} onSelect={vi.fn()} />)
  expect(screen.getByText(topic)).toBeInTheDocument()
  expect(screen.getByText('暂无模块')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '定位当前点' })).toBeDisabled()
  const more = screen.getByRole('button', { name: '放大地图' })
  await user.tripleClick(more)
  expect(more).toBeDisabled()
  expect(screen.getByText('150%')).toBeVisible()
  const less = screen.getByRole('button', { name: '缩小地图' })
  await user.tripleClick(less)
  await user.dblClick(less)
  expect(less).toBeDisabled()
  await user.click(screen.getByRole('button', { name: '重置缩放' }))
  expect(screen.getByText('100%')).toBeVisible()
})
