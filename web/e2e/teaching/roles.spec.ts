import { expect, test, type Browser, type Page } from '@playwright/test'
import { randomBytes } from 'node:crypto'
import { spawnSync } from 'node:child_process'
import { readFileSync, realpathSync, writeFileSync } from 'node:fs'
import { resolve, sep } from 'node:path'
import { button, heading, link, shot } from '../study'

// These tests mutate only a disposable local course fixture. Their one-off
// passwords stay in process memory and are sent to the CLI on stdin.
const root = realpathSync(process.env.MP_E2E_SERVER || '..')
const db = realpathSync(process.env.MP_E2E_DATABASE || resolve(root, '.local/m3-web.sqlite3'))
const clock = realpathSync(process.env.MP_E2E_CLOCK_FILE || resolve(root, '.local/clock.txt'))
if (![clock, db].every(file => file.startsWith(root + sep + '.local' + sep))) {
  throw new Error('请使用测试实例的专用 .local 目录。')
}
const salt = randomBytes(4).toString('hex')
const password = randomBytes(18).toString('base64url')
const username = (role: string) => 'web-' + role + '-' + salt
const box = (page: Page, name: string) => page.getByRole('textbox', { name, exact: true })
const oldTime = readFileSync(clock, 'utf8')
const setTime = (when: string) => writeFileSync(clock, when + '+08:00\n')
const errors: string[] = []

test.beforeAll(() => {
  const result = spawnSync(process.env.MP_E2E_PYTHON || resolve(root, '.venv/bin/python'), [
    '-m', 'server.identity.admin', 'create', '--username', username('audit'), '--display-name', '审核员',
    '--database', db, '--password-stdin',
  ], { cwd: root, input: password + '\n' })
  expect(result.status).toBe(0)
})
test.beforeEach(() => {
  errors.length = 0
  setTime('2026-12-30T19:50:00')
})
test.afterEach(() => {
  writeFileSync(clock, oldTime)
  expect(errors).toEqual([])
})

async function open(browser: Browser, baseURL: string | undefined, width = 1280) {
  const context = await browser.newContext({
    baseURL, locale: 'zh-CN', timezoneId: 'Europe/London', viewport: { width, height: 800 },
  })
  const page = await context.newPage()
  page.on('pageerror', e => errors.push(e.message))
  await page.goto('/')
  await expect(heading(page, '今天想学什么？')).toBeVisible()
  return page
}

async function sign(page: Page, role: string, display?: string) {
  await link(page, '登录 / 注册').click()
  if (display) {
    await button(page, '注册').click()
    await box(page, '显示名称').fill(display)
  }
  await box(page, '账号').fill(username(role))
  await page.getByLabel('密码', { exact: true }).fill(password)
  await button(page, display ? '创建账号' : '登录账号').click()
  await expect(page.locator('.identity-link')).toContainText(display || '审核员')
}

test('访客空间只在明确确认后迁入，登录和退出清空另一标签页', async ({ browser, baseURL }) => {
  const page = await open(browser, baseURL)
  await page.getByRole('textbox', { name: '学习主题' }).fill('访客独立路径')
  await button(page,'创建路径').click()
  await expect(heading(page, '访客独立路径 编辑路径')).toBeVisible()
  const other = await page.context().newPage()
  await other.goto(page.url())
  await expect(heading(other, '访客独立路径 编辑路径')).toBeVisible()
  await other.getByRole('button', { name: '编辑路径' }).click()
  await expect(other.getByRole('dialog')).toBeVisible()
  await page.bringToFront()
  await sign(page, 'personal', '体验账号')
  await expect(other.getByRole('dialog')).toHaveCount(0)
  await expect(other.getByText(/其他标签页已切换账号/)).toBeVisible()
  await expect(other.getByText('访客独立路径')).toHaveCount(0)
  await expect(page.getByText('访客独立路径')).toHaveCount(0)
  await shot(page, 'identity-claim')
  await button(page, '关联个人空间').click()
  await button(page, '确认关联').click()
  await expect(heading(page, '访客独立路径')).toBeVisible()
  await button(other, '重新载入空间').click()
  await expect(heading(other, '访客独立路径')).toBeVisible()
  await page.locator('.identity-link').click()
  await button(page, '退出登录').click()
  await button(page, '确认退出').click()
  await expect(heading(page, '今天想学什么？')).toBeVisible()
  await expect(other.getByText(/其他标签页已切换账号/)).toBeVisible()
  await expect(other.getByText('访客独立路径')).toHaveCount(0)
  await page.context().close()
})

async function apply(page: Page, retry: boolean) {
  await button(page, retry ? '补交材料' : '申请教师资格').click()
  await page.getByLabel('工作证明').setInputFiles(resolve('..','.local/handouts/v1/lecture.pdf'))
  await box(page, '申请说明').fill(retry ? '合成验证，已补充任教科目。' : '合成验证，演示材料审批。')
  await button(page, '提交申请').click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.locator('.identity-body')).toContainText('待审核')
}
async function decide(admin: Page, approve: boolean) {
  await button(admin, '刷新').click()
  const application = admin.locator('.admin-application').filter({ hasText: username('teacher') })
  await expect(application).toBeVisible()
  const file = admin.waitForEvent('download')
  await button(application, '下载证明').click()
  const downloaded = await file
  expect(downloaded.suggestedFilename()).toBe('lecture.pdf')
  expect(await downloaded.failure()).toBeNull()
  expect(readFileSync(await downloaded.path()).equals(readFileSync(resolve('..', '.local/handouts/v1/lecture.pdf')))).toBe(true)
  await button(application, approve ? '通过' : '驳回').click()
  await admin.getByRole('dialog').getByRole('textbox').fill(approve ? '核验合成材料通过。' : '请补充任教科目。')
  await button(admin, approve ? '确认通过' : '确认驳回').click()
  await expect(admin.getByRole('dialog')).toHaveCount(0)
  await expect(application).toHaveCount(0)
}
async function approveTeacher(admin: Page, teacher: Page) {
  await sign(admin, 'audit')
  await link(admin, '系统管理').click()
  await sign(teacher, 'teacher', '合成讲师')
  await link(teacher, '我的课程').click()
  await expect(button(teacher, '创建教学班')).toHaveCount(0)
  await link(teacher, '申请教师资格').click()
  await apply(teacher, false)
  await decide(admin, false)
  await button(teacher, '刷新进度').click()
  await expect(teacher.getByText('请补充任教科目。')).toBeVisible()
  await shot(teacher, 'identity-rejected')
  await apply(teacher, true)
  await decide(admin, true)
  await button(teacher, '刷新进度').click()
  await link(teacher, '进入我的课程').click()
  await expect(button(teacher, '创建教学班')).toBeVisible()
}

async function createClass(page: Page, name: string) {
  await button(page, '创建教学班').click()
  await box(page, '课程名称').fill(name)
  await box(page, '学期').fill('2026 秋')
  await button(page, '确认建班').click()
  await expect(page.locator('.code-text')).toHaveText(/^[0-9]{6}$/)
  return (await page.locator('.code-text').innerText()).trim()
}

test('真实审批补交、扫码入班、旧码失效、按班授权与退班', async ({ browser, baseURL }) => {
  const admin = await open(browser, baseURL)
  const teacher = await open(browser, baseURL)
  const student = await open(browser, baseURL)
  await approveTeacher(admin, teacher)
  const oldCode = await createClass(teacher, '操作系统 · 甲班')
  await shot(teacher, 'course-members')
  const image = await teacher.locator('.qr-paper').screenshot()
  await sign(student, 'student', '学习同学')
  await link(student, '我的课程').click()
  await button(student, '加入课程').click()
  await student.getByLabel('选择二维码图片').setInputFiles({ name: 'class.png', mimeType: 'image/png', buffer: image })
  await expect(box(student, '邀请码')).toHaveValue(oldCode)
  await button(student, '预览课程').click()
  await expect(student.getByRole('dialog')).toContainText('操作系统 · 甲班')
  await shot(student, 'course-preview')
  await button(teacher, '重置邀请码').click()
  await button(teacher, '确认重置').click()
  await expect(teacher.locator('.code-text')).not.toHaveText(oldCode)
  await button(student, '确认加入').click()
  await expect(student.getByRole('alert')).toBeVisible()
  await button(student, '重新输入').click()
  await box(student, '邀请码').fill((await teacher.locator('.code-text').innerText()).trim())
  await button(student, '预览课程').click()
  await button(student, '确认加入').click()
  await expect(student.locator('.course-name')).toContainText('学生')
  await expect(link(student, '课程题库')).toHaveCount(0)
  await button(teacher, '刷新成员').click()
  const member = teacher.locator('.member-rows li').filter({ hasText: username('student') })
  await expect(teacher.locator('.course-header')).toContainText('1 名学生')
  await button(member, '设为助教').click()
  await button(teacher, '确认授权').click()
  await expect(member).toContainText('撤销授权')
  await expect(teacher.locator('.course-header')).toContainText('0 名学生')
  await student.bringToFront()
  await expect(link(student,'课程题库')).toBeVisible({ timeout: 15_000 })
  await expect(link(student,'课程作业')).toHaveCount(0)
  await link(student,'课程题库').click()
  await expect(heading(student,'课程题库')).toBeVisible()
  await button(member,'撤销授权').click()
  await button(teacher,'确认撤销').click()
  await expect(member).toContainText('设为助教')
  await expect(teacher.locator('.course-header')).toContainText('1 名学生')
  await expect(heading(student,'暂时无法进入')).toBeVisible({ timeout: 15_000 })
  await link(student, '查看课程目录').click()
  await button(student, '退出课程').click()
  await button(student, '确认退出课程').click()
  await expect(heading(student,'还没有加入课程')).toBeVisible()
  await Promise.all([admin, teacher, student].map(page => page.context().close()))
})
