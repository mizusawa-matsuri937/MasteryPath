// This function runs in the application document, serialized by Playwright.
// Watch the *trusted click* in capture phase, before React updates the screen.
export function arm(element, { kind, expected }) {
  const selector = {
    map: '.path-page button.point',
    card: '.mp-study-card textarea',
    reviews: '.review-list li .tools button.primary',
    submit: '.mp-feedback-title strong',
  }[kind]

  function usable(node) {
    if (!node || node.matches(':disabled,[readonly]') || document.hidden) return false
    const r = node.getBoundingClientRect()
    const x = r.x + r.width / 2
    const y = r.y + r.height / 2
    if (!r.width || !r.height || !node.contains(document.elementFromPoint(x, y))) return false
    for (let e = node; e; e = e.parentElement) {
      const style = getComputedStyle(e)
      if (style.visibility !== 'visible' || +style.opacity === 0 || e.inert) return false
    }
    return true
  }

  function matches(node) {
    if (!usable(node)) return false
    if (kind === 'map') return node.innerText.includes('进程调度')
    if (kind === 'card') {
      return node.closest('.mp-study-card').querySelector('.mp-card-stem').innerText.includes('时间片轮转')
    }
    if (kind === 'reviews') {
      return node.innerText.includes('开始复习') && node.closest('li').innerText.includes('进程调度')
    }
    return node.innerText.trim() === (expected === 'correct' ? '回答正确' : '回答错误')
      && node.closest('.mp-feedback').dataset.result === expected
  }

  if (!usable(element)) throw Error('action unavailable')
  window.__mpTiming = new Promise(resolve => {
    function clicked(event) {
      if (!event.isTrusted || !element.contains(event.target)) {
        resolve({ status: 'failed', reason: 'untrusted-or-missed-click' })
        return
      }
      const start = event.timeStamp
      const old = document.querySelector(selector)
      let frame
      let seen
      let timeout
      function finish(status, reason) {
        cancelAnimationFrame(frame)
        clearTimeout(timeout)
        const elapsed = performance.now() - start
        resolve({
          status, reason, clickedAt: performance.timeOrigin + start,
          visibleMs: status === 'visible' ? elapsed : null,
          observedMs: elapsed,
        })
      }
      function poll() {
        const alerts = Array.from(document.querySelectorAll('[role=alert], [role=status]'))
        if (alerts.some(a => /降级|切换为手动|暂不可用|仅保留/.test(a.innerText))) {
          return finish('degraded', 'fallback')
        }
        if (alerts.some(a => a.matches('[role=alert]') && a.innerText.trim())) {
          return finish('failed', 'application-alert')
        }
        const node = document.querySelector(selector)
        // A refresh must replace the old review list. Check two frames so that
        // the first visible frame has had a chance to paint before we stop.
        if (node && node !== old && matches(node)) {
          if (node === seen) return finish('visible')
          seen = node
        } else {
          seen = undefined
        }
        frame = requestAnimationFrame(poll)
      }
      timeout = setTimeout(() => finish('timedout', 'no-render'), 8000)
      frame = requestAnimationFrame(poll)
    }
    window.addEventListener('click', clicked, { capture: true, once: true })
  })
  const rect = element.getBoundingClientRect()
  return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 }
}

export const limitMs = 1500

export function summarize(rows, expected) {
  const visible = rows.filter(r => r.status === 'visible' && Number.isFinite(r.visibleMs) && r.visibleMs >= 0)
  const times = visible.map(r => r.visibleMs).sort((a, b) => a - b)
  const late = times.filter(t => t > limitMs).length
  const noRender = rows.filter(r => r.status === 'timedout').length
  const degraded = rows.filter(r => r.status === 'degraded').length
  return {
    expected, samples: rows.length, rendered: times.length, limitMs,
    maxMs: times.at(-1) ?? null,
    p95Ms: times[Math.ceil(times.length * 0.95) - 1] ?? null,
    failed: rows.length - times.length - noRender - degraded,
    timeouts: late + noRender, late, noRender, degraded,
    ok: rows.length === expected && times.length === expected && expected > 0 && late === 0,
  }
}

export function simultaneity(rows, count) {
  const starts = rows.map(r => r.clickedAt)
  if (rows.length !== count || !starts.every(Number.isFinite)) return { ok: false }
  const latest = Math.max(...starts)
  const spreadMs = latest - Math.min(...starts)
  if (!rows.every(r => Number.isFinite(r.visibleMs))) return { spreadMs, ok: false }
  // Browser clocks are aligned by timeOrigin. A serial set of submissions
  // cannot qualify as a concurrent wave even if every latency was short.
  const overlapMs = Math.min(...rows.map(r => r.clickedAt + r.visibleMs)) - latest
  return { spreadMs, overlapMs, ok: overlapMs > 0 }
}
