// Execute the native Page definition and only replace the WeChat transport boundary.
import { readFileSync, existsSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import vm from 'node:vm'

const root = fileURLToPath(new URL('../../miniprogram/', import.meta.url))
export const tap = dataset => ({ currentTarget: { dataset } })
export const input = (value, field) => ({ detail: { value }, ...tap({ field }) })
export const httpError = (status, code) => Object.assign(new Error(code), { status, code })
export const fixture = name => JSON.parse(readFileSync(new URL('../../fixtures/m4/' + name + '.json', import.meta.url)))

export function native(name, options = {}) {
  const { query = {}, handle = () => { throw Error('Unexpected call') }, platform = {} } = options
  const requests = [], urls = [], scheduled = []
  let user = 's1', page
  const call = async (method, path, body) => {
    requests.push({ method, path, body: structuredClone(body) })
    return handle(method, path, body)
  }
  const api = {
    updateBadge() {}, requireLogin: () => !!user, learnerId: () => user,
    url: (page, args) => '/pages/' + page + '/index?' + new URLSearchParams(args),
    send: (path, body = {}, method = 'POST') => call(method, path, body),
    request: (path, options = {}) => call(options.method || 'GET', path, options.data),
    upload: (path, filePath, formData) => call('UPLOAD', path, { filePath, formData }),
    download: path => call('DOWNLOAD', path), errorText: e => e.code && e.message || '请求失败',
    stamp: t => t || '', percent: n => Math.round(100 * n) + '%',
  }
  const redirect = ({ url }) => urls.push(url)
  const wx = {
    navigateTo: redirect, redirectTo: redirect, switchTab: redirect, showToast() {}, pageScrollTo() {},
    showModal: ({ success }) => success({ confirm: true }), ...platform,
  }
  function load(path) {
    if (path === resolve(root, 'common/api')) return api
    const filename = path + '.js'
    if (!path.startsWith(root) || !existsSync(filename)) throw new Error('Unexpected import ' + path)
    const module = { exports: {} }
    vm.runInNewContext(readFileSync(filename, 'utf8'), {
      module, wx, Page: spec => { page = spec },
      setTimeout: (fn, delay) => { scheduled.push({ fn, delay }); return scheduled.length - 1 },
      clearTimeout: n => { if (scheduled[n]) scheduled[n].cancelled = true },
      require: rel => load(resolve(dirname(filename), rel)),
    }, { filename })
    return module.exports
  }
  if (name) {
    load(resolve(root, 'pages', name, 'index'))
    page.data = structuredClone(page.data)
    page.setData = patch => Object.assign(page.data, structuredClone(patch))
    page.onLoad(query)
  }
  return { page, requests, urls, scheduled, wx,
    lib: name => load(resolve(root, 'components/study-kit', name)),
    pageLib: (dir, name) => load(resolve(root, 'pages', dir, name)),
    user: next => { user = next },
  }
}
