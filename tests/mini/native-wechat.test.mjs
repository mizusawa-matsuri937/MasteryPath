import test from 'node:test'
import assert from 'node:assert/strict'
import api from '../../miniprogram/common/api.js'
import { actor, form, page, setup, signed, signIn, tap } from './native-helper.mjs'

const expiresAt = new Date(Date.now() + 90000).toISOString()
const challengeId = 'synthetic-preview-identifier-test-123456'
const grant = { grantId: 'example', templateId: 'sample', expiresAt }
const status = { loginAvailable: true, linked: true, subscribed: false, templateId: 'sample', remaining: 0 }

test('first use requires explicit confirmation, no platform credentials reach the rendered data', async () => {
  const { calls, navigation } = setup({
    '/wechat/login': () => ({ status: 'CONFIRM_REQUIRED', ticket: 'sample-ticket', expiresAt }),
    '/wechat/confirm': () => signed(actor),
  })
  const login = page('login')
  login.onLoad({ next: 'reviews' })
  await login.wechat()
  assert.equal(login.data.mode, 'confirm')
  assert.ok(!JSON.stringify(login.data).includes('sample-ticket'))
  assert.equal(api.account(), null)
  assert.deepEqual(navigation, [])
  await login.confirm(form({ displayName: ' 同学 ' }))
  assert.deepEqual(calls.at(-1).data, { ticket: 'sample-ticket', displayName: '同学', confirm: true })
  assert.equal(api.learnerId(), actor.learnerId)
  assert.deepEqual(navigation, ['/pages/reviews/index'])
})

test('platform failure preserves password login, account lock and explicit binding', async () => {
  const { calls, routes } = setup()
  wx.login = options => options.fail({})
  const login = page('login')
  await login.wechat()
  assert.match(login.data.error, /账号密码/)
  login.change(tap({ mode: 'password' }))
  const credentials = form({ username: 'example', password: 'synthetic' })
  routes['/auth/login'] = () => ({ statusCode: 423, data: { code: 'ACCOUNT_LOCKED', message: '账号锁定' } })
  await login.password(credentials)
  assert.match(login.data.error, /锁定/)
  assert.equal(api.account(), null)
  routes['/auth/login'] = () => signed(actor)
  await login.password(credentials)
  assert.equal(api.account().displayName, actor.account.displayName)
  assert.equal(JSON.stringify(login.data).includes('synthetic'), false)
  wx.login = options => options.success({ code: 'new-code' })
  routes['/wechat/bind'] = () => actor
  routes['/wechat/status'] = () => status
  const account = page('account')
  await account.bind()
  assert.equal(calls.at(-1).path, '/auth/login')
  account.ask(tap({ operation: 'bind' }))
  await account.bind()
  assert.deepEqual(calls.at(-2), { path: '/wechat/bind', data: { confirm: true, code: 'new-code' } })
  assert.equal(account.data.status.linked, true)
})

test('scanning rejects other codes, distinguishes purpose, and only sends approval after confirmation', async () => {
  const { calls, routes } = setup({
    '/wechat/qr/preview': () => ({ purpose: 'LOGIN', expiresAt }),
    '/wechat/qr/confirm': () => ({ status: 'APPROVED', pairingCode: '012345' }),
  })
  const scan = page('scan')
  wx.scanCode = options => options.success({ result: 'https://invalid.example/' + challengeId })
  await scan.scan()
  assert.equal(calls.length, 0)
  wx.scanCode = options => options.success({ result: 'masterypath://wechat/' + challengeId })
  await scan.scan()
  assert.match(scan.data.error, /先在小程序登录/)
  routes['/wechat/qr/preview'] = () => ({ purpose: 'BIND', displayName: '已有账号', expiresAt })
  await scan.scan()
  assert.equal(scan.data.name, '已有账号')
  assert.ok(!JSON.stringify(scan.data).includes(challengeId))
  scan.cancel()
  await scan.confirm()
  assert.equal(calls.at(-1).path, '/wechat/qr/preview')
  await scan.scan()
  await scan.confirm()
  assert.equal(scan.data.approved, true)
  assert.deepEqual(calls.at(-1).data, { challengeId, code: 'synthetic', confirm: true })
  assert.equal(api.account(), null)
  assert.equal(scan.data.pairing, '012345')
  scan.onHide()
  assert.equal(scan.data.pairing, '')
  await signIn()
  routes['/wechat/qr/preview'] = () => ({ purpose: 'LOGIN', expiresAt })
  await scan.scan()
  assert.equal(scan.data.name, actor.account.displayName)
  await scan.confirm()
  assert.equal(scan.data.approved, true)
  assert.equal(scan.data.pairing, '')
})

test('subscribe only prompts synchronously on a second tap, retries the same grant, and cancels explicitly', async () => {
  const { calls, routes } = setup({
    '/wechat/status': () => status,
    '/wechat/subscription/challenge': () => grant,
    '/wechat/subscription': () => null,
  })
  await signIn()
  const account = page('account')
  await account.refresh()
  let prompts = 0
  wx.requestSubscribeMessage = options => {
    prompts += 1
    options.success({ [options.tmplIds[0]]: 'accept' })
  }
  await account.prepare()
  assert.equal(prompts, 0)
  assert.deepEqual(calls.at(-1).data, { code: 'synthetic' })
  const saving = account.subscribe()
  assert.equal(prompts, 1)
  await saving
  assert.ok(account.data.retryGrant)
  const first = calls.at(-1)
  assert.deepEqual(first.data, { grantId: grant.grantId, enabled: true, result: 'accept' })
  routes['/wechat/subscription'] = ({ data }) => data.enabled ? { ...status, subscribed: true, remaining: 1 } : status
  await account.retry()
  assert.equal(account.data.status.remaining, 1)
  assert.deepEqual(calls.at(-1), first)
  assert.equal(prompts, 1)
  account.ask(tap({ operation: 'cancel' }))
  await account.unsubscribe()
  assert.deepEqual(calls.at(-1).data, { enabled: false })
  assert.equal(account.data.status.subscribed, false)
})

test('denial is reported unchanged, missing callbacks never generate an authorization or affect review rounds', async () => {
  const { calls } = setup({
    '/wechat/status': () => status, '/wechat/subscription/challenge': () => grant, '/wechat/subscription': () => status,
  })
  await signIn()
  const account = page('account')
  await account.refresh()
  for (const result of ['reject', 'ban', 'filter']) {
    wx.requestSubscribeMessage = options => options.success({ sample: result })
    await account.prepare()
    await account.subscribe()
    assert.equal(calls.at(-1).data.result, result)
    assert.equal(account.data.status.remaining, 0)
  }
  wx.requestSubscribeMessage = options => options.success({})
  await account.prepare()
  await account.subscribe()
  assert.match(account.data.error, /有效授权/)
  assert.equal(calls.at(-1).path, '/wechat/subscription/challenge')
  assert.equal(calls.some(item => item.path.startsWith('/reviews')), false)
})

test('bind code expires in memory and late confirmations after leaving cannot repopulate it', async context => {
  context.mock.timers.enable({ apis: ['setTimeout'] })
  const { routes } = setup({
    '/wechat/qr/preview': () => ({ purpose: 'BIND', displayName: '合成同学', expiresAt }),
    '/wechat/qr/confirm': () => ({ status: 'APPROVED', pairingCode: '012345' }),
  })
  const scan = page('scan')
  wx.scanCode = options => options.success({ result: 'masterypath://wechat/' + challengeId })
  await scan.scan()
  await scan.confirm()
  assert.equal(scan.data.pairing, '012345')
  context.mock.timers.tick(120000)
  assert.equal(scan.data.pairing, '')
  assert.match(scan.data.error, /过期/)
  routes['/wechat/qr/confirm'] = () => ({ status: 'APPROVED', pairingCode: 12345 })
  await scan.scan()
  await scan.confirm()
  assert.equal(scan.data.approved, false)
  assert.match(scan.data.error, /有效配对码/)
  routes['/wechat/qr/confirm'] = () => ({ status: 'APPROVED', pairingCode: '001234' })
  await scan.scan()
  const pending = scan.confirm()
  scan.onHide()
  await pending
  assert.equal(scan.data.pairing, '')
  assert.equal(scan.data.approved, false)
})
