const { apiBase } = require('../config')

// Never persist cookies, platform codes, passwords, or API results. Authorization is
// checked by the service on each request. The learner header guards old UI actions.
let session = { cookie: '', id: '', account: null }
let opening
const pending = new Set()

function failure(status, code, message) {
  const err = new Error(message)
  err.status = status
  err.code = code
  return err
}
const changed = () => failure(409, 'SESSION_CHANGED', '登录身份已变化，请重新进入。')
const interrupted = () => failure(0, 'NETWORK_ERROR', '连接中断，请检查网络后重试。')
const invalid = () => failure(502, 'INVALID_RESPONSE', '未收到有效结果，请刷新后重试。')
function errorText(error) {
  return error && error.code && error.message ? error.message : interrupted().message
}
function learnerId() { return session.id }
function account() { return session.account }

function replace(next) {
  session = next
  opening = undefined
  const old = Array.from(pending)
  pending.clear()
  old.forEach(item => {
    item.reject(changed())
    if (item.task && item.task.abort) item.task.abort()
  })
}
function updateBadge(items) {
  const size = Array.isArray(items) ? items.length : 0
  if (size && wx.setTabBarBadge) wx.setTabBarBadge({ index: 1, text: size > 99 ? '99+' : String(size) })
  if (!size && wx.removeTabBarBadge) wx.removeTabBarBadge({ index: 1 })
}
function clear() {
  replace({ cookie: '', id: '', account: null })
  if (typeof wx !== 'undefined') updateBadge([])
}
function requireLogin(next) {
  if (session.account) return true
  const target = ['reviews', 'account'].includes(next) ? next : 'home'
  wx.reLaunch({ url: url('login', { next: target }) })
  return false
}

function cookieOf(result) {
  const headers = result.header || {}
  const values = (result.cookies || []).concat(Object.keys(headers)
    .filter(k => k.toLowerCase() === 'set-cookie').map(k => headers[k]))
  for (const raw of values) {
    const item = String(raw).match(/(?:^|,\s*)(mp_session=[a-zA-Z0-9_-]+)(?:;|,|$)/)
    if (item) return item[1]
  }
  return ''
}
function decode(result, path, kind) {
  const status = result.statusCode
  const ok = status >= 200 && status < 300
  if (ok && kind === 'downloadFile') {
    if (!result.tempFilePath) throw invalid()
    return result.tempFilePath
  }
  if (status === 204) return undefined
  let data = result.data
  if (ok && path === '/tutor/ask' && typeof data === 'string') return data
  if (typeof data === 'string') {
    try { data = JSON.parse(data) } catch (_) { data = null }
  }
  if (!ok) {
    const code = (data && data.code) || (status === 401 ? 'SESSION_REQUIRED' : 'INVALID_RESPONSE')
    const message = (data && data.message) || (status === 403 ? '当前内容不可访问。' : '服务暂时不可用，请重试。')
    if (['SESSION_CHANGED', 'SESSION_REQUIRED', 'ACCOUNT_DISABLED'].includes(code)) {
      const active = !!session.account
      clear()
      if (active) wx.reLaunch({ url: url('login', { reason: code }) })
    }
    throw failure(status, code, message)
  }
  if (!data || typeof data !== 'object') throw invalid()
  return data
}

function exchange(path, options, kind, internal) {
  const bound = session
  if (!internal && !bound.account) return Promise.reject(changed())
  if (!/^\/[a-zA-Z0-9]/.test(path) || /[\\#\r\n]/.test(path) || path.split('?')[0].split('/').includes('..') ||
    !/^(https:\/\/[a-zA-Z0-9.-]+(:\d+)?|http:\/\/(127\.0\.0\.1|localhost)(:\d+)?)\/api\/v1$/.test(apiBase)) {
    return Promise.reject(failure(0, 'INVALID_ADDRESS', '服务地址无效，请检查小程序配置。'))
  }
  const header = { 'X-MP-Client': 'miniprogram' }
  if (bound.cookie) header.Cookie = bound.cookie
  if (bound.id && path !== '/session') header['X-MP-Learner'] = bound.id
  if (kind === 'request') {
    header['Content-Type'] = 'application/json'
    header.Accept = path === '/tutor/ask' ? 'text/event-stream' : 'application/json'
  }
  return new Promise((resolve, reject) => {
    const item = { reject }
    pending.add(item)
    const fail = () => {
      pending.delete(item)
      reject(session !== bound ? changed() : interrupted())
    }
    const success = result => {
      pending.delete(item)
      if (session !== bound) return reject(changed())
      try {
        const data = decode(result, path, kind)
        if (internal) {
          const cookie = cookieOf(result)
          if (path === '/session') {
            if (!data.learnerId || (!cookie && !bound.cookie)) throw invalid()
            bound.id = data.learnerId
            bound.cookie = cookie || bound.cookie
          } else if (data.account && data.learnerId) {
            if (['/auth/login', '/wechat/login', '/wechat/confirm'].includes(path) && !cookie) throw invalid()
            if (!cookie && data.learnerId !== bound.id) throw changed()
            replace({ cookie: cookie || bound.cookie, id: data.learnerId, account: data.account })
          }
        }
        resolve(data)
      } catch (e) { reject(e) }
    }
    try {
      item.task = wx[kind](Object.assign({}, options, {
        url: apiBase + path, header, timeout: path === '/tutor/ask' ? 60000 : 30000, success, fail,
      }))
    } catch (_) { fail() }
  })
}
function request(path, options = {}) {
  const settings = { method: options.method || 'GET', dataType: path === '/tutor/ask' ? 'text' : 'json' }
  if (options.data !== undefined) settings.data = options.data
  return exchange(path, settings, 'request', false)
}
function send(path, data = {}, method = 'POST') { return request(path, { method, data }) }
function upload(path, filePath, formData = {}, name = 'file') {
  return exchange(path, { filePath, name, formData }, 'uploadFile', false)
}
function download(path) { return exchange(path, {}, 'downloadFile', false) }

function start() {
  if (session.id) return Promise.resolve()
  if (!opening) {
    const p = exchange('/session', { method: 'GET' }, 'request', true)
    opening = p
    const done = () => { if (opening === p) opening = undefined }
    p.then(done, done)
  }
  return opening
}
async function authorize(path, data) {
  const prior = session
  await start()
  if (session !== prior) throw changed()
  return exchange(path, data === undefined ? { method: 'GET' } : { method: 'POST', data }, 'request', true)
}
async function logout() {
  const prior = session
  try { await send('/auth/logout') }
  finally { if (session === prior) clear() }
}

function url(page, values = {}) {
  const fields = Object.keys(values).filter(k => values[k] !== undefined && values[k] !== null)
    .map(k => encodeURIComponent(k) + '=' + encodeURIComponent(values[k]))
  return '/pages/' + page + '/index' + (fields.length ? '?' + fields.join('&') : '')
}
function stamp(iso) {
  const ms = Date.parse(iso)
  if (!Number.isFinite(ms)) return ''
  return new Date(ms + 8 * 3600000).toISOString().slice(0, 16).replace('T', ' ').replace(/-/g, '/')
}
function percent(value) { return Number.isFinite(value) ? Math.round(value * 100) + '%' : '未练习' }

module.exports = { request, send, upload, download, requireLogin, learnerId, account, errorText,
  start, authorize, logout, clear, updateBadge, url, stamp, percent }
