import { randomBytes } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { expect, test, type APIResponse } from '@playwright/test'
import { button, heading, link, shot } from '../study'

// Use the isolated teaching instance. Exercise the published HTTP contracts
// without seeding database rows, changing the clock or invoking a model.
test('个人学习报告与已保存的判分一致，手机切换日期并下载本人 PDF', async ({ page }) => {
  async function read(response: APIResponse) {
    expect(response.ok(), new URL(response.url()).pathname + ' ' + response.status()).toBe(true)
    return response.json()
  }
  const api = '/api/v1'
  const post = async (path: string, data: object) => read(await page.request.post(api + path, { data }))
  await read(await page.request.get(api + '/session'))
  await post('/auth/register', {
    username: 'report-' + randomBytes(6).toString('hex'), displayName: '报告演练',
    password: randomBytes(18).toString('base64url'),
  })
  const path = await post('/paths', { topic: '操作系统' })
  const saved = await read(await page.request.put(api + '/paths/' + path.id, { data: {
    topic: path.topic, revision: path.revision, goal: '', libraryIds: [],
    modules: [{ title: '进程管理', points: [{ name: '进程调度', type: '概念' }] }],
  } }))
  const card = await post('/paths/' + path.id + '/cards', {
    pointId: saved.modules[0].points[0].id, kind: 'SHORT', stem: '先来先服务的英文缩写是什么？', correctAnswer: 'FCFS',
  })
  const grade = await post('/attempts/submit', { attemptId: card.attemptId, answer: 'FCFS' })
  expect(grade.mastery).toBe(0.2)
  await page.goto('/')
  await link(page, '学习报告').click()
  await expect(heading(page, '个人报告')).toBeVisible()
  const mastery = page.getByRole('region', { name: '期末掌握度' })
  await expect(mastery).toContainText('进程调度')
  await expect(mastery).toContainText('20%')
  await expect(page.getByText('暂无到期', { exact: true })).toBeVisible()
  await shot(page, 'm4-report-desktop')

  await page.setViewportSize({ width: 320, height: 720 })
  const refresh = page.waitForResponse(response => new URL(response.url()).pathname === api + '/reports/personal')
  await button(page, '近 7 天').click()
  const { scope, start, end, reviews } = await (await refresh).json()
  expect(scope.id).toBe(path.id)
  expect(Date.parse(end) - Date.parse(start)).toBe(6 * 86400_000)
  expect(reviews).toMatchObject({ completed: 0, due: 0, rate: null })
  await expect(mastery).toContainText('20%')
  await shot(page, 'm4-report-mobile')
  const downloading = page.waitForEvent('download')
  await button(page, '导出 PDF').click()
  const file = await downloading
  expect(file.suggestedFilename()).toBe('个人学习报告-' + start + '_' + end + '.pdf')
  expect(readFileSync(await file.path()).subarray(0, 5).toString()).toBe('%PDF-')
  await file.delete()
})
