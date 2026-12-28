import { expect, type Locator, type Page } from '@playwright/test'
import { resolve } from 'node:path'
import { mkdirSync } from 'node:fs'

export const button = (page: Page | Locator, name: string) => page.getByRole('button', { name, exact: true })
export const link = (page: Page | Locator, name: string) => page.getByRole('link', { name, exact: true })
export const heading = (page: Page, name: string) => page.getByRole('heading', { name, exact: true })

export async function shot(page: Page, name: string) {
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  const folder = process.env.MP_E2E_SCREENSHOTS
  if (!folder) return
  const dismiss = button(page, '关闭提示')
  if (await dismiss.isVisible() && !await page.getByRole('dialog').count()) await dismiss.click()
  mkdirSync(folder, { recursive: true })
  await page.screenshot({ path: resolve(folder, name + '.png'), animations: 'disabled' })
}

export async function create(page: Page) {
  await page.goto('/')
  await page.getByRole('textbox', { name: '学习主题' }).fill('操作系统')
  await page.getByRole('textbox', { name: '学习目标' }).fill('理解进程调度，掌握常用调度算法。')
  await button(page, '创建路径').click()
  await button(page, '添加模块').click()
  await page.getByLabel('模块 1 名称').fill('进程管理')
  await page.getByLabel('模块 1 名称').press('Enter')
  await page.getByLabel('知识点 1.1 名称').fill('进程调度')
  await button(page, '保存修改').click()
  await expect(heading(page, '进程调度')).toBeVisible()
}
