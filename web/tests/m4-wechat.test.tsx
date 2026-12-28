import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { bindSession } from '../src/api'
import { AccountPage, SignIn } from '../src/identity/Account'
import { SessionBoundary } from '../src/identity/session'

const status = { loginAvailable: true, templateId: 'example', linked: false, subscribed: false, remaining: 0 }
const user = { id: 'account-a', displayName: '测试学员', username: 'demo-wechat', isAdmin: false }
const identity = { learnerId: 'owner-space', account: user, qualification: 'NONE', application: null, canClaim: false }
const guest = { ...identity, learnerId: 'guest-space', account: null }
const challenge = (purpose = 'LOGIN', id = 'synthetic-scan') => ({
  purpose, challengeId: id, payload: 'masterypath://wechat/' + id, expiresAt: '2026-12-30T12:00:00Z',
})
const denied = (status: number, code: string, message: string) => Response.json({ code, message }, { status })
const button = (name: string) => screen.getByRole('button', { name: value => value === name })
const click = (name: string) => act(async () => { fireEvent.click(button(name)) })
const advance = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

type Handler = (path: string, body: unknown, init: RequestInit) => Response | Promise<Response> | undefined
async function mount(handler: Handler, account = false, returnTo = '#/') {
  const calls: { path: string; body: unknown; init: RequestInit }[] = []
  let signed = account
  const fetcher = vi.fn(async (url: string, init: RequestInit) => {
    const path = url.slice('/api/v1'.length)
    const person = signed ? identity : guest
    if (path === '/session') return Response.json({ learnerId: person.learnerId })
    if (path === '/auth/me') return Response.json(person)
    if (['/notifications', '/reviews', '/paths', '/libraries'].includes(path)) return Response.json({ items: [] })
    const body = init.body ? JSON.parse(String(init.body)) : undefined
    calls.push({ path, body, init })
    const result = await handler(path, body, init)
    if (result) {
      if (path === '/wechat/qr/poll' && result.ok && (await result.clone().json()).status === 'APPROVED') signed = true
      return result
    }
    if (path === '/wechat/status') return Response.json(status)
    if (path === '/wechat/qr') return Response.json(challenge(account ? 'BIND' : 'LOGIN'))
    if (path === '/wechat/qr/cancel') return new Response(null, { status: 204 })
    throw new Error('未指定离线响应 ' + path)
  })
  vi.stubGlobal('fetch', fetcher)
  const view = render(<SessionBoundary>{() => account ? <AccountPage tab="wechat" /> : <SignIn returnTo={returnTo} />}</SessionBoundary>)
  if (account) await screen.findByRole('button', { name: '刷新状态' })
  else await screen.findByRole('button', { name: '微信扫码登录' })
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  return { calls, view }
}

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  bindSession('')
  history.replaceState(null, '', '/')
  localStorage.clear()
})

test('未配置微信时不申请二维码，关闭后保留用户名和密码登录入口', async () => {
  const { calls } = await mount(path => path === '/wechat/status' ? Response.json({ ...status, loginAvailable: false }) : undefined)
  expect(calls).toHaveLength(0)
  fireEvent.change(screen.getByLabelText('账号'), { target: { value: 'sample' } })
  await click('微信扫码登录')
  expect(screen.getByRole('alert')).toHaveTextContent('尚未配置')
  expect(calls.map(c => c.path)).toEqual(['/wechat/status'])
  expect(screen.queryByRole('img')).not.toBeInTheDocument()
  await click('改用密码登录')
  expect(screen.getByLabelText('账号')).toHaveValue('sample')
  expect(button('登录账号')).toBeEnabled()
})

test('只轮询当前挑战，每次间隔 2.5 秒，通过后轮换会话并返回原受保护地址', async () => {
  let polls = 0
  const { calls } = await mount(path => {
    if (path === '/wechat/qr/poll') return Response.json(++polls === 1 ? { status: 'PENDING' } : { status: 'APPROVED', identity })
  }, false, '#/reports?scopeId=alpha')
  await click('微信扫码登录')
  expect(screen.getByRole('img', { name: '微信登录二维码' })).toBeVisible()
  expect(screen.getByText('20:00:00')).toBeVisible()
  expect(calls[1].body).toEqual({ purpose: 'LOGIN' })
  await advance(2499)
  expect(polls).toBe(0)
  await advance(1)
  expect(calls[2].body).toEqual({ challengeId: 'synthetic-scan' })
  expect(new Headers(calls[2].init.headers).get('X-MP-Learner')).toBe('guest-space')
  await advance(2500)
  expect(location.hash).toBe('#/reports?scopeId=alpha')
  await advance(10_000)
  expect(polls).toBe(2)
  expect(calls.some(c => c.path === '/wechat/qr/cancel')).toBe(false)
  expect(localStorage.getItem('masterypath.session.change')).not.toContain('synthetic-scan')
})

test('访客空间有记录时扫码后先核对归属，不能从扫码结果自动认领', async () => {
  const { calls } = await mount(path => path === '/wechat/qr/poll'
    ? Response.json({ status: 'APPROVED', identity: { ...identity, canClaim: true } }) : undefined, false, '#/courses')
  await click('微信扫码登录')
  await advance(2500)
  expect(location.hash).toBe('#/account')
  expect(calls.some(row => row.path === '/auth/claim')).toBe(false)
})

test('二维码过期后清除图案，重新发起取消旧码，关闭后停止轮询', async () => {
  let issued = 0
  const { calls } = await mount(path => {
    if (path === '/wechat/qr') return Response.json(challenge('LOGIN', 'sample-' + ++issued))
    if (path === '/wechat/qr/poll') return denied(410, 'QR_EXPIRED', '授权过期')
  })
  await click('微信扫码登录')
  await advance(2500)
  expect(screen.getByRole('alert')).toHaveTextContent('二维码已过期')
  expect(screen.queryByRole('img')).not.toBeInTheDocument()
  await click('重试')
  expect(screen.getByRole('img')).toBeVisible()
  await click('改用密码登录')
  await advance(10_000)
  expect(calls.filter(item => item.path === '/wechat/qr/cancel').map(item => item.body)).toEqual([
    { challengeId: 'sample-1' }, { challengeId: 'sample-2' },
  ])
  expect(calls.filter(item => item.path === '/wechat/qr/poll')).toHaveLength(1)
})

test('关闭时中断尚未返回的轮询，迟到的授权不能切换当前页面', async () => {
  let release!: (result: Response) => void
  const pending = new Promise<Response>(resolve => { release = resolve })
  const { calls } = await mount(path => path === '/wechat/qr/poll' ? pending : undefined)
  await click('微信扫码登录')
  await advance(12_000)
  const polls = calls.filter(row => row.path === '/wechat/qr/poll')
  expect(polls).toHaveLength(1)
  await click('改用密码登录')
  expect(polls[0].init.signal?.aborted).toBe(true)
  await act(async () => { release(Response.json({ status: 'APPROVED', identity })); await pending })
  expect(location.hash).toBe('')
  expect(button('登录账号')).toBeVisible()
})

test('创建中关闭仍撤销迟到的挑战，终止后不轮询', async () => {
  let release!: (result: Response) => void
  const pending = new Promise<Response>(resolve => { release = resolve })
  const { calls } = await mount(path => path === '/wechat/qr' ? pending : undefined)
  await click('微信扫码登录')
  await click('改用密码登录')
  await act(async () => { release(Response.json(challenge())); await pending })
  await advance(6000)
  expect(calls.map(row => row.path)).toEqual(['/wechat/status', '/wechat/qr', '/wechat/qr/cancel'])
})

test.each([
  [403, 'ACCOUNT_DISABLED', '账号已被禁用'],
  [423, 'ACCOUNT_LOCKED', '账号临时锁定'],
  [409, 'QR_CANCELLED', '本次扫码已取消'],
] as const)('扫码拒绝 %s %s 不移除访客密码登录入口', async (code, type, reason) => {
  await mount(path => path === '/wechat/qr/poll' ? denied(code, type, reason) : undefined)
  await click('微信扫码登录')
  await advance(2500)
  expect(screen.getByRole('alert')).toHaveTextContent(reason)
  expect(screen.queryByRole('img')).not.toBeInTheDocument()
  await click('改用密码登录')
  expect(button('登录账号')).toBeVisible()
})

test('绑定用 BIND 挑战并核对目标账号，禁止切换到其他账户', async () => {
  const { calls } = await mount(path => path === '/wechat/qr/poll'
    ? Response.json({ status: 'APPROVED', identity: { ...identity, account: { ...user, id: 'another' } } }) : undefined, true)
  await click('关联微信')
  expect(calls[1].body).toEqual({ purpose: 'BIND' })
  expect(screen.getByRole('img', { name: '微信关联二维码' })).toBeVisible()
  expect(screen.getByRole('dialog')).toHaveTextContent('@demo-wechat')
  await advance(2500)
  expect(screen.getByRole('alert')).toHaveTextContent('无法确认扫码身份')
  expect(location.hash).toBe('')
})

test('退订需确认，失败仍保留次数，成功不发起任何重排请求', async () => {
  let attempts = 0
  const { calls } = await mount(path => {
    if (path === '/wechat/status') return Response.json({ ...status, linked: true, subscribed: true, remaining: 2 })
    if (path === '/wechat/subscription') return ++attempts === 1
      ? denied(503, 'STORAGE_UNAVAILABLE', '暂时无法保存') : Response.json({ ...status, linked: true })
  }, true)
  expect(screen.getByText('已订阅 · 剩余 2 次')).toBeVisible()
  await click('取消订阅')
  await click('取消')
  expect(calls).toHaveLength(1)
  await click('取消订阅')
  await click('确认取消订阅')
  expect(within(screen.getByRole('dialog')).getByRole('alert')).toHaveTextContent('暂时无法保存')
  expect(screen.getByText('已订阅 · 剩余 2 次')).toBeInTheDocument()
  await click('确认取消订阅')
  expect(screen.getByText('未订阅')).toBeVisible()
  expect(screen.getByRole('status')).toHaveTextContent('站内复习安排保持不变')
  expect(calls.slice(1).map(c => [c.path, c.body])).toEqual([
    ['/wechat/subscription', { enabled: false }], ['/wechat/subscription', { enabled: false }],
  ])
})

test('关联扫码停在配对界面，保留前导零，仅在主动确认后发送，输错可重试', async () => {
  let poll = 0
  const { calls } = await mount(path => {
    if (path === '/wechat/status') return Response.json({ ...status, linked: poll === 3 })
    if (path !== '/wechat/qr/poll') return
    poll++
    if (poll === 1) return Response.json({ status: 'CONFIRM_BINDING' })
    if (poll === 2) return denied(422, 'PAIRING_MISMATCH', '配对码不符，请核对后重试。')
    return Response.json({ status: 'APPROVED', identity })
  }, true)
  await click('关联微信')
  await advance(20_000)
  expect(poll).toBe(1)
  expect(screen.queryByRole('img')).not.toBeInTheDocument()
  const field = screen.getByLabelText('小程序配对码')
  expect(screen.getByRole('dialog')).toHaveTextContent(user.displayName)
  expect(field).toHaveFocus()
  fireEvent.change(field, { target: { value: '1a23' } })
  await click('确认关联')
  expect(screen.getByRole('alert')).toHaveTextContent('6 位数字')
  expect(poll).toBe(1)
  fireEvent.change(field, { target: { value: '999999' } })
  await click('确认关联')
  expect(screen.getByRole('alert')).toHaveTextContent('配对码不符')
  expect(field).toHaveValue('')
  await advance(10_000)
  expect(poll).toBe(2)
  fireEvent.change(field, { target: { value: '000123' } })
  await click('确认关联')
  expect(calls.filter(c => c.path.endsWith('/poll')).at(-1)?.body).toEqual({
    challengeId: 'synthetic-scan', pairingCode: '000123',
  })
  expect(location.hash).toBe('#/account/wechat')
  expect(screen.getByText('已关联')).toBeVisible()
  expect(localStorage.getItem('masterypath.session.change')).not.toContain('000123')
})

test.each([[409, 'QR_CANCELLED', '已取消'], [410, 'QR_EXPIRED', '已过期']] as const)(
  '配对终止 %s 后清除配对字段，必须重新申请挑战', async (statusCode, code, expected) => {
    const { calls } = await mount((path, body) => {
      if (path === '/wechat/qr/poll') return (body as { pairingCode?: string }).pairingCode
        ? denied(statusCode, code, '本次配对已失效') : Response.json({ status: 'CONFIRM_BINDING' })
    }, true)
    await click('关联微信')
    await advance(2500)
    fireEvent.change(screen.getByLabelText('小程序配对码'), { target: { value: '123456' } })
    await click('确认关联')
    expect(screen.getByRole('alert')).toHaveTextContent(expected)
    expect(screen.queryByLabelText('小程序配对码')).not.toBeInTheDocument()
    await click('重试')
    expect(calls.filter(item => item.path === '/wechat/qr')).toHaveLength(2)
    expect(screen.getByRole('img', { name: '微信关联二维码' })).toBeVisible()
  },
)

test('尚未设置订阅模板时展示站内入口，不会主动申请或投递', async () => {
  const { calls } = await mount(path => path === '/wechat/status'
    ? Response.json({ ...status, templateId: null, linked: true }) : undefined, true)
  expect(screen.getByText(/尚未配置提醒模板/)).toBeVisible()
  expect(screen.getByRole('link', { name: '查看待复习清单' })).toHaveAttribute('href', '#/reviews')
  expect(calls.map(row => row.path)).toEqual(['/wechat/status'])
})
