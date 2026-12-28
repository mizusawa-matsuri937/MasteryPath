import { spawnSync } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { readFileSync, realpathSync } from 'node:fs'
import { resolve, sep } from 'node:path'
import { expect, test, type APIRequestContext, type APIResponse } from '@playwright/test'
import { button, heading, link, shot } from '../study'

// Use the disposable teaching server and the same local administrator bootstrap as classroom.spec.
// One available teacher question fills the entire request. No OCR or generation is required.
test('学生手动校对、修订错因、重访同类题和删除，保留个人复习排期', async ({ page, playwright, baseURL }) => {
  const root = realpathSync(process.env.MP_E2E_SERVER || '..')
  const db = realpathSync(process.env.MP_E2E_DATABASE || resolve(root, '.local/m3-web.sqlite3'))
  if (!db.startsWith(root + sep + '.local' + sep)) throw new Error('请使用教学演练专用数据库。')
  const salt = randomBytes(5).toString('hex')
  const password = randomBytes(18).toString('base64url')
  const account = (role: string) => ({ username: 'mistakes-' + role + '-' + salt, password })
  const result = spawnSync(process.env.MP_E2E_PYTHON || resolve(root, '.venv/bin/python'), [
    '-m', 'server.identity.admin', 'create', '--username', account('review').username,
    '--display-name', '审核员', '--database', db, '--password-stdin',
  ], { cwd: root, input: password + '\n' })
  expect(result.status).toBe(0)
  const api = '/api/v1'
  const admin = await playwright.request.newContext({ baseURL })
  const teacher = await playwright.request.newContext({ baseURL })
  const learner = page.request
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.name))
  async function json(response: APIResponse) {
    expect(response.ok(), new URL(response.url()).pathname + ' ' + response.status()).toBe(true)
    return response.json()
  }
  const post = async (client: APIRequestContext, path: string, data: object) =>
    json(await client.post(api + path, { data }))
  try {
    for (const client of [admin, teacher, learner]) await json(await client.get(api + '/session'))
    await post(admin, '/auth/login', account('review'))
    await post(teacher, '/auth/register', { ...account('teacher'), displayName: '合成教师' })
    await post(learner, '/auth/register', { ...account('student'), displayName: '合成学生' })
    const application = await json(await teacher.post(api + '/teacher-applications', { multipart: {
      statement: '合成材料，仅供教学演练。',
      proof: { name: 'synthetic.pdf', mimeType: 'application/pdf',
        buffer: readFileSync(resolve('..', '.local/handouts/v1/lecture.pdf')) },
    } }))
    await post(admin, '/admin/teacher-applications/' + application.id + '/decision', {
      decision: 'APPROVED', reason: '合成材料核验通过。',
    })
    const { id, inviteCode: code } = await post(teacher, '/courses', { name: '操作系统', term: '秋季' })
    await post(learner, '/courses/preview', { code })
    await post(learner, '/courses/join', { courseId: id, code })
    const path = '/courses/' + id
    const curriculum = await json(await teacher.put(api + path + '/catalog', { data: {
      revision: 0, chapters: [{ title: '进程管理', sections: [
        { title: '调度算法', points: [{ name: '进程调度', type: '概念', active: true }] },
      ] }],
    } }))
    const pointId = curriculum.chapters[0].sections[0].points[0].id
    await post(teacher, path + '/bank', {
      pointId, kind: 'SHORT', stem: '先来先服务调度算法的英文缩写是什么？',
      correctAnswer: 'FCFS', explanation: '按到达的先后顺序处理就绪进程。',
    })
    await page.goto('/#/mistakes/' + id)
    await link(page, '录入错题').click()
    await page.getByTestId('mistake-stem').fill('时间片轮转为什么能让多个进程获得处理器时间？')
    await page.getByTestId('mistake-answer').fill('我认为它总是选择执行时间最短的进程。')
    await shot(page, 'm4-mistakes-entry')
    await button(page, '手动分类').click()
    await page.getByLabel('知识点', { exact: true }).selectOption(pointId)
    await page.getByRole('radio', { name: '概念不清' }).check()
    await button(page, '确认保存').click()
    await expect(heading(page, '错题详情')).toBeVisible()
    await expect(page.locator('.mk-progress')).toContainText('第 1 轮')
    await button(page, '更正错题').click()
    await button(page, '手动分类').click()
    await page.getByRole('radio', { name: '审题不清' }).check()
    await button(page, '保存更正').click()
    await expect(page.locator('.mk-summary')).toContainText('审题不清')
    await page.locator('.mk-revisions summary').click()
    await expect(page.locator('.mk-revisions')).toContainText('概念不清')
    await page.locator('.mk-revisions summary').click()
    await button(page, '练同类题').click()
    await expect(page.locator('.mk-active')).toContainText('教师题库')
    await page.getByLabel('我的答案', { exact: true }).fill('FCFS')
    await button(page, '提交答案').click()
    await expect(page.locator('.mk-progress')).toContainText('第 2 轮')
    await expect(page.locator('.mk-progress')).toContainText('会了 1 次')
    await shot(page, 'm4-mistakes-feedback')
    await page.setViewportSize({ width: 340, height: 740 })
    await page.reload()
    await page.getByRole('button', { name: /先来先服务调度算法/ }).click()
    await expect(page.locator('.mk-active')).toContainText('回答正确')
    await shot(page, 'm4-mistakes-mobile')
    await button(page, '删除').click()
    await button(page, '确认删除').click()
    await expect(heading(page, '还没有收录错题')).toBeVisible()
    const after = await json(await learner.get(api + path + '/catalog'))
    expect(after.chapters[0].sections[0].points[0]).toMatchObject({ mastery: .2, roundId: expect.any(String) })
    expect(errors).toEqual([])
  } finally {
    await Promise.all([admin.dispose(), teacher.dispose()])
  }
})
