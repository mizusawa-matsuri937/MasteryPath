const api = require('../../common/api')
const platform = require('../../common/platform')

const blank = { busy: false, purpose: '', name: '', expires: '', error: '', approved: false, pairing: '' }
Page({
  data: blank,
  onHide() {
    if (this.data.purpose || this.challenge) this.cancel()
  },
  onUnload() {
    this.gone = true
    this.challenge = null
    clearTimeout(this.timer)
    this.data.pairing = ''
  },
  cancel() {
    clearTimeout(this.timer)
    this.challenge = null
    this.setData(blank)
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
      const expiresAt = Date.parse(preview.expiresAt)
      if (!name || !Number.isFinite(expiresAt)) throw platform.problem('未收到完整的账号信息，请重新扫码。')
      this.challenge = { challengeId, actor: api.learnerId(), expiresAt }
      this.setData({ name, purpose: preview.purpose, expires: api.stamp(preview.expiresAt) })
    } catch (e) {
      if (!this.gone) this.setData({ error: api.errorText(e) })
    } finally {
      if (!this.gone) this.setData({ busy: false })
    }
  },
  async confirm() {
    const pending = this.challenge
    if (this.data.busy || !pending) return
    const { challengeId, actor, expiresAt } = pending
    const current = () => !this.gone && this.challenge === pending
    this.setData({ busy: true, error: '' })
    try {
      if (!actor || actor !== api.learnerId()) throw platform.problem('身份已变化，请重新扫码。')
      const result = await platform.exchange('/wechat/qr/confirm', { challengeId, confirm: true }, current)
      if (!current()) return
      if (result.status !== 'APPROVED') throw platform.problem('确认未完成，请查看网页状态。')
      if (this.data.purpose === 'BIND') {
        if (typeof result.pairingCode !== 'string' || !/^\d{6}$/.test(result.pairingCode)) {
          throw platform.problem('未收到有效配对码，请重新扫码。')
        }
        const remain = Math.min(120000, expiresAt - Date.now())
        if (remain <= 0) throw platform.problem('配对码已过期，请重新扫码。')
        this.setData({ pairing: result.pairingCode })
        this.timer = setTimeout(() => {
          this.cancel()
          this.setData({ error: '配对码已过期，请重新扫码。' })
        }, remain)
      }
      this.setData({ approved: true })
    } catch (e) {
      if (current()) this.setData({ error: api.errorText(e), purpose: '', name: '', expires: '' })
    } finally {
      if (current()) {
        this.challenge = null
        this.setData({ busy: false })
      }
    }
  },
  back() { this.cancel(); wx.navigateBack({ fail: () => platform.go('home') }) },
})
