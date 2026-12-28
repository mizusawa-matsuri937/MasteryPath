import test from 'node:test'
import assert from 'node:assert/strict'
import { arm, summarize, simultaneity } from '../../../tools/performance/client/timing.mjs'

const shown = (visibleMs, clickedAt = 100) => ({ status: 'visible', visibleMs, clickedAt })

test('nearest-rank P95 and every single-operation limit', () => {
  const values = Array.from({ length: 30 }, (_, i) => shown(30 - i))
  assert.equal(summarize(values, 30).p95Ms, 29)
  assert.equal(summarize(values, 30).maxMs, 30)
  assert.equal(summarize([shown(1500)], 1).ok, true)
  assert.equal(summarize([shown(1500.01)], 1).ok, false)
  assert.equal(summarize(values, 31).ok, false)
})

test('failure, degradation, no-render and late result are never normal successes', () => {
  const rows = ['failed', 'degraded', 'timedout'].map(status => ({ status }))
  const report = summarize([...rows, shown(1510)], 4)
  assert.equal(report.failed, 1)
  assert.equal(report.degraded, 1)
  assert.equal(report.timeouts, 2)
  assert.equal(report.noRender, 1)
  assert.equal(report.late, 1)
  assert.equal(report.ok, false)
  assert.equal(summarize(rows, 3).p95Ms, null)
})

test('a concurrent wave must overlap and have every click', () => {
  const rows = [shown(40, 1000), shown(35, 1020)]
  assert.deepEqual(simultaneity(rows, 2), { spreadMs: 20, overlapMs: 20, ok: true })
  assert.equal(simultaneity(rows, 3).ok, false)
  assert.equal(simultaneity([rows[0], shown(1, 1040)], 2).ok, false)
  assert.equal(simultaneity([rows[0], { status: 'failed' }], 2).ok, false)
})

test('the old review list, a disabled control and a single frame cannot stop the timer', async t => {
  let click, poll
  function control() {
    return {
      contains: other => !!other,
      innerText: '开始复习',
      closest: () => ({ innerText: '进程调度' }),
      getBoundingClientRect: () => ({ x: 0, y: 0, width: 10, height: 20 }),
      matches() { return this.disabled },
    }
  }
  const target = control()
  let node = control()
  const globals = {
    window: { addEventListener: (_, fn) => { click = fn } },
    document: { querySelector: () => node, querySelectorAll: () => [], elementFromPoint: () => node },
    getComputedStyle: () => ({ visibility: 'visible', opacity: '1' }),
    requestAnimationFrame: fn => { poll = fn },
    cancelAnimationFrame: () => {},
  }
  for (const [key, value] of Object.entries(globals)) {
    globalThis[key] = value
    t.after(() => delete globalThis[key])
  }
  assert.deepEqual(arm(target, { kind: 'reviews' }), { x: 5, y: 10 })
  click({ isTrusted: true, target, timeStamp: performance.now() })
  let done = false
  window.__mpTiming.then(() => { done = true })
  poll()
  poll()
  node = control()
  node.disabled = true
  poll()
  poll()
  node.disabled = false
  poll()
  await Promise.resolve()
  assert.equal(done, false)
  poll()
  assert.equal((await window.__mpTiming).status, 'visible')
  arm(target, { kind: 'reviews' })
  click({ isTrusted: false, target })
  assert.equal((await window.__mpTiming).status, 'failed')
})
