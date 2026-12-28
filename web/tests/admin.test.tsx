import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { AdminPage } from '../src/admin'

const person = { username: 'demo-review', displayName: '测试教员' }
const application = {
  ...person, id: 'first+one', accountId: 'candidate', submittedAt: '2026-12-28T06:12:33Z', status: 'PENDING',
  statement: '合成材料，仅供审核测试', proofName: '证明.pdf', decidedAt: null, reason: null,
}
const account = {
  ...person, id: 'candidate', isAdmin: false, disabled: false, lockedUntil: '2026-12-28T06:15:00Z', qualification: 'APPROVED',
}

const button = (name: string) => screen.getByRole('button', { name })
const failure = (status: number, code: string, message: string) => Response.json({ code, message }, { status })
function mock(...responses: (Response | object)[]) {
  const fetcher = vi.fn(async (url: string, _init: RequestInit) => {
    const next = responses.shift()
    if (!next) throw new Error('Unexpected request ' + url)
    return next instanceof Response ? next : Response.json(next)
  })
  vi.stubGlobal('fetch', fetcher)
  return fetcher
}

test('证明只在点击时读取，失去查看权后清除受限页面', async () => {
  const user = userEvent.setup()
  const fetcher = mock({ items: [application] }, failure(403, 'ACCESS_DENIED', '无权访问'))
  render(<AdminPage accountId="admin" tab="applications" />)
  await screen.findByText(application.statement)
  expect(fetcher).toHaveBeenCalledTimes(1)
  expect(fetcher.mock.calls[0][0]).toBe('/api/v1/admin/teacher-applications?status=PENDING')
  await user.click(button('下载证明'))
  expect(fetcher.mock.calls[1][0]).toBe('/api/v1/teacher-applications/first%2Bone/proof')
  expect(await screen.findByRole('alert')).toHaveTextContent('无权')
  expect(screen.queryByText(application.statement)).not.toBeInTheDocument()
  expect(screen.queryByText(application.proofName)).not.toBeInTheDocument()
})

test('驳回要求非空原因，写入失败可重试，已处理申请只能回看', async () => {
  const user = userEvent.setup()
  const rejected = { ...application, status: 'REJECTED', reason: '请补充说明', decidedAt: '2026-12-28T06:30:00Z' }
  const fetcher = mock({ items: [application] }, failure(503, 'STORAGE_UNAVAILABLE', '审核写入失败'),
    rejected, { items: [] }, { items: [rejected] })
  render(<AdminPage accountId="admin" tab="applications" />)
  await user.click(await screen.findByRole('button', { name: '驳回' }))
  const reason = screen.getByLabelText('驳回原因')
  expect(reason).toHaveFocus()
  await user.type(reason, '  ')
  await user.click(button('确认驳回'))
  expect(screen.getByRole('alert')).toHaveTextContent('请填写驳回原因')
  expect(fetcher).toHaveBeenCalledTimes(1)
  await user.type(reason, rejected.reason)
  await user.click(button('确认驳回'))
  expect(await screen.findByRole('alert')).toHaveTextContent('审核写入失败')
  expect(reason).toHaveValue('  请补充说明')
  expect(fetcher.mock.calls[1][0]).toBe('/api/v1/admin/teacher-applications/first%2Bone/decision')
  expect(JSON.parse(String(fetcher.mock.calls[1][1].body))).toEqual({ decision: 'REJECTED', reason: rejected.reason })
  await user.click(button('确认驳回'))
  await screen.findByText(/暂无待审核/)
  await user.click(button('已驳回'))
  expect(await screen.findByText(rejected.reason)).toBeVisible()
  expect(fetcher.mock.calls[4][0]).toMatch(/status=REJECTED$/)
  expect(screen.queryByRole('button', { name: '通过' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '驳回' })).not.toBeInTheDocument()
})

test('自审不可用，通过无需驳回原因，重复审批重新读取列表且不重试写入', async () => {
  const user = userEvent.setup()
  const mine = { ...application, id: 'mine', accountId: 'admin' }
  const fetcher = mock({ items: [mine, application] }, failure(409, 'ALREADY_REVIEWED', '已处理'), { items: [mine] })
  render(<AdminPage accountId="admin" tab="applications" />)
  await screen.findByText('需由其他管理员审核')
  await user.click(button('通过'))
  await user.click(button('取消'))
  expect(fetcher).toHaveBeenCalledTimes(1)
  await user.click(button('通过'))
  await user.click(button('确认通过'))
  expect(await screen.findByRole('alert')).toHaveTextContent('其他管理员已处理')
  expect(JSON.parse(String(fetcher.mock.calls[1][1].body))).toEqual({ decision: 'APPROVED', reason: '' })
  expect(fetcher).toHaveBeenCalledTimes(3)
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '通过' })).not.toBeInTheDocument()
})

test('检索只发送关键词，禁用与恢复需确认依据且独立于锁定和资质', async () => {
  const user = userEvent.setup()
  const disabled = { ...account, disabled: true }
  const fetcher = mock({ items: [] }, { items: [account] }, disabled, { items: [disabled] }, account, { items: [account] })
  render(<AdminPage accountId="admin" tab="accounts" />)
  await user.type(screen.getByLabelText('搜索账号'), ' 教 & 员 {Enter}')
  await screen.findByText('@demo-review')
  expect(fetcher.mock.calls[1][0]).toBe('/api/v1/admin/accounts?q=' + encodeURIComponent('教 & 员'))
  await user.click(button('禁用账号'))
  await user.click(button('确认禁用'))
  expect(screen.getByRole('alert')).toHaveTextContent('请填写操作依据')
  expect(fetcher).toHaveBeenCalledTimes(2)
  await user.type(screen.getByLabelText('操作依据'), '异常登录')
  await user.click(button('确认禁用'))
  await screen.findByText('已禁用')
  expect(screen.getByText(/临时锁定至/)).toHaveTextContent('14:15')
  expect(screen.getByText('教师资格已通过')).toBeVisible()
  await user.click(button('恢复账号'))
  expect(screen.getByRole('dialog')).toHaveTextContent('保留教师资格状态和未到期的临时锁定')
  await user.type(screen.getByLabelText('操作依据'), '核查完毕')
  await user.click(button('确认恢复'))
  await screen.findByText('已启用')
  expect(screen.getByText(/临时锁定至/)).toBeVisible()
  const writes = fetcher.mock.calls.filter(([, init]) => init.method === 'POST')
  expect(writes.map(([url, init]) => [url, JSON.parse(String(init.body))])).toEqual([
    ['/api/v1/admin/accounts/candidate/status', { disabled: true, reason: '异常登录' }],
    ['/api/v1/admin/accounts/candidate/status', { disabled: false, reason: '核查完毕' }],
  ])
})

test('重置仅发送新密码和依据，保留首尾空白，不会解除禁用或将密码显示在结果中', async () => {
  const user = userEvent.setup()
  const disabled = { ...account, disabled: true }
  const fetcher = mock({ items: [disabled] }, disabled, { items: [disabled] })
  render(<AdminPage accountId="admin" tab="accounts" />)
  await user.click(await screen.findByRole('button', { name: '重置密码' }))
  const password = ' ' + crypto.randomUUID() + ' '
  expect(screen.getByLabelText('新密码')).toHaveAttribute('type', 'password')
  await user.type(screen.getByLabelText('新密码'), password)
  await user.type(screen.getByLabelText('操作依据'), '本人申请')
  await user.click(button('确认重置'))
  expect(screen.getByRole('alert')).toHaveTextContent('不一致')
  expect(fetcher).toHaveBeenCalledTimes(1)
  await user.type(screen.getByLabelText('确认新密码'), password)
  await user.click(button('确认重置'))
  await screen.findByText(/密码已重置/)
  expect(fetcher.mock.calls[1][0]).toBe('/api/v1/admin/accounts/candidate/reset-password')
  expect(JSON.parse(String(fetcher.mock.calls[1][1].body))).toEqual({ password, reason: '本人申请' })
  expect(screen.getByText('已禁用')).toBeVisible()
  expect(document.body).not.toHaveTextContent(password.trim())
})

test('管理员无法禁用自身，重置本人密码要求会话外壳重新登录', async () => {
  const user = userEvent.setup()
  const myself = { ...account, isAdmin: true }
  mock({ items: [myself] }, myself)
  const login = vi.fn()
  window.addEventListener('mp:login-required', login, { once: true })
  render(<AdminPage accountId={account.id} tab="accounts" />)
  await screen.findByText('当前账号')
  expect(screen.queryByRole('button', { name: '禁用账号' })).not.toBeInTheDocument()
  await user.click(button('重置密码'))
  const password = crypto.randomUUID()
  await user.type(screen.getByLabelText('新密码'), password)
  await user.type(screen.getByLabelText('确认新密码'), password)
  await user.type(screen.getByLabelText('操作依据'), '更换密码')
  await user.click(button('确认重置'))
  expect(login).toHaveBeenCalledTimes(1)
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})

test('审计按北京时间左闭右开筛选，呈现新旧值，未知字段和凭据均不展示', async () => {
  const user = userEvent.setup()
  const log = {
    id: 'log-1', actorName: '测试管理员', actorId: 'admin', target: 'system', action: 'SETTINGS_CHANGED',
    createdAt: '2026-12-28T13:07:45Z', reason: '按教学安排调整',
    before: { coachSteps: 10, proof: '不可显示附件' }, after: { coachSteps: 7, password: '不可显示凭据' },
  }
  const fetcher = mock({ items: [] }, { items: [log] })
  render(<AdminPage accountId="admin" tab="audit" />)
  await screen.findByText(/暂无审计记录/)
  await user.selectOptions(screen.getByLabelText('操作类型'), 'SETTINGS_CHANGED')
  await user.type(screen.getByLabelText('起始时间（含）'), '2026-12-28T20:00')
  await user.type(screen.getByLabelText('结束时间（不含）'), '2026-12-28T19:00')
  await user.click(button('查询'))
  expect(screen.getByRole('alert')).toHaveTextContent('必须晚于')
  expect(fetcher).toHaveBeenCalledTimes(1)
  await user.clear(screen.getByLabelText('结束时间（不含）'))
  await user.type(screen.getByLabelText('结束时间（不含）'), '2026-12-28T22:30')
  await user.click(button('查询'))
  await screen.findByText('测试管理员')
  const query = new URL(fetcher.mock.calls[1][0], 'http://localhost').searchParams
  expect(Object.fromEntries(query)).toEqual({
    start: '2026-12-28T20:00:00+08:00', end: '2026-12-28T22:30:00+08:00', action: 'SETTINGS_CHANGED',
  })
  expect(screen.getByText(/21:07:45/)).toBeVisible()
  expect(screen.getByText(/按教学安排调整/)).toBeVisible()
  await user.click(screen.getByText('查看变更前后'))
  const table = within(screen.getByRole('table'))
  expect(table.getByText('教练步数上限')).toBeVisible()
  expect(table.getByText('10')).toBeVisible()
  expect(table.getByText('7')).toBeVisible()
  expect(document.body).not.toHaveTextContent('不可显示')
})

test('切换账号中止旧检索，迟到的受限结果不可见', async () => {
  let finish!: (response: Response) => void
  const pending = new Promise<Response>(resolve => { finish = resolve })
  const fetcher = vi.fn().mockReturnValueOnce(pending).mockResolvedValueOnce(Response.json({ items: [] }))
  vi.stubGlobal('fetch', fetcher)
  const view = render(<AdminPage accountId="admin" tab="accounts" />)
  view.rerender(<AdminPage accountId="replacement" tab="accounts" />)
  await screen.findByText('暂无账号')
  expect(fetcher.mock.calls[0][1].signal.aborted).toBe(true)
  await act(async () => { finish(Response.json({ items: [account] })); await pending })
  expect(screen.queryByText(person.displayName)).not.toBeInTheDocument()
})

test('审计区分退出教学班与助教权限变更，核对授予和撤销所属班级', async () => {
  const user = userEvent.setup()
  const base = { actorId: 'operator', actorName: '测试操作人', createdAt: '2026-12-30T11:00:00Z' }
  const left = {
    ...base, id: 'left', action: 'COURSE_LEFT', target: 'class-two', reason: '确认退出教学班',
    before: { role: 'STUDENT' }, after: null,
  }
  const changed = {
    ...base, id: 'grant', action: 'ASSISTANT_CHANGED', target: 'candidate', reason: '授予本班助教',
    before: { courseId: 'class-one', role: 'STUDENT' }, after: { courseId: 'class-one', role: 'ASSISTANT' },
  }
  const fetcher = mock({ items: [changed, left] }, { items: [left] })
  render(<AdminPage accountId="admin" tab="audit" />)
  await screen.findByRole('heading', { name: '调整助教权限' })
  await user.click(screen.getAllByText('查看变更前后')[0])
  const table = within(screen.getByRole('table', { name: '调整助教权限前后对照' }))
  expect(table.getByRole('rowheader', { name: '教学班' })).toBeVisible()
  expect(table.getAllByText('class-one')).toHaveLength(2)
  expect(table.getByText('助教')).toBeVisible()
  await user.selectOptions(screen.getByLabelText('操作类型', { exact: true }), 'COURSE_LEFT')
  await user.click(button('查询'))
  expect(fetcher.mock.calls[1][0]).toBe('/api/v1/admin/audit?action=COURSE_LEFT')
  expect(await screen.findByRole('heading', { name: '退出教学班' })).toBeVisible()
  await user.click(screen.getByText('查看变更前后'))
  expect(screen.getByRole('table')).toHaveTextContent('学生—')
})
