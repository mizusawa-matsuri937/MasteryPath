import { expect, test, type Page, type Route } from '@playwright/test'
import { button, heading, link, shot } from '../study'

const actor = { id: 'operator', username: 'admin-test', displayName: '测试管理员', isAdmin: true }
const profile = { learnerId: 'admin-space', account: actor, qualification: 'NONE', application: null, canClaim: false }
const applicant = { id: 'candidate', displayName: '测试教员', username: 'course-demo', isAdmin: false }
const submittedAt = '2026-12-28T05:20:33Z'
const application = {
  ...applicant, accountId: applicant.id, id: 'review-a', proofName: '课程任教证明.pdf', submittedAt,
  statement: '负责本学期操作系统课程的实验教学，申请建立教学班。', status: 'PENDING', reason: null, decidedAt: null,
}
const account = { ...applicant, disabled: false, lockedUntil: '2026-12-28T07:00:00Z', qualification: 'APPROVED' }
const defaults = { loginAttempts: 5, lockMinutes: 15, coachSteps: 12, masteryThreshold: 0.8,
  chunkSize: 800, chunkOverlap: 80, model: 'model-one' }

async function fixtures(page: Page, custom: (path: string, route: Route) => Promise<void> | undefined) {
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname.slice('/api/v1'.length)
    const result = custom(path, route)
    if (result) return result
    if (path === '/session') return route.fulfill({ json: { learnerId: profile.learnerId } })
    if (path === '/auth/me') return route.fulfill({ json: profile })
    if (['/paths', '/libraries', '/courses', '/reviews', '/notifications'].includes(path)) {
      return route.fulfill({ json: { items: [] } })
    }
    throw new Error('未声明的请求 ' + path)
  })
}

test('教师证明由管理员按需下载，键盘取消不审批，通过后可在记录中核对', async ({ page }) => {
  let decided = false
  let downloads = 0
  const approved = { ...application, status: 'APPROVED', reason: '已核实', decidedAt: '2026-12-28T06:30:00Z' }
  await fixtures(page, (path, route) => {
    if (path === '/admin/teacher-applications') {
      const current = decided ? approved : application
      const filter = new URL(route.request().url()).searchParams.get('status')
      return route.fulfill({ json: { items: filter === current.status ? [current] : [] } })
    }
    if (path === '/teacher-applications/review-a/proof') {
      downloads++
      return route.fulfill({ contentType: 'application/pdf', body: '%PDF-1.4\n% synthetic proof\n%%EOF' })
    }
    if (path === '/admin/teacher-applications/review-a/decision') {
      expect(route.request().method()).toBe('POST')
      expect(route.request().postDataJSON()).toEqual({ decision: 'APPROVED', reason: '已核实' })
      decided = true
      return route.fulfill({ json: approved })
    }
  })
  await page.goto('/#/admin')
  await expect(heading(page, '系统管理')).toBeVisible()
  await expect(page.getByText(application.statement)).toBeVisible()
  expect(downloads).toBe(0)
  await shot(page, 'admin-applications')
  const event = page.waitForEvent('download')
  await button(page, '下载证明').click()
  const attachment = await event
  expect(attachment.suggestedFilename()).toBe(application.proofName)
  expect(await attachment.failure()).toBeNull()
  expect(downloads).toBe(1)
  await button(page, '驳回').press('Enter')
  await expect(page.getByLabel('驳回原因')).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(button(page, '驳回')).toBeFocused()
  expect(decided).toBe(false)
  await button(page, '通过').click()
  await page.getByLabel('审核依据').fill('已核实')
  await button(page, '确认通过').click()
  await expect(page.getByText(/暂无待审核/)).toBeVisible()
  expect(decided).toBe(true)
  await button(page, '已通过').click()
  await expect(page.getByText('已核实')).toBeVisible()
  await expect(button(page, '通过')).toHaveCount(0)
})

test('窄屏核实禁用与锁定，恢复后切换审计，失权时旧账号与详情立即清空', async ({ page }) => {
  let disabled = true
  let denied = false
  const entry = {
    id: 'row', actorId: actor.id, actorName: actor.displayName, action: 'ACCOUNT_STATUS',
    target: applicant.id, createdAt: submittedAt, reason: '已核实登录异常', before: { disabled: true }, after: { disabled: false },
  }
  await fixtures(page, (path, route) => {
    if (path === '/admin/accounts') return route.fulfill({ json: { items: [
      { ...account, disabled }, { ...account, ...actor, lockedUntil: null, qualification: 'NONE' },
    ] } })
    if (path === '/admin/accounts/candidate/status') {
      expect(route.request().postDataJSON()).toEqual({ disabled: false, reason: entry.reason })
      disabled = false
      return route.fulfill({ json: account })
    }
    if (path === '/admin/audit') return denied
      ? route.fulfill({ status: 403, json: { code: 'ACCESS_DENIED', message: '无权查看审计。' } })
      : route.fulfill({ json: { items: [entry] } })
  })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#/admin/accounts')
  await expect(page.getByText('已禁用')).toBeVisible()
  await expect(page.getByText(/临时锁定至/)).toBeVisible()
  await shot(page, 'admin-accounts-mobile')
  await button(page, '恢复账号').click()
  await page.getByLabel('操作依据').fill(entry.reason)
  await shot(page, 'admin-restore-mobile')
  await button(page, '确认恢复').click()
  await expect(page.getByText(/已解除禁用/)).toBeVisible()
  await expect(page.getByText(/临时锁定至/)).toBeVisible()
  await link(page, '审计日志').click()
  await page.getByText('查看变更前后').click()
  await expect(page.getByRole('table')).toContainText('已启用')
  await shot(page, 'admin-audit-mobile')
  await page.setViewportSize({ width: 1280, height: 800 })
  await shot(page, 'admin-audit')
  denied = true
  await button(page, '查询').click()
  await expect(page.getByRole('alert')).toContainText('无权')
  await expect(page.getByText(entry.target)).toHaveCount(0)
  await expect(page.getByText(new RegExp(entry.reason))).toHaveCount(0)
  await expect(page.getByRole('table')).toHaveCount(0)
})

test('参数确认跨版本核对，移动端保留编辑字段后以最新修订号提交', async ({ page }) => {
  let revision = 2
  const models = [defaults.model, 'a-long-approved-local-model-for-compatibility-checks']
  let writes = 0
  await fixtures(page, (path, route) => {
    if (path !== '/admin/settings') return
    if (route.request().method() === 'PUT') {
      writes++
      const body = route.request().postDataJSON()
      expect(body.revision).toBe(revision)
      if (writes === 1) {
        revision++
        return route.fulfill({ status: 409, json: { code: 'REVISION_CONFLICT', message: '更新冲突' } })
      }
      expect(body).toEqual({ revision: 3, values: { ...defaults, chunkSize: 500, coachSteps: 9 }, reason: '核对完毕' })
      revision++
    }
    const values = { ...defaults, chunkSize: revision === 2 ? 800 : 500, coachSteps: revision === 4 ? 9 : 12 }
    return route.fulfill({ json: { revision, values, models, defaults } })
  })
  await page.goto('/#/admin/settings')
  await expect(page.getByLabel('教练步数上限')).toHaveValue('12')
  await shot(page, 'admin-settings')
  await page.getByLabel('教练步数上限').fill('9')
  await button(page, '保存修改').click()
  await expect(page.getByLabel('变更依据')).toBeFocused()
  await page.getByLabel('变更依据').fill('调整上限')
  await shot(page, 'admin-settings-confirm')
  await button(page, '确认保存').click()
  await expect(page.getByRole('alert')).toContainText('其他管理员')
  await page.setViewportSize({ width: 390, height: 844 })
  await button(page, '重新读取').click()
  await expect(heading(page, '核对最新配置')).toBeVisible()
  await shot(page, 'admin-conflict-mobile')
  await button(page, '保留我的修改').click()
  await expect(page.getByLabel('段长（字符）')).toHaveValue('500')
  await expect(page.getByLabel('教练步数上限')).toHaveValue('9')
  await shot(page, 'admin-settings-mobile')
  await page.setViewportSize({ width: 320, height: 640 })
  await shot(page, 'admin-settings-narrow')
  await button(page, '保存修改').click()
  await page.getByLabel('变更依据').fill('核对完毕')
  await button(page, '确认保存').click()
  await expect(page.getByText(/参数已保存/)).toBeVisible()
  await expect(page.getByText(/当前版本 4/)).toBeVisible()
  expect(writes).toBe(2)
})
