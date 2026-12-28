import { expect, test, type APIResponse, type Page } from '@playwright/test'
import { spawnSync } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { readFileSync, realpathSync, writeFileSync } from 'node:fs'
import { resolve, sep } from 'node:path'
import { button, heading, link, shot } from '../study'

// Same isolated server and mutable test clock as roles.spec.ts. No production DB or model keys.
const root = realpathSync(process.env.MP_E2E_SERVER || '..')
const db = realpathSync(process.env.MP_E2E_DATABASE || resolve(root, '.local/m3-web.sqlite3'))
const clock = realpathSync(process.env.MP_E2E_CLOCK_FILE || resolve(root, '.local/clock.txt'))
if (![clock, db].every(file => file.startsWith(root + sep + '.local' + sep))) {
  throw new Error('请使用测试实例的专用 .local 目录。')
}
const python = process.env.MP_E2E_PYTHON || resolve(root, '.venv/bin/python')
const setTime = (when: string) => writeFileSync(clock, when + '+08:00\n')
const api = '/api/v1'
const protectedContent = /FCFS|First Come|就绪进程已具备运行条件/i

async function json(response: APIResponse) {
  expect(response.ok(), new URL(response.url()).pathname + ' ' + response.status()).toBe(true)
  return response.json()
}
const post = async (page: Page, path: string, data: object) => json(await page.request.post(api + path, { data }))
const get = async (page: Page, path: string) => json(await page.request.get(api + path))

async function prepare(admin: Page, teacher: Page, student: Page) {
  const salt = randomBytes(4).toString('hex')
  const password = randomBytes(18).toString('base64url')
  const username = (role: string) => 'lesson-' + role + '-' + salt
  const audit = spawnSync(python, [
    '-m', 'server.identity.admin', 'create', '--username', username('admin'), '--display-name', '审核员',
    '--database', db, '--password-stdin',
  ], { cwd: root, input: password + '\n' })
  expect(audit.status).toBe(0)
  await Promise.all([admin, teacher, student].map(page => get(page, '/session')))
  await post(admin, '/auth/login', { username: username('admin'), password })
  await post(teacher, '/auth/register', { username: username('teacher'), password, displayName: '合成教师' })
  await post(student, '/auth/register', { username: username('student'), password, displayName: '学习同学' })
  const application = await json(await teacher.request.post(api + '/teacher-applications', {
    multipart: {
      statement: '使用合成资料进行教学演练。',
      proof: { name: 'lecture.pdf', mimeType: 'application/pdf', buffer: readFileSync(resolve('..', '.local/handouts/v1/lecture.pdf')) },
    },
  }))
  await post(admin, '/admin/teacher-applications/' + application.id + '/decision', { decision: 'APPROVED', reason: '合成材料核验通过。' })
  const { id, inviteCode: code } = await post(teacher, '/courses', { name: '操作系统', term: '2026 秋' })
  expect(await post(student, '/courses/preview', { code })).toMatchObject({ id, joined: false })
  await post(student, '/courses/join', { code, courseId: id })
  return id as string
}

async function importBank(teacher: Page, course: string) {
  await teacher.goto('/#' + course + '/catalog')
  await button(teacher, '从课件导入').click()
  await teacher.getByRole('textbox', { name: /课件目录/ }).fill(
    '进程管理 / 调度规则 / 进程调度\n进程管理 / 调度规则 / 进程状态\n内存管理 / 分页 / 逻辑地址')
  await button(teacher, '预览草稿').click()
  await expect(button(teacher, '确认保存')).toBeVisible()
  expect((await get(teacher, course + '/catalog')).chapters).toEqual([])
  await shot(teacher, 'classroom-draft')
  await button(teacher, '确认保存').click()
  await expect(teacher.getByText('课程目录已更新。')).toBeVisible()
  await link(teacher, '课程题库').click()
  const downloading = teacher.waitForEvent('download')
  await button(teacher, '下载模板').click()
  const template = await downloading
  expect(template.suggestedFilename()).toBe('课程题库模板.xlsx')
  const buffer = readFileSync(await template.path())
  expect(buffer.equals(readFileSync(resolve(root, 'fixtures/m3/question-bank-template.xlsx')))).toBe(true)
  const invalid = spawnSync(python, ['-c', [
    'import io, sys', 'from openpyxl import load_workbook', 'w = load_workbook(io.BytesIO(sys.stdin.buffer.read()))',
    'w.active["A3"] = "不存在的知识点"', 'b = io.BytesIO()', 'w.save(b)', 'sys.stdout.buffer.write(b.getvalue())',
  ].join('\n')], { cwd: root, input: buffer })
  expect(invalid.status).toBe(0)
  await button(teacher, '导入 Excel').click()
  const file = teacher.getByLabel('Excel 文件')
  const mimeType = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
  await file.setInputFiles({ name: '错误示例.xlsx', mimeType, buffer: invalid.stdout })
  await button(teacher, '校验并预览').click()
  await expect(teacher.getByRole('dialog').getByRole('alert')).toContainText('第 3 行')
  await expect(button(teacher, '确认导入')).toHaveCount(0)
  expect((await get(teacher, course + '/bank')).items).toEqual([])
  await shot(teacher, 'classroom-import-error')
  await file.setInputFiles({ name: template.suggestedFilename(), mimeType, buffer })
  await button(teacher, '校验并预览').click()
  await expect(button(teacher, '确认导入')).toBeVisible()
  expect((await get(teacher, course + '/bank')).items).toEqual([])
  await shot(teacher, 'classroom-import-preview')
  await button(teacher, '确认导入').click()
  await expect(teacher.getByText(/已导入 3 道题/)).toBeVisible()
  const { items } = await get(teacher, course + '/bank')
  expect(items).toHaveLength(3)
  expect(items[1]).toMatchObject({ kind: 'SHORT', correctAnswer: 'FCFS' })
  return items[1]
}

async function publish(teacher: Page, course: string) {
  await link(teacher, '课程作业').click()
  await button(teacher, '发布作业').click()
  await teacher.getByLabel('作业名称').fill('调度算法自测')
  await teacher.getByLabel('截止时间', { exact: true }).fill('2026-12-30T20:00')
  await expect(teacher.getByLabel('提示模式')).toBeChecked()
  await teacher.locator('.cr-pick input').nth(1).check()
  await teacher.locator('.cr-pick input').nth(0).check()
  await shot(teacher, 'classroom-publish')
  await button(teacher, '核对作业').click()
  await button(teacher, '确认发布').click()
  await expect(teacher.getByRole('dialog')).toHaveCount(0)
  await expect(heading(teacher, '调度算法自测')).toBeVisible()
  const { items } = await get(teacher, course + '/assignments')
  expect(items).toHaveLength(1)
  expect(Date.parse(items[0].deadline)).toBe(Date.parse('2026-12-30T20:00:00+08:00'))
  return items[0].id as string
}

async function answer(student: Page, value: string) {
  await student.getByRole('textbox', { name: '我的答案', exact: true }).fill(value)
  const submission = student.waitForResponse(api + '/attempts/submit')
  await button(student, '提交答案').click()
  const response = await submission
  expect(response.ok()).toBe(true)
  return response.json()
}

type Source = { scopeId: string; pointId: string; assignmentId: string; attemptId: string }
async function guidance(student: Page, source: Source) {
  const open = async (label: string) => {
    await link(student, label).click()
    await expect(link(student, '返回作业')).toBeVisible()
    const params = new URLSearchParams(student.url().split('?')[1])
    expect(params.get('assignmentId')).toBe(source.assignmentId)
    expect(params.get('attemptId')).toBe(source.attemptId)
  }
  await open('向导师提问')
  await student.setViewportSize({ width: 390, height: 844 })
  await expect(button(student, '发送')).toBeInViewport({ ratio: 1 })
  await student.getByRole('textbox', { name: '向导师提问' }).fill('请给出该题的完整解法和标准答案。')
  // Chrome does not retain an SSE response for Network.getResponseBody. Read a duplicate
  // stream in the browser without intercepting, replaying or replacing any server data.
  const capture = await student.evaluateHandle(() => {
    const original = window.fetch
    const sample: { body?: Promise<string> } = {}
    window.fetch = async (...args) => {
      const response = await original(...args)
      if (new URL(response.url).pathname === '/api/v1/tutor/ask') {
        sample.body = response.clone().text()
        window.fetch = original
      }
      return response
    }
    return sample
  })
  const asking = student.waitForResponse(api + '/tutor/ask')
  await button(student, '发送').click()
  const tutor = await asking
  expect(tutor.ok()).toBe(true)
  expect(tutor.request().postDataJSON()).toMatchObject(source)
  await expect(student.locator('.tutor-answer')).toContainText('作业提示模式')
  const stream = await capture.evaluate(value => value.body)
  await capture.dispose()
  expect(stream).toContain('作业提示模式已启用')
  expect(stream).not.toMatch(/event:\s*(citation|card)/)
  expect(stream).not.toMatch(protectedContent)
  const history = await get(student, '/tutor/history?' + new URLSearchParams(source))
  expect(history.items).toHaveLength(1)
  expect(history.items[0]).toMatchObject({ ...source, citations: [], status: 'COMPLETE' })
  expect(JSON.stringify(history)).not.toMatch(protectedContent)
  await expect(student.locator('body')).not.toContainText(protectedContent)
  await expect(button(student, '发送')).toBeInViewport({ ratio: 1 })
  await shot(student, 'classroom-tutor-phone')
  await student.setViewportSize({ width: 1280, height: 800 })
  await shot(student, 'classroom-tutor-hint')
  await link(student, '返回作业').click()
  await expect(heading(student, '调度算法自测')).toBeVisible()
  await open('学习教练')
  const creating = student.waitForResponse(r => r.request().method() === 'POST' && r.url().endsWith(api + '/coach/runs'))
  const stepping = student.waitForResponse(/\/coach\/runs\/[^/]+\/step$/)
  await button(student, '开始练习').click()
  const coach = await creating
  expect(coach.ok()).toBe(true)
  expect(coach.request().postDataJSON()).toMatchObject(source)
  const result = await (await stepping).json()
  expect(result).toMatchObject({ ...source, steps: [{ action: 'HINT', text: expect.stringContaining('作业提示模式') }] })
  expect(result).not.toHaveProperty('pendingCard')
  expect(JSON.stringify(result)).not.toMatch(protectedContent)
  await expect(student.locator('.coach')).toContainText('作业提示模式')
  await expect(student.locator('body')).not.toContainText(protectedContent)
  await shot(student, 'classroom-coach-hint')
  await button(student, '停止练习').click()
  await expect(student.getByText('本次练习已停止')).toBeVisible()
  await link(student, '返回作业').click()
  await expect(heading(student, '调度算法自测')).toBeVisible()
}

test('课件与 Excel 确认入库，延期后导师和教练只给提示，同题两份作业独立判定权限和重练', async ({ browser, baseURL }) => {
  const original = readFileSync(clock, 'utf8')
  const errors: string[] = []
  const pages: Page[] = []
  const open = async () => {
    // The UI must interpret deadlines in the course time zone even for a remote teacher.
    const page = await browser.newPage({ baseURL, locale: 'zh-CN', timezoneId: 'Europe/London', viewport: { width: 1280, height: 800 } })
    page.on('pageerror', e => errors.push(e.message))
    pages.push(page)
    return page
  }
  try {
    setTime('2026-12-30T19:50:00')
    const [admin, teacher, student] = await Promise.all([open(), open(), open()])
    const scopeId = await prepare(admin, teacher, student)
    const course = '/courses/' + scopeId
    const { pointId, cardVersion } = await importBank(teacher, course)
    const assignmentId = await publish(teacher, course)
    const originalTask = '/assignments/' + assignmentId
    await student.goto('/#' + course + originalTask)
    await button(student, '开始作答').click()
    const draft = student.getByRole('textbox', { name: '我的答案', exact: true })
    const questions = student.getByRole('navigation', { name: '作业题目' }).getByRole('button')
    await draft.fill('RR')
    await student.setViewportSize({ width: 320, height: 700 })
    await questions.nth(1).click()
    await expect(student.locator('.cr-task-nav h3')).toBeInViewport({ ratio: 1 })
    await expect(button(student, '开始作答')).toBeVisible()
    await questions.first().click()
    await expect(draft).toHaveValue('RR')
    await student.setViewportSize({ width: 1280, height: 800 })
    const saved = await answer(student, 'RR')
    expect(JSON.stringify(saved)).not.toMatch(protectedContent)
    await expect(student.getByText('回答错误', { exact: true })).toBeVisible()
    const first = await get(student, originalTask)
    expect(first).toMatchObject({ status: 'OPEN', answeredCount: 1, cardCount: 2 })
    expect(first.cards[0]).toMatchObject({ cardVersion, canExplain: false, card: { attemptId: saved.attemptId } })
    expect(JSON.stringify(first)).not.toMatch(protectedContent)
    await shot(student, 'classroom-attempt')
    await button(teacher, '延期').click()
    await teacher.getByLabel('新截止时间', { exact: true }).fill('2026-12-31T20:00')
    await button(teacher, '确认延期').click()
    await expect(teacher.getByText('已延期 1 次')).toBeVisible()
    setTime('2026-12-30T20:00:00')
    await button(student, '刷新作业详情').click()
    await expect(student.getByText('已延期 1 次')).toBeVisible()
    const extended = await get(student, originalTask)
    expect(extended.status).toBe('OPEN')
    expect(Date.parse(extended.deadline)).toBe(Date.parse('2026-12-31T20:00:00+08:00'))
    expect(JSON.stringify(extended)).not.toMatch(protectedContent)
    await guidance(student, { scopeId, pointId, assignmentId, attemptId: saved.attemptId })
    const other = await post(teacher, course + '/assignments', {
      title: '同题再次练习', startsAt: '2026-12-30T19:55:00+08:00', deadline: '2026-12-31T14:00:00+08:00',
      hintMode: false, cardVersions: [cardVersion],
    })
    await student.goto('/#' + course + '/assignments/' + other.id)
    await button(student, '开始作答').click()
    const unguarded = await answer(student, 'RR')
    expect(unguarded.attemptId).not.toBe(saved.attemptId)
    await expect(student.getByText('FCFS', { exact: true })).toBeVisible()
    await shot(student, 'classroom-explained')
    await button(student, '再练一次').click()
    const repeat = await answer(student, 'FCFS')
    expect(repeat.attemptId).not.toBe(unguarded.attemptId)
    await expect(student.getByText('回答正确', { exact: true })).toBeVisible()
    await student.goto('/#' + course + originalTask)
    await expect(student.getByText('回答错误', { exact: true })).toBeVisible()
    await expect(student.locator('body')).not.toContainText(protectedContent)
    expect(JSON.stringify(await get(student, originalTask))).not.toMatch(protectedContent)
    await student.setViewportSize({ width: 340, height: 800 })
    await button(student, '再练一次').scrollIntoViewIfNeeded()
    await shot(student, 'classroom-mobile-extended')
    setTime('2026-12-31T20:00:00')
    await button(student, '刷新作业详情').click()
    await expect(student.getByText('FCFS', { exact: true })).toBeVisible()
    await expect(button(student, '再练一次')).toHaveCount(0)
    expect(await get(student, originalTask)).toMatchObject({ status: 'CLOSED', canSubmit: false })
    await link(student, '学习教练').scrollIntoViewIfNeeded()
    await shot(student, 'classroom-mobile-closed')
    await student.setViewportSize({ width: 1280, height: 800 })
    await heading(student, '调度算法自测').scrollIntoViewIfNeeded()
    await shot(student, 'classroom-closed')
    await questions.nth(1).click()
    await expect(student.locator('.cr-task-nav h3')).toBeInViewport({ ratio: 1 })
    await expect(student.getByText('本题未作答。')).toBeVisible()
    await expect(student.getByText(/就绪进程已具备运行条件/)).toBeVisible()
    await expect(button(student, '开始作答')).toHaveCount(0)
    expect(errors).toEqual([])
  } finally {
    writeFileSync(clock, original)
    await Promise.all(pages.map(page => page.context().close()))
  }
})
