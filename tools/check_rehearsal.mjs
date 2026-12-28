// Audit the demo workflow using accounts created for this run, never an operator's browser.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { resolve } from 'node:path'
import { readFileSync } from 'node:fs'

const { chromium, expect } = createRequire(resolve('web/package.json'))('@playwright/test')
const base = new URL(process.env.MP_E2E_URL)
assert.equal(base.hostname, '127.0.0.1')
const users = JSON.parse(readFileSync(0, 'utf8'))
const browser = await chromium.launch(process.env.MP_CHROME_PATH
  ? { executablePath: process.env.MP_CHROME_PATH } : { channel: 'chrome' })
const errors = []
const records = []
const byRole = (p, role, name) => p.getByRole(role, { name, exact: true }).first()
const button = (p, name) => byRole(p, 'button', name)
const link = (p, name) => byRole(p, 'link', name)

async function enter(role, width = 1280) {
  const user = users[role]
  const page = await browser.newPage({
    locale: 'zh-CN', timezoneId: 'Asia/Shanghai', viewport: { width, height: 800 },
  })
  page.setDefaultTimeout(7000)
  page.on('pageerror', err => errors.push(err.name))
  page.on('response', res => {
    const url = new URL(res.url())
    if (url.pathname.startsWith('/api/')) {
      records.push(res.status())
      if (res.status() >= 400) errors.push([res.status(), url.pathname.split('/')[3]])
    }
  })
  await page.goto(base.href)
  await link(page, '登录或注册').click()
  await page.getByLabel('账号', { exact: true }).fill(user.username)
  await page.getByLabel('密码', { exact: true }).fill(user.password)
  await button(page, '登录账号').click()
  await expect(page.locator('.identity-link')).toContainText(/个人账号|系统管理员|教师已认证/)
  return page
}

async function capture(page, name) {
  await page.evaluate(() => document.fonts.ready)
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)
  assert.equal(overflow, false, name)
  if (process.env.MP_E2E_SCREENSHOTS) {
    await page.screenshot({
      path: resolve(process.env.MP_E2E_SCREENSHOTS, 'demo-' + name + '.png'),
      animations: 'disabled',
    })
  }
  console.log('通过 ·', name)
}

async function course(page) {
  await link(page, '我的课程').click()
  await page.locator('.course-row').filter({ hasText: '操作系统原理' }).click()
  await expect(page.locator('.course-name')).toContainText('操作系统原理')
}

async function student() {
  const learner = await enter('student1')
  await expect(link(learner, '操作系统复习')).toBeVisible()
  await capture(learner, 'home')
  await link(learner, '操作系统复习').click()
  await expect(learner.getByText('进程调度').first()).toBeVisible()
  await capture(learner, 'knowledge')
  await learner.getByRole('link', { name: /待复习/ }).first().click()
  await expect(learner.locator('.review-list')).toContainText('进程状态转换')
  await capture(learner, 'reviews')
  await course(learner)
  await expect(link(learner, '课程题库')).toHaveCount(0)
  await link(learner, '课程资料').click()
  const input = learner.getByLabel('检索课程资料')
  await input.fill('就绪')
  await input.press('Enter')
  await learner.locator('.search-results button').first().click()
  await expect(learner.getByRole('dialog')).toContainText('就绪')
  await capture(learner, 'source')
  await learner.keyboard.press('Escape')
  await link(learner, '课程作业').click()
  await learner.locator('.cr-assignment a').filter({ hasText: '调度策略与时间片' }).click()
  await button(learner, '开始作答').click()
  await learner.getByLabel('我的答案', { exact: true }).fill('RR')
  await button(learner, '提交答案').click()
  await expect(learner.locator('.mp-feedback')).toContainText('回答错误')
  await expect(learner.locator('.mp-feedback')).not.toContainText(/FCFS|正确答案|First Come/)
  await capture(learner, 'hint')
  await link(learner, '向导师提问').click()
  const prompt = learner.getByLabel('向导师提问', { exact: true })
  await prompt.fill('请提示这道题的解题方向。')
  await prompt.press('Enter')
  await expect(button(learner, '回答报错')).toBeVisible({ timeout: 15000 })
  await expect(learner.locator('.answer-body')).not.toContainText(/FCFS|First Come/)
  await capture(learner, 'guided')
  await learner.setViewportSize({ width: 390, height: 844 })
  await expect(button(learner, '发送')).toBeInViewport({ ratio: 1 })
  await capture(learner, 'narrow')
}

async function teaching() {
  const teacher = await enter('teacher')
  await course(teacher)
  await link(teacher, '班级成员').click()
  await expect(teacher.locator('.member-rows')).toContainText('学习者 06')
  await expect(teacher.locator('.course-header')).toContainText('6 名学生')
  await capture(teacher, 'members')
  await link(teacher, '课程作业').click()
  await expect(button(teacher, '发布作业')).toBeVisible()
  await expect(teacher.locator('.cr-assignment')).toHaveCount(2)
  await capture(teacher, 'assignments')
  const aide = await enter('assistant')
  await course(aide)
  await link(aide, '课程题库').click()
  await expect(button(aide, '导入 Excel')).toBeVisible()
  await expect(link(aide, '课程作业')).toHaveCount(0)
  await expect(link(aide, '班级成员')).toHaveCount(0)
  await capture(aide, 'assistant')
  const admin = await enter('admin')
  await link(admin, '系统管理').click()
  await expect(admin.locator('.admin-application')).toContainText('学习者 06')
  await capture(admin, 'approvals')
  await link(admin, '系统参数').click()
  await expect(admin.getByText(/掌握判定|掌握阈值/).first()).toBeVisible()
  await capture(admin, 'settings')
  await link(admin, '审计日志').click()
  await expect(admin.locator('.admin-audit-entry').filter({ hasText: '延长作业期限' }).first()).toBeVisible()
  await capture(admin, 'audit')
}

try {
  await student()
  await teaching()
  assert.deepEqual(errors, [])
  console.log('课堂演练已完成，业务请求', records.length)
} finally {
  await browser.close()
}
