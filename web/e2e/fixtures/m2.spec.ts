import { expect, test, type Page, type Route } from '@playwright/test'
import m1 from '../../../fixtures/m1.json' with { type: 'json' }
import sample from '../../../fixtures/m2/web.json' with { type: 'json' }
import lessons from '../../../fixtures/m2/learning.json' with { type: 'json' }
import { button, heading, link, shot } from '../study'

type Handler = (path: string, route: Route) => Promise<void> | undefined
const asEvents = (messages: object[]) => messages.map(message => {
  const { event, data } = message as { event: string; data: object }
  return 'event: ' + event + '\ndata: ' + JSON.stringify(data) + '\n\n'
}).join('')
const stream = (route: Route, messages: object[]) =>
  route.fulfill({ contentType: 'text/event-stream', body: asEvents(messages) })
const empty = { items: [] }
const path = m1.http.saved.body
const saved = { ...path, modules: [{ ...path.modules[0], points: [
  ...path.modules[0].points, { id: 'point-b', name: '内存管理', type: '流程', active: true },
] }] }

async function fixtures(page: Page, handle: Handler) {
  await page.route('**/api/v1/**', async route => {
    const url = new URL(route.request().url())
    const endpoint = url.pathname.slice('/api/v1'.length)
    const response = handle(endpoint, route)
    if (response) return response
    switch (endpoint) {
      case '/session': return route.fulfill({ json: { learnerId: 'a' } })
      case '/auth/me': return route.fulfill({ json: { learnerId: 'a', account: null, qualification: 'NONE', application: null, canClaim: false } })
      case '/paths': return route.fulfill({ json: { items: [saved] } })
      case '/paths/path-a': return route.fulfill({ json: saved })
      case '/libraries': return route.fulfill({ json: m1.http.libraries.body })
      case '/reviews':
      case '/attempts':
      case '/coach/runs':
      case '/tutor/history': return route.fulfill({ json: empty })
      default: throw new Error('未声明的学习请求 ' + endpoint)
    }
  })
}

test('地图生成展示增删差异，取消不保存，重新确认才停用，原标识不丢失', async ({ page }) => {
  const updates: Array<typeof saved> = []
  await fixtures(page, (endpoint, route) => {
    if (endpoint === '/maps/draft') return route.fulfill({ json: lessons.map.response })
    if (endpoint === '/paths/path-a' && route.request().method() === 'PUT') {
      const body = route.request().postDataJSON()
      updates.push(body)
      return route.fulfill({ json: {
        ...saved, revision: 3,
        modules: body.modules.map((m: typeof saved.modules[number], n: number) => ({
          ...m,id: m.id ?? 'm' + n,
          points: m.points.map((p, i) => ({ ...p, id: p.id ?? 'p' + n + i })),
        })),
      } })
    }
  })
  await page.goto('/#/paths/path-a')
  await button(page,'重新生成地图').click()
  await expect(page.getByText('AI 生成 · 尚未保存')).toBeVisible()
  await page.getByText(/查看 .* 项差异/).click()
  await expect(page.getByText('停用“内存管理”')).toBeVisible()
  await page.getByLabel('模块 1 名称').fill('未保存模块')
  await button(page,'取消').click()
  await expect(heading(page,'进程调度')).toBeVisible()
  expect(updates).toHaveLength(0)
  await button(page,'重新生成地图').click()
  await page.getByLabel('模块 1 名称').fill('手动修订')
  await button(page,'保存修改').click()
  await expect(heading(page,'确认停用旧知识点？')).toBeVisible()
  expect(updates).toHaveLength(0)
  await button(page,'确认停用并保存').click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expect(updates).toHaveLength(1)
  expect(updates[0].modules[0].title).toBe('手动修订')
  expect(updates[0].modules.at(-1)?.points.map(p => [p.id, p.active])).toEqual([['point-a',false],['point-b',false]])
})

test('未命中、故障和中断分别提示，重发保留问题并以可信引用渲染公式', async ({ page }) => {
  const requests: Array<{question: string; retryOf?: string}> = []
  await fixtures(page, (endpoint, route) => {
    if (endpoint === '/tutor/ask') {
      requests.push(route.request().postDataJSON())
      const flows = [sample.noMatch, sample.unavailable, sample.interrupted, [
        sample.withCitation[0], { event: 'delta', data: { text: '时间为 $x^2$ [1] [99] <em>测试</em>，令 $f[n]=x[0]+x[1]$，foo[0] / a[1][2]，`[1]` 和 [1](https://example.invalid)' } },
        sample.withCitation[2], sample.withCitation[4],
      ]]
      return stream(route, flows[requests.length - 1])
    }
    if (endpoint === '/tutor/citations/ref-1') return route.fulfill({ json: { ...sample.historical, page: 10 } })
  })
  await page.goto('/#/learn/path-a/point-a/tutor')
  const prompt = page.getByRole('textbox', { name: '向导师提问' })
  for (const [question, notice] of [['问题一', '资料库中未找到相关内容'], ['问题二', '检索暂不可用'], ['问题三', '未完成']]) {
    await prompt.fill(question)
    await prompt.press('Enter')
    await expect(page.locator('.exchange').last()).toContainText(notice)
  }
  await button(page, '重发问题').click()
  await expect(button(page,'查阅出处 1')).toBeVisible()
  expect(requests[3]).toMatchObject({ question: '问题三', retryOf: 'q-1' })
  await expect(page.locator('.answer-body .katex')).toHaveCount(2)
  await expect(page.locator('.answer-body .katex annotation').first()).toHaveText('x^2')
  await expect(page.locator('.answer-body .katex annotation').last()).toHaveText('f[n]=x[0]+x[1]')
  await expect(page.locator('.answer-body').last()).toContainText('foo[0] / a[1][2]，`[1]` 和 [1](https://example.invalid)')
  await expect(page.locator('.answer-body .citation')).toHaveCount(1)
  await expect(page.locator('.answer-body em')).toHaveCount(0)
  await expect(page.getByText(/\[99\]/)).toHaveCount(0)
  await button(page, '查阅出处 1').click()
  await expect(page.getByRole('alert')).toContainText('来源不可用')
  await expect(page.getByText('The scheduler selects a ready task.')).toHaveCount(0)
})

test('切换知识点后迟到回答不可见', async ({ page }) => {
  let release!: () => void
  const blocked = new Promise<void>(resolve => { release = resolve })
  await fixtures(page, (endpoint, route) => {
    if (endpoint === '/tutor/ask') return blocked.then(() => stream(route, sample.withCitation))
  })
  await page.goto('/#/learn/path-a/point-a/tutor')
  await page.getByRole('textbox', { name: '向导师提问' }).fill('只属于调度的问题')
  const request = page.waitForRequest('**/tutor/ask')
  await button(page,'发送').click()
  await request
  await link(page,'内存管理').click()
  await expect(heading(page,'内存管理')).toBeVisible()
  release()
  await expect(heading(page,'关于“内存管理”，想从哪里开始？')).toBeVisible()
  await expect(page.locator('.exchange')).toHaveCount(0)
  await expect(page.getByText('只属于调度的问题')).toHaveCount(0)
})

test('末步等待原题，提交真实格式后同步第三次连错，不请求第 13 步', async ({ page }) => {
  const active = lessons.coach.waiting
  let answered = false
  let step = 0
  let submit = 0
  await fixtures(page, (endpoint, route) => {
    if (endpoint === '/coach/runs') return route.fulfill({ json: { items: [active] } })
    if (endpoint === '/coach/runs/run-12') return route.fulfill({ json: answered ? {
      ...active, ...lessons.coach.afterObservation, pendingCard: undefined,
      steps: active.steps.map(s => s.number === 12 ? { ...s, feedback: sample.afterSubmission.feedback } : s),
    } : active })
    if (endpoint.endsWith('/step')) {
      step++
      return route.fulfill({ json: active })
    }
    if (endpoint === '/attempts/submit') {
      expect(route.request().postDataJSON()).toEqual(sample.afterSubmission.submit)
      submit++
      answered = true
      return route.fulfill({ json: sample.afterSubmission.feedback })
    }
  })
  await page.goto('/#/learn/path-a/point-a/coach')
  await expect(page.getByText('等待作答', { exact: true })).toBeVisible()
  await page.reload()
  await expect(page.locator('.coach-latest')).toContainText(active.pendingCard.stem)
  await expect(button(page, '下一步')).toHaveCount(0)
  await page.locator('.coach-latest').getByRole('radio', { name: /阻塞/ }).check()
  await button(page.locator('.coach-latest'), '提交答案').click()
  await expect(page.locator('.coach-ending')).toContainText('连续三次答错')
  await expect(page.locator('.coach-latest')).toContainText('回答错误')
  await expect(page.getByText(/第 12 \/ 12 步/)).toBeVisible()
  await expect(button(page, '下一步')).toHaveCount(0)
  expect({ submit, step }).toEqual({ submit: 1, step: 0 })
  await shot(page, 'fixture-coach-12')
})

test('首次判分反馈丢失，用原标识读回原结果且不重交', async ({ page }) => {
  let submitted = 0
  let reads = 0
  const card = { ...lessons.coach.waiting.pendingCard, source:'TUTOR', runId: undefined }
  await fixtures(page, (endpoint, route) => {
    if (endpoint === '/attempts') return route.fulfill({ json: { items: [
      { card, feedback: submitted ? sample.afterSubmission.feedback : null },
    ] } })
    if (endpoint === '/attempts/submit') {
      submitted++
      expect(route.request().postDataJSON()).toEqual(sample.afterSubmission.submit)
      return route.abort('connectionreset')
    }
    if (endpoint === '/attempts/attempt-1') {
      reads++
      return route.fulfill({ json: { card, feedback: sample.afterSubmission.feedback } })
    }
  })
  await page.goto('/#/learn/path-a/point-a/practice')
  await page.locator('.mp-attempts button').first().click()
  await page.getByRole('radio', { name: /阻塞/ }).check()
  await button(page,'提交答案').click()
  await expect(page.getByRole('alert')).toContainText('未收到保存确认')
  await button(page,'取回结果').click()
  await expect(page.locator('.mp-study-card')).toContainText('掌握度 60%')
  await expect(page.locator('.mp-study-card')).toContainText('19:10')
  expect({submitted, reads}).toEqual({submitted: 1, reads: 1})
})

test('导师生成期间查阅前一轮引用，权限变化立即关闭原文并清空受限回答', async ({ page }) => {
  let release!: () => void
  const blocked = new Promise<void>(resolve => { release = resolve })
  let requests = 0
  await fixtures(page, (endpoint, route) => {
    if (endpoint === '/tutor/citations/ref-1') return route.fulfill({ json: sample.historical })
    if (endpoint !== '/tutor/ask') return
    if (++requests === 1) return stream(route, sample.withCitation)
    return blocked.then(() => stream(route, [
      sample.noMatch[0],
      { event: 'delta', data: { text: '中断前一段未经核验的文字' } },
      { event: 'error', data: { code: 'SOURCE_UNAVAILABLE', status: 'INCOMPLETE', message: '来源不可用，已隐藏本次回答。' } },
    ]))
  })
  await page.goto('/#/learn/path-a/point-a/tutor')
  const prompt = page.getByRole('textbox', { name: '向导师提问' })
  await prompt.fill('问题一')
  await prompt.press('Enter')
  await expect(button(page, '查阅出处 1')).toBeVisible()
  await prompt.fill('问题二')
  const request = page.waitForRequest('**/tutor/ask')
  await prompt.press('Enter')
  await request
  await button(page, '查阅出处 1').click()
  await expect(page.getByRole('dialog')).toContainText(sample.historical.text)
  release()
  await expect(page.getByRole('dialog')).toHaveCount(0, { timeout: 2000 })
  await expect(page.getByRole('alert')).toContainText('已隐藏本次回答')
  await expect(page.locator('.exchange')).toHaveCount(0)
  await expect(page.getByText(sample.historical.text)).toHaveCount(0)
  await expect(page.getByText('中断前一段未经核验的文字')).toHaveCount(0)
})

test('没有引用的回答也保留公式、代码与数组原文', async ({ page }) => {
  await fixtures(page, (endpoint, route) => {
    if (endpoint === '/tutor/ask') return stream(route, [
      sample.noMatch[0],
      { event: 'delta', data: { text: '令 $f[n]=x[0]+x[1]$，foo[0] / a[1]。\n```ts\nconst a = [1]\n```' } },
      sample.noMatch.at(-1)!,
    ])
  })
  await page.goto('/#/learn/path-a/point-a/tutor')
  await page.getByRole('textbox', { name: '向导师提问' }).fill('举例说明')
  await button(page, '发送').click()
  await expect(page.locator('.answer-notice')).toContainText('未引用资料')
  await expect(page.locator('.answer-body .katex annotation')).toHaveText('f[n]=x[0]+x[1]')
  await expect(page.locator('.answer-body')).toContainText('foo[0] / a[1]')
  await expect(page.locator('.answer-body')).toContainText('const a = [1]')
  await expect(page.locator('.citation, .answer-sources')).toHaveCount(0)
})
