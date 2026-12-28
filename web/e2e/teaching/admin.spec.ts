import { expect, test, type Browser, type Page } from '@playwright/test'
import { randomBytes } from 'node:crypto'
import { spawnSync } from 'node:child_process'
import { readFileSync, realpathSync, writeFileSync } from 'node:fs'
import { resolve, sep } from 'node:path'
import type { SettingsData } from '../../src/admin/parameters'
import { button, heading, link, shot } from '../study'

const root = realpathSync(process.env.MP_E2E_SERVER || '..')
const db = realpathSync(process.env.MP_E2E_DATABASE || resolve(root, '.local/m3-web.sqlite3'))
const clock = realpathSync(process.env.MP_E2E_CLOCK_FILE || resolve(root, '.local/clock.txt'))
if (![clock, db].every(file => file.startsWith(root + sep + '.local' + sep))) {
  throw new Error('请使用测试实例的专用 .local 目录。')
}

const run = randomBytes(5).toString('hex')
const secret = () => randomBytes(18).toString('base64url')
const identity = (role: string, displayName: string) => ({
  username: 'admin-check-' + role + '-' + run, password: secret(), displayName,
})
type User = ReturnType<typeof identity>
const primary = identity('one', '测试管理员')
const peer = identity('two', '复核管理员')
const member = identity('member', '测试学员')
const pages: Page[] = []
const errors: string[] = []
const setTime = (time: string) => writeFileSync(clock, '2026-12-30T' + time + '+08:00\n')
let previousTime: string

test.describe.configure({ mode: 'serial' })
test.beforeAll(() => {
  for (const admin of [primary, peer]) {
    const result = spawnSync(process.env.MP_E2E_PYTHON || resolve(root, '.venv/bin/python'), [
      '-m', 'server.identity.admin', 'create', '--username', admin.username,
      '--display-name', admin.displayName, '--database', db, '--password-stdin',
    ], { cwd: root, input: admin.password + '\n' })
    expect(result.status).toBe(0)
  }
})
test.beforeEach(() => {
  errors.length = 0
  previousTime = readFileSync(clock, 'utf8')
  setTime('18:40:00')
})
test.afterEach(async () => {
  try {
    await Promise.all(pages.splice(0).map(page => page.context().close()))
  } finally {
    writeFileSync(clock, previousTime)
  }
  expect(errors).toEqual([])
})

async function open(browser: Browser, baseURL?: string) {
  const page = await browser.newPage({ baseURL, locale: 'zh-CN', timezoneId: 'Europe/London', viewport: { width: 1280, height: 800 } })
  page.on('pageerror', e => errors.push(e.name))
  pages.push(page)
  return page
}

async function sign(page: Page, user: User, status = 200) {
  const register = status === 201
  await page.goto(register ? '/#/account/register' : '/#/account/login')
  await page.getByLabel('账号', { exact: true }).fill(user.username)
  if (register) await page.getByLabel('显示名称').fill(user.displayName)
  await page.getByLabel('密码', { exact: true }).fill(user.password)
  const answer = page.waitForResponse('**/api/v1/auth/' + (register ? 'register' : 'login'))
  await button(page, register ? '创建账号' : '登录账号').click()
  expect((await answer).status()).toBe(status)
  if (status < 400) await expect(page.locator('.identity-link')).toContainText(user.displayName)
  else await expect(page.getByRole('alert')).toBeVisible()
}

async function settings(page: Page): Promise<SettingsData> {
  const result = await page.request.get('/api/v1/admin/settings')
  expect(result.status()).toBe(200)
  return result.json()
}

async function save(page: Page, reason: string) {
  await button(page, '保存修改').click()
  await page.getByLabel('变更依据').fill(reason)
  const response = page.waitForResponse(r => r.url().endsWith('/admin/settings') && r.request().method() === 'PUT')
  await button(page, '确认保存').click()
  return (await response).status()
}

test('两位管理员并发修改，核对并保留各自字段，按北京时间查审计后恢复默认', async ({ browser, baseURL }) => {
  const a = await open(browser, baseURL)
  const b = await open(browser, baseURL)
  await sign(a, primary)
  await sign(b, peer)
  const initial = await settings(a)
  const steps = initial.values.coachSteps === 9 ? 8 : 9
  const threshold = initial.values.masteryThreshold === 0.75 ? 0.85 : 0.75
  const reasonA = '调整教练上限 ' + run
  const reasonB = '调整掌握阈值 ' + run
  try {
    await a.goto('/#/admin/settings')
    await b.goto('/#/admin/settings')
    await a.getByLabel('教练步数上限').fill(String(steps))
    await b.getByLabel('掌握阈值').fill(String(threshold))
    expect(await save(b, reasonB)).toBe(200)
    setTime('18:41:00')
    expect(await save(a, reasonA)).toBe(409)
    await expect(a.getByRole('alert')).toContainText('其他管理员')
    await button(a, '重新读取').click()
    await expect(heading(a, '核对最新配置')).toBeVisible()
    await shot(a, 'admin-live-conflict')
    await button(a, '保留我的修改').click()
    await expect(a.getByLabel('教练步数上限')).toHaveValue(String(steps))
    await expect(a.getByLabel('掌握阈值')).toHaveValue(String(threshold))
    expect(await save(a, reasonA)).toBe(200)
    await a.reload()
    await expect(a.getByLabel('教练步数上限')).toHaveValue(String(steps))
    await expect(a.getByLabel('掌握阈值')).toHaveValue(String(threshold))
    expect((await settings(b)).revision).toBe(initial.revision + 2)
    await shot(a, 'admin-live-settings')

    await link(a, '审计日志').click()
    await a.getByRole('combobox', { name: '操作类型' }).selectOption('SETTINGS_CHANGED')
    await a.getByLabel('起始时间（含）').fill('2026-12-30T18:40')
    await a.getByLabel('结束时间（不含）').fill('2026-12-30T18:41')
    const audit = a.waitForResponse('**/api/v1/admin/audit?*')
    await button(a, '查询').click()
    expect((await audit).status()).toBe(200)
    const entries = a.locator('.admin-audit-entry')
    const row = entries.filter({ hasText: reasonB })
    await expect(row).toContainText(peer.displayName)
    await expect(entries.filter({ hasText: reasonA })).toHaveCount(0)
    await row.getByText('查看变更前后').click()
    const item = row.getByRole('row').filter({ hasText: '掌握阈值' })
    await expect(item.getByRole('cell')).toHaveText([String(initial.values.masteryThreshold), String(threshold)])
    await shot(a, 'admin-live-audit')

    await link(a, '系统参数').click()
    await button(a, '恢复默认值').click()
    await a.getByLabel('变更依据').fill('结束本轮教学测试')
    await button(a, '确认恢复默认值').click()
    await expect(a.getByText(/已恢复默认值/)).toBeVisible()
    expect((await settings(a)).values).toEqual(initial.defaults)
  } finally {
    // Restore even on a failed assertion so later browser checks see the original service policy.
    const current = await settings(a)
    if (JSON.stringify(current.values) !== JSON.stringify(initial.values)) {
      const restored = await a.request.put('/api/v1/admin/settings', {
        data: { revision: current.revision, values: initial.values, reason: '恢复隔离实例的原始配置' },
      })
      expect(restored.status()).toBe(200)
    }
  }
})

async function search(page: Page, user: User) {
  await page.getByLabel('搜索账号').fill(user.username)
  await button(page, '查询').click()
  const row = page.locator('.admin-account').filter({ hasText: user.username })
  await expect(row).toBeVisible()
  return row
}

async function reset(page: Page, user: User, replacement: string) {
  const row = await search(page, user)
  await button(row, '重置密码').click()
  await page.getByLabel('新密码', { exact: true }).fill(replacement)
  await page.getByLabel('确认新密码').fill(replacement)
  await page.getByLabel('操作依据').fill('核验本人申请 ' + run)
  await button(page, '确认重置').click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
}

test('账号禁用与临时锁定叠加，重置不解禁，恢复不提前解锁，旧会话持续无效', async ({ browser, baseURL }) => {
  const admin = await open(browser, baseURL)
  const enrolled = await open(browser, baseURL)
  const visitor = await open(browser, baseURL)
  await sign(admin, primary)
  await sign(enrolled, member, 201)
  expect((await enrolled.request.get('/api/v1/admin/settings')).status()).toBe(403)
  expect((await settings(admin)).values).toMatchObject({ loginAttempts: 5, lockMinutes: 15 })
  setTime('19:00:00')
  const incorrect = { ...member, password: secret() }
  for (let i = 1; i <= 5; i++) await sign(visitor, incorrect, i === 5 ? 423 : 401)
  await admin.goto('/#/admin/accounts')
  const row = await search(admin, member)
  await expect(row).toContainText('临时锁定至 2026/12/30 19:15')
  await button(row, '禁用账号').click()
  await admin.getByLabel('操作依据').fill('核查异常登录 ' + run)
  await button(admin, '确认禁用').click()
  await expect(row).toContainText('已禁用')
  expect((await enrolled.request.get('/api/v1/auth/me')).status()).toBe(403)
  await shot(admin, 'admin-live-disabled-locked')

  const renewed = { ...member, password: secret() }
  await reset(admin, member, renewed.password)
  await expect(row).toContainText('已禁用')
  await sign(visitor, renewed, 403)
  await button(row, '恢复账号').click()
  await admin.getByLabel('操作依据').fill('异常已排除 ' + run)
  await button(admin, '确认恢复').click()
  await expect(row).toContainText('已启用')
  await expect(row).toContainText('临时锁定至 2026/12/30 19:15')
  setTime('19:14:59')
  await sign(visitor, renewed, 423)
  setTime('19:15:00')
  await sign(visitor, renewed)
  expect((await enrolled.request.get('/api/v1/auth/me')).status()).toBe(401)
  const result = await admin.request.get('/api/v1/admin/audit?action=PASSWORD_RESET')
  expect(result.status()).toBe(200)
  const audit = await result.text()
  expect(audit.includes('核验本人申请 ' + run)).toBe(true)
  expect([member.password, renewed.password].some(value => audit.includes(value))).toBe(false)
  const updated = { ...primary, password: secret() }
  await reset(admin, primary, updated.password)
  await expect(button(admin, '登录账号')).toBeVisible()
  await expect(admin.locator('.admin-account')).toHaveCount(0)
  await sign(admin, updated)
  await expect(link(admin, '系统管理')).toBeVisible()
})
