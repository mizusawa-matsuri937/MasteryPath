const api = require('../../common/api')
const platform = require('../../common/platform')

Page({
  data: { busy: false, purpose: '', name: '', expires: '', error: '', approved: false },
  onUnload() { this.gone = true; this.challenge = null },
  cancel() {
    this.challenge = null
    this.setData({ purpose: '', name: '', expires: '', error: '', approved: false })
  },
  async scan() {
    if (this.data.busy) return
    this.cancel()
    this.setData({ busy: true })
    try {
      const challengeId = await platform.scan()
      if (this.gone) return
      const preview = await api.authorize('/wechat/qr/preview', { challengeId })
      if (this.gone) return
      const login = preview.purpose === 'LOGIN'
      if (!login && preview.purpose !== 'BIND') throw platform.problem('请重新扫描网页二维码。')
      if (login && !api.account()) throw platform.problem('请先在小程序登录已绑定微信的账号，再到“我的”扫码。')
      const name = login ? api.account().displayName : preview.displayName
      if (!name || !preview.expiresAt) throw platform.problem('未收到完整的账号信息，请重新扫码。')
      this.challenge = { challengeId, actor: api.learnerId() }
      this.setData({ name, purpose: preview.purpose, expires: api.stamp(preview.expiresAt) })
    } catch (e) {
      if (!this.gone) this.setData({ error: api.errorText(e) })
    } finally {
      if (!this.gone) this.setData({ busy: false })
    }
  },
  async confirm() {
    if (this.data.busy || !this.challenge) return
    const { challengeId, actor } = this.challenge
    this.challenge = null
    this.setData({ busy: true, error: '' })
    try {
      if (!actor || actor !== api.learnerId()) throw platform.problem('身份已变化，请重新扫码。')
      const result = await platform.exchange('/wechat/qr/confirm', { challengeId, confirm: true }, () => !this.gone)
      if (result.status !== 'APPROVED') throw platform.problem('确认未完成，请查看网页状态。')
      if (!this.gone) this.setData({ approved: true })
    } catch (e) {
      if (!this.gone) this.setData({ error: api.errorText(e), purpose: '', name: '', expires: '' })
    } finally {
      if (!this.gone) this.setData({ busy: false })
    }
  },
  back() { wx.navigateBack({ fail: () => platform.go('home') }) },
})
