import { createRequire } from 'node:module'
import { afterEach } from 'node:test'
import api from '../../miniprogram/common/api.js'

const require = createRequire(import.meta.url)
export function page(name) {
  const path = require.resolve('../../miniprogram/pages/' + name + '/index.js')
  delete require.cache[path]
  let current
  globalThis.Page = options => {
    current = Object.assign({}, options, {
      data: structuredClone(options.data),
      setData(value) { Object.assign(this.data, value) },
    })
  }
  require(path)
  return current
}
export const actor = { learnerId: 'student', account: { id: 'user', displayName: '同学', username: 'example' } }
export const form = value => ({ detail: { value } })
export const tap = dataset => ({ currentTarget: { dataset } })
export const signed = data => ({ statusCode: 200, cookies: ['mp_session=sample; HttpOnly; Secure'], data })

export function setup(routes = {}) {
  const calls = []
  const navigation = []
  const badges = []
  const available = {
    '/session': () => signed({ learnerId: 'guest' }),
    '/auth/login': () => signed(actor),
    ...routes,
  }
  const navigate = ({ url, success }) => { navigation.push(url); if (success) success() }
  globalThis.wx = {
    request(options) {
      const path = new URL(options.url).pathname.slice('/api/v1'.length)
      calls.push({ path, data: options.data })
      const action = available[path]
      if (!action) throw new Error('Unexpected request to ' + path)
      const response = action(options)
      if (!response) return options.fail()
      if (response.then) return void response.then(options.success, options.fail)
      options.success(response.statusCode ? response : { statusCode: 200, data: response })
    },
    reLaunch: navigate, navigateTo: navigate, switchTab: navigate,
    login: ({ success }) => success({ code: 'synthetic' }),
    setTabBarBadge: body => badges.push(body), removeTabBarBadge: () => badges.push(null),
  }
  return { calls, navigation, routes: available, badges }
}
export async function signIn() {
  await api.authorize('/auth/login', { username: 'example', password: 'synthetic' })
}
afterEach(() => {
  api.clear()
  delete globalThis.wx
  delete globalThis.Page
})
