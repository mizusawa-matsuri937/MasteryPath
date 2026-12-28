// One isolated tab and one synthetic account. All client requests stay on loopback.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { resolve } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'

const {chromium} = createRequire(resolve('web/package.json'))('@playwright/test')
const input = JSON.parse(readFileSync(0, 'utf8'))
const {base, scope, course, point, scenario, questions, images} = input
assert.equal(new URL(base).hostname, '127.0.0.1')
const browser = await chromium.launch(process.env.MP_CHROME_PATH
  ? {executablePath: process.env.MP_CHROME_PATH} : {channel:'chrome'})
const page = await browser.newPage({viewport:{width:1280,height:800},locale:'zh-CN',timezoneId:'Asia/Shanghai'})
page.setDefaultTimeout(9000)
page.on('dialog', d => d.accept())
await page.route('**/*', route => {
  const url = new URL(route.request().url())
  return url.origin === base || ['data:','blob:'].includes(url.protocol) ? route.continue() : route.abort()
})
const api = base + '/api/v1'
const button = name => page.getByRole('button', {name, exact:true})
const route = {tutor:'learn/'+scope+'/'+point+'/tutor', coach:'learn/'+scope+'/'+point+'/coach',
  map:'paths/'+scope, ocr:'mistakes/'+course+'/new'}[scenario]
const endpoint = {tutor:'/tutor/ask',coach:'/step',map:'/maps/draft',ocr:'/mistakes/ocr'}[scenario]
const events = {tutor:37000,coach:32000,map:40500,ocr:11000}
const rows = []
let lastRequest = -Infinity
const shouldPace = scenario !== 'ocr' && !input.short

async function setup(i) {
  await page.goto('about:blank')
  await page.goto(base+'/#/'+route)
  if (scenario === 'ocr') {
    await page.getByTestId('mistake-file').setInputFiles(images[i])
    const trigger = page.getByTestId('mistake-ocr')
    await trigger.waitFor()
    await page.waitForFunction(() => document.querySelector('[data-testid=mistake-ocr]:enabled'))
    return trigger
  }
  if (scenario === 'map') return button('重新生成地图')
  if (scenario === 'coach') {
    const stop = button('停止练习')
    await page.getByRole('button',{name:/^(停止练习|开始练习|重新开始)$/}).first().waitFor()
    if (await stop.isVisible()) {
      await stop.click()
      await page.locator('.coach-ending').waitFor()
    }
    return page.getByRole('button',{name:/^(开始练习|重新开始)$/}).first()
  }
  const text = page.getByRole('textbox',{name:'向导师提问'})
  await text.fill(questions[(i+15)%20]+' 请依据讲义简短回答，标明出处，限500字。')
  assert.ok([...(await text.inputValue())].length <= 100)
  return button('发送')
}

// Install the boundary before Playwright dispatches the click. An rAF observation
// only counts a mounted, visible result. No network timestamp stands in for the DOM.
async function prepareTiming(trigger) {
  await trigger.evaluate((element, {scenario, cap}) => {
    const oldTurns = document.querySelectorAll('.exchange').length
    const visible = node => {
      if (!node || !node.getClientRects().length || getComputedStyle(node).visibility === 'hidden') return false
      const bounds = node.getBoundingClientRect()
      return bounds.bottom > 0 && bounds.right > 0 && bounds.top < innerHeight && bounds.left < innerWidth
    }
    const find = selector => document.querySelector(selector)
    window.resultTiming = new Promise(resolve => {
      element.addEventListener('click', () => {
        const start = performance.now()
        let firstMs = null
        const elapsed = () => Math.round((performance.now()-start)*10)/10
        const finish = (status, extra = {}) => resolve({
          status, ...(scenario === 'tutor' ? {firstMs} : {}),
          completeMs: status === 'ok' ? elapsed() : null, observedMs: elapsed(), ...extra
        })
        function inspect() {
          if (elapsed() > cap) return finish('timeout')
          const failure = find('.problem[role=alert], .problem, .error-message')
          if (visible(failure)) return finish('failure')
          if (scenario === 'map') {
            const module = find('[role=dialog] input[aria-label="模块 1 名称"], dialog input[aria-label="模块 1 名称"]')
            if (visible(module) && module.value && !module.disabled && !module.readOnly && !module.matches(':disabled')) return finish('ok')
          } else if (scenario === 'tutor') {
            const turn = document.querySelectorAll('.exchange')[oldTurns]
            const answer = turn?.querySelector('.answer-body')
            if (visible(answer) && /[\p{L}\p{N}]/u.test(answer.textContent)) {
              firstMs ??= elapsed()
              if (!turn.querySelector('.writing') && find('.composer button[type=submit]')) {
                return finish('ok', {characters:[...answer.textContent].length,
                  references:turn.querySelectorAll('.answer-sources button').length,
                  method:turn.dataset.method, retrieval:turn.dataset.retrieval, outcome:turn.dataset.status})
              }
            }
            if (turn && !turn.querySelector('.writing') && turn.querySelector('.answer-tools') && !answer) return finish('failure')
          } else if (scenario === 'coach') {
            const latest = find('.coach-latest .step-heading')
            if (visible(latest) && !find('.coach-ending') && /第\s*1\s*步/.test(latest.textContent)) return finish('ok')
            if (find('.coach-ending[data-status="FAILED"]') && !find('.coach-ending[data-status="STOPPED"]') && elapsed()>500) return finish('degraded')
          } else {
            const area = find('[data-testid=mistake-stem]')
            if (visible(area) && area.value.trim() && !area.disabled && !area.readOnly) {
              return finish('ok',{characters:[...area.value].length, matchedHeading:/operating\s+systems/i.test(area.value)})
            }
            if (find('.mk-photo [role=status]') && !area?.value.trim() && find('[data-testid=mistake-ocr]:enabled')) {
              const isLate = /5 秒|超时|超过/.test(find('.mk-photo [role=status]').textContent)
              return finish(isLate ? 'timeout' : 'degraded')
            }
          }
          requestAnimationFrame(inspect)
        }
        requestAnimationFrame(inspect)
      }, {once:true,capture:true})
    })
  }, {scenario, cap:events[scenario]})
}

async function sample(i) {
  const trigger = await setup(i)
  await trigger.waitFor()
  const pause = lastRequest + 7100 - performance.now()
  if (shouldPace && pause>0) await delay(pause)
  await prepareTiming(trigger)
  const response = page.waitForResponse(r=> r.request().method()==='POST' &&
    new URL(r.url()).pathname.endsWith(endpoint), {timeout:events[scenario]+3000}).catch(()=>null)
  await trigger.click()
  lastRequest = performance.now()
  const result = await page.evaluate(() => window.resultTiming)
  const http = await response
  if (!http) return {...result, status:'timeout'}
  result.http = http.status()
  if (!http.ok()) result.status = [408,504].includes(result.http) ? 'timeout' : 'failure'
  else if (scenario==='tutor') {
    if (result.status==='ok') {
      if (result.outcome==='DEGRADED' || result.method==='KEYWORD' || result.retrieval==='UNAVAILABLE') result.status='degraded'
      else if (result.outcome!=='COMPLETE' || result.characters>500 || result.retrieval!=='HIT') result.status='failure'
    }
  } else if (scenario==='ocr') {
    const data = await http.json()
    result.ocrCode = data.code
    if (result.status==='ok' && (data.code!=='OK' || !data.text?.trim())) result.status='degraded'
  } else if (scenario==='coach') {
    const data = await http.json()
    result.action = data.steps?.at(-1)?.action
    if (data.status==='FAILED') result.status='degraded'
  }
  return result
}

try {
  const auth = page.context().request
  assert.ok((await auth.get(api+'/session')).ok())
  assert.ok((await auth.post(api+'/auth/login',{data:input.login})).ok())
  const size = input.short ? 1 : 25
  for (let i=0; i<size; ++i) {
    const record = {index:i+1,warmup: !input.short && i<5}
    try { Object.assign(record, await sample(i)) }
    catch (error) {
      record.status = error.name === 'TimeoutError' ? 'timeout' : 'failure'
      record.code = error.name
      record.stage = String(error.stack || '').match(/browser[.]mjs:(\d+)/)?.[1] || 'setup'
      lastRequest = performance.now()
    }
    rows.push(record)
    // Stop broken setups early without inflating the denominator or spending more.
    if (rows.length>=2 && rows.slice(-2).every(r=>r.status!=='ok')) break
  }
  process.stdout.write(JSON.stringify({client:browser.version(),rows}))
} finally {
  await browser.close()
}
