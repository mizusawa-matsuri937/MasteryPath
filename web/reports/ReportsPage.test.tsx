import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, test, vi } from 'vitest'
import { bindSession } from '../src/api'
import { route } from '../src/routes'
import type { Classroom, Personal, Scope } from './data'
import { ReportsPage } from './index'

const user = vi.hoisted(() => ({ id: 'first' }))
vi.mock('../src/identity/session', () => ({
  useAccount: () => ({ me: { learnerId: user.id, account: user.id ? { id: user.id } : null } }),
}))

const path: Scope = { id: 'my-path', name: '编译原理', kind: 'PATH', role: 'OWNER' }
const course: Scope = { id: 'student', name: '计算机网络', kind: 'COURSE', role: 'STUDENT' }
const teaching: Scope = { id: 'alpha', name: '操作系统一班', kind: 'COURSE', role: 'TEACHER' }
const directory = { items: [path, course, teaching], today: '2026-12-30' }
const period = { start: '2026-12-01', end: directory.today }
const personal: Personal = {
  scope: path, ...period, status: 'READY',
  gradedCount: 8, streakDays: 42, reviews: { due: 1, completed: 0, rate: 0 },
  points: [
    { pointId: 'p1', name: '词法分析', mastery: 0.4, mastered: true },
    { pointId: 'p2', name: '语法分析', mastery: 0, mastered: false },
  ],
  causes: [],
}
const classroom: Classroom = {
  scope: teaching, ...period, status: 'READY',
  points: [{ pointId: 'p3', name: '进程调度', mastery: 0.44 }],
  causes: [{ name: '概念不清', count: 5 }], topics: [{ name: '其他提问主题（合并）', count: 6 }],
  hidden: { points: false, causes: false, topics: true }, minimum: 5,
}

type Mock = object | Promise<Response>
function mock(...results: Mock[]) {
  const fetcher = vi.fn(async (url: string, _init: RequestInit) => {
    const next = results.shift()
    if (!next) throw new Error('未预期的请求 ' + url)
    return next instanceof Promise || next instanceof Response ? next : Response.json(next)
  })
  vi.stubGlobal('fetch', fetcher)
  return fetcher
}

function deferred() {
  let resolve!: (value: Response) => void
  const promise = new Promise<Response>(finish => { resolve = finish })
  return { promise, resolve }
}

const page = (hash = '#/reports') => <ReportsPage route={route(hash)} />
const button = (name: string) => screen.getByRole('button', { name })
const denied = () => Response.json({ code: 'ACCESS_DENIED', message: '无权访问' }, { status: 403 })
const reportUrl = '/api/v1/reports/personal?scopeId=my-path&start=2026-12-01&end=2026-12-30'

afterEach(() => {
  user.id = 'first'
  bindSession('')
})

test('个人范围按服务端日期默认查询，保留零分、历史阈值与超出期间的连续天数', async () => {
  bindSession('first')
  const fetcher = mock(directory, personal)
  render(page())
  await screen.findByText('词法分析')
  expect(fetcher.mock.calls.map(item => item[0])).toEqual(['/api/v1/reports/scopes', reportUrl])
  expect(new Headers(fetcher.mock.calls[1][1].headers).get('X-MP-Learner')).toBe('first')
  expect(screen.getByRole('combobox', { name: '学习范围' })).toHaveValue(path.id)
  expect(screen.getAllByRole('option')).toHaveLength(2)
  expect(screen.getByText('42')).toHaveTextContent('42天')
  expect(screen.getAllByText('0%')).toHaveLength(2)
  expect(screen.getByText('词法分析').parentElement).toHaveTextContent('已掌握40%')
  expect(screen.getByText('语法分析').parentElement).toHaveTextContent('学习中0%')
  expect(screen.getByText('已完成 0 轮，共到期 1 轮')).toBeVisible()
  expect(screen.getByRole('link', { name: '班级报告' })).toHaveAttribute('href',
    '#/reports/alpha?start=2026-12-01&end=2026-12-30')
  expect(button('导出 PDF')).toBeEnabled()
})

test('无到期轮次不显示比率，本人错因按题计，查询参数不能代选其他账号', async () => {
  const fetcher = mock(directory, {
    ...personal, scope: course, points: [], causes: [{ name: '未归类', count: 1 }],
    reviews: { due: 0, completed: 0, rate: null },
  })
  render(page('#/reports?scopeId=student&learnerId=other'))
  expect(await screen.findByText('暂无到期')).toBeVisible()
  expect(screen.queryByText(/%/)).not.toBeInTheDocument()
  expect(screen.getByText('未归类').parentElement).toHaveTextContent('1 题')
  expect(fetcher.mock.calls[1][0]).toBe(reportUrl.replace('my-path', 'student'))
})

test('自定义日期拒绝越界和倒序，近七天按北京时间含首尾，切换不保留旧建议', async () => {
  const actor = userEvent.setup()
  const fetcher = mock(directory, personal, { status: 'READY', text: '先回看词法规则。' },
    { ...personal, start: '2026-12-24', reviews: { due: 3, completed: 1, rate: 1 / 3 } },
    { ...personal, start: '2026-12-15', end: '2026-12-16', reviews: { due: 1, completed: 1, rate: 1 } })
  render(page())
  await actor.click(await screen.findByRole('button', { name: '生成学习建议' }))
  expect(await screen.findByText('先回看词法规则。')).toBeVisible()
  expect(JSON.parse(String(fetcher.mock.calls[2][1].body))).toEqual({ ...period, scopeId: path.id })
  await actor.click(button('近 7 天'))
  expect(await screen.findByText('33.33%')).toBeVisible()
  expect(screen.queryByText('先回看词法规则。')).not.toBeInTheDocument()
  await actor.click(button('自定义'))
  function setDate(name: string, value: string) { fireEvent.change(screen.getByLabelText(name), { target: { value } }) }
  setDate('开始日期', '1969-12-31')
  await actor.click(button('查看报告'))
  expect(screen.getByRole('alert')).toHaveTextContent('1970')
  setDate('开始日期', '2026-12-15')
  setDate('结束日期', '2026-12-14')
  await actor.click(button('查看报告'))
  expect(screen.getByRole('alert')).toHaveTextContent('开始日期不能晚于结束日期')
  setDate('结束日期', '2027-01-01')
  await actor.click(button('查看报告'))
  expect(screen.getByRole('alert')).toHaveTextContent('今天')
  expect(fetcher).toHaveBeenCalledTimes(4)
  setDate('结束日期', '2026-12-16')
  await actor.click(button('查看报告'))
  expect(await screen.findByText('100%')).toBeVisible()
  expect(fetcher.mock.calls[4][0]).toContain('start=2026-12-15&end=2026-12-16')
})

test('空个人报告与无可用范围分开处理，按需导出，未登录不查询', async () => {
  const fetcher = mock({ items: [], today: directory.today }, directory, { ...personal, status: 'EMPTY' })
  user.id = ''
  const view = render(page())
  expect(screen.getByRole('link', { name: '登录账号' })).toBeVisible()
  expect(fetcher).not.toHaveBeenCalled()
  user.id = 'first'
  view.rerender(page())
  expect(await screen.findByText('暂无可选的学习范围')).toBeVisible()
  expect(fetcher).toHaveBeenCalledOnce()
  user.id = 'second'
  view.rerender(page())
  expect(await screen.findByText('暂无数据')).toBeVisible()
  expect(screen.queryByText('词法分析')).not.toBeInTheDocument()
  expect(button('导出 PDF')).toBeEnabled()
  expect(button('生成学习建议')).toBeDisabled()
})

test.each(['#/reports/student', '#/reports/my-path', '#/reports?scopeId=alpha', '#/reports/unknown'])(
  '无权访问 %s 时不读取报告或展示私有名称', async hash => {
    const fetcher = mock(directory)
    render(page(hash))
    expect(await screen.findByRole('alert')).toHaveTextContent('无权')
    expect(fetcher).toHaveBeenCalledOnce()
    expect(screen.queryByText('编译原理')).not.toBeInTheDocument()
    expect(screen.queryByText('操作系统一班')).not.toBeInTheDocument()
  },
)

test('班级仅有任课教师范围，不呈现个人作答和小样本明细，未生成建议时不调用模型', async () => {
  const actor = userEvent.setup()
  const fetcher = mock(directory, { ...classroom, causes: [...classroom.causes, { name: '四人记录', count: 4 }],
    answers: ['不予披露的答案'], messages: ['不予披露的对话'] }, { status: 'UNAVAILABLE', text: null })
  render(page('#/reports/alpha'))
  expect(await screen.findByText('44%')).toBeVisible()
  expect(screen.getAllByRole('option')).toHaveLength(1)
  expect(screen.getByText('概念不清').parentElement).toHaveTextContent('5 人')
  expect(screen.getByText('其他提问主题（合并）').parentElement).toHaveTextContent('6 人')
  expect(screen.queryByText(/不予披露|四人记录|编译原理|连续学习/)).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '导出 PDF' })).not.toBeInTheDocument()
  expect(fetcher).toHaveBeenCalledTimes(2)
  await actor.click(button('生成教学建议'))
  expect(await screen.findByText(/建议服务暂不可用/)).toBeVisible()
  expect(fetcher.mock.calls[2][0]).toBe('/api/v1/reports/classroom/advice')
  expect(JSON.parse(String(fetcher.mock.calls[2][1].body))).toEqual({ scopeId: 'alpha', ...period })
  expect(screen.getByText('44%')).toBeVisible()
})

test.each([['HIDDEN', '统计项已隐藏'], ['EMPTY', '暂无数据']])('班级 %s 不展示明细、人数、建议或导出', async (status, title) => {
  mock(directory, { ...classroom, status })
  render(page('#/reports/alpha'))
  expect(await screen.findByText(title)).toBeVisible()
  expect(screen.queryByText(/44%|概念不清|进程调度|6 人/)).not.toBeInTheDocument()
  expect(button('生成教学建议')).toBeDisabled()
  expect(screen.queryByRole('button', { name: '导出 PDF' })).not.toBeInTheDocument()
})

test('切换账号或班级后忽略迟到响应，拒绝范围不一致的快照', async () => {
  const old = deferred()
  const fetcher = mock(directory, old.promise, directory, classroom, directory, { ...personal, scope: course })
  const view = render(page())
  await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(2))
  user.id = 'second'
  view.rerender(page('#/reports/alpha'))
  expect(await screen.findByText('44%')).toBeVisible()
  expect(fetcher.mock.calls[1][1].signal?.aborted).toBe(true)
  await act(async () => old.resolve(Response.json(personal)))
  expect(screen.queryByText('词法分析')).not.toBeInTheDocument()
  view.rerender(page())
  expect(await screen.findByRole('alert')).toHaveTextContent('不一致')
  expect(screen.queryByText('词法分析')).not.toBeInTheDocument()
})

test('重新聚焦时任课权限撤销，立即抹去统计与建议', async () => {
  const actor = userEvent.setup()
  mock(directory, classroom, { status: 'READY', text: '对照讲解调度流程。' }, { ...directory, items: [course] })
  render(page('#/reports/alpha'))
  await actor.click(await screen.findByRole('button', { name: '生成教学建议' }))
  await screen.findByText('对照讲解调度流程。')
  act(() => { window.dispatchEvent(new Event('focus')) })
  expect(await screen.findByRole('alert')).toHaveTextContent('无权')
  expect(screen.queryByText(/进程调度|对照讲解调度流程/)).not.toBeInTheDocument()
})

function interceptDownload() {
  const create = vi.fn(() => 'blob:test-document')
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = create
    static revokeObjectURL = vi.fn()
  })
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  return { create, click }
}

test('PDF 下载使用已选范围和当前会话，失败不下载错误页，失权清空报告', async () => {
  const actor = userEvent.setup()
  const { create, click } = interceptDownload()
  const pdf = () => new Response('%PDF-1.7\n', { headers: { 'Content-Type': 'application/pdf' } })
  const fetcher = mock(directory, personal, new Response('error'), pdf(), denied())
  bindSession('first')
  render(page())
  await screen.findByText('词法分析')
  await actor.click(button('导出 PDF'))
  expect(await screen.findByRole('alert')).toHaveTextContent('导出文件无效')
  expect(create).not.toHaveBeenCalled()
  await actor.click(button('导出 PDF'))
  await screen.findByText('已开始下载')
  expect(fetcher.mock.calls[3][0]).toBe(reportUrl.replace('/personal?', '/personal.pdf?'))
  expect(new Headers(fetcher.mock.calls[3][1].headers).get('X-MP-Learner')).toBe('first')
  expect(click).toHaveBeenCalledOnce()
  expect(click.mock.contexts[0]).toHaveProperty('download', '个人学习报告-2026-12-01_2026-12-30.pdf')
  await actor.click(button('导出 PDF'))
  expect(await screen.findByRole('alert')).toHaveTextContent('无权')
  expect(screen.queryByText('词法分析')).not.toBeInTheDocument()
  expect(create).toHaveBeenCalledOnce()
})

test('切换期间取消在途建议与导出，迟到文件不会下载', async () => {
  const actor = userEvent.setup()
  const { click } = interceptDownload()
  const advice = deferred()
  const pdf = deferred()
  const fetcher = mock(directory, personal, advice.promise, pdf.promise, {
    ...personal, start: '2026-12-24', points: [], causes: [{ name: '概念不清', count: 2 }],
  })
  render(page())
  await screen.findByText('词法分析')
  await actor.click(button('生成学习建议'))
  await actor.click(button('导出 PDF'))
  await actor.click(button('近 7 天'))
  expect(await screen.findByText('概念不清')).toBeVisible()
  await act(async () => {
    advice.resolve(Response.json({ status: 'READY', text: '过期建议' }))
    pdf.resolve(new Response('%PDF-1.7\n', { headers: { 'Content-Type': 'application/pdf' } }))
  })
  for (const index of [2, 3]) expect(fetcher.mock.calls[index][1].signal?.aborted).toBe(true)
  expect(click).not.toHaveBeenCalled()
  expect(screen.queryByText('过期建议')).not.toBeInTheDocument()
})

test('超过六个知识点可展开并查看全部掌握度与口径说明', async () => {
  const actor = userEvent.setup()
  const points = Array.from({ length: 8 }, (_, i) => ({ pointId: 'm' + i, name: '知识点' + i, mastery: i / 10 }))
  mock(directory, { ...classroom, points })
  render(page('#/reports/alpha'))
  const chart = await screen.findByRole('region', { name: '知识点平均掌握度' })
  expect(within(chart).getAllByRole('listitem')).toHaveLength(6)
  await actor.click(within(chart).getByRole('button', { name: /展开全部/ }))
  expect(within(chart).getAllByRole('listitem')).toHaveLength(8)
  await actor.click(screen.getByText('统计口径'))
  expect(screen.getByText(/可比细项合并后按人去重/)).toBeVisible()
})
