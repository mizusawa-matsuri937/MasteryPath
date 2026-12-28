const api = require('../../common/api')
const platform = require('../../common/platform')

Page({
  data: {
    name: '', username: '', status: null, busy: '', confirm: '', grantExpiry: '',
    error: '', notice: '', retryGrant: false, scanUrl: api.url('scan'),
  },
  onShow() {
    if (!api.requireLogin('account') || this.data.busy) return
    const user = api.account()
    this.setData({ name: user.displayName, username: user.username, status: null, confirm: '' })
    this.refresh()
  },
  onHide() {
    if (this.data.busy) return
    this.cancel()
    this.setData({ status: null, username: '', name: '' })
  },
  onUnload() { this.gone = true; this.grant = null; this.decision = null },
  async onPullDownRefresh() {
    try { await this.refresh() } finally { wx.stopPullDownRefresh() }
  },
  async act(busy, operation) {
    if (this.data.busy || !api.requireLogin('account')) return
    const actor = api.learnerId()
    this.setData({ busy, error: '', notice: '' })
    const active = () => !this.gone && actor === api.learnerId()
    try {
      const changes = await operation(active)
      if (active() && changes) this.setData(changes)
    } catch (error) {
      if (active()) this.setData({ error: api.errorText(error) })
    } finally {
      if (active()) this.setData({ busy: '' })
    }
  },
  refresh() {
    return this.act('status', async () => ({ status: await api.request('/wechat/status') }))
  },
  ask(event) {
    if (this.data.busy) return
    this.setData({ confirm: event.currentTarget.dataset.operation, error: '', notice: '' })
  },
  cancel() {
    this.grant = null
    this.decision = null
    this.setData({ confirm: '', grantExpiry: '', error: '', notice: '', retryGrant: false })
  },
  bind() {
    if (this.data.confirm !== 'bind') return
    return this.act('bind', async active => {
      await platform.exchange('/wechat/bind', { confirm: true }, active)
      if (!active()) return
      this.setData({ confirm: '', notice: '绑定成功，后续可使用微信登录。' })
      return { status: await api.request('/wechat/status') }
    })
  },
  prepare() {
    const status = this.data.status
    if (!status || !status.linked || !status.templateId) return
    return this.act('prepare', async active => {
      const grant = await platform.exchange('/wechat/subscription/challenge', {}, active)
      if (!active()) return
      if (!grant.grantId || grant.templateId !== status.templateId || !grant.expiresAt) {
        throw platform.problem('订阅配置已变更，请刷新后重试。')
      }
      this.grant = grant
      return { confirm: 'subscribe', grantExpiry: api.stamp(grant.expiresAt) }
    })
  },
  subscribe() {
    if (this.data.confirm !== 'subscribe' || !this.grant) return
    return this.act('subscribe', async active => {
      // The WeChat prompt must execute on the tap stack. Do not await a network request first.
      const { templateId, grantId } = this.grant
      const result = await platform.subscribe(templateId)
      if (!active()) return
      this.grant = null
      this.decision = { grantId, enabled: true, result }
      this.setData({ confirm: '', grantExpiry: '' })
      return this.record(active)
    })
  },
  retry() {
    if (!this.decision) return
    return this.act('retry', active => this.record(active))
  },
  async record(active) {
    const body = this.decision
    let status
    try { status = await api.send('/wechat/subscription', body) }
    catch (err) {
      if (!active()) return
      if (err.status === 0 || err.status >= 500) {
        this.setData({ retryGrant: true })
        throw platform.problem('未收到保存确认。可以重试同一次授权，无需重复授权。')
      }
      this.decision = null
      this.setData({ retryGrant: false })
      throw err
    }
    if (!active()) return
    this.decision = null
    return { status, retryGrant: false, notice: body.result === 'accept'
      ? '订阅已记录，有到期知识点时可接收摘要。' : '未授权微信提醒，站内复习清单仍可正常使用。' }
  },
  unsubscribe() {
    if (this.data.confirm !== 'cancel') return
    return this.act('cancel', async active => {
      const status = await api.send('/wechat/subscription', { enabled: false })
      if (!active()) return
      this.cancel()
      return { status, notice: '已取消微信摘要。复习排期保持不变。' }
    })
  },
  async signOut() {
    if (this.data.busy || this.data.confirm !== 'logout') return
    this.setData({ busy: 'logout' })
    try { await api.logout() }
    catch (_) { wx.showToast({ title: '已退出本机，请检查网络', icon: 'none' }) }
    finally {
      this.cancel()
      this.setData({ status: null, username: '', name: '' })
      wx.reLaunch({ url: api.url('login') })
    }
  },
})
