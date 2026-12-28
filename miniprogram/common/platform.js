const { authorize, learnerId, url } = require('./api')

function problem(message) {
  const error = new Error(message)
  error.code = 'WECHAT_FAILED'
  return error
}
function invoke(method, options, message) {
  return new Promise((resolve, reject) => {
    const fail = detail => {
      const cancelled = detail && /cancel/i.test(detail.errMsg || '')
      reject(problem(cancelled ? '操作已取消。' : message))
    }
    try { wx[method](Object.assign({}, options, { success: resolve, fail })) }
    catch (_) { fail() }
  })
}
async function code() {
  const actor = learnerId()
  const result = await invoke('login', { timeout: 12000 }, '微信授权失败，可重试或使用账号密码。')
  if (!result.code || actor !== learnerId()) throw problem('登录状态已更新，请重新授权。')
  return result.code
}
async function exchange(path, body = {}, active = () => true) {
  const fresh = await code()
  if (!active()) throw problem('操作已取消。')
  return authorize(path, Object.assign({}, body, { code: fresh }))
}

async function scan() {
  const info = await invoke('scanCode', { onlyFromCamera: true, scanType: ['qrCode'] },
    '无法扫码。请检查相机权限，或改用账号密码登录。')
  const match = /^masterypath:\/\/wechat\/([A-Za-z0-9_-]{32,80})$/.exec(info.result || '')
  if (!match) throw problem('请扫描 MasteryPath 网页上的登录码或绑定码。')
  return match[1]
}

// Called synchronously from a tap, only after a separate challenge has been obtained.
async function subscribe(templateId) {
  const answer = await invoke('requestSubscribeMessage', { tmplIds: [templateId] },
    '未取得订阅授权，请检查微信设置。仍可正常查看站内复习清单。')
  const result = answer[templateId]
  if (!['accept', 'reject', 'ban', 'filter'].includes(result)) {
    throw problem('微信未返回有效授权结果，复习清单不受影响。')
  }
  return result
}

function go(next) {
  wx.reLaunch({ url: url(['reviews', 'account'].includes(next) ? next : 'home') })
}
module.exports = { exchange, scan, subscribe, go, problem }
