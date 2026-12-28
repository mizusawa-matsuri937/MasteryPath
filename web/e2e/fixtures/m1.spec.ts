import { test, expect, type Page, type Route } from '@playwright/test'
import sample from '../../../fixtures/m1.json' with { type: 'json' }

const f = sample.http
const reply = (route: Route, response: { status: number; body: unknown }) =>
  route.fulfill({ status: response.status, json: response.body })
const action = (page: Page, name: string) => page.getByRole('button', { name, exact: true })

async function useFixture(page: Page, paths: object[] = []) {
  await page.route('**/api/v1/**', async route => {
    const endpoint = new URL(route.request().url()).pathname.replace('/api/v1', '')
    switch (endpoint) {
      case '/reviews': return reply(route, f.empty)
      case '/session': return route.fulfill({ json: { learnerId: 'a' } })
      case '/auth/me': return route.fulfill({ json: { learnerId: 'a', account: null, qualification: 'NONE', application: null, canClaim: false } })
      case '/paths': return route.fulfill({ json: { items: paths } })
      case '/libraries': return reply(route, f.libraries)
      case '/libraries/lib-a/documents': return reply(route, f.documents)
      default: throw new Error('未声明的样例请求 ' + endpoint)
    }
  })
}

test('键盘建路径、添加知识点、取消编辑、冲突保留输入、刷新读回', async ({ page }) => {
  const paths: object[] = []
  const writes: { revision: number; modules: unknown[] }[] = []
  await useFixture(page, paths)
  await page.route('**/api/v1/paths', async route => {
    if (route.request().method() !== 'POST') return route.fallback()
    expect(route.request().postDataJSON()).toEqual(f.create.request)
    paths.push(f.create.body)
    await reply(route, f.create)
  })
  await page.route('**/api/v1/paths/path-a', async route => {
    const data = route.request().postDataJSON()
    writes.push(data)
    if (writes.length === 1) {
      expect(data.modules).toEqual([{ title: '进程管理', points: [{ name: '进程调度', active: true, type: '概念' }] }])
      paths[0] = f.saved.body
      await reply(route, f.saved)
    } else {
      expect(data.modules[0].id).toBe('mod-a')
      expect(data.modules[0].points[0].id).toBe('point-a')
      await reply(route, f.conflict)
    }
  })
  await page.goto('/')
  const topic = page.getByRole('textbox', { name: '学习主题' })
  await topic.focus()
  await page.keyboard.insertText('操作系统')
  await page.keyboard.press('Tab')
  await page.keyboard.insertText('理解进程调度')
  await page.keyboard.press('Tab') // 可选资料库
  await page.keyboard.press('Tab') // 建库
  await page.keyboard.press('Tab')
  await expect(action(page, '创建路径')).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.getByText('路径草稿', { exact: true })).toBeVisible()
  await action(page, '添加模块').focus()
  await page.keyboard.press('Enter')
  await expect(page.getByLabel('模块 1 名称')).toBeFocused()
  await page.keyboard.insertText('进程管理')
  await page.keyboard.press('Enter')
  const point = page.getByLabel('知识点 1.1 名称')
  await expect(point).toBeFocused()
  await page.keyboard.insertText('进程调度')
  await action(page, '保存修改').focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await action(page, '编辑地图').press('Enter')
  await point.fill('进程排队')
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /进程调度/ })).toBeVisible()
  expect(writes).toHaveLength(1)
  await action(page, '编辑地图').press('Enter')
  await point.fill('另一份草稿')
  await action(page, '保存修改').press('Enter')
  await expect(page.getByRole('alert')).toHaveText(f.conflict.body.message)
  await expect(point).toHaveValue('另一份草稿')
  await action(page, '取消').press('Enter')
  await page.reload()
  await expect(page.getByRole('button', { name: /进程调度/ })).toBeVisible()
  expect(writes.map(w => w.revision)).toEqual([1, 2])
})

test('空主题、无权限和断网都保留建路径输入', async ({ page }) => {
  await useFixture(page)
  let attempts = 0
  await page.route('**/api/v1/paths', route => {
    if (route.request().method() === 'GET') return route.fallback()
    return attempts++ === 0 ? reply(route, f.forbidden) : route.abort('internetdisconnected')
  })
  await page.goto('/')
  const topic = page.getByRole('textbox', { name: '学习主题' })
  await topic.fill('  ')
  await action(page, '创建路径').click()
  await expect(page.getByRole('alert')).toContainText('请填写学习主题')
  expect(attempts).toBe(0)
  await topic.fill('操作系统')
  await page.getByRole('checkbox', { name: '我的讲义' }).check()
  await action(page, '创建路径').click()
  await expect(page.getByRole('alert')).toContainText(f.forbidden.body.message)
  await expect(topic).toHaveValue('操作系统')
  await expect(page.getByRole('checkbox')).toBeChecked()
  await action(page, '创建路径').click()
  await expect(page.getByRole('alert')).toContainText('连接中断')
  await expect(topic).toHaveValue('操作系统')
  await expect(page.getByRole('checkbox')).toBeChecked()
  expect(attempts).toBe(2)
})

test('按标识重传，失败不影响生效版本，刷新状态与索引补建', async ({ page }) => {
  await useFixture(page, [f.saved.body])
  let posts = 0
  let failed = false
  await page.route('**/api/v1/libraries/lib-a/documents', async route => {
    if (route.request().method() === 'GET') {
      if (!failed) return reply(route, f.documents)
      return route.fulfill({ json: { items: [{ ...f.documents.body.items[0], candidate: f.failed.body }] } })
    }
    const payload = route.request().postDataBuffer()!.toString('utf8')
    expect(payload).toContain('name="documentId"')
    expect(payload).toContain('doc-a')
    expect(payload).not.toContain('allowOcr')
    if (posts++ === 0) return reply(route, f.uploadError)
    failed = true
    return reply(route, f.failed)
  })
  await page.route('**/api/v1/versions/v2/retry', async route => {
    expect(route.request().postDataJSON()).toEqual({ allowOcr: false })
    failed = false
    return reply(route, f.accepted)
  })
  await page.goto('/#/libraries/lib-a')
  await expect(page.getByText('待建索引')).toBeVisible()
  await action(page, '替换').click()
  await page.getByLabel('选择文件').setInputFiles({
    name: 'lecture.pdf', mimeType: 'application/pdf', buffer: Buffer.from('synthetic'),
  })
  await action(page, '上传新版本').click()
  await expect(page.getByRole('alert')).toHaveText(f.uploadError.body.message)
  await expect(page.getByRole('dialog')).toContainText('lecture.pdf')
  await action(page, '上传新版本').click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByRole('alert')).toContainText('处理失败')
  await expect(page.getByText('版本 v1 已生效')).toBeVisible()
  await action(page, '重试处理').click()
  await action(page, '确认重试').click()
  await expect(action(page, '补建索引')).toBeVisible()
  await page.getByRole('link', { name: '学习空间' }).click()
  await expect(page.getByRole('heading', { name: '我的学习路径' })).toBeVisible()
  await expect(page.locator('.toast')).toHaveCount(0)
})

test('扫描文件明确同意后才发起 OCR', async ({ page }) => {
  await useFixture(page)
  await page.route('**/api/v1/libraries/lib-a/documents', route => {
    const doc = f.documents.body.items[0]
    return route.fulfill({ json: { items: [{ ...doc, candidate: { ...doc.candidate, status: 'NEEDS_OCR' } }] } })
  })
  let retries = 0
  await page.route('**/api/v1/versions/v2/retry', route => {
    expect(route.request().postDataJSON()).toEqual({ allowOcr: true })
    retries++
    return reply(route, f.accepted)
  })
  await page.goto('/#/libraries')
  await action(page, '确认识别').click()
  await expect(page.getByRole('dialog')).toContainText('可能使用云端 OCR')
  await action(page, '取消').click()
  expect(retries).toBe(0)
  await action(page, '确认识别').click()
  await action(page, '允许识别').click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expect(retries).toBe(1)
})

test('来源失权后不残留原片段，未命中与检索故障区分展示', async ({ page }) => {
  await useFixture(page, [f.saved.body])
  let searches = 0
  await page.route('**/api/v1/paths/path-a/search', route => {
    if (++searches === 1) return route.fulfill({ json: sample.retrieval.fallback })
    if (searches === 2) return route.fulfill({ json: sample.retrieval.empty })
    return route.fulfill({ status: 503, json: { ...sample.retrieval.error, message: '检索暂不可用' } })
  })
  await page.route('**/api/v1/documents/doc-a/versions/v3', route => reply(route, f.forbidden))
  await page.route('**/api/v1/versions/v3/chunks/c3', route => reply(route, f.forbidden))
  await page.goto('/#/paths/path-a')
  await action(page, '检索').click()
  await expect(page.getByText(/已改用关键词检索/)).toBeVisible()
  await page.getByRole('button', { name: /第 10 页/ }).click()
  await expect(page.getByRole('alert')).toContainText('来源不可用')
  await expect(page.getByText('The scheduler selects a ready task.')).toHaveCount(0)
  await page.keyboard.press('Escape')
  await action(page, '检索').click()
  await expect(page.getByText(/资料库中未找到相关内容/)).toBeVisible()
  await action(page, '检索').click()
  await expect(page.getByRole('alert')).toContainText('检索暂不可用')
})

test('移动导航抽屉获得焦点，Esc 关闭后回到原触发器', async ({ page }) => {
  await useFixture(page, [f.saved.body])
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#/paths/path-a')
  await action(page, '切换导航').click()
  await expect(page.locator('aside :focus')).toHaveCount(1)
  await expect(page.locator('main')).toHaveAttribute('inert', '')
  await page.keyboard.press('Tab')
  await expect(page.locator('aside :focus')).toHaveCount(1)
  await page.keyboard.press('Escape')
  await expect(action(page, '切换导航')).toBeFocused()
  await expect(page.locator('main')).not.toHaveAttribute('inert', '')
})
