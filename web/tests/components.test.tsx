import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import fixture from '../../fixtures/m1.json'
import { Editor } from '../src/paths/Editor'
import { Metadata } from '../src/paths/Home'
import { WorkspaceContext } from '../src/workspace'
import type { Path } from '../src/model'

const path = fixture.http.saved.body as Path
const workspace = {
  reviews: { value: { items: [] }, loading: false, reload: vi.fn(), error: undefined },
  refreshStudy: vi.fn(), paths: [path], libraries: fixture.http.libraries.body.items,
  session: { learnerId: 'a' },
  updatePath: vi.fn(), updateLibrary: vi.fn(), removeLibrary: vi.fn(),
  newLibrary: vi.fn(), newPath: vi.fn(), notify: vi.fn(),
}

test('confirmed deactivation only edits the draft until save and includes the stable id', async () => {
  const user = userEvent.setup()
  const deactivated = structuredClone(path)
  deactivated.modules[0].points[0].active = false
  deactivated.revision = 3
  const fetcher = vi.fn().mockResolvedValue(Response.json(deactivated))
  vi.stubGlobal('fetch', fetcher)
  render(<WorkspaceContext.Provider value={workspace}>
    <Editor mode="map" path={path} onClose={vi.fn()} />
  </WorkspaceContext.Provider>)
  const deactivate = screen.getByRole('button', { name: '停用知识点 1.1' })
  await user.click(deactivate)
  const confirmation = screen.getByRole('dialog', { name: '停用“进程调度”？' })
  expect(confirmation).toHaveTextContent('撤销当前复习排期')
  await user.click(within(confirmation).getByText('取消'))
  expect(screen.getByLabelText('知识点 1.1 名称')).toBeEnabled()
  await user.click(deactivate)
  await user.click(screen.getByText('确认停用'))
  expect(screen.getByLabelText('知识点 1.1 名称')).toBeDisabled()
  expect(fetcher).not.toHaveBeenCalled()
  await user.click(screen.getByText('保存修改'))
  expect(fetcher).toHaveBeenCalledTimes(1)
  expect(JSON.parse(fetcher.mock.calls[0][1].body).modules).toEqual(deactivated.modules)
  expect(workspace.updatePath).toHaveBeenCalledWith(deactivated)
})

test('failed save keeps reordered modules and points, including renamed original', async () => {
  const user = userEvent.setup()
  const current = structuredClone(path)
  current.modules[0].points.push({ id: 'new', name: '队列', type: '流程', active: true })
  current.modules.push({ id: 'm2', title: '存储', points: [] })
  const fetcher = vi.fn().mockResolvedValue(Response.json({ code: 'STORAGE_UNAVAILABLE', message: '写入失败' }, { status: 503 }))
  vi.stubGlobal('fetch', fetcher)
  render(<WorkspaceContext.Provider value={workspace}>
    <Editor mode="map" path={current} onClose={vi.fn()} />
  </WorkspaceContext.Provider>)
  await user.type(screen.getByLabelText('知识点 1.1 名称'), '原理')
  await user.click(screen.getByRole('button', { name: '下移知识点 1.1' }))
  await user.click(screen.getByRole('button', { name: '下移模块 1' }))
  await user.click(screen.getByText('保存修改'))
  expect(await screen.findByRole('alert')).toHaveTextContent('写入失败')
  expect(screen.getByLabelText('知识点 2.2 名称')).toHaveValue('进程调度原理')
  const modules = JSON.parse(fetcher.mock.calls[0][1].body).modules
  expect(modules[0]).toEqual({ id: 'm2', title: '存储', points: [] })
  expect(modules[1].points[1]).toMatchObject({ id: 'point-a', name: '进程调度原理' })
})

test('link editor checks a newly created library and never writes on cancel', async () => {
  const user = userEvent.setup()
  const fetcher = vi.fn()
  vi.stubGlobal('fetch', fetcher)
  const onClose = vi.fn()
  render(<WorkspaceContext.Provider value={workspace}>
    <Editor mode="libraries" path={{ ...path, libraryIds: [] }} addedLibrary="lib-a" onClose={onClose} />
  </WorkspaceContext.Provider>)
  expect(screen.getByRole('checkbox', { name: '我的讲义' })).toBeChecked()
  await user.click(screen.getByText('取消'))
  expect(onClose).toHaveBeenCalledTimes(1)
  expect(fetcher).not.toHaveBeenCalled()
})

test('metadata lets the learner remove an unavailable link without losing the topic', async () => {
  const user = userEvent.setup()
  const onChange = vi.fn()
  render(<WorkspaceContext.Provider value={workspace}>
    <Metadata value={{ topic: '测试', goal: '', libraryIds: ['removed','lib-a'] }} onChange={onChange} />
  </WorkspaceContext.Provider>)
  await user.click(screen.getByText('移除不可用的关联'))
  expect(onChange).toHaveBeenCalledWith({ topic: '测试', goal: '', libraryIds: ['lib-a'] })
})
