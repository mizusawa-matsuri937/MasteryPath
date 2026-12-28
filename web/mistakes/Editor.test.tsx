import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import { Editor } from './Editor'
import { parseSource } from './model'
import { catalog, course, sample } from './samples.testdata'

const fetcher = vi.fn()
const button = (name: string) => screen.getByRole('button', { name })
const form = (name: string) => screen.getByLabelText(name)
const posted = (index: number) => JSON.parse(fetcher.mock.calls[index][1].body)
const photo = () => new File(['synthetic'], 'sample.jpg', { type: 'image/jpeg' })
const failure = (message: string, code = 'UNAVAILABLE', status = 503) => Response.json({ message, code }, { status })

beforeEach(() => {
  vi.stubGlobal('fetch', fetcher.mockReset())
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = () => 'blob:local'
    static revokeObjectURL = vi.fn()
  })
  fetcher.mockResolvedValueOnce(Response.json(catalog))
  location.hash = '#/mistakes/os/new'
})

it('requests suggestions only after proofreading and permits manual corrections and empty cause', async () => {
  const user = userEvent.setup()
  render(<Editor course={course} />)
  await user.type(await screen.findByLabelText('题干'), '手工题干')
  await user.type(form('我的作答'), '手工作答')
  expect(fetcher).toHaveBeenCalledOnce()
  fetcher.mockResolvedValueOnce(Response.json({ pointId: 'p2', cause: '计算失误', notice: null }))
  await user.click(button('已校对，推荐分类'))
  expect(fetcher.mock.calls[1][0]).toBe('/api/v1/mistakes/suggest')
  expect(posted(1)).toEqual({ scopeId: 'os', stem: '手工题干', answer: '手工作答' })
  expect(form('知识点')).toHaveValue('p2')
  expect(form('计算失误')).toBeChecked()
  expect(screen.queryByText(/下架知识点/)).toBeNull()
  await user.selectOptions(form('知识点'), 'p1')
  await user.click(form('暂不归类'))
  fetcher.mockResolvedValueOnce(failure('保存中断')).mockResolvedValueOnce(Response.json(sample))
  await user.click(button('确认保存'))
  expect(await screen.findByRole('alert')).toHaveTextContent('保存中断')
  expect(form('知识点')).toHaveValue('p1')
  await user.click(button('确认保存'))
  expect(posted(2)).toEqual({
    scopeId: 'os', stem: '手工题干', answer: '手工作答', pointId: 'p1', cause: null, clientId: expect.any(String),
  })
  expect(posted(2)).toEqual(posted(3))
  expect(location.hash).toBe('#/mistakes/os/m1')
})

it('fills an empty stem from OCR, keeps typed text on a second recognition and saves the retained photo', async () => {
  const user = userEvent.setup()
  render(<Editor course={course} />)
  await user.upload(await screen.findByLabelText('上传题图'), photo())
  expect(fetcher).toHaveBeenCalledOnce()
  fetcher.mockResolvedValueOnce(Response.json({ imageId: 'img1', text: '识别草稿', code: 'OK', notice: null }))
  await user.click(button('识别题图'))
  expect(form('题干')).toHaveValue('识别草稿')
  await user.type(form('题干'), '已校对')
  await user.type(form('我的作答'), '原答案')
  fetcher.mockResolvedValueOnce(Response.json({ imageId: 'img2', text: '', code: 'OCR_TIMEOUT', notice: '识别超时，请手填。' }))
  await user.click(button('重新识别'))
  expect(screen.getByRole('status')).toHaveTextContent('识别超时')
  expect(form('题干')).toHaveValue('识别草稿已校对')
  expect(form('我的作答')).toHaveValue('原答案')
  expect(screen.getByAltText('错题原图')).toBeInTheDocument()
  await user.click(button('手动分类'))
  await user.selectOptions(form('知识点'), 'p1')
  fetcher.mockResolvedValueOnce(Response.json(sample))
  await user.click(button('确认保存'))
  expect(posted(3)).toMatchObject({ imageId: 'img2', stem: '识别草稿已校对', answer: '原答案', cause: null })
})

it('imports from the authorized question, keeps source IDs and falls back when recommendations fail', async () => {
  const user = userEvent.setup()
  const original = {
    scopeId: 'os', questionId: 'q1', pointId: 'p1', assignmentId: 'hw', attemptId: 'a',
    restricted: true, stem: '已经核验的问题', answer: '原作答',
  }
  fetcher.mockResolvedValueOnce(Response.json(original))
    .mockResolvedValueOnce(failure('暂不可用')).mockResolvedValueOnce(Response.json(sample))
  render(<Editor course={course} source={{ questionId: 'q1' }} />)
  expect(await screen.findByLabelText('题干')).toHaveValue(original.stem)
  expect(fetcher.mock.calls[1][0]).toBe('/api/v1/mistakes/source?scopeId=os&questionId=q1')
  expect(screen.getByText(/原作业仍限制解析/)).toBeVisible()
  expect(screen.queryByLabelText('上传题图')).toBeNull()
  await user.click(button('已校对，推荐分类'))
  expect(screen.getByRole('status')).toHaveTextContent('手动选择')
  await user.click(button('确认保存'))
  expect(posted(3)).toEqual({
    scopeId: 'os', questionId: 'q1', pointId: 'p1', stem: original.stem, answer: '原作答',
    cause: null, clientId: expect.any(String),
  })
})

it('rejects mixed source IDs and ignores caller-provided question text', async () => {
  expect(parseSource(new URLSearchParams('questionId=q&attemptId=a'))).toBeNull()
  expect(parseSource(new URLSearchParams('questionId=a&questionId=b'))).toBeNull()
  expect(parseSource(new URLSearchParams('attemptId=a&answer=private&assignmentId=x'))).toEqual({ attemptId: 'a' })
  fetcher.mockResolvedValueOnce(Response.json({ scopeId: 'wrong', attemptId: 'a', stem: '其他班题干' }))
  render(<Editor course={course} source={{ attemptId: 'a' }} />)
  expect(await screen.findByRole('alert')).toHaveTextContent('不一致')
  expect(screen.queryByText('其他班题干')).toBeNull()
})

it('does not replace a newer edit or resubmit the source when revisions conflict', async () => {
  const user = userEvent.setup()
  const saved = vi.fn()
  render(<Editor course={course} existing={{ ...sample, questionId: 'q1' }} saved={saved}/>)
  await user.type(await screen.findByLabelText('题干'), '更正')
  await user.click(button('手动分类'))
  fetcher.mockResolvedValueOnce(failure('已被其他设备更正', 'REVISION_CONFLICT', 409))
  await user.click(button('保存更正'))
  expect(fetcher.mock.calls[1][1].method).toBe('PUT')
  expect(posted(1)).toEqual({
    stem: sample.stem + '更正', answer: sample.answer, revision: sample.revision,
    pointId: sample.pointId, cause: sample.cause,
  })
  expect(screen.getByRole('alert')).toHaveTextContent('其他设备')
  expect(button('保存更正')).toBeDisabled()
  await user.click(button('放弃本次修改，读取最新版本'))
  expect(saved).toHaveBeenCalledOnce()
})

it('allows a correction to retain its existing inactive point without offering it to new entries', async () => {
  const user = userEvent.setup()
  const existing = { ...sample, pointId: 'old', pointName: '下架知识点', canPractice: false }
  const saved = vi.fn()
  fetcher.mockResolvedValueOnce(Response.json(existing))
  render(<Editor course={course} existing={existing} saved={saved} />)
  await user.type(await screen.findByLabelText('我的作答'), '补记')
  await user.click(button('手动分类'))
  expect(form('知识点')).toHaveValue('old')
  expect(screen.getByText(/保留原分类/)).toBeInTheDocument()
  await user.click(button('保存更正'))
  expect(posted(1)).toMatchObject({ pointId: 'old', answer: existing.answer + '补记' })
  expect(saved).toHaveBeenCalledOnce()
})

it('never reuses the manual classification control as a submit button for an existing entry', async () => {
  const user = userEvent.setup()
  const saved = vi.fn()
  const existing = { ...sample, revision: 2 }
  render(<Editor course={course} existing={existing} saved={saved} />)
  await screen.findByLabelText('题干')
  for (const changeAgain of [true, false]) {
    const manual = button('手动分类')
    await user.click(manual)
    expect(button('保存更正')).not.toBe(manual)
    expect(manual).toHaveAttribute('type', 'button')
    expect(fetcher).toHaveBeenCalledTimes(1)
    expect(saved).not.toHaveBeenCalled()
    if (changeAgain) await user.click(button('返回校对'))
  }
  fetcher.mockResolvedValueOnce(Response.json({ ...existing, revision: 3 }))
  await user.click(button('保存更正'))
  expect(posted(1).revision).toBe(2)
  expect(saved).toHaveBeenCalledOnce()
})
