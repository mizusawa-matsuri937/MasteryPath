// Invoked only by the disposable loopback launcher. No persisted browser profiles or traces.
import { randomUUID } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { resolve } from 'node:path'
import { arm, simultaneity, summarize } from './timing.mjs'

const require = createRequire(resolve('web/package.json'))
const { chromium, request } = require('@playwright/test')
const { base, data, plan } = JSON.parse(readFileSync(0, 'utf8'))
if (!/^http:\/\/127\.0\.0\.1:\d+\/$/.test(base)) throw Error('loopback only')
const viewport = { width: 1440, height: 1000 }
const settings = { baseURL: base, viewport, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' }
const button = (page, name) => page.getByRole('button', { name, exact: true })
const series = []
const idle = []
let stage = 'startup'

async function api(client, path, body) {
  const response = await client.fetch('/api/v1/' + path, {
    method: body ? 'POST' : 'GET', data: body, timeout: 10000, maxRedirects: 0,
  })
  if (!response.ok()) throw Error('setup request failed')
  return await response.json()
}

async function network() {
  const probe = async (path, init, size) => {
    const start = performance.now()
    const response = await fetch(base + path, { ...init, signal: AbortSignal.timeout(5000), redirect: 'error' })
    const bytes = await response.arrayBuffer()
    if (!response.ok || (size !== undefined && bytes.byteLength !== size)) throw Error('probe failed')
    return performance.now() - start
  }
  await probe('api/v1/health')
  const rttMs = []
  for (let i = 0; i < 5; i++) rttMs.push(await probe('api/v1/health'))
  const up = 8000 / await probe('__probe', { method: 'POST', body: new Uint8Array(1_000_000) }, 0)
  const down = 8000 / await probe('__probe', {}, 1_000_000)
  return {
    rttMs, upMbitPerSecond: up, downMbitPerSecond: down,
    ok: Math.max(...rttMs) <= 50 && up >= 20 && down >= 20,
  }
}

async function prepareClick(page, action, kind, expected) {
  await action.click({ trial: true })
  const { x, y } = await action.evaluate(arm, { kind, expected })
  return async () => {
    let timer
    try {
      await page.mouse.click(x, y)
      return await Promise.race([
        page.evaluate(() => window.__mpTiming ?? { status: 'failed', reason: 'monitor-lost' }),
        new Promise(resolve => {
          timer = setTimeout(() => resolve({ status: 'timedout', reason: 'no-click-or-frame' }), 10000)
        }),
      ])
    } catch {
      return { status: 'failed', reason: 'browser-action' }
    } finally {
      clearTimeout(timer)
    }
  }
}

function record(name, batches, width, count) {
  const warmup = batches.slice(0, plan.warmup)
  const measured = batches.slice(plan.warmup)
  const summary = summarize(measured.flatMap(b => b.rows), count * width)
  const warmupSummary = summarize(warmup.flatMap(b => b.rows), plan.warmup * width)
  const valid = b => b.rows.length === width && (width === 1 || b.concurrent.ok)
  const ok = summary.ok && measured.length === count && batches.every(valid)
    && warmupSummary.rendered === plan.warmup * width
  series.push({ name, ok, summary, warmupSummary, warmup, measured })
}

async function p1(browser) {
  const context = await browser.newContext(settings)
  const page = await context.newPage()
  page.setDefaultTimeout(8000)
  await api(context.request, 'session')
  await api(context.request, 'auth/login', data.login)
  for (const kind of ['map', 'card', 'reviews']) {
    stage = kind
    const batches = []
    for (let i = 0; i < plan.warmup + plan.p1; i++) {
      let sample
      try {
        let action
        if (kind === 'map') {
          await page.goto('#/')
          action = page.locator('.path-item')
        } else if (kind === 'card') {
          // Enter from the history list, never count an already-open card.
          await page.goto('#/paths/' + data.path)
          await page.locator('.study-actions a[href$="/practice"]').click()
          action = page.locator('.mp-attempts button').filter({ hasText: '时间片轮转' })
        } else {
          await page.goto('#/reviews')
          await button(page, '开始复习').waitFor()
          action = button(page, '刷新清单')
        }
        const fire = await prepareClick(page, action, kind)
        sample = await fire()
      } catch {
        sample = { status: 'failed', reason: 'preparation' }
      }
      batches.push({ rows: [sample] })
      if (sample.status !== 'visible') await page.goto('about:blank')
    }
    record(kind, batches, 1, plan.p1)
  }
  await api(context.request, 'auth/logout', {})
  await context.close()
}

async function verifySessions(sessions) {
  const ids = new Set()
  for (const [i, client] of sessions.entries()) {
    const me = await api(client, 'auth/me')
    if (me.account?.username !== 'perf-' + (i + 1)) throw Error('identity changed')
    ids.add(me.learnerId)
  }
  if (ids.size !== plan.online || ids.has(undefined)) throw Error('session count')
  return ids.size
}

async function p2(browser) {
  stage = 'enrol'
  const sessions = []
  const pages = []
  for (let i = 1; i <= plan.online; i++) {
    let client
    if (i <= plan.concurrent) {
      const context = await browser.newContext(settings)
      client = context.request
      const page = await context.newPage()
      page.setDefaultTimeout(8000)
      pages.push(page)
    } else {
      client = await request.newContext({ baseURL: base, extraHTTPHeaders: { Connection: 'close' } })
      idle.push(client)
    }
    await api(client, 'session')
    await api(client, 'auth/register', {
      username: 'perf-' + i, displayName: '合成学习者 ' + i, password: randomUUID(),
    })
    await api(client, 'courses/join', { courseId: data.course, code: data.code })
    sessions.push(client)
  }

  stage = 'start-session-check'
  const before = await verifySessions(sessions)
  const batches = []
  for (const [i, job] of data.jobs.entries()) {
    stage = 'submission-' + (i + 1)
    const triggers = []
    // Limit preparation to two pages at a time. Only the measured clicks are fanned out.
    for (let j = 0; j < pages.length; j += 2) {
      const part = await Promise.all(pages.slice(j, j + 2).map(async (page, offset) => {
        const correct = (i + j + offset + 1) % 2 === 0
        try {
          await page.goto('#/courses/' + data.course + '/assignments/' + job)
          await button(page, '开始作答').click()
          await page.getByLabel('我的答案', { exact: true }).fill(correct ? 'FCFS' : 'RR')
          return await prepareClick(page, button(page, '提交答案'), 'submit', correct ? 'correct' : 'incorrect')
        } catch {
          return async () => ({ status: 'failed', reason: 'preparation' })
        }
      }))
      triggers.push(...part)
    }
    const rows = await Promise.all(triggers.map(async (fire, k) => ({ student: k + 1, ...await fire() })))
    batches.push({ rows, concurrent: simultaneity(rows, plan.concurrent) })
    if (rows.some(r => r.status !== 'visible')) {
      for (const row of rows) {
        if (row.status !== 'visible') await pages[row.student - 1].goto('about:blank')
      }
    }
    console.error('P2', i + 1, '/', data.jobs.length, '可见', rows.filter(r => r.status === 'visible').length)
  }
  record('submit', batches, plan.concurrent, plan.rounds)
  stage = 'end-session-check'
  return { before, after: await verifySessions(sessions), idle: idle.length, pages: pages.length }
}

let browser
let result
try {
  stage = 'network'
  const transport = await network()
  stage = 'launch'
  browser = await chromium.launch(process.env.MP_CHROME_PATH
    ? { executablePath: process.env.MP_CHROME_PATH } : { channel: 'chrome' })
  const client = {
    viewport, chrome: browser.version(), node: process.version,
    playwright: require('@playwright/test/package.json').version,
  }
  if (plan.p1) await p1(browser)
  const sessions = plan.online ? await p2(browser) : undefined
  result = { ok: transport.ok && series.every(s => s.ok), client, transport, sessions, series }
} catch {
  console.error('浏览器演练中断，环节', stage)
  result = { ok: false, stoppedAt: stage, series }
} finally {
  if (browser) await browser.close()
  for (const client of idle) await client.dispose()
}
console.log(JSON.stringify(result))
