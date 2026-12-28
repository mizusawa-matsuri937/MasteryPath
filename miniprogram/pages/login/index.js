const api = require('../../common/api')
const platform = require('../../common/platform')

Page({
  data: { mode: 'wechat', busy: false, error: '', available: null, expires: '', scanUrl: api.url('scan') },
  onLoad(query = {}) {
    this.next = query.next
    this.setData({ error: query.reason === 'ACCOUNT_DISABLED' ? '账号已被禁用，请联系管理员。' :
      query.reason ? '登录状态已变化，请重新登录。' : '' })
  },
  onShow() {
    if (api.account()) return platform.go(this.next)
    if (!this.data.busy) this.check()
  },
  onUnload() { this.gone = true; this.ticket = null },
  async check() {
    const sequence = this.statusSequence = (this.statusSequence || 0) + 1
    try {
      const status = await api.authorize('/wechat/status')
      if (!this.gone && sequence === this.statusSequence) this.setData({ available: !!status.loginAvailable })
    } catch (_) {
      if (!this.gone && sequence === this.statusSequence) this.setData({ available: null })
    }
  },
  change(event) {
    if (this.data.busy) return
    this.ticket = null
    this.setData({ mode: event.currentTarget.dataset.mode, error: '', expires: '' })
  },
  async run(start) {
    if (this.data.busy) return
    this.setData({ busy: true, error: '' })
    try {
      const result = await start()
      if (this.gone) return
      if (result.status === 'CONFIRM_REQUIRED' && result.ticket) {
        this.ticket = result.ticket
        this.setData({ mode: 'confirm', expires: api.stamp(result.expiresAt) })
      } else if (api.account()) {
        this.ticket = null
        platform.go(this.next)
      } else throw platform.problem('登录未完成，请重试。')
    } catch (error) {
      if (!this.gone) this.setData({ error: api.errorText(error) })
    } finally {
      if (!this.gone) this.setData({ busy: false })
    }
  },
  wechat() {
    return this.run(async () => {
      await api.start()
      if (this.gone) throw platform.problem('已离开登录页。')
      return platform.exchange('/wechat/login', {}, () => !this.gone)
    })
  },
  password(event) {
    const { username, password } = event.detail.value
    if (!username.trim() || !password) return this.setData({ error: '请输入账号和密码。' })
    return this.run(() => api.authorize('/auth/login', { username: username.trim(), password }))
  },
  confirm(event) {
    const displayName = event.detail.value.displayName.trim()
    if (!displayName || !this.ticket) return this.setData({ error: '请填写显示名称，或重新发起微信登录。' })
    return this.run(() => api.authorize('/wechat/confirm', { ticket: this.ticket, displayName, confirm: true }))
  },
})
